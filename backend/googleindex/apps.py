from django.apps import AppConfig


class GoogleIndexConfig(AppConfig):
    name = "googleindex"

    def ready(self) -> None:
        from briefs import jobs, schedules

        from . import checking, chosen

        jobs.HANDLERS[checking.JOB] = checking.run
        jobs.HANDLERS[chosen.JOB] = chosen.run
        schedules.EVERY[checking.JOB] = checking.EVERY
