"""Add a sample brief and draft, for working on the app without search keys.

    uv run python manage.py sample

The brief is built by the real builder from invented pages kept in the
repository, so it makes no network calls and spends nothing.
"""

from __future__ import annotations

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from accounts.models import User, Workspace, workspace_for
from briefs import sample


class Command(BaseCommand):
    help = "Add a sample brief and draft that need no keys. Development only."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--email", help="Whose workspace gets the sample, when there is more than one.")

    def handle(self, *args, email: str | None, **options) -> None:
        if not settings.DEBUG:
            raise CommandError("The sample is for development. Set DJANGO_DEBUG=1 to add it.")
        user = None
        if email:
            user = User.objects.filter(email=email.strip().lower(), is_active=True).first()
            workspace = workspace_for(user) if user else None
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
