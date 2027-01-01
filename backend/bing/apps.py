from django.apps import AppConfig


class BingConfig(AppConfig):
    name = "bing"

    def ready(self) -> None:
        from alerts import registry
        from briefs import jobs, schedules
        from googledata import importing as search_importing

        from . import checks, importing

        registry.source(checks.SOURCE, "Bing", checks.newest)
        registry.register(
            "bing.clicks-fell",
            "Clicks from Bing fell",
            checks.ClicksFell,
            checks.clicks_fell,
            source=checks.SOURCE,
            about="Compares Bing's clicks in the last 14 days with the 14 before.",
        )
        registry.register(
            "bing.import-stopped",
            "Bing figures stopped",
            checks.Stopped,
            checks.import_stopped,
            source=checks.SOURCE,
            about="Says when a key stopped working or an import failed or is stuck.",
            every_look=True,
        )

        jobs.HANDLERS[importing.IMPORT_JOB] = importing.run
        jobs.FAILURE_HANDLERS[importing.IMPORT_JOB] = importing.failed
        schedules.EVERY[importing.IMPORT_JOB] = importing.EVERY
        # Google's automatic imports stand aside for work somebody asked for, which one of these isn't
        # unless it says who.
        search_importing.IMPORTS.add(importing.IMPORT_JOB)
