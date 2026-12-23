import json
import sys
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from types import FrameType
from typing import Any
from unittest.mock import patch

from django.test import Client

from engine import build

OWNER = {"name": "Sam", "email": "Sam@Example.com", "password": "a long enough passphrase"}
DOC = {
    "type": "doc",
    "content": [
        {
            "type": "heading",
            "attrs": {"level": 1},
            "content": [{"type": "text", "text": "Sourdough starter"}],
        },
        {
            "type": "paragraph",
            "content": [{"type": "text", "text": "Feed the sourdough starter with flour."}],
        },
    ],
}


def work(run: Callable[[], Any]) -> tuple[int, Any]:
    """How much work `run` does, and what it returns: one for each step Python takes in
    this thread, and one for each character of text handed to a function, since a search
    through text is a single step to Python however long the text is.

    For tests of how work grows. A stopwatch also counts whatever else the machine does
    meanwhile, and Python's own pauses to clear memory (issue 353); this is the same
    every time. `run` is called twice and the second call counted, as Python misses a few
    steps the first time it traces some code. Work inside built-in functions given anything
    but text is not seen."""
    done = 0

    def trace(frame: FrameType, event: str, _arg: object) -> Callable:
        nonlocal done
        if event == "call":
            frame.f_trace_opcodes = True
            frame.f_trace_lines = False
            done += sum(len(value) for value in frame.f_locals.values() if isinstance(value, str))
        elif event == "opcode":
            done += 1
        return trace

    before = sys.gettrace()
    sys.settrace(trace)
    try:
        run()
        done = 0
        result = run()
    finally:
        sys.settrace(before)
    return done, result


def send(client: Client, method: str, path: str, body: dict | None = None):
    client.get("/api/session")
    return getattr(client, method)(
        path,
        data=json.dumps(body) if body is not None else None,
        content_type="application/json",
        headers={"X-CSRFToken": client.cookies["csrftoken"].value},
    )


def member_of(user, organisation=None, role: str = "member", organisation_id=None):
    """A membership as 1.1 made it: an owner, or a member of every workspace of the
    organisation (decision 0051 gives members a row per workspace)."""
    from accounts.models import Membership, Workspace, WorkspaceAccess

    organisation_id = organisation_id or organisation.pk
    membership = Membership.objects.create(user=user, organisation_id=organisation_id, role=role)
    if role == "member":
        for workspace in Workspace.objects.filter(organisation_id=organisation_id).order_by("id"):
            WorkspaceAccess.objects.create(workspace=workspace, membership=membership, role="member")
    return membership


def remove(user_id, organisation_id) -> None:
    """Remove a person from an organisation as the app does: the membership is suspended
    (decision 0051), with the locks taken in the order of decision 0040."""
    from django.db import transaction
    from django.utils import timezone

    from accounts import api
    from accounts.models import Membership, User, Workspace

    with transaction.atomic():
        api._lock_members(Workspace.objects.filter(organisation_id=organisation_id).order_by("id").first())
        membership = Membership.objects.get(user_id=user_id, organisation_id=organisation_id)
        user = User.objects.select_for_update().get(id=user_id)
        api.suspend(membership, user, timezone.now())


@contextmanager
def without_workspace_keys(*tables: str):
    """Let a test write a row Postgres would refuse: one filed under another workspace than
    its brief (decision 0060). The app still guards against such rows, since an install may
    hold one the keys never saw (a restore made with triggers off), and these tests check it.

    The keys come back afterwards, as NOT VALID so the rows the test made can stay. They
    check every new row as before, and the test's own rollback or flush clears the rest."""
    from django.db import connection

    with connection.cursor() as cursor:
        # A table can't be altered while it has checks waiting for commit: run them first.
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        for table in tables:
            cursor.execute(f'ALTER TABLE "{table}" DROP CONSTRAINT "{table}_brief_same_workspace"')
        cursor.execute("SET CONSTRAINTS ALL DEFERRED")
    try:
        yield
    finally:
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
            for table in tables:
                cursor.execute(
                    f'ALTER TABLE "{table}" ADD CONSTRAINT "{table}_brief_same_workspace" '
                    'FOREIGN KEY ("workspace_id", "brief_id") '
                    'REFERENCES "briefs_brief" ("workspace_id", "id") '
                    "DEFERRABLE INITIALLY DEFERRED NOT VALID"
                )
            cursor.execute("SET CONSTRAINTS ALL DEFERRED")


@contextmanager
def builds_finished() -> Iterator[None]:
    """Wait at the end for every thread that builds started inside have left running."""
    pools = []

    class Pool(ThreadPoolExecutor):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            pools.append(self)

    with patch.object(build, "ThreadPoolExecutor", Pool):
        try:
            yield
        finally:
            for pool in pools:
                pool.shutdown(wait=True)
