from django.apps import AppConfig


class AlertsConfig(AppConfig):
    name = "alerts"

    def ready(self) -> None:
        from briefs import jobs

        from . import runs

        jobs.HANDLERS[runs.JOB_KIND] = runs.run
