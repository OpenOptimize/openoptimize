from django.apps import AppConfig


class BriefsConfig(AppConfig):
    name = "briefs"

    def ready(self) -> None:
        from . import jobs, schedules

        if schedules.tick not in jobs.HOUSEKEEPING:
            jobs.HOUSEKEEPING.append(schedules.tick)
