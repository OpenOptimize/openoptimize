"""Load a saved set of briefs into a workspace, without building them again.

    uv run python manage.py load_seed path/to/seed.json --workspace default
    uv run python manage.py load_seed path/to/seed.json --workspace <id> --clear

Each brief is made ready from the data in the file: nothing is searched, fetched or
spent. Each draft is scored here. `--clear` deletes the workspace's briefs first.
"""

from __future__ import annotations

import json
from pathlib import Path
from uuid import UUID

from django.core.management.base import BaseCommand, CommandError
from ninja.errors import HttpError

from accounts.models import Workspace
from briefs import seed


class Command(BaseCommand):
    help = "Load saved briefs and drafts into a workspace without building them again."

    def add_arguments(self, parser) -> None:
        parser.add_argument("file", help="The seed file (JSON).")
        parser.add_argument(
            "--workspace",
            required=True,
            help="The workspace's id, or 'default' when the install has only one workspace.",
        )
        parser.add_argument(
            "--clear", action="store_true", help="Delete every brief in the workspace before loading."
        )

    def handle(self, *args, file: str, workspace: str, clear: bool, **options) -> None:
        target = self._workspace(workspace)
        try:
            content = json.loads(Path(file).read_text(encoding="utf-8"))
        except OSError as error:
            raise CommandError(f"Could not read {file}: {error.strerror}") from error
        except ValueError as error:
            raise CommandError(f"{file} is not JSON: {error}") from error
        try:
            loaded = seed.load(target, content, clear_first=clear)
        except seed.SeedError as error:
            raise CommandError(f"Nothing was loaded or deleted. {error}") from error
        except HttpError as error:
            raise CommandError(f"Nothing was loaded or deleted. {error}") from error
        except Workspace.DoesNotExist as error:
            raise CommandError("The workspace was deleted while loading.") from error

        if clear:
            self.stdout.write(f"Deleted {loaded.cleared} briefs from {target.name}.")
        for brief, score in loaded.added:
            shown = "not started" if score is None else f"score {score}"
            self.stdout.write(f"Added {brief.keyword} ({brief.country}), {shown}: /briefs/{brief.id}")
        for keyword in loaded.skipped:
            self.stdout.write(f"Skipped {keyword}: the workspace already has it.")
        self.stdout.write(f"Loaded {len(loaded.added)} briefs into {target.name}. Nothing was spent.")

    def _workspace(self, given: str) -> Workspace:
        if given == "default":
            found = list(Workspace.objects.all()[:2])
            if not found:
                raise CommandError("There is no workspace yet. Create the first account, then try again.")
            if len(found) > 1:
                raise CommandError("There is more than one workspace. Pass its id to --workspace.")
            return found[0]
        try:
            return Workspace.objects.get(id=UUID(given))
        except (ValueError, Workspace.DoesNotExist) as error:
            raise CommandError(f"No workspace has the id {given}") from error
