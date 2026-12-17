"""Account-free alerts. Each private token manages exactly one subscription."""

import hashlib
import json
import re
import secrets
import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints, model_validator

from suscine.mail import Mail, email_html, link

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class Subscription(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    email: EmailStr
    chain: Literal["cinemark", "cinepolis"]
    url: Name
    title: Name
    mode: Literal["any", "one", "range"]
    start: str = Field(alias="from")
    to: str
    cinemas: list[Annotated[str, Field(max_length=150)]] = Field(min_length=1, max_length=100)
    language: str = Field(max_length=60)
    format: str = Field(max_length=60)

    @model_validator(mode="after")
    def check_preferences(self) -> Self:
        prefix = (
            "https://www.cinemark.cl/pelicula/"
            if self.chain == "cinemark"
            else "https://cinepolis.com/cl#"
        )
        if not self.url.startswith(prefix) or not re.fullmatch(
            "[a-z0-9-]+", self.url[len(prefix) :]
        ):
            raise ValueError("Invalid movie identifier")
        if self.mode == "any":
            if self.start or self.to:
                raise ValueError("Unexpected dates")
        else:
            first, last = date.fromisoformat(self.start), date.fromisoformat(self.to)
            if first.isoformat() != self.start or last.isoformat() != self.to:
                raise ValueError("Use YYYY-MM-DD")
            days = (last - first).days + 1
            if self.mode == "one" and days != 1:
                raise ValueError("Expected a single day")
            if self.mode == "range" and not 2 <= days <= 14:
                raise ValueError("Invalid date range")
        self.cinemas = sorted(set(self.cinemas))
        if "" in self.cinemas and len(self.cinemas) > 1:
            raise ValueError("Choose all or specific cinemas")
        return self


CONFIRMATION_LIFETIME = timedelta(hours=24)
SEND_WINDOW = timedelta(hours=1)
MAX_PER_RECIPIENT = 5
MAX_TOTAL = 30


def now_utc() -> datetime:
    return datetime.now(UTC)


class ConfirmationLimit(ValueError):
    """Too many confirmation emails in the last hour."""


def reserve_confirmation(db: sqlite3.Connection, email: str, now: datetime) -> None:
    """Run inside the subscription transaction so failed sends release the slot."""
    db.execute("""CREATE TABLE IF NOT EXISTS confirmation_sends (
        recipient TEXT NOT NULL, sent_at TEXT NOT NULL
    )""")
    cutoff = (now - SEND_WINDOW).isoformat()
    db.execute("DELETE FROM confirmation_sends WHERE sent_at <= ?", (cutoff,))
    recipient = digest(email.casefold())
    total, personal = db.execute(
        "SELECT count(*), count(*) FILTER (WHERE recipient=?) FROM confirmation_sends",
        (recipient,),
    ).fetchone()
    if total >= MAX_TOTAL or personal >= MAX_PER_RECIPIENT:
        raise ConfirmationLimit()
    db.execute("INSERT INTO confirmation_sends VALUES (?, ?)", (recipient, now.isoformat()))


class DuplicateAlert(ValueError):
    pass


def digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def initialize(db: sqlite3.Connection) -> None:
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("""CREATE TABLE IF NOT EXISTS subscriptions (
            id TEXT PRIMARY KEY, email TEXT NOT NULL, preferences TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(email, preferences)
        )""")
    db.execute("""CREATE TABLE IF NOT EXISTS confirmations (
        id TEXT PRIMARY KEY REFERENCES subscriptions(id) ON DELETE CASCADE,
        challenge TEXT UNIQUE, expires TEXT NOT NULL, confirmed TEXT
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS deliveries (
        event TEXT, recipient TEXT, management TEXT UNIQUE,
        id TEXT REFERENCES subscriptions(id) ON DELETE SET NULL,
        PRIMARY KEY(event,recipient)
    )""")


def send_confirmation(
    mail: Mail, watch: Subscription, port: int, token: str, challenge: str, poster: str | None
) -> None:
    manage = link(port, token)
    confirm = f"{manage}&confirmar={challenge}"
    mail.send(
        watch.email,
        "Confirma tu alerta de Suscine",
        f"Solicitaste una alerta para {watch.title}.\n\n"
        f"Confirma tu correo dentro de 24 horas:\n{confirm}\n\n"
        f"Para editar o cancelar tu alerta:\n{manage}\n\n"
        "Si no la solicitaste, ignora este mensaje.",
        html=email_html(
            watch.title,
            "Confirma tu correo dentro de 24 horas.",
            manage,
            confirm=confirm,
            poster=poster,
        ),
    )


def change_alert(
    path: Path,
    method: str,
    token: str,
    watch: Subscription | None,
    mail: Mail | None = None,
    port: int = 8000,
    poster: str | None = None,
) -> dict | None:
    """The browser and each delivered message have private management links."""
    if method == "POST":
        token = secrets.token_urlsafe(32)
    if not re.fullmatch(r"[a-zA-Z0-9_-]{43}", token):
        return None
    key = digest(token)
    if method != "POST" and not path.exists():
        return None
    if method == "POST":
        path.parent.mkdir(parents=True, exist_ok=True)
        # Email addresses belong to the account running the local server.
        try:
            path.touch(mode=0o600, exist_ok=False)
        except FileExistsError:
            pass
    with closing(sqlite3.connect(path)) as db, db:
        initialize(db)
        now = now_utc()
        if method == "CONFIRM":
            updated = db.execute(
                """UPDATE confirmations SET confirmed=?, challenge=NULL
                   WHERE challenge=? AND expires>?""",
                (now.isoformat(), key, now.isoformat()),
            )
            return {"confirmed": True} if updated.rowcount else None
        if method != "POST":
            row = db.execute(
                """SELECT s.id, email, preferences, c.confirmed, c.expires FROM subscriptions s
                   LEFT JOIN confirmations c ON c.id=s.id
                   WHERE s.id=? OR s.id=(SELECT id FROM deliveries WHERE management=?)""",
                (key, key),
            ).fetchone()
            if row is None:
                return None
            key, email, preferences, confirmed, expires = row
            if method == "GET":
                result = {"email": email, **json.loads(preferences)}
                if expires:
                    result["delivery"] = "active" if confirmed else "pending"
                    result["id"] = key
                return result
            if (
                method == "PUT"
                and expires
                and (
                    not watch or watch.email != email or watch.url != json.loads(preferences)["url"]
                )
            ):
                raise ValueError("Create a separate alert for a different address or film")
        if method == "DELETE":
            removed = db.execute("DELETE FROM subscriptions WHERE id=?", (key,))
            return {"removed": True} if removed.rowcount else None
        if watch is None:
            raise ValueError("Missing preferences")
        prefs = watch.model_dump_json(by_alias=True, exclude={"email"})
        values = (watch.email, prefs, key)
        try:
            if method == "POST":
                db.execute("INSERT INTO subscriptions(email,preferences,id) VALUES(?,?,?)", values)
            elif method == "PUT":
                updated = db.execute(
                    "UPDATE subscriptions SET email=?,preferences=? WHERE id=?", values
                )
                if not updated.rowcount:
                    return None
            else:
                raise ValueError("Invalid method")
        except sqlite3.IntegrityError as exc:
            raise DuplicateAlert from exc
        result = watch.model_dump(by_alias=True)
        if method == "POST" and mail:
            reserve_confirmation(db, watch.email, now)
            challenge = secrets.token_urlsafe(32)
            expires = (now + CONFIRMATION_LIFETIME).isoformat()
            db.execute(
                "INSERT INTO confirmations(id,challenge,expires) VALUES(?,?,?)",
                (key, digest(challenge), expires),
            )
            send_confirmation(mail, watch, port, token, challenge, poster)
            result.update(delivery="pending", id=key)
        elif method == "PUT" and expires:
            result.update(delivery="active" if confirmed else "pending", id=key)
        return {"token": token, "watch": result}


def confirmed_alerts(path: Path) -> list[Subscription]:
    """Read a snapshot without holding a database connection during collection."""
    if not path.exists():
        return []
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='confirmations'"
        ).fetchone():
            return []
        rows = db.execute("""
            SELECT email, preferences FROM subscriptions JOIN confirmations USING(id)
            WHERE confirmed IS NOT NULL
        """)
        return [Subscription(email=email, **json.loads(prefs)) for email, prefs in rows]
