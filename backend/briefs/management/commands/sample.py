"""Add a sample brief and draft, for working on the app without search keys.

    uv run python manage.py sample
    docker compose exec web python manage.py sample --workspace "My workspace"

The brief is built by the real builder from invented pages kept in the
repository, so it calls no search or page service and spends nothing. On a published
install, name an existing workspace: the command never makes an account there.
"""

from __future__ import annotations

from pathlib import Path
from secrets import token_urlsafe
from tempfile import NamedTemporaryFile
from uuid import UUID

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts import access
from accounts.models import User, Workspace
from accounts.setup import create_first_owner
from briefs import sample, seed
from briefs.models import Brief


class Command(BaseCommand):
    help = (
        "Add a sample brief and draft that need no keys. "
        "Name a workspace with --workspace; the rest is for development."
    )

    def add_arguments(self, parser) -> None:
        target = parser.add_mutually_exclusive_group()
        target.add_argument(
            "--workspace",
            help="The id or name of an existing workspace. This works on a published install.",
        )
        target.add_argument("--email", help="Whose workspace gets the sample. Development only.")
        target.add_argument(
            "--with-account", action="store_true", help="Create a development account on a fresh database."
        )
        parser.add_argument(
            "--replace", action="store_true", help="Delete the sample brief first and add it again."
        )

    def handle(
        self, *args, workspace: str | None, email: str | None, with_account: bool, replace: bool, **options
    ) -> None:
        if with_account:
            if not settings.DEBUG:
                raise CommandError("--with-account is for development. Set DJANGO_DEBUG=1 to use it.")
            if replace:
                raise CommandError("--replace needs an existing workspace. Leave out --with-account.")
            self._install_with_account()
            return
        if not settings.DEBUG and workspace is None:
            raise CommandError(
                "Name the workspace to add the sample to with --workspace <id or name>. "
                "Without it, the sample is for development: set DJANGO_DEBUG=1."
            )
        if email and not settings.DEBUG:
            raise CommandError("--email is for development. Use --workspace <id or name> instead.")
        user = None
        if workspace is not None:
            target = self._named_workspace(workspace)
        elif email:
            user = User.objects.filter(email=email.strip().lower(), is_active=True).first()
            found = access.workspaces_of(user.pk) if user else []
            target = found[0][0] if found else None
            if target is None:
                raise CommandError(f"No account in a workspace uses {email}")
        else:
            workspaces = list(Workspace.objects.all()[:2])
            if not workspaces:
                raise CommandError("Open the app and create the first account, then run this again.")
            if len(workspaces) > 1:
                raise CommandError(
                    "There is more than one workspace. Pass --workspace or --email to choose one."
                )
            target = workspaces[0]
        had_one = (
            replace
            and Brief.objects.in_workspace(target).filter(keyword=sample.KEYWORD, title=sample.TITLE).exists()
        )
        try:
            brief, made = sample.install(target, user, replace=replace)
        except Workspace.DoesNotExist as error:
            raise CommandError("The workspace was deleted while adding the sample.") from error
        except seed.SeedError as error:
            raise CommandError(f"Nothing was changed. {error}") from error
        if made and had_one:
            self.stdout.write(f"Replaced the sample brief in {target.name}: /briefs/{brief.id}")
        elif made:
            self.stdout.write(f"Added the sample brief to {target.name}: /briefs/{brief.id}")
        else:
            self.stdout.write(
                f"The sample brief is already in {target.name}: /briefs/{brief.id}. "
                "Add --replace to refresh it."
            )

    def _named_workspace(self, given: str) -> Workspace:
        given = given.strip()
        try:
            matches = list(Workspace.objects.filter(id=UUID(given))[:2])
        except ValueError:
            matches = []
        if not matches:
            # Also when the name merely looks like an id.
            matches = list(Workspace.objects.filter(name__iexact=given)[:2])
        if not matches:
            raise CommandError(f"No workspace has the id or name {given}")
        if len(matches) > 1:
            raise CommandError(f"More than one workspace is named {given}. Pass its id to --workspace.")
        return matches[0]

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
