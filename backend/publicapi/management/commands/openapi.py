import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from publicapi.api import v1

SPEC = settings.REPO_DIR / "docs" / "api" / "openapi.json"


def spec_text() -> str:
    schema = v1.get_openapi_schema(path_prefix="/api/v1")
    return json.dumps(schema, indent=2, sort_keys=True) + "\n"


class Command(BaseCommand):
    help = "Print the public API's OpenAPI description, or write it to docs/api/openapi.json."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--write", action="store_true", help=f"Write it to {SPEC}")

    def handle(self, *args, **options) -> None:
        text = spec_text()
        if options["write"]:
            Path(SPEC).parent.mkdir(parents=True, exist_ok=True)
            Path(SPEC).write_text(text, "utf-8")
            self.stdout.write(f"Wrote {SPEC}")
        else:
            self.stdout.write(text, ending="")
