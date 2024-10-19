"""Email provider abstraction.

console  → log to stdout (dev default)
smtp     → send via SMTP_* settings
"""

from __future__ import annotations

import logging
import smtplib
from abc import ABC, abstractmethod
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from core.config import get_settings

logger = logging.getLogger(__name__)


class EmailProvider(ABC):
    @abstractmethod
    def send(self, *, to: str, subject: str, body_html: str) -> None: ...


class ConsoleEmailProvider(EmailProvider):
    def send(self, *, to: str, subject: str, body_html: str) -> None:
        logger.info(
            "email_console",
            extra={"to": to, "subject": subject},
        )


class SmtpEmailProvider(EmailProvider):
    def send(self, *, to: str, subject: str, body_html: str) -> None:
        settings = get_settings()
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = settings.email_from
        msg["To"] = to
        msg.attach(MIMEText(body_html, "html", "utf-8"))
        try:
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=30) as s:
                s.starttls()
                if settings.smtp_username:
                    s.login(settings.smtp_username, settings.smtp_password)
                s.sendmail(settings.email_from, [to], msg.as_string())
        except Exception as exc:
            logger.error("smtp_send_failed", extra={"to": to, "error": str(exc)})


_provider: EmailProvider | None = None


def get_email_provider() -> EmailProvider:
    global _provider
    if _provider is None:
        settings = get_settings()
        if settings.email_provider == "smtp":
            _provider = SmtpEmailProvider()
        else:
            _provider = ConsoleEmailProvider()
    return _provider


def send_email(*, to: str, subject: str, body_html: str) -> None:
    get_email_provider().send(to=to, subject=subject, body_html=body_html)
