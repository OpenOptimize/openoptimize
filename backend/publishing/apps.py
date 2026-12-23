from django.apps import AppConfig


class PublishingConfig(AppConfig):
    name = "publishing"

    def ready(self) -> None:
        from django.db.models.signals import post_delete

        from accounts.api import member_suspended
        from accounts.models import Membership
        from briefs import jobs

        from . import lost, send

        jobs.HANDLERS[send.JOB_KIND] = send.run
        jobs.FAILURE_HANDLERS[send.JOB_KIND] = send.failed

        # This app is ready before `publicapi`, so connections are locked before webhooks are.
        post_delete.connect(lost.on_member_lost, sender=Membership, dispatch_uid="publishing.lost")
        member_suspended.connect(lost.on_member_lost, sender=Membership, dispatch_uid="publishing.lost.s")
