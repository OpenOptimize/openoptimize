import gc
import json
import re
import sys
import threading
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from typing import Any
from unittest.mock import patch

from django.test import Client
from pytest import MonkeyPatch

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
    through text is a single step to Python however long the text is. (Text given first to a
    Python function counts twice, which changes nothing about how the work grows.)

    For tests of how work grows. A stopwatch also counts whatever else the machine does
    meanwhile, and Python's own pauses to clear memory (issue 353). Those pauses are off
    while this counts, as they can run code of their own.

    A built-in function is one step however much it handles, with two exceptions. One given
    a text first, as `text.index(...)` and `len(text)` are, counts that text. So does a
    compiled pattern's search, once `count_searches` has been called. Copying a list, cutting
    a piece out of a text and `in` are not seen."""
    done = 0
    thread = threading.get_ident()
    watch = sys.monitoring
    # Not the debugger's place or a coverage tool's, so either can be in use as well.
    tool = next(n for n in (3, 4) if watch.get_tool(n) is None)

    def step(*_where: object) -> None:
        nonlocal done
        if threading.get_ident() == thread:
            done += 1

    def called(*_where: object) -> None:
        nonlocal done
        if threading.get_ident() == thread:
            given = sys._getframe(1).f_locals.values()
            done += sum(len(value) for value in given if isinstance(value, str))

    def asked(_code: object, _where: int, _function: object, first: object) -> None:
        nonlocal done
        # For a method such as `text.index(...)`, the first argument is the text itself.
        if isinstance(first, str) and threading.get_ident() == thread:
            done += len(first)

    clearing = gc.isenabled()
    gc.disable()
    watch.use_tool_id(tool, "work")
    try:
        watch.register_callback(tool, watch.events.INSTRUCTION, step)
        watch.register_callback(tool, watch.events.PY_START, called)
        watch.register_callback(tool, watch.events.CALL, asked)
        watch.set_events(tool, watch.events.INSTRUCTION | watch.events.PY_START | watch.events.CALL)
        result = run()
    finally:
        watch.set_events(tool, 0)
        # Python keeps these for whoever has the place next unless they are taken off.
        watch.register_callback(tool, watch.events.INSTRUCTION, None)
        watch.register_callback(tool, watch.events.PY_START, None)
        watch.register_callback(tool, watch.events.CALL, None)
        watch.free_tool_id(tool)
        if clearing:
            gc.enable()
    return done, result


class _Searched:
    """A compiled pattern whose methods are Python functions, so `work` sees the text each
    is handed."""

    def __init__(self, pattern: re.Pattern) -> None:
        self.pattern = pattern

    def __getattr__(self, name: str) -> Any:
        found = getattr(self.pattern, name)
        if not callable(found):
            return found

        # Named, not `*args`: `work` looks for text among the arguments themselves.
        def search(first: Any, second: Any = None, *rest: Any) -> Any:
            return found(first) if second is None else found(first, second, *rest)

        return search


def count_searches(monkeypatch: MonkeyPatch, *holders: object) -> None:
    """Let `work` see the searches made with every compiled pattern these modules or
    objects hold."""
    for holder in holders:
        for name, value in list(vars(holder).items()):
            if isinstance(value, re.Pattern):
                monkeypatch.setattr(holder, name, _Searched(value))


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
