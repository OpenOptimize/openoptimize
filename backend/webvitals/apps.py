from django.apps import AppConfig


class WebVitalsConfig(AppConfig):
    name = "webvitals"

    def ready(self) -> None:
        from briefs import jobs, schedules

        from . import reading

        jobs.HANDLERS[reading.JOB] = reading.run
        schedules.EVERY[reading.JOB] = reading.EVERY
