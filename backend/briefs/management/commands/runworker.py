import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from briefs import jobs


class Command(BaseCommand):
    help = "Run background jobs (brief building) until stopped."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--once", action="store_true", help="Run what is queued, then exit")

    def handle(self, *args, **options) -> None:
        self.stdout.write("Worker started")
        while True:
            close_old_connections()
            jobs.requeue_stale()
            worked = jobs.run_next()
            if worked:
                continue
            if options["once"]:
                return
            time.sleep(1)
