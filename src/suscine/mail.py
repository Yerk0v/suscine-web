"""Opt-in Gmail delivery for the loopback server."""

import os
import smtplib
import ssl
from dataclasses import dataclass, field
from email.headerregistry import Address
from email.message import EmailMessage

from dotenv import dotenv_values
from pydantic import EmailStr, TypeAdapter


@dataclass(frozen=True)
class Mail:
    username: str
    password: str = field(repr=False)
    name: str

    @classmethod
    def load(cls):
        config = {**dotenv_values(".env", interpolate=False), **os.environ}
        try:
            username = TypeAdapter(EmailStr).validate_python(config["SMTP_USERNAME"])
            password = "".join(config["SMTP_PASSWORD"].split())
            name = config.get("SMTP_FROM_NAME") or "Suscine"
            if (
                not password
                or config["SMTP_HOST"] != "smtp.gmail.com"
                or config["SMTP_PORT"] != "587"
            ):
                raise ValueError
            Address(name, addr_spec=username)
        except (KeyError, AttributeError, ValueError):
            raise ValueError("Check Gmail SMTP settings in .env") from None
        return cls(username, password, name)

    def send(self, recipient: str, subject: str, body: str) -> None:
        message = EmailMessage()
        message["From"] = Address(self.name, addr_spec=self.username)
        message["To"] = Address(addr_spec=recipient)
        message["Subject"] = subject
        message.set_content(body)
        with smtplib.SMTP("smtp.gmail.com", 587, timeout=10) as client:
            client.starttls(context=ssl.create_default_context())
            client.login(self.username, self.password)
            client.send_message(message)


def link(port: int, token: str) -> str:
    return f"http://127.0.0.1:{port}/#alerta={token}"
