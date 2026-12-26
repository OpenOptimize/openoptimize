from django.apps import AppConfig


class GoogleDataConfig(AppConfig):
    name = "googledata"

    def ready(self) -> None:
        from briefs import jobs, schedules

        from . import importing, joining, properties, upkeep

        jobs.HANDLERS[properties.IMPORT_JOB] = importing.run
        jobs.FAILURE_HANDLERS[properties.IMPORT_JOB] = importing.failed
        jobs.HANDLERS[properties.CHECK_JOB] = upkeep.run
        schedules.EVERY[properties.CHECK_JOB] = upkeep.EVERY
        jobs.HANDLERS[properties.JOIN_JOB] = joining.run
        jobs.FAILURE_HANDLERS[properties.JOIN_JOB] = joining.failed
        jobs.HANDLERS[properties.REMOVE_JOB] = importing.remove
        jobs.FAILURE_HANDLERS[properties.REMOVE_JOB] = importing.remove_failed
