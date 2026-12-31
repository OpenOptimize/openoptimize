from django.apps import AppConfig


class BingConfig(AppConfig):
    name = "bing"

    def ready(self) -> None:
        from briefs import jobs, schedules

        from . import importing

        jobs.HANDLERS[importing.IMPORT_JOB] = importing.run
        jobs.FAILURE_HANDLERS[importing.IMPORT_JOB] = importing.failed
        schedules.EVERY[importing.IMPORT_JOB] = importing.EVERY
