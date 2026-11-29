
import json
import smtplib
import ssl
from email.message import EmailMessage

import httpx

from .settings import Settings


class MailDeliveryError(Exception):
    pass


def send_code(settings: Settings, recipient: str, code: str) -> None:
    subject = "Код входа в Vio Games"
    body = (
        f"Ваш код входа: {code}\n"
        f"Код действует {settings.otp_ttl_seconds} сек. и доступен для одного входа.\n"
        "Если вы не запрашивали код, проигнорируйте письмо."
    )
    try:
        if settings.mail_backend == "smtp":
            message = EmailMessage()
            message["From"] = settings.mail_from
            message["To"] = recipient
            message["Subject"] = subject
            message.set_content(body)
            send_smtp(settings, message)
        else:
            response = httpx.post(
                settings.mail_relay_url,
                headers={"X-Mail-Relay-Key": settings.mail_relay_secret.get_secret_value()},
                json={"to": recipient, "code": code, "ttl_seconds": settings.otp_ttl_seconds},
                timeout=settings.mail_timeout_seconds,
            )
            response.raise_for_status()
            if response.json() != {"ok": True}:
                raise MailDeliveryError("Unexpected mail relay response")

    except httpx.ConnectError as error:
        raise MailDeliveryError(
            f"ConnectError: {error}"
        ) from None

    except httpx.HTTPStatusError as error:
        raise MailDeliveryError(
            f"HTTPStatusError: {error.response.status_code}"
        ) from None

    except (OSError, smtplib.SMTPException, httpx.HTTPError, json.JSONDecodeError) as error:
        raise MailDeliveryError(type(error).__name__) from None


def send_smtp(settings: Settings, message: EmailMessage) -> None:
    options = {
        "host": settings.smtp_host,
        "port": settings.smtp_port,
        "timeout": settings.mail_timeout_seconds,
    }
    context = ssl.create_default_context()
    connection = (
        smtplib.SMTP_SSL(**options, context=context)
        if settings.smtp_tls == "ssl"
        else smtplib.SMTP(**options)
    )
    with connection:
        if settings.smtp_tls == "starttls":
            connection.starttls(context=context)
        if settings.smtp_username:
            connection.login(settings.smtp_username, settings.smtp_password.get_secret_value())
        connection.send_message(message)
