"""What happens to access tokens when people come and go. See docs/decisions/0033."""

from __future__ import annotations

from django.utils import timezone

from accounts.models import Membership

from .models import ApiToken


def on_member_removed(sender, instance: Membership, **kwargs) -> None:
    """Revoke the tokens someone made once they leave.

    They saw each secret when it was made and may still hold a copy, so a token
    that outlived them would be a key a former colleague could use.
    """
    ApiToken.objects.filter(
        workspace__organisation_id=instance.organisation_id,
        created_by_id=instance.user_id,
        revoked__isnull=True,
    ).update(revoked=timezone.now())
