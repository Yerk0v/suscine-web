"""Account-free subscriptions in Firestore."""

import random
import re
import secrets
import time

from google.api_core.exceptions import Aborted
from google.cloud import firestore
from google.cloud.firestore_v1.base_query import FieldFilter

from suscine import subscriptions as alerts
from suscine.firestore import storage_errors
from suscine.mail import Mail
from suscine.subscriptions import ConfirmationLimit, DuplicateAlert, Subscription, digest


class FirestoreSubscriptions:
    def __init__(self, client: firestore.Client, namespace: str):
        self.client = client
        root = client.collection("runs").document(namespace)
        self.subscriptions = root.collection("subscriptions")
        self.confirmations = root.collection("confirmations")
        self.aliases = root.collection("management_links")
        self.unique = root.collection("unique_alerts")
        self.window = root.collection("limits").document("confirmations")

    @storage_errors()
    def confirmed_alerts(self) -> list[Subscription]:
        query = self.subscriptions.where(filter=FieldFilter("delivery", "==", "active"))
        return [Subscription.model_validate(doc.get("watch")) for doc in query.stream()]

    @storage_errors()
    def change_alert(
        self,
        method: str,
        token: str,
        watch: Subscription | None,
        mail: Mail | None = None,
        port: int = 8000,
        poster: str | None = None,
    ) -> dict | None:
        if method == "POST":
            token = secrets.token_urlsafe(32)
        if not re.fullmatch(r"[a-zA-Z0-9_-]{43}", token):
            return None
        key = digest(token)
        if method == "CONFIRM":
            return firestore.transactional(self._confirm)(self.client.transaction(), key)

        challenge = secrets.token_urlsafe(32) if method == "POST" and mail else None
        result = self._commit_change(method, key, watch, digest(challenge) if challenge else None)
        if challenge:
            # A retryable transaction must never perform SMTP side effects.
            try:
                alerts.send_confirmation(mail, watch, port, token, challenge, poster)
            except Exception:
                firestore.transactional(self._undo_send)(self.client.transaction(), key)
                raise
        if method in {"POST", "PUT"} and result:
            return {"token": token, "watch": result}
        return result

    def _commit_change(self, method, key, watch, challenge):
        # A contended signup can exhaust the SDK's retries. Start one fresh
        # transaction after jitter so both callers do not race again in sync.
        for attempt in range(2):
            try:
                return firestore.transactional(self._manage)(
                    self.client.transaction(), method, key, watch, challenge
                )
            except (Aborted, ValueError) as exc:
                # The SDK wraps exhausted commit attempts in ValueError.
                if not isinstance(exc, Aborted) and not isinstance(exc.__cause__, Aborted):
                    raise
                if method != "POST" or attempt:
                    raise OSError("Firestore subscription transaction aborted") from exc
                time.sleep(random.uniform(0.05, 0.2))

    def _confirm(self, tx, challenge):
        ref = self.confirmations.document(challenge)
        pending = ref.get(transaction=tx).to_dict()
        now = alerts.now_utc()
        if not pending or pending["expires"] <= now:
            return None
        tx.update(
            self.subscriptions.document(pending["id"]),
            {
                "delivery": "active",
                "confirmed": now,
                "challenge": firestore.DELETE_FIELD,
            },
        )
        tx.delete(ref)
        return {"confirmed": True}

    def _manage(self, tx, method, key, watch, challenge):
        ref = self.subscriptions.document(key)
        prior = None
        if method != "POST":
            prior = ref.get(transaction=tx).to_dict()
            if not prior:
                alias = self.aliases.document(key).get(transaction=tx).to_dict()
                if not alias:
                    return None
                key = alias["id"]
                ref = self.subscriptions.document(key)
                prior = ref.get(transaction=tx).to_dict()
                if not prior:
                    return None
            if method == "DELETE":
                self._remove(tx, ref, prior)
                return {"removed": True}
            if method == "GET":
                return self._response(key, prior)
            if method != "PUT":
                raise ValueError("Invalid method")
        if watch is None:
            raise ValueError("Missing preferences")
        if prior and prior.get("delivery"):
            old = prior["watch"]
            if watch.email != old["email"] or watch.url != old["url"]:
                raise ValueError("Create a separate alert for a different address or film")

        fingerprint = digest(watch.model_dump_json(by_alias=True))
        unique = self.unique.document(fingerprint)
        expired = None
        now = alerts.now_utc()
        if not prior or prior["fingerprint"] != fingerprint:
            owner = unique.get(transaction=tx).to_dict()
            if owner:
                if not challenge:
                    raise DuplicateAlert()
                expired = self._expired_signup(tx, owner["id"], now)
        data = dict(prior or {}, watch=watch.model_dump(by_alias=True), fingerprint=fingerprint)
        if not prior:
            data["created"] = now
            if challenge:
                self._reserve(tx, key, watch.email, now)
                if expired:
                    # The uniqueness document transfers to the new subscription below.
                    old_alert, old_challenge = expired
                    tx.delete(old_alert)
                    tx.delete(old_challenge)
                data.update(delivery="pending", challenge=challenge)
                tx.create(
                    self.confirmations.document(challenge),
                    {"id": key, "expires": now + alerts.CONFIRMATION_LIFETIME},
                )
            tx.create(ref, data)
        else:
            if prior["fingerprint"] != fingerprint:
                tx.delete(self.unique.document(prior["fingerprint"]))
            tx.set(ref, data)
        tx.set(unique, {"id": key})
        return self._response(key, data)

    def _expired_signup(self, tx, key, now):
        ref = self.subscriptions.document(key)
        data = ref.get(transaction=tx).to_dict()
        if not data or data.get("delivery") != "pending":
            raise DuplicateAlert()
        challenge = self.confirmations.document(data["challenge"])
        pending = challenge.get(transaction=tx).to_dict()
        if not pending or pending["expires"] > now:
            raise DuplicateAlert()
        return ref, challenge

    @staticmethod
    def _response(key, data):
        result = data["watch"].copy()
        if "delivery" in data:
            result.update(delivery=data["delivery"], id=key)
        return result

    def _remove(self, tx, ref, data):
        if "challenge" in data:
            tx.delete(self.confirmations.document(data["challenge"]))
        tx.delete(self.unique.document(data["fingerprint"]))
        tx.delete(ref)

    def _reserve(self, tx, key, email, now):
        # The global cap bounds this shared document to 30 recent reservations.
        window = self.window.get(transaction=tx).to_dict() or {}
        recent = {k: row for k, row in window.items() if row["sent"] > now - alerts.SEND_WINDOW}
        recipient = digest(email.casefold())
        personal = sum(row["recipient"] == recipient for row in recent.values())
        if len(recent) >= alerts.MAX_TOTAL or personal >= alerts.MAX_PER_RECIPIENT:
            raise ConfirmationLimit()
        recent[key] = {"recipient": recipient, "sent": now}
        tx.set(self.window, recent)

    def _undo_send(self, tx, key):
        ref = self.subscriptions.document(key)
        data = ref.get(transaction=tx).to_dict()
        if data and data.get("delivery") == "pending":
            window = self.window.get(transaction=tx).to_dict() or {}
            window.pop(key, None)
            tx.set(self.window, window)
            self._remove(tx, ref, data)
