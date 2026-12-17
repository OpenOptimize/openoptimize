import time

from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import close_old_connections
from django.utils import timezone

from briefs import jobs


class Command(BaseCommand):
    help = "Run background jobs (brief building) until stopped."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--once", action="store_true", help="Run what is queued, then exit")

    def handle(self, *args, **options) -> None:
        # Pages are fetched here, so older cache entries must be under their new keys first.
        call_command("normalise_page_cache")
        self.stdout.write("Worker started")
        tidied = None
        while True:
            close_old_connections()
            jobs.requeue_stale()
            if tidied is None or timezone.now() - tidied > jobs.HOUSEKEEPING_EVERY:
                for task in jobs.HOUSEKEEPING:
                    task()
                tidied = timezone.now()
            worked = jobs.run_next()
            if worked:
                continue
            if options["once"]:
                return
            time.sleep(1)
