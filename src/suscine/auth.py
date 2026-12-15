"""One local account. Signing keys last for one server process."""

import base64
import secrets
import time

import jwt

USER = "suscine"
LIFETIME = 1800


class Auth:
    def __init__(self, password: str):
        if not password.strip():
            raise ValueError("A local password is required")
        self.credentials = f"{USER}:{password}".encode()
        self.key = secrets.token_bytes(32)

    def issue(self, header: str) -> str | None:
        scheme, _, value = header.partition(" ")
        if scheme.lower() != "basic":
            return None
        try:
            supplied = base64.b64decode(value, validate=True)
        except ValueError:
            return None
        if not secrets.compare_digest(supplied, self.credentials):
            return None
        now = int(time.time())
        return jwt.encode(
            {"sub": USER, "iat": now, "exp": now + LIFETIME},
            self.key,
            algorithm="HS256",
        )

    def accepts(self, header: str) -> bool:
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "bearer":
            return False
        try:
            claims = jwt.decode(
                token, self.key, algorithms=["HS256"], options={"require": ["sub", "iat", "exp"]}
            )
        except jwt.InvalidTokenError:
            return False
        return claims["sub"] == USER
