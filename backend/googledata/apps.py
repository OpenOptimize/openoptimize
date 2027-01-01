from django.apps import AppConfig


class GoogleDataConfig(AppConfig):
    name = "googledata"

    def ready(self) -> None:
        from alerts import registry
        from briefs import jobs, schedules

        from . import checks, importing, joining, ownalerts, properties, provisional, upkeep

        registry.source(properties.SOURCE, "Search Console", upkeep.newest_day)
        checks.register()
        ownalerts.register()
        jobs.HANDLERS[properties.IMPORT_JOB] = importing.run
        jobs.FAILURE_HANDLERS[properties.IMPORT_JOB] = importing.failed
        jobs.HANDLERS[properties.CHECK_JOB] = upkeep.run
        schedules.EVERY[properties.CHECK_JOB] = upkeep.EVERY
        jobs.HANDLERS[properties.PROVISIONAL_JOB] = provisional.run
        if provisional.expire not in jobs.HOUSEKEEPING:
            jobs.HOUSEKEEPING.append(provisional.expire)
        jobs.HANDLERS[properties.JOIN_JOB] = joining.run
        jobs.FAILURE_HANDLERS[properties.JOIN_JOB] = joining.failed
        jobs.HANDLERS[properties.REMOVE_JOB] = importing.remove
        jobs.FAILURE_HANDLERS[properties.REMOVE_JOB] = importing.remove_failed
