from django.apps import AppConfig


class AnalyticsConfig(AppConfig):
    name = "analytics"

    def ready(self) -> None:
        from briefs import jobs, schedules
        from googledata import google
        from googledata import importing as search_importing
        from googledata import properties as search_properties

        from . import checks, importing, properties, upkeep

        checks.register()
        jobs.HANDLERS[properties.IMPORT_JOB] = importing.run
        jobs.FAILURE_HANDLERS[properties.IMPORT_JOB] = importing.failed
        jobs.HANDLERS[properties.CHECK_JOB] = upkeep.run
        schedules.EVERY[properties.CHECK_JOB] = upkeep.EVERY
        jobs.HANDLERS[properties.REMOVE_JOB] = upkeep.remove
        jobs.FAILURE_HANDLERS[properties.REMOVE_JOB] = upkeep.remove_failed
        search_importing.IMPORTS.add(properties.IMPORT_JOB)
        search_importing.UNWAITED.add(properties.CHECK_JOB)
        search_properties.AFTER[google.ANALYTICS] = properties.after
