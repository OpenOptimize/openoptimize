from django.apps import AppConfig


class CrawlersConfig(AppConfig):
    name = "crawlers"

    def ready(self) -> None:
        from alerts import registry
        from briefs import jobs

        from . import alerting, counting, logs

        jobs.HANDLERS[logs.COUNT_JOB] = counting.run
        jobs.HANDLERS[logs.REMOVE_JOB] = counting.remove
        jobs.FAILURE_HANDLERS[logs.COUNT_JOB] = counting.run_failed
        jobs.FAILURE_HANDLERS[logs.REMOVE_JOB] = counting.remove_failed
        if counting.forget not in jobs.HOUSEKEEPING:
            jobs.HOUSEKEEPING.append(counting.forget)
        if alerting.look_daily not in jobs.HOUSEKEEPING:
            jobs.HOUSEKEEPING.append(alerting.look_daily)

        registry.source(alerting.SOURCE, "Crawlers", alerting.newest)
        registry.register(
            "crawlers.stopped",
            "A crawler stopped coming",
            alerting.Stopped,
            alerting.stopped,
            source=alerting.SOURCE,
            about="Search and AI crawlers that came on at least half the days for 28 days, then on none.",
        )
        registry.register(
            "crawlers.errors",
            "Crawlers get more errors",
            alerting.Errors,
            alerting.errors,
            source=alerting.SOURCE,
            about="The share of requests for pages answered with an error, in the last 7 days and in the 7 "
            "before it rose. Addresses that were never there don't count.",
        )
        registry.register(
            "crawlers.ai-blocked",
            "An AI crawler is turned away",
            alerting.Blocked,
            alerting.blocked,
            source=alerting.SOURCE,
            about="Requests for pages in the last 7 days that were refused. One kept out by robots.txt never "
            "asks, so it can't be seen here.",
        )
        registry.register(
            "crawlers.silent",
            "Requests stopped coming in",
            alerting.Silent,
            alerting.silent,
            source=alerting.SOURCE,
            about="A site whose log came in on most days, and then stopped.",
            every_look=True,
        )
