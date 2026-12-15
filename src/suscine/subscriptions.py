"""Account-free alerts. Each private token manages exactly one subscription."""

import hashlib
import json
import re
import secrets
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints, model_validator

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


class DuplicateAlert(ValueError):
    pass


def change_alert(path: Path, method: str, token: str, watch: Subscription | None) -> dict | None:
    """A token's digest is the stable ID. Never return another browser's token."""
    if method == "POST":
        token = secrets.token_urlsafe(32)
    if not re.fullmatch(r"[a-zA-Z0-9_-]{43}", token):
        return None
    key = hashlib.sha256(token.encode()).hexdigest()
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
        db.execute("""CREATE TABLE IF NOT EXISTS subscriptions (
            id TEXT PRIMARY KEY, email TEXT NOT NULL, preferences TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(email, preferences)
        )""")
        if method == "GET":
            row = db.execute(
                "SELECT email, preferences FROM subscriptions WHERE id=?", (key,)
            ).fetchone()
            if row is None:
                return None
            return {"email": row[0], **json.loads(row[1])}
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
        return {"token": token, "watch": watch.model_dump(by_alias=True)}
