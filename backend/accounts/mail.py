"""Optional email for invite and reset links. See docs/decisions/0020.

An email holds the link, the name of the owner who sent it and the install's
address, and nothing else. A send is tried once: if it fails, the owner is told
and can copy the link instead.
"""

from __future__ import annotations

import logging
import os
import smtplib

from django.conf import settings
from django.core.mail import EmailMessage
from django.http import HttpRequest

from .models import User

log = logging.getLogger(__name__)


class MailFailed(Exception):
    """The mail server did not take the message."""


def install_address(request: HttpRequest | None = None) -> str:
    """The address people open OpenOptimize at, without a trailing slash.

    A configured https origin is the address people use behind a proxy, where the
    request itself may look like plain http. Without one, the request's own host
    (already checked against DJANGO_ALLOWED_HOSTS) is right.
    """
    if settings.CSRF_TRUSTED_ORIGINS:
        return settings.CSRF_TRUSTED_ORIGINS[0].rstrip("/")
    if request is not None:
        return request.build_absolute_uri("/").rstrip("/")
    return f"http://localhost:{os.environ.get('OPENOPTIMIZE_PORT') or 8000}"


def _sender(user: User) -> str:
    return user.name.strip() or "An owner"


def invite_message(to: str, url: str, sender: User, address: str) -> EmailMessage:
    name = _sender(sender)
    body = (
        f"{name} invited you to OpenOptimize at {address}\n"
        "\n"
        "Open this link to choose a name and password and join:\n"
        f"{url}\n"
        "\n"
        f"The link works once, for {settings.INVITE_DAYS} days.\n"
    )
    return EmailMessage(f"{name} invited you to OpenOptimize", body, to=[to])


def reset_message(to: str, url: str, sender: User, address: str) -> EmailMessage:
    name = _sender(sender)
    body = (
        f"{name} made you a link to set a new password for OpenOptimize at {address}\n"
        "\n"
        "Open this link to choose your new password:\n"
        f"{url}\n"
        "\n"
        f"The link works once, for {settings.RESET_LINK_HOURS} hours. "
        "Until you use it, your current password keeps working.\n"
    )
    return EmailMessage("Set a new OpenOptimize password", body, to=[to])


def send(message: EmailMessage, what: str) -> None:
    """Send once. Never retried: a failure goes back to the owner who asked."""
    try:
        sent = message.send(fail_silently=False)
    except (smtplib.SMTPException, OSError) as e:
        # The type only: the server's reply can echo addresses, and the message holds a link.
        log.warning("Sending the %s email failed: %s", what, type(e).__name__)
        raise MailFailed from e
    if sent != 1:
        log.warning("Sending the %s email failed: the mail server took nothing", what)
        raise MailFailed
