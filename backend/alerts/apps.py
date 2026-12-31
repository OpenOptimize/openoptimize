from django.apps import AppConfig


class AlertsConfig(AppConfig):
    name = "alerts"

    def ready(self) -> None:
        from briefs import jobs

        from . import news, runs, tell

        jobs.HANDLERS[runs.JOB_KIND] = runs.run
        jobs.HANDLERS[news.JOB_KIND] = tell.run
        jobs.HANDLERS[tell.DIGEST_KIND] = tell.run_digest
        jobs.FAILURE_HANDLERS[news.JOB_KIND] = tell.on_failed
        jobs.FAILURE_HANDLERS[tell.DIGEST_KIND] = tell.on_digest_failed
        if tell.tick not in jobs.HOUSEKEEPING:
            jobs.HOUSEKEEPING.append(tell.tick)
