from datetime import timedelta

from django.apps import AppConfig


class GoogleDataConfig(AppConfig):
    name = "googledata"

    def ready(self) -> None:
        from briefs import jobs, schedules

        from . import daily, importing, joining, properties

        jobs.HANDLERS[properties.IMPORT_JOB] = importing.run
        jobs.FAILURE_HANDLERS[properties.IMPORT_JOB] = importing.failed
        jobs.HANDLERS[properties.DAILY_JOB] = daily.run
        schedules.EVERY[properties.DAILY_JOB] = timedelta(days=1)
        jobs.HANDLERS[properties.JOIN_JOB] = joining.run
        jobs.HANDLERS[properties.REMOVE_JOB] = importing.remove
        jobs.FAILURE_HANDLERS[properties.REMOVE_JOB] = importing.remove_failed
