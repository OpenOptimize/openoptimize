from django.apps import AppConfig


class PublicApiConfig(AppConfig):
    name = "publicapi"

    def ready(self) -> None:
        from django.db.models.signals import post_delete

        from accounts.models import Membership
        from briefs import jobs
        from briefs.signals import brief_settled

        from . import tokens, webhooks

        jobs.HANDLERS[webhooks.JOB_KIND] = webhooks.deliver
        brief_settled.connect(webhooks.on_brief_settled, dispatch_uid="publicapi.webhooks")
        post_delete.connect(tokens.on_member_removed, sender=Membership, dispatch_uid="publicapi.tokens")
