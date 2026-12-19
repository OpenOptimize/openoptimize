"""Add a sample brief and draft, for working on the app without search keys.

    uv run python manage.py sample

The brief is built by the real builder from invented pages kept in the
repository, so it makes no network calls and spends nothing.
"""

from __future__ import annotations

from pathlib import Path
from secrets import token_urlsafe
from tempfile import NamedTemporaryFile

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts import access
from accounts.models import User, Workspace
from accounts.setup import create_first_owner
from briefs import sample


class Command(BaseCommand):
    help = "Add a sample brief and draft that need no keys. Development only."

    def add_arguments(self, parser) -> None:
        target = parser.add_mutually_exclusive_group()
        target.add_argument("--email", help="Whose workspace gets the sample, when there is more than one.")
        target.add_argument(
            "--with-account", action="store_true", help="Create a development account on a fresh database."
        )

    def handle(self, *args, email: str | None, with_account: bool, **options) -> None:
        if not settings.DEBUG:
            raise CommandError("The sample is for development. Set DJANGO_DEBUG=1 to add it.")
        if with_account:
            self._install_with_account()
            return
        user = None
        if email:
            user = User.objects.filter(email=email.strip().lower(), is_active=True).first()
            found = access.workspaces_of(user.pk) if user else []
            workspace = found[0][0] if found else None
            if workspace is None:
                raise CommandError(f"No account in a workspace uses {email}")
        else:
            workspaces = list(Workspace.objects.all()[:2])
            if not workspaces:
                raise CommandError("Open the app and create the first account, then run this again.")
            if len(workspaces) > 1:
                raise CommandError("There is more than one workspace. Pass --email to choose one.")
            workspace = workspaces[0]
        brief, made = sample.install(workspace, user)
        if made:
            self.stdout.write(f"Added the sample brief: /briefs/{brief.id}")
        else:
            self.stdout.write(f"The sample brief is already there: /briefs/{brief.id}")

    def _install_with_account(self) -> None:
        email = "sample@openoptimize.test"
        password = token_urlsafe(32)
        password_file: Path | None = None
        try:
            with transaction.atomic():
                account = create_first_owner(email, password, "Sample Owner", "Sample Workspace")
                if account is None:
                    self.stdout.write(
                        "An account already exists. Run sample without --with-account to add the brief."
                    )
                    return
                user, workspace = account
                brief, _ = sample.install(workspace, user)
                cache_dir = settings.REPO_DIR / ".cache"
                try:
                    cache_dir.mkdir(parents=True, exist_ok=True)
                    with NamedTemporaryFile(
                        mode="w", encoding="utf-8", dir=cache_dir, prefix="sample-password-", delete=False
                    ) as credentials:
                        password_file = Path(credentials.name)
                        credentials.write(f"{password}\n")
                except OSError as error:
                    raise CommandError("Could not save the sample password under .cache/.") from error
        except BaseException:
            if password_file is not None:
                password_file.unlink(missing_ok=True)
            raise

        self.stdout.write(f"Created the development account {email}")
        self.stdout.write(f"Password saved to {password_file}")
        self.stdout.write(f"Added the sample brief: /briefs/{brief.id}")
