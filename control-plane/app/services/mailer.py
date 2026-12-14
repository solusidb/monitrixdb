"""
Lightweight SMTP helper for platform notifications (login alerts, etc.).
Fails soft: never raises to callers; logs and returns False on error.
"""
from __future__ import annotations

import logging
import os
import smtplib
import ssl
import threading
from email.message import EmailMessage
from typing import Iterable, Optional

logger = logging.getLogger(__name__)


def _env(key: str, default: str = "") -> str:
    return (os.getenv(key) or default).strip()


def smtp_configured() -> bool:
    return bool(_env("SMTP_HOST"))


def login_notify_enabled() -> bool:
    flag = _env("LOGIN_NOTIFY_ENABLED", "true").lower()
    if flag in ("0", "false", "no", "off"):
        return False
    return smtp_configured() and bool(_env("LOGIN_NOTIFY_TO", "info@monitrixdb.com"))


def send_email(
    *,
    to: Iterable[str] | str,
    subject: str,
    body_text: str,
    body_html: Optional[str] = None,
) -> bool:
    host = _env("SMTP_HOST")
    if not host:
        logger.warning("SMTP_HOST not set — email skipped: %s", subject)
        return False

    port = int(_env("SMTP_PORT", "587") or "587")
    user = _env("SMTP_USER")
    password = _env("SMTP_PASSWORD")
    mail_from = _env("SMTP_FROM") or user or "noreply@monitrixdb.com"
    use_tls = _env("SMTP_TLS", "true").lower() not in ("0", "false", "no", "off")
    use_ssl = _env("SMTP_SSL", "false").lower() in ("1", "true", "yes", "on")

    recipients = [t.strip() for t in ([to] if isinstance(to, str) else list(to)) if t and t.strip()]
    if not recipients:
        return False

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = mail_from
    msg["To"] = ", ".join(recipients)
    msg.set_content(body_text)
    if body_html:
        msg.add_alternative(body_html, subtype="html")

    try:
        if use_ssl:
            context = ssl.create_default_context()
            with smtplib.SMTP_SSL(host, port, context=context, timeout=20) as smtp:
                if user:
                    smtp.login(user, password)
                smtp.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=20) as smtp:
                smtp.ehlo()
                if use_tls:
                    smtp.starttls(context=ssl.create_default_context())
                    smtp.ehlo()
                if user:
                    smtp.login(user, password)
                smtp.send_message(msg)
        logger.info("Email sent to %s subject=%s", recipients, subject)
        return True
    except Exception as exc:
        logger.error("Failed to send email to %s (%s): %s", recipients, subject, exc, exc_info=True)
        return False


def send_email_async(**kwargs) -> None:
    """Fire-and-forget so auth latency is unaffected."""
    threading.Thread(target=send_email, kwargs=kwargs, daemon=True).start()


def notify_login_activity(
    *,
    username: str,
    email: Optional[str],
    method: str,
    success: bool,
    ip: Optional[str] = None,
    user_agent: Optional[str] = None,
    detail: Optional[str] = None,
    app_name: str = "MonitrixDB",
) -> None:
    if not login_notify_enabled():
        return

    to = _env("LOGIN_NOTIFY_TO", "info@monitrixdb.com")
    status = "SUCCESS" if success else "FAILED"
    subject = f"[{app_name}] Login {status}: {username or email or 'unknown'}"
    lines = [
        f"Application: {app_name}",
        f"Status: {status}",
        f"Username: {username or '-'}",
        f"Email: {email or '-'}",
        f"Method: {method}",
        f"IP: {ip or '-'}",
        f"User-Agent: {user_agent or '-'}",
    ]
    if detail:
        lines.append(f"Detail: {detail}")
    body = "\n".join(lines) + "\n"
    send_email_async(to=to, subject=subject, body_text=body)
