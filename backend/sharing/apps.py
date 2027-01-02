from django.apps import AppConfig


class SharingConfig(AppConfig):
    name = "sharing"

    def ready(self) -> None:
        from briefs import jobs, schedules

        from . import emails

        jobs.HANDLERS[emails.JOB_KIND] = emails.run
        schedules.EVERY[emails.JOB_KIND] = emails.EVERY
