import smtplib
import ssl
from email.message import EmailMessage
from urllib.parse import urlparse

from flask import current_app


class EmailNotConfiguredError(RuntimeError):
    pass


class EmailDeliveryError(RuntimeError):
    pass


def email_delivery_configured():
    base_url = current_app.config.get("PUBLIC_BASE_URL", "")
    parsed_base_url = urlparse(base_url)
    if not parsed_base_url.netloc:
        return False
    if current_app.config.get("APP_ENV") == "production" and parsed_base_url.scheme != "https":
        return False
    if callable(current_app.config.get("EMAIL_SENDER")):
        return True
    transport_is_secure = (
        current_app.config.get("MAIL_USE_SSL")
        or current_app.config.get("MAIL_USE_TLS")
        or current_app.config.get("APP_ENV") != "production"
    )
    return bool(
        current_app.config.get("MAIL_SERVER")
        and current_app.config.get("MAIL_DEFAULT_SENDER")
        and parsed_base_url.netloc
        and transport_is_secure
    )


def account_action_url(path, token):
    base_url = current_app.config.get("PUBLIC_BASE_URL", "").rstrip("/")
    if not base_url:
        raise EmailNotConfiguredError("Public application URL is not configured.")
    from urllib.parse import urlencode

    return f"{base_url}{path}?{urlencode({'token': token})}"


def send_account_email(recipient, subject, body):
    custom_sender = current_app.config.get("EMAIL_SENDER")
    if callable(custom_sender):
        custom_sender(recipient, subject, body)
        return

    if not email_delivery_configured():
        raise EmailNotConfiguredError("Email delivery is not configured.")

    message = EmailMessage()
    message["From"] = current_app.config["MAIL_DEFAULT_SENDER"]
    message["To"] = recipient
    message["Subject"] = subject
    message.set_content(body)

    server = current_app.config["MAIL_SERVER"]
    port = current_app.config["MAIL_PORT"]
    timeout = current_app.config["MAIL_TIMEOUT"]
    use_ssl = current_app.config["MAIL_USE_SSL"]
    use_tls = current_app.config["MAIL_USE_TLS"]
    username = current_app.config["MAIL_USERNAME"]
    password = current_app.config["MAIL_PASSWORD"]

    try:
        if use_ssl:
            smtp = smtplib.SMTP_SSL(
                server,
                port,
                timeout=timeout,
                context=ssl.create_default_context(),
            )
        else:
            smtp = smtplib.SMTP(server, port, timeout=timeout)
        with smtp:
            if use_tls and not use_ssl:
                smtp.starttls(context=ssl.create_default_context())
            if username:
                smtp.login(username, password)
            smtp.send_message(message)
    except (OSError, smtplib.SMTPException) as exc:
        current_app.logger.error("Account email delivery failed.", exc_info=True)
        raise EmailDeliveryError("Account email could not be delivered.") from exc
