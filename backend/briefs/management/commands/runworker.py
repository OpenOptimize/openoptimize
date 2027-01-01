import logging
import os
import threading
import time
from collections.abc import Callable

from django.core.management import call_command
from django.core.management.base import BaseCommand
from django.db import OperationalError, close_old_connections, connection
from django.utils import timezone

from briefs import jobs

log = logging.getLogger(__name__)

# The longest an import or site thread waits before trying the database again.
MAX_RETRY_PAUSE = 30


def work(kinds: tuple[str, ...] | None, once: bool, skip: tuple[str, ...] = ()) -> None:
    """Run jobs until stopped, or until none is left when `once` is set. Jobs of the kinds in
    `skip` are left for the threads kept for them."""
    tidied = None
    while True:
        close_old_connections()
        # Import and site threads put back their own lost jobs, so a retry never waits
        # for the main thread to finish a long brief build.
        jobs.requeue_stale(kinds)
        # Housekeeping, such as deleting expired exports, is the main thread's alone.
        if kinds is None and (tidied is None or timezone.now() - tidied > jobs.HOUSEKEEPING_EVERY):
            for task in jobs.HOUSEKEEPING:
                try:
                    task()
                except OperationalError:
                    raise  # Most likely no database, so nothing else would work either.
                except Exception:
                    # A chore that fails can't be let stop the work people are waiting for.
                    log.exception("Housekeeping failed at %s", getattr(task, "__qualname__", task))
            tidied = timezone.now()
        if jobs.run_next(kinds, skip):
            continue
        if once:
            return
        time.sleep(1)


def work_on_imports(
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    kinds: tuple[str, ...] = jobs.QUICK_KINDS,
) -> None:
    """Run jobs of `kinds` (page imports unless told otherwise) for as long as the worker runs.

    The main thread keeps the process alive, so a thread that stopped on a database error
    would never be restarted, and its jobs would wait behind brief builds.
    """
    pause = 1
    while True:
        began = clock()
        try:
            work(kinds, False)
        except Exception:
            # A thread that ran well for a while starts its waits again from the shortest.
            if clock() - began > MAX_RETRY_PAUSE * 2:
                pause = 1
            log.exception("Worker thread for %s hit an error; trying again in %s s", ", ".join(kinds), pause)
        finally:
            # Each thread has its own database connection, and a broken one is not reused.
            connection.close()
        sleep(pause)
        pause = min(pause * 2, MAX_RETRY_PAUSE)


class Command(BaseCommand):
    help = "Run background jobs (brief building, page imports and site reads) until stopped."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--once", action="store_true", help="Run what is queued, then exit")
        parser.add_argument(
            "--import-threads",
            type=int,
            default=int(os.environ.get("WORKER_IMPORT_THREADS", "2")),
            help="Threads that run only page imports, so an import never waits behind a brief build",
        )
        parser.add_argument(
            "--check-threads",
            type=int,
            default=int(os.environ.get("WORKER_CHECK_THREADS", "2")),
            help="Threads that run only AI search score checks, so a slow one holds up nothing else",
        )
        parser.add_argument(
            "--send-threads",
            type=int,
            default=int(os.environ.get("WORKER_SEND_THREADS", "2")),
            help="Threads that run only sends to a website, so nothing else waits behind a slow one",
        )
        parser.add_argument(
            "--site-threads",
            type=int,
            default=int(os.environ.get("WORKER_SITE_THREADS", "1")),
            help="Threads that run only site reads, so a brief build never waits behind one",
        )

        parser.add_argument(
            "--icon-threads",
            type=int,
            default=int(os.environ.get("WORKER_ICON_THREADS", "1")),
            help="Threads that run only site icon lookups, so one shows soon after its brief opens",
        )

        parser.add_argument(
            "--score-threads",
            type=int,
            default=int(os.environ.get("WORKER_SCORE_THREADS", "1")),
            help="Threads that run only the scoring of a site's pages, so nothing else waits behind it",
        )
        parser.add_argument(
            "--inspect-threads",
            type=int,
            default=int(os.environ.get("WORKER_INSPECT_THREADS", "1")),
            help="Threads that only ask Google about sites' pages, which goes on for hours",
        )
        parser.add_argument(
            "--vitals-threads",
            type=int,
            default=int(os.environ.get("WORKER_VITALS_THREADS", "1")),
            help="Threads that only read Core Web Vitals, which waits on Google's limit for hours",
        )
        parser.add_argument(
            "--count-threads",
            type=int,
            default=int(os.environ.get("WORKER_COUNT_THREADS", "1")),
            help="Threads that only add up each site's days for All sites",
        )

        parser.add_argument(
            "--crawler-threads",
            type=int,
            default=int(os.environ.get("WORKER_CRAWLER_THREADS", "1")),
            help="Threads that run only the counting of crawler requests, so nothing waits behind it",
        )

        parser.add_argument(
            "--alert-threads",
            type=int,
            default=int(os.environ.get("WORKER_ALERT_THREADS", "1")),
            help="Threads that run only the checks for alerts, so nothing else waits behind them",
        )

        parser.add_argument(
            "--webhook-threads",
            type=int,
            default=int(os.environ.get("WORKER_WEBHOOK_THREADS", "1")),
            help="Threads that only send to webhooks, so nothing else waits for a slow receiver",
        )

    def handle(self, *args, **options) -> None:
        # Pages are fetched here, so older cache entries must be under their new keys first.
        call_command("normalise_page_cache")
        self.stdout.write("Worker started")
        skip: tuple[str, ...] = ()
        if not options["once"]:
            for n in range(max(options["import_threads"], 0)):
                threading.Thread(target=work_on_imports, name=f"imports-{n + 1}", daemon=True).start()
            # A site read can take an hour, and a send many minutes: with threads of their own they
            # never hold up a build.
            for name, kinds, threads in (
                ("sites", jobs.LONG_KINDS, options["site_threads"]),
                ("scores", jobs.SCORE_KINDS, options["score_threads"]),
                ("inspections", jobs.INSPECT_KINDS, options["inspect_threads"]),
                ("vitals", jobs.VITALS_KINDS, options["vitals_threads"]),
                ("counts", jobs.COUNT_KINDS, options["count_threads"]),
                ("checks", jobs.CHECK_KINDS, options["check_threads"]),
                ("sends", jobs.SEND_KINDS, options["send_threads"]),
                ("icons", jobs.ICON_KINDS, options["icon_threads"]),
                ("crawlers", jobs.CRAWLER_KINDS, options["crawler_threads"]),
                ("alerts", jobs.ALERT_KINDS, options["alert_threads"]),
                ("webhooks", jobs.HOOK_KINDS, options["webhook_threads"]),
            ):
                for n in range(max(threads, 0)):
                    threading.Thread(
                        target=work_on_imports, kwargs={"kinds": kinds}, name=f"{name}-{n + 1}", daemon=True
                    ).start()
                if threads > 0:
                    skip += kinds
        # The main thread takes any other job, imports included, and puts back lost ones.
        work(None, options["once"], skip)
