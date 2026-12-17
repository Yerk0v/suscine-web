"""Opt-in Gmail delivery with an explicit, trusted link origin."""

import os
import re
import smtplib
import ssl
from dataclasses import dataclass, field
from email.headerregistry import Address
from email.message import EmailMessage
from html import escape

from dotenv import dotenv_values
from pydantic import EmailStr, TypeAdapter


@dataclass(frozen=True)
class Mail:
    username: str
    password: str = field(repr=False)
    name: str

    @classmethod
    def load(cls):
        public_origin()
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

    def send(self, recipient: str, subject: str, body: str, *, html: str | None = None) -> None:
        message = EmailMessage()
        message["From"] = Address(self.name, addr_spec=self.username)
        message["To"] = Address(addr_spec=recipient)
        message["Subject"] = subject
        message.set_content(body)
        if html:
            message.add_alternative(html, subtype="html")
        with smtplib.SMTP("smtp.gmail.com", 587, timeout=10) as client:
            client.starttls(context=ssl.create_default_context())
            client.login(self.username, self.password)
            client.send_message(message)


def public_origin() -> str:
    """Only accept an operator-supplied HTTPS hostname. Never use an HTTP Host header."""
    value = os.environ.get("SUSCINE_PUBLIC_URL", "")
    if not value:
        return ""
    label = r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
    if not re.fullmatch(rf"https://(?:{label}\.)+[a-zA-Z]{{2,63}}/?", value):
        raise ValueError("SUSCINE_PUBLIC_URL must be an HTTPS origin without a path")
    return value.rstrip("/")


def link(port: int, token: str) -> str:
    origin = public_origin() or f"http://127.0.0.1:{port}"
    return f"{origin}/#alerta={token}"


def email_html(
    title: str,
    details: str,
    manage: str,
    *,
    confirm: str | None = None,
    poster: str | None = None,
    heading: str = "Nueva función",
) -> str:
    """Render the same actions as the plain text message without tracking links."""

    def button(url: str, label: str) -> str:
        return (
            f'<a href="{escape(url)}" style="display:inline-block;color:#141418;'
            "background:#ff9063;padding:14px 20px;border-radius:12px;"
            f'font-weight:bold;text-decoration:none">{label}</a>'
        )

    image = (
        f'<img src="{escape(poster)}" width="144" alt="" style="border-radius:12px">'
        if poster
        else ""
    )
    if confirm:
        heading = "Confirma tu alerta"
        action = button(confirm, "Confirmar mi correo")
        note = "Si no solicitaste esta alerta, ignora este correo."
    else:
        action = button(manage.split("#")[0], "Ver cartelera")
        note = "Horarios en hora de Santiago. Revisa la disponibilidad en el cine."
    hint = (
        "Guarda este correo. El enlace para administrar tu alerta es privado."
        if manage.startswith("https://")
        else "Abre los enlaces en el computador que ejecuta Suscine."
    )
    return f"""<!doctype html>
<html lang="es-CL"><body style="margin:0;padding:20px;background:#141418">
<div style="max-width:480px;margin:auto;overflow-wrap:anywhere;
font:16px/1.5 Arial,sans-serif;color:#fff6e6">
<strong style="color:#ff966d;font-size:22px">Suscine</strong>
<p>{escape(heading)}</p>{image}
<h1 style="font-size:26px;line-height:1.2">{escape(title)}</h1>
<p>{escape(details).replace(chr(10), "<br>")}</p>
<p>{action}</p>
<p style="color:#d0c9c4;font-size:14px">{note}</p>
<a style="color:#ffb398" href="{escape(manage)}">Editar o cancelar mi alerta</a>
<p style="color:#d0c9c4;font-size:13px">{hint}</p>
</div></body></html>"""
