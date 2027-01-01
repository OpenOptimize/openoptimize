from django.apps import AppConfig


class GoogleIndexConfig(AppConfig):
    name = "googleindex"

    def ready(self) -> None:
        from briefs import jobs, schedules

        from . import checking, checks, chosen, sitemaps

        jobs.HANDLERS[checking.JOB] = checking.run
        jobs.HANDLERS[chosen.JOB] = chosen.run
        jobs.HANDLERS[sitemaps.JOB] = sitemaps.run
        schedules.EVERY[checking.JOB] = checking.EVERY
        checks.add()
