import logging
import os
import threading
import time
from collections.abc import Callable

from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import close_old_connections, connection
from django.utils import timezone

from briefs import jobs

log = logging.getLogger(__name__)

# The longest an import thread waits before trying the database again.
MAX_RETRY_PAUSE = 30


def work(kinds: tuple[str, ...] | None, once: bool) -> None:
    """Run jobs until stopped, or until none is left when `once` is set."""
    tidied = None
    while True:
        close_old_connections()
        # Import threads put back lost imports themselves, so a retry never waits
        # for the main thread to finish a long brief build.
        jobs.requeue_stale(kinds)
        # Housekeeping, such as deleting expired exports, is the main thread's alone.
        if kinds is None and (tidied is None or timezone.now() - tidied > jobs.HOUSEKEEPING_EVERY):
            for task in jobs.HOUSEKEEPING:
                task()
            tidied = timezone.now()
        if jobs.run_next(kinds):
            continue
        if once:
            return
        time.sleep(1)


def work_on_imports(
    sleep: Callable[[float], None] = time.sleep, clock: Callable[[], float] = time.monotonic
) -> None:
    """Run imports for as long as the worker runs.

    The main thread keeps the process alive, so an import thread that stopped on a
    database error would never be restarted, and imports would wait behind brief builds.
    """
    pause = 1
    while True:
        began = clock()
        try:
            work(jobs.QUICK_KINDS, False)
        except Exception:
            # A thread that ran well for a while starts its waits again from the shortest.
            if clock() - began > MAX_RETRY_PAUSE * 2:
                pause = 1
            log.exception("Import thread hit an error; trying again in %s s", pause)
        finally:
            # Each thread has its own database connection, and a broken one is not reused.
            connection.close()
        sleep(pause)
        pause = min(pause * 2, MAX_RETRY_PAUSE)


class Command(BaseCommand):
    help = "Run background jobs (brief building and page imports) until stopped."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--once", action="store_true", help="Run what is queued, then exit")
        parser.add_argument(
            "--import-threads",
            type=int,
            default=int(os.environ.get("WORKER_IMPORT_THREADS", "2")),
            help="Threads that run only page imports, so an import never waits behind a brief build",
        )

    def handle(self, *args, **options) -> None:
        # Pages are fetched here, so older cache entries must be under their new keys first.
        call_command("normalise_page_cache")
        self.stdout.write("Worker started")
        if not options["once"]:
            for n in range(max(options["import_threads"], 0)):
                threading.Thread(target=work_on_imports, name=f"imports-{n + 1}", daemon=True).start()
        # The main thread takes any job, imports included, and puts back lost ones.
        work(None, options["once"])
