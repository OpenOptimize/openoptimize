from django.core.management.base import BaseCommand

from engine.fetch import normalise_cache


class Command(BaseCommand):
    help = "Move page cache entries to one spelling of each address. Runs once per cache folder."

    def handle(self, *args, **options) -> None:
        moved = normalise_cache()
        if moved:
            self.stdout.write(f"Moved {moved} page cache entries to one spelling of each address")
