"""Make a password reset link from the server, for when no owner can sign in.

    docker compose exec app python manage.py reset_link owner@example.com

Whoever can run commands on the server already has the database, so this answers
plainly when the email has no account.
"""

from __future__ import annotations

from django.core.management.base import BaseCommand, CommandError

from accounts import access
from accounts.api import make_reset_link
from accounts.mail import install_address
from accounts.models import User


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
        # Any workspace the login can open: a reset link changes the one password it has.
        found = access.workspaces_of(user.pk) if user else []
        workspace = found[0][0] if found else None
        if user is None or workspace is None:
            raise CommandError(f"No account in a workspace uses {email}")
        made = make_reset_link(user, workspace, created_by=None)
        if made is None:
            raise CommandError(f"No account in a workspace uses {email}")
        token, link = made
        address = base.rstrip("/") if base else install_address()
        self.stdout.write(f"{address}/reset/{token}")
        self.stdout.write(f"Works once, until {link.expires:%Y-%m-%d %H:%M} UTC.")
