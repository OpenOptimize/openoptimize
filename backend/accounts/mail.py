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
    # One line: a name with line breaks must not add lines to the email or its subject.
    return " ".join(user.name.split()) or "An owner"


def invite_message(to: str, url: str, sender: User, address: str) -> EmailMessage:
    name = _sender(sender)
    body = f"{name} invited you to join OpenOptimize at {address}:\n\n{url}\n"
    return EmailMessage(f"{name} invited you to OpenOptimize", body, to=[to])


def reset_message(to: str, url: str, sender: User, address: str) -> EmailMessage:
    name = _sender(sender)
    body = f"{name} sent you a link to reset your OpenOptimize password at {address}:\n\n{url}\n"
    return EmailMessage("Set a new OpenOptimize password", body, to=[to])


def send(message: EmailMessage, what: str) -> None:
    """Send once. Never retried: a failure goes back to the owner who asked."""
    try:
        sent = message.send(fail_silently=False)
    except (smtplib.SMTPException, OSError, ValueError) as e:
        # ValueError: a header the mail library refuses to write.
        # The type only: the server's reply can echo addresses, and the message holds a link.
        log.warning("Sending the %s email failed: %s", what, type(e).__name__)
        raise MailFailed from e
    if sent != 1:
        log.warning("Sending the %s email failed: the mail server took nothing", what)
        raise MailFailed
