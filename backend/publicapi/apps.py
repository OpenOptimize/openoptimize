from django.apps import AppConfig


class PublicApiConfig(AppConfig):
    name = "publicapi"

    def ready(self) -> None:
        from django.db.models.signals import post_delete

        from accounts.api import member_suspended
        from accounts.models import Membership
        from briefs import jobs
        from briefs.signals import brief_settled, draft_done
        from publishing.signals import send_settled

        from . import tokens, webhooks

        jobs.HANDLERS[webhooks.JOB_KIND] = webhooks.deliver
        jobs.FAILURE_HANDLERS[webhooks.JOB_KIND] = webhooks.fail_delivery
        brief_settled.connect(webhooks.on_brief_settled, dispatch_uid="publicapi.webhooks")
        draft_done.connect(webhooks.on_draft_done, dispatch_uid="publicapi.done")
        send_settled.connect(webhooks.on_send_settled, dispatch_uid="publicapi.sent")
        post_delete.connect(tokens.on_member_removed, sender=Membership, dispatch_uid="publicapi.tokens")
        post_delete.connect(webhooks.on_member_removed, sender=Membership, dispatch_uid="publicapi.removed")
        # Removing someone suspends their membership rather than deleting it (decision 0051).
        member_suspended.connect(
            tokens.on_member_removed, sender=Membership, dispatch_uid="publicapi.tokens.s"
        )
        member_suspended.connect(
            webhooks.on_member_removed, sender=Membership, dispatch_uid="publicapi.removed.s"
        )
