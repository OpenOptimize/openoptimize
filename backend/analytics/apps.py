from django.apps import AppConfig


class AnalyticsConfig(AppConfig):
    name = "analytics"

    def ready(self) -> None:
        from briefs import jobs
        from googledata import google
        from googledata import importing as search_importing
        from googledata import properties as search_properties

        from . import importing, properties

        jobs.HANDLERS[properties.IMPORT_JOB] = importing.run
        jobs.FAILURE_HANDLERS[properties.IMPORT_JOB] = importing.failed
        search_importing.IMPORTS.add(properties.IMPORT_JOB)
        search_properties.AFTER[google.ANALYTICS] = properties.after
