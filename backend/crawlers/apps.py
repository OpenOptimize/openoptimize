from django.apps import AppConfig


class CrawlersConfig(AppConfig):
    name = "crawlers"

    def ready(self) -> None:
        from briefs import jobs

        from . import counting, logs

        jobs.HANDLERS[logs.COUNT_JOB] = counting.run
        jobs.HANDLERS[logs.REMOVE_JOB] = counting.remove
        jobs.FAILURE_HANDLERS[logs.COUNT_JOB] = counting.run_failed
        jobs.FAILURE_HANDLERS[logs.REMOVE_JOB] = counting.remove_failed
        if counting.forget not in jobs.HOUSEKEEPING:
            jobs.HOUSEKEEPING.append(counting.forget)
