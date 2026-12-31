"""Conditions as an address writes them: in full, or by the id of those kept here."""

from __future__ import annotations

import hashlib
import json
from uuid import UUID

from . import tree
from .models import KeptFilter

PREFIX = "kept:"
GONE = "Those filters are no longer here. Clear them and try again."


def read(workspace, site_id: UUID, text: str, fields: frozenset[str], name: str = "") -> tree.Group:
    if not text.startswith(PREFIX):
        return tree.read(text, fields, name)
    return tree.from_json(find(workspace, site_id, text.removeprefix(PREFIX)), fields)


def find(workspace, site_id: UUID, said: str) -> list | dict:
    try:
        id_ = UUID(said)
    except ValueError:
        raise tree.Refused(GONE) from None
    rows = KeptFilter.objects.in_workspace(workspace).filter(site_id=site_id, id=id_)
    found = rows.values_list("conditions", flat=True).first()
    if found is None:
        raise tree.Refused(GONE)
    return found


def keep(workspace, site_id: UUID, conditions: list | dict) -> UUID:
    """Call with the workspace and the site held."""
    written = json.dumps(conditions, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(written.encode()).hexdigest()
    row, _ = KeptFilter.objects.get_or_create(
        workspace=workspace, site_id=site_id, digest=digest, defaults={"conditions": conditions}
    )
    return row.id
