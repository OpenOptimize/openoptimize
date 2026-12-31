"""Adding and removing a workspace's Bing API keys. See docs/decisions/0180.

A key is sealed at rest and unsealed in one function, `value`. No response, log, export or
error carries it.
"""

from __future__ import annotations

import logging

from django.db import transaction
from django.utils import timezone

from accounts import access
from accounts.access import Action
from accounts.models import Workspace
from alerts import runs as alerts
from briefs import linktokens

from . import client
from .models import BingKey, BingLink

log = logging.getLogger(__name__)

# What one workspace may hold, so a form can't be used to fill the table.
KEYS_MAX = 50


class NotAllowed(Exception):
    """The person may no longer manage the workspace."""


class Already(Exception):
    """The workspace has this key."""


class TooMany(Exception):
    pass


def _seal(row: BingKey, key: str) -> str:
    return linktokens.seal(f"{row.id}:{key}", purpose=linktokens.BING_PURPOSE)


def value(row: BingKey) -> str | None:
    """The key: the one place it is unsealed. None when it was sealed with a link key this
    server no longer has, or for another row."""
    opened = linktokens.unseal(row.key_sealed, purpose=linktokens.BING_PURPOSE)
    owner, _, key = (opened or "").partition(":")
    return key if key and owner == str(row.id) else None


def require_manager(workspace: Workspace, user_id) -> None:
    """Call inside a transaction: it holds the workspace and the membership (decision 0040)."""
    if not access.allows(access.held_role(user_id, workspace), Action.MANAGE):
        raise NotAllowed


def add(workspace: Workspace, user_id, name: str, key: str) -> BingKey:
    """Check the key with Bing, then keep it. Raises `client.BingError`."""
    client.user_sites(key)
    with transaction.atomic():
        require_manager(workspace, user_id)
        held = list(BingKey.objects.in_workspace(workspace).select_for_update().order_by("id"))
        for row in held:
            if value(row) == key:
                # Adding it again is how a key marked as refused is tried once more.
                if not row.problem:
                    raise Already
                BingKey.objects.in_workspace(workspace).filter(id=row.id).update(problem="")
                return row
        if len(held) >= KEYS_MAX:
            raise TooMany
        row = BingKey(workspace=workspace, added=timezone.now(), added_by_id=user_id)
        row.name = name or f"API key {len(held) + 1}"
        row.key_sealed = _seal(row, key)
        row.save()
    return row


def remove(workspace: Workspace, user_id, key_id) -> bool:
    """Forget a key. What it imported is kept, and sites go on with another key that can read them."""
    with transaction.atomic():
        require_manager(workspace, user_id)
        removed = bool(BingKey.objects.in_workspace(workspace).filter(id=key_id).delete()[0])
        # A site may have nothing left to read its figures with, which a check can say.
        sites = BingLink.objects.in_workspace(workspace).values_list("site_id", flat=True)
        alerts.queue(workspace, sites, "bing", brought=False)
        return removed


def mark_refused(workspace_id, key_id) -> None:
    BingKey.objects.in_workspace(workspace_id).filter(id=key_id).update(problem=BingKey.Problem.REFUSED)


def working(workspace) -> list[BingKey]:
    return list(BingKey.objects.in_workspace(workspace).filter(problem="").order_by("added", "id"))
