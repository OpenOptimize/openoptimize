from django.apps import AppConfig


class PublicApiConfig(AppConfig):
    name = "publicapi"

    def ready(self) -> None:
        from briefs import jobs
        from briefs.signals import brief_settled

        from . import webhooks

        jobs.HANDLERS[webhooks.JOB_KIND] = webhooks.deliver
        brief_settled.connect(webhooks.on_brief_settled, dispatch_uid="publicapi.webhooks")
