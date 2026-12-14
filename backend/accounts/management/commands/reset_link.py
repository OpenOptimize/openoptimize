"""Make a password reset link from the server, for when no owner can sign in.

    docker compose exec app python manage.py reset_link owner@example.com

Whoever can run commands on the server already has the database, so this answers
plainly when the email has no account.
"""

from __future__ import annotations

import os

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from accounts.api import make_reset_link
from accounts.models import User, workspace_for


class Command(BaseCommand):
    help = "Print a single-use link that sets a new password for one account."

    def add_arguments(self, parser) -> None:
        parser.add_argument("email")
        parser.add_argument(
            "--base",
            help="The address people open OpenOptimize at, for example https://briefs.example.com",
        )

    def handle(self, *args, email: str, base: str | None, **options) -> None:
        user = User.objects.filter(email=email.strip().lower(), is_active=True).first()
        workspace = workspace_for(user) if user else None
        if user is None or workspace is None:
            raise CommandError(f"No account in a workspace uses {email}")
        token, link = make_reset_link(user, workspace, created_by=None)
        self.stdout.write(f"{_base(base)}/reset/{token}")
        self.stdout.write(f"Works once, until {link.expires:%Y-%m-%d %H:%M} UTC.")


def _base(given: str | None) -> str:
    if given:
        return given.rstrip("/")
    if settings.CSRF_TRUSTED_ORIGINS:
        return settings.CSRF_TRUSTED_ORIGINS[0].rstrip("/")
    return f"http://localhost:{os.environ.get('OPENOPTIMIZE_PORT') or 8000}"
