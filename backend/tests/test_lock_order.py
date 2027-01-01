"""Every transaction takes its row locks in the one order docs/decisions/0038 sets out.

The order, outermost first. A transaction may skip any step, but never goes back to an
earlier one once it holds a later one:

    workspace -> job -> folder -> tag -> site -> site scopes -> site markets -> site sources
        -> pages -> page addresses -> search console properties -> brief
        -> share links -> brief tags -> draft -> upload quota -> webhooks -> deliveries

The check watches the SQL each transaction sends and works out which rows it locks. A row is
locked by SELECT ... FOR UPDATE (with or without NO KEY / OF), by UPDATE and by DELETE, and the
upload quota by its advisory lock. The rows are read back with the same conditions just before
the statement runs, so the check knows the rows and not just the tables:

- A new row must not rank below a row the transaction already holds, and rows of one table are
  taken in id order. Writing a row it already holds is fine, which is how Django's cascade
  deletes rows a brief delete locked first. So is writing a row it inserted itself.
- One statement locks rows of one table. Several rows of it are locked in an ORDER BY order.
- A locking query never joins the brief, its draft or its links without locking them: a joined
  row can come from before the wait.
- A transaction that loaded the brief, its draft or a link without a lock must not then lock or
  write that row: what it decided was read before it held the row.

It also checks that a request which locked or created a brief answers from inside that
transaction: once it ends, the request may not read the brief, its draft or its links again
outside a transaction that holds a brief, because a rebuild can publish in between and the
answer would pair one brief with another's draft.
"""

from __future__ import annotations

import json
import re
import threading
import time
import uuid
from datetime import timedelta

import httpx
import pytest
from django.apps import apps
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.core.signals import request_finished, request_started
from django.db import connection, transaction
from django.db.models.query import QuerySet
from django.test import Client
from django.utils import timezone
from ninja.errors import HttpError

from accounts import access
from accounts.models import Membership, User, Workspace, hold_workspace
from briefs import api as briefs_api
from briefs import jobs, uploads
from briefs.models import Brief, BriefTag, Draft, Folder, Job, ShareLink, Tag, Upload
from changes.models import Move
from engine import build as build_mod
from engine import sitemaps
from engine.fetch import Fetched
from publicapi import api as publicapi_api
from publicapi import webhooks
from publicapi.models import ApiToken, Webhook, WebhookDelivery
from publishing.models import Publication, PublishAttempt, PublishConnection, PublishedMedia
from sites.models import Page, SitePage
from workspaces import api as workspaces_api
from workspaces import delete as workspace_delete

from .helpers import DOC, member_of, send
from .pages import URLS
from .test_score_split import offline_builder  # noqa: F401 - a fixture
from .test_uploads import PNG, draft_with

pytestmark = pytest.mark.django_db(transaction=True)

QUOTA = "upload quota"
ORDER = [
    "accounts_workspace",
    "briefs_job",
    "briefs_folder",
    "briefs_tag",
    "sites_site",
    "sites_sitescope",
    "sites_sitemarket",
    "sites_sitesource",
    "sites_page",
    "sites_pageurl",
    "sites_sitepage",
    "sites_pagelink",
    "sites_linkcheck",
    "changes_note",
    "changes_notepage",
    "publishing_publishconnection",
    "googledata_siteproperty",
    "googledata_property",
    "analytics_siteanalytics",
    "analytics_analyticsproperty",
    "briefs_schedule",
    "briefs_brief",
    "briefs_sharelink",
    "briefs_brieftag",
    "briefs_draft",
    "briefs_draftversion",
    "briefs_linktargets",
    QUOTA,
    "publishing_publication",
    "publishing_publishattempt",
    "publishing_publishedmedia",
    "alerts_ownalert",
    "alerts_sitecheck",
    "alerts_alert",
    "alerts_destination",
    "alerts_told",
    "publicapi_webhook",
    "publicapi_webhookdelivery",
]
RANK = {table: n for n, table in enumerate(ORDER)}
# Upload rows go with the quota lock that guards them.
RANK["briefs_upload"] = RANK[QUOTA]
# What an answer about a brief is read from: once the brief's lock is gone, these may have moved on.
ANSWER_TABLES = {"briefs_brief", "briefs_draft", "briefs_sharelink"}
# Rows a job decides on and then writes back: a row loaded without its lock is a stale decision.
DECIDED_TABLES = {"publicapi_webhookdelivery"}


def _parents() -> dict[str, dict[str, str]]:
    """Each table's foreign key columns that point at a ranked table, from the models.

    Postgres checks them at commit (Django makes them deferred), taking KEY SHARE on the parent
    then, after every other lock. That waits for a FOR UPDATE or a delete of the parent.
    """
    found: dict[str, dict[str, str]] = {}
    for model in apps.get_models():
        for f in model._meta.concrete_fields:
            if f.is_relation and f.related_model is not None and f.related_model._meta.db_table in RANK:
                found.setdefault(model._meta.db_table, {})[f.column] = f.related_model._meta.db_table
    return found


PARENTS = _parents()

_WRITE = re.compile(r'^\s*(?:UPDATE|DELETE FROM)\s+"(\w+)"')
# Several rows come as VALUES (...), (...) or, from bulk_create, as one array per column
# unnested: INSERT ... SELECT * FROM UNNEST((%s)::uuid[], ...).
_INSERT = re.compile(r'^\s*INSERT INTO\s+"(\w+)"\s*\(([^)]*)\)\s*(VALUES|SELECT \* FROM UNNEST)', re.S)
_SET = re.compile(r'^\s*UPDATE\s+"\w+"\s+SET\s+')
_LOCK = re.compile(
    r"\s+FOR (?:NO KEY UPDATE|UPDATE|KEY SHARE|SHARE)\b(?: OF (?P<of>[^;]*?))?(?: SKIP LOCKED| NOWAIT)?\s*$"
)
_TABLES = re.compile(r'(?:FROM|JOIN)\s+"(\w+)"')
_ADVISORY = re.compile(r"pg_advisory_xact_lock\(\s*%s\s*,\s*hashtext\(\s*%s\s*\)\s*\)")


def _top_level(sql: str, word: str, start: int = 0) -> int:
    """Where `word` first appears outside brackets and quotes, or -1."""
    depth, quoted = 0, False
    for i in range(start, len(sql)):
        c = sql[i]
        if c == '"':
            quoted = not quoted
        elif quoted:
            continue
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        elif depth == 0 and sql.startswith(word, i):
            return i
    return -1


def _split_top_level(sql: str) -> list[str]:
    """Split on the commas outside brackets and quotes."""
    parts, depth, quote, start = [], 0, "", 0
    for i, c in enumerate(sql):
        if quote:
            if c == quote:
                quote = ""
            continue
        if c in "\"'":
            quote = c
        elif c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
        elif c == "," and depth == 0:
            parts.append(sql[start:i])
            start = i + 1
    parts.append(sql[start:])
    return parts


def _rows(sql: str, params, tables: list[str], start: int) -> tuple[str, list]:
    """The same query with the ids of `tables` added as its last columns. The statement's own
    columns stay, so an ORDER BY that names one by position still means the same column."""
    columns = ", ".join(f'"{t}"."id"' for t in tables)
    return f"{sql[:start]}, {columns}{sql[start:]}", list(params or [])


def locks_of(sql: str, params) -> tuple[str, list[str], tuple[str, list] | None]:
    """What a statement does to ranked rows: its kind, the tables, and how to find the rows."""
    if match := _WRITE.match(sql):
        table = match.group(1)
        if table not in RANK:
            return "", [], None
        where = _top_level(sql, " WHERE ")
        if sql.lstrip().upper().startswith("DELETE"):
            probe = (f'SELECT "{table}"."id" FROM "{table}"{sql[where:] if where >= 0 else ""}', params)
        else:
            before = sql[:where] if where >= 0 else sql
            rest = sql[where:] if where >= 0 else ""
            probe = (f'SELECT "{table}"."id" FROM "{table}"{rest}', list(params or [])[before.count("%s") :])
        return "write", [table], probe
    if match := _LOCK.search(sql):
        named = re.findall(r'"(\w+)"', match.group("of")) if match.group("of") else _TABLES.findall(sql)
        tables = [t for t in dict.fromkeys(named) if t in RANK]
        if not tables:
            return "", [], None
        query = sql[: match.start()]
        return "lock", tables, _rows(query, params, tables, _top_level(query, " FROM "))
    if _ADVISORY.search(sql) and params and params[0] == uploads._QUOTA_LOCK:
        return "quota", [QUOTA], None
    if match := _INSERT.match(sql):
        return "insert", [match.group(1)], None
    return "", [], None


def _uuid(value) -> uuid.UUID:
    return value if isinstance(value, uuid.UUID) else uuid.UUID(str(value))


class Transaction:
    def __init__(self) -> None:
        self.held: list[tuple[str, uuid.UUID]] = []
        self.owned: set[tuple[str, uuid.UUID]] = set()
        self.read: set[tuple[str, uuid.UUID]] = set()
        # Parents of inserted rows, which the deferred foreign key check locks at commit.
        self.parents: list[tuple[str, uuid.UUID, str]] = []
        # Rows held only by a shared lock (FOR KEY SHARE or FOR SHARE).
        self.shared: set[tuple[str, uuid.UUID]] = set()

    def briefs(self) -> set[uuid.UUID]:
        """The briefs this transaction holds, locked or made by it."""
        return {i for t, i in [*self.held, *self.owned] if t == "briefs_brief"}

    def copy(self) -> Transaction:
        kept = Transaction()
        kept.held, kept.owned, kept.read = list(self.held), set(self.owned), set(self.read)
        kept.parents, kept.shared = list(self.parents), set(self.shared)
        return kept


class LockOrder:
    """Watches one connection and notes every transaction that locks out of order."""

    def __init__(self) -> None:
        self.transaction = 0
        self.open: dict[int, Transaction] = {}
        self.broken: list[str] = []
        self.checked = 0
        # Within one request: the briefs held by transactions that have ended.
        self.in_request = False
        self.released: set[uuid.UUID] = set()
        self.late: list[str] = []
        # What each savepoint started from, so a rollback to it gives back the locks taken since.
        self.savepoints: list[tuple[Transaction, int]] = []
        self.blocks: list[bool] = []
        # Every lock and write still in force, in order: (transaction, kind, table, id).
        self.events: list[tuple[int, str, str, uuid.UUID]] = []
        # While a write goes through a share link: the link, and how many writes held it.
        self.through: tuple[str, uuid.UUID] | None = None
        self.through_writes = 0
        # Within one job run: decided rows it loaded without holding their lock.
        self.in_job = False
        self.unlocked: set[tuple[str, uuid.UUID]] = set()
        # While a workspace delete takes its first lock: the one FOR UPDATE of a workspace.
        self.deleting = False
        # Each webhook send: (transaction, events so far, delivery, job attempt's job).
        self.sends: list[tuple[int, int, uuid.UUID, uuid.UUID]] = []

    def current(self) -> Transaction:
        return self.open.setdefault(self.transaction, Transaction())

    def ended(self, rolled_back: bool = False) -> None:
        """The outermost transaction has just ended, and its locks with it."""
        done = self.open.pop(self.transaction, None)
        self.savepoints.clear()
        if done is not None and not rolled_back:
            self._check_parents(done)
        if self.in_request and done is not None:
            self.released |= done.briefs()

    def savepoint(self) -> None:
        self.savepoints.append((self.current().copy(), len(self.events)))

    def savepoint_ended(self, rolled_back: bool) -> None:
        kept, events = self.savepoints.pop()
        if rolled_back:
            # Postgres gives up the row locks a rolled-back savepoint took, and undoes its writes.
            self.open[self.transaction] = kept
            del self.events[events:]

    def _check_strength(self, tx: Transaction, table: str, ids: list[uuid.UUID], sql: str) -> None:
        """FOR UPDATE waits for every KEY SHARE: two transactions that both hold a row shared and
        then both take it FOR UPDATE wait for each other. Every write and lease key-shares its
        workspace, so only a workspace delete, as its first lock, may take one FOR UPDATE."""
        for row_id in ids:
            if (table, row_id) in tx.shared:
                self.broken.append(f"{table} taken FOR UPDATE after a shared lock on it: {sql[:160]}")
        if table == "accounts_workspace" and (not self.deleting or tx.held or len(ids) > 1):
            self.broken.append(f"accounts_workspace locked FOR UPDATE outside a delete: {sql[:160]}")

    def _check_parents(self, tx: Transaction) -> None:
        """The commit locks each inserted row's parent last: it must not wait while later rows are held."""
        for table, row_id, sql in tx.parents:
            if (table, row_id) in tx.held or (table, row_id) in tx.owned:
                continue
            if table == "accounts_workspace":
                # The commit takes the workspace after the account and every other row the new
                # ones point at, which a workspace delete takes after the workspace.
                self.broken.append(
                    f"accounts_workspace locked at commit by a foreign key, not held first: {sql[:160]}"
                )
                continue
            above = sorted({t for t, _ in tx.held if RANK[t] > RANK[table]}, key=RANK.__getitem__)
            if above:
                self.broken.append(f"{table} locked at commit by a foreign key, after {above}: {sql[:160]}")

    def locked(self, table: str, row_id, kind: str = "lock") -> list[int]:
        """The transactions that took this row with a lock (or with a write)."""
        return [n for n, k, t, i in self.events if (k, t, i) == (kind, table, _uuid(row_id))]

    def _probe(self, context, query: str, params, quiet: bool = False) -> list[tuple]:
        """Run a read of the rows beside the application's statement, without disturbing it."""
        raw = context["connection"].connection
        in_atomic = context["connection"].in_atomic_block
        with raw.cursor() as cursor:
            if in_atomic:
                cursor.execute("SAVEPOINT lock_order_probe")
            try:
                cursor.execute(query, params)
                rows = cursor.fetchall()
            except Exception as e:
                if in_atomic:
                    cursor.execute("ROLLBACK TO SAVEPOINT lock_order_probe")
                if quiet:
                    raise
                self.broken.append(f"could not tell which rows this statement locks ({e}): {query[:160]}")
                return []
            if in_atomic:
                cursor.execute("RELEASE SAVEPOINT lock_order_probe")
        return rows

    def _take(
        self,
        tx: Transaction,
        table: str,
        ids: list[uuid.UUID],
        sql: str,
        ordered: bool,
        kind: str = "lock",
        shared: bool = False,
    ) -> None:
        before = list(tx.held)
        for row_id in ids:
            self.events.append((self.transaction, kind, table, row_id))
            if kind == "write" and (table, row_id) in self.unlocked:
                self.broken.append(f"{table} written from a read made without its lock: {sql[:160]}")
        new = [i for i in dict.fromkeys(ids) if (table, i) not in tx.held and (table, i) not in tx.owned]
        if not ordered and len(new) > 1:
            # An UPDATE or DELETE takes its rows in whatever order the scan finds them.
            self.broken.append(
                f"writes {len(new)} {table} rows not locked first, in no set order: {sql[:160]}"
            )
        for row_id in ids:
            key = (table, row_id)
            if key in tx.held or key in tx.owned:
                continue
            self.checked += 1
            above = sorted({t for t, _ in tx.held if RANK[t] > RANK[table]}, key=RANK.__getitem__)
            if above:
                self.broken.append(f"{table} after {above}: {sql[:160]}")
            # Rows of one table in id order. Several rows in one write come in no set order, so
            # only an ordered lock is checked against the rows it took itself.
            earlier = tx.held if ordered else before
            # Shared locks do not wait for each other, and only a workspace delete takes a
            # workspace FOR UPDATE, one workspace at a time: their id order cannot deadlock.
            if not shared and any(t == table and held > row_id for t, held in earlier):
                self.broken.append(f"{table} rows out of id order: {sql[:160]}")
            if key in tx.read:
                self.broken.append(f"{table} read before it was locked: {sql[:160]}")
            tx.held.append(key)

    def _note_reads(self, context, tx: Transaction, sql: str, params) -> None:
        """Remember which brief, draft and link rows the transaction loaded without a lock."""
        start = _top_level(sql, " FROM ")
        if start < 0:
            return
        listed = [t for t in ANSWER_TABLES if f'"{t}"."id"' in sql[:start]]
        if not listed:
            return
        query, args = _rows(sql, params, listed, start)
        for row in self._probe(context, query, args):
            for table, row_id in zip(listed, row[-len(listed) :], strict=True):
                if row_id is not None and (table, _uuid(row_id)) not in self.current().held:
                    tx.read.add((table, _uuid(row_id)))

    def _note_loaded(self, context, sql: str, params, in_atomic: bool) -> None:
        """Remember the decided rows a job loads without holding their lock, in any transaction."""
        start = _top_level(sql, " FROM ")
        listed = [t for t in DECIDED_TABLES if start >= 0 and f'"{t}"."id"' in sql[:start]]
        if not listed:
            return
        held = self.current().held if in_atomic else []
        query, args = _rows(sql, params, listed, start)
        for row in self._probe(context, query, args):
            for table, row_id in zip(listed, row[-len(listed) :], strict=True):
                if row_id is not None and (table, _uuid(row_id)) not in held:
                    self.unlocked.add((table, _uuid(row_id)))

    def _note_set_parents(self, context, tx: Transaction, table: str, sql: str, params, probe) -> None:
        """An UPDATE that points a row at a new parent, as an insert does: the commit locks it.
        Postgres skips the check when the key is unchanged, as in a whole-row save."""
        start = _SET.match(sql)
        if not start or table not in PARENTS:
            return
        where = _top_level(sql, " WHERE ")
        assignments = sql[start.end() : where if where >= 0 else len(sql)]
        used = 0
        for assignment in _split_top_level(assignments):
            column, _, value = assignment.partition("=")
            column, value = column.strip().strip('"'), value.strip()
            if column in PARENTS[table] and value.upper() != "NULL":
                if value not in ("%s", "%s::uuid"):
                    # Such as bulk_update's CASE: which parent each row gets is not read here.
                    unread = f"{table}.{column} set by an expression the check cannot read"
                    self.broken.append(f"{unread}: {sql[:160]}")
                elif params[used] is not None:
                    new = _uuid(params[used])
                    query, args = probe
                    current = query.replace(f'SELECT "{table}"."id"', f'SELECT "{table}"."{column}"', 1)
                    rows = self._probe(context, current, args)
                    if any(row[0] is None or _uuid(row[0]) != new for row in rows):
                        tx.parents.append((PARENTS[table][column], new, sql))
            used += value.count("%s")

    def _check_through(self, kind: str, tables: list[str], sql: str, in_atomic: bool) -> None:
        """A write through a share link happens while its own transaction holds the link."""
        written = [t for t in tables if t in RANK and t != "briefs_sharelink"]
        if self.through is None or kind not in ("write", "insert") or not written:
            return
        if in_atomic and self.through in self.current().held:
            self.through_writes += 1
        else:
            self.broken.append(f"a write through a share link without the link held: {sql[:160]}")

    def __call__(self, execute, sql, params, many, context):
        in_atomic = context["connection"].in_atomic_block
        kind, tables, probe = locks_of(sql, params) if not many else ("", [], None)
        self._check_through(kind, tables, sql, in_atomic)
        if self.in_job and not kind and sql.lstrip().upper().startswith("SELECT"):
            self._note_loaded(context, sql, params, in_atomic)
        if in_atomic and kind:
            tx = self.current()
            if kind == "insert":
                match = _INSERT.match(sql)
                columns = [c.strip().strip('"') for c in match.group(2).split(",")]
                if match.group(3) == "VALUES":
                    width = len(columns)
                    rows = [params[n : n + width] for n in range(0, len(params or []), width)]
                else:
                    rows = list(zip(*params, strict=True))
                for row in rows:
                    if "id" in columns:
                        tx.owned.add((tables[0], _uuid(row[columns.index("id")])))
                    for column, parent in PARENTS.get(tables[0], {}).items():
                        if column in columns and row[columns.index(column)] is not None:
                            tx.parents.append((parent, _uuid(row[columns.index(column)]), sql))
            elif kind == "quota":
                self._take(tx, QUOTA, [_uuid(params[1])], sql, ordered=True)
            else:
                if len(tables) > 1:
                    self.broken.append(f"locks {tables} in one statement: {sql[:160]}")
                joined = (set(_TABLES.findall(sql)) & ANSWER_TABLES) - set(tables)
                if kind == "lock" and joined:
                    self.broken.append(f"joins {sorted(joined)} into a locking query: {sql[:160]}")
                rows = [row[-len(tables) :] for row in self._probe(context, *probe)]
                for n, table in enumerate(tables):
                    ids = [_uuid(row[n]) for row in rows if row[n] is not None]
                    if kind == "lock" and len(ids) > 1 and _top_level(sql, " ORDER BY ") < 0:
                        self.broken.append(f"locks several {table} rows in no set order: {sql[:160]}")
                    shared = kind == "lock" and bool(re.search(r"\sFOR (?:KEY )?SHARE\b", sql))
                    if kind == "lock" and re.search(r"\sFOR UPDATE\b", sql):
                        self._check_strength(tx, table, ids, sql)
                    for row_id in ids:
                        if shared and (table, row_id) not in tx.held:
                            tx.shared.add((table, row_id))
                        elif not shared:
                            tx.shared.discard((table, row_id))
                    self._take(tx, table, ids, sql, ordered=kind == "lock", kind=kind, shared=shared)
                if kind == "write":
                    self._note_set_parents(context, tx, tables[0], sql, params, probe)
        elif in_atomic and sql.lstrip().upper().startswith("SELECT"):
            self._note_reads(context, self.current(), sql, params)

        if self.released and sql.lstrip().upper().startswith("SELECT"):
            self._check_late(context, sql, params, in_atomic)
        return execute(sql, params, many, context)

    def _check_late(self, context, sql: str, params, in_atomic: bool) -> None:
        """A read of a released brief, its draft or links, unless this transaction holds that brief."""
        read = sorted(set(_TABLES.findall(sql)) & ANSWER_TABLES)
        start = _top_level(sql, " FROM ")
        if not read or start < 0:
            return
        columns = ", ".join(f'"{t}"."{"id" if t == "briefs_brief" else "brief_id"}"' for t in read)
        query = f"{sql[:start]}, {columns}{sql[start:]}"
        try:
            rows = self._probe(context, query, list(params or []), quiet=True)
        except Exception:
            rows = None
        holding = self.current().briefs() if in_atomic else set()
        if rows is None:
            briefs = self.released  # could not tell which brief: count it against all of them
        else:
            briefs = {_uuid(v) for row in rows for v in row[-len(read) :] if v is not None}
        if (briefs & self.released) - holding:
            self.late.append(f"{read} read after the brief's lock was released: {sql[:160]}")


@pytest.fixture
def row_locks(monkeypatch):
    watcher = LockOrder()
    real_enter = transaction.Atomic.__enter__
    real_exit = transaction.Atomic.__exit__

    def enter(self):
        db = transaction.get_connection(self.using)
        if not db.in_atomic_block:
            watcher.transaction += 1
        elif self.savepoint:
            watcher.savepoint()
        # Blocks nest, so a stack says which exit belongs to a savepoint.
        watcher.blocks.append(db.in_atomic_block and self.savepoint)
        return real_enter(self)

    def exit(self, *exc):
        db = transaction.get_connection(self.using)
        rolled_back = exc[0] is not None or db.needs_rollback
        try:
            return real_exit(self, *exc)
        finally:
            if watcher.blocks.pop():
                watcher.savepoint_ended(rolled_back)
            if not db.in_atomic_block:
                watcher.ended(rolled_back)

    real_run = jobs.run
    real_delete_lock = workspace_delete.lock

    def delete_lock(workspace_id):
        watcher.deleting = True
        try:
            return real_delete_lock(workspace_id)
        finally:
            watcher.deleting = False

    def run(job):
        watcher.in_job, watcher.unlocked = True, set()
        try:
            return real_run(job)
        finally:
            watcher.in_job, watcher.unlocked = False, set()

    def started(**kwargs):
        watcher.in_request, watcher.released = True, set()

    def finished(**kwargs):
        watcher.in_request, watcher.released = False, set()

    monkeypatch.setattr(transaction.Atomic, "__enter__", enter)
    monkeypatch.setattr(transaction.Atomic, "__exit__", exit)
    monkeypatch.setattr(jobs, "run", run)
    monkeypatch.setattr(workspace_delete, "lock", delete_lock)
    monkeypatch.setattr(workspaces_api, "lock", delete_lock)
    request_started.connect(started, weak=False)
    request_finished.connect(finished, weak=False)
    try:
        with connection.execute_wrapper(watcher):
            yield watcher
    finally:
        request_started.disconnect(started)
        request_finished.disconnect(finished)


def _ready_brief(owner: Client) -> str:
    made = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter", "country": "AU"})
    call_command("runworker", "--once")
    return made.json()["id"]


def _upload(client: Client, path: str):
    client.get("/api/session")
    return client.post(
        path,
        {"file": SimpleUploadedFile("gutter.png", PNG, content_type="image/png")},
        headers={"X-CSRFToken": client.cookies["csrftoken"].value},
    )


def _work() -> None:
    while jobs.run_next():
        pass


def _member(workspace: Workspace, email: str) -> User:
    user = User.objects.create_user(email, "a long enough passphrase", name=email)
    member_of(user=user, organisation=workspace.organisation, role=Membership.Role.MEMBER)
    return user


# --- the check itself --------------------------------------------------------


# Takes locks out of order on purpose, so the suite-wide check (decision 0040) stands aside.
@pytest.mark.no_lock_order_check
def test_the_check_catches_a_lock_taken_out_of_order(owner, offline_builder, row_locks):  # noqa: F811
    brief_id = _ready_brief(owner)
    row_locks.broken.clear()
    with transaction.atomic():
        Draft.objects.select_for_update().get(brief_id=brief_id)
        Brief.objects.select_for_update().get(id=brief_id)
    assert len(row_locks.broken) == 1 and row_locks.broken[0].startswith(
        "briefs_brief after ['briefs_draft']"
    )


# Takes locks out of order on purpose, so the suite-wide check (decision 0040) stands aside.
@pytest.mark.no_lock_order_check
def test_the_check_catches_a_shared_lock_taken_for_update(owner, row_locks):
    # Two of these at once both hold the workspace shared and both wait to take it alone.
    workspace = Workspace.objects.get()
    row_locks.broken.clear()
    with transaction.atomic():
        hold_workspace(workspace.id)
        Workspace.objects.select_for_update().get(id=workspace.id)
    expected = "accounts_workspace taken FOR UPDATE after a shared lock on it"
    assert any(b.startswith(expected) for b in row_locks.broken), row_locks.broken


# Takes locks out of order on purpose, so the suite-wide check (decision 0040) stands aside.
@pytest.mark.no_lock_order_check
def test_the_check_catches_a_second_row_of_a_table_taken_after_a_later_step(owner, row_locks):
    workspace = Workspace.objects.get()
    first, second = (jobs.enqueue(workspace, "ping", {}) for _ in range(2))
    hook = Webhook.objects.create(
        workspace=workspace,
        url="https://a.example.com/h",
        events=[],
        secret="s",
        created_by=User.objects.get(),
    )
    (delivery,) = webhooks.queue_event(workspace, "ping", None, only=hook)
    row_locks.broken.clear()
    with transaction.atomic():
        Job.objects.select_for_update().get(id=first.id)
        WebhookDelivery.objects.select_for_update().get(id=delivery.id)
        Job.objects.select_for_update().get(id=second.id)
    assert any(b.startswith("briefs_job after ['publicapi_webhookdelivery']") for b in row_locks.broken)


def test_the_check_sees_the_upload_quota_lock(owner, offline_builder, row_locks):  # noqa: F811
    brief_id = _ready_brief(owner)
    row_locks.broken.clear()
    with transaction.atomic():
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s, hashtext(%s))", [uploads._QUOTA_LOCK, brief_id])
        Brief.objects.select_for_update().get(id=brief_id)
    assert any(b.startswith(f"briefs_brief after ['{QUOTA}']") for b in row_locks.broken)


@pytest.mark.no_lock_order_check
def test_the_check_refuses_two_tables_locked_by_one_statement(owner, offline_builder, row_locks):  # noqa: F811
    brief_id = _ready_brief(owner)
    row_locks.broken.clear()
    with transaction.atomic():
        Draft.objects.select_related("brief").select_for_update().get(brief_id=brief_id)
    assert any("in one statement" in b for b in row_locks.broken)


def test_the_check_refuses_a_draft_joined_into_a_locking_query(owner, offline_builder, row_locks):  # noqa: F811
    brief_id = _ready_brief(owner)
    row_locks.broken.clear()
    with transaction.atomic():
        Brief.objects.select_related("draft").select_for_update(of=("self",)).get(id=brief_id)
    assert any(b.startswith("joins ['briefs_draft']") for b in row_locks.broken)


def test_the_check_refuses_a_write_to_a_row_read_without_its_lock(owner, offline_builder, row_locks):  # noqa: F811
    brief_id = _ready_brief(owner)
    row_locks.broken.clear()
    with transaction.atomic():
        brief = Brief.objects.get(id=brief_id)
        Brief.objects.filter(id=brief.id).update(title="Read before it was held")
    assert any(b.startswith("briefs_brief read before it was locked") for b in row_locks.broken)


def test_the_check_catches_an_answer_read_after_the_lock(owner, offline_builder, row_locks):  # noqa: F811
    brief_id = _ready_brief(owner)
    row_locks.late.clear()
    request_started.send(sender=None)
    with transaction.atomic():
        brief = Brief.objects.select_for_update().get(id=brief_id)
    Draft.objects.filter(brief=brief).first()
    request_finished.send(sender=None)
    assert len(row_locks.late) == 1 and row_locks.late[0].startswith("['briefs_draft'] read after")


def test_the_check_catches_an_answer_read_in_a_later_transaction(owner, offline_builder, row_locks):  # noqa: F811
    brief_id = _ready_brief(owner)
    row_locks.late.clear()
    request_started.send(sender=None)
    with transaction.atomic():
        brief = Brief.objects.select_for_update().get(id=brief_id)
    with transaction.atomic():
        Draft.objects.filter(brief=brief).first()
    request_finished.send(sender=None)
    assert len(row_locks.late) == 1 and row_locks.late[0].startswith("['briefs_draft'] read after")


def test_the_check_gives_back_locks_a_savepoint_rolled_back(owner, offline_builder, row_locks):  # noqa: F811
    brief_id = _ready_brief(owner)
    row_locks.broken.clear()
    with transaction.atomic():
        try:
            with transaction.atomic():
                Brief.objects.select_for_update().get(id=brief_id)
                raise RuntimeError
        except RuntimeError:
            pass
        Draft.objects.select_for_update().get(brief_id=brief_id)
        Brief.objects.select_for_update().get(id=brief_id)
    assert any(b.startswith("briefs_brief after ['briefs_draft']") for b in row_locks.broken)


def test_the_check_catches_a_late_read_while_another_brief_is_held(owner, offline_builder, row_locks):  # noqa: F811
    first = _ready_brief(owner)
    second = _ready_brief(owner)
    row_locks.late.clear()
    request_started.send(sender=None)
    with transaction.atomic():
        Brief.objects.select_for_update().get(id=first)
    with transaction.atomic():
        Brief.objects.select_for_update().get(id=second)
        Draft.objects.filter(brief_id=first).first()
    request_finished.send(sender=None)
    assert len(row_locks.late) == 1 and row_locks.late[0].startswith("['briefs_draft'] read after")


# Skips the tag locks on purpose, so the suite-wide check (decision 0040) stands aside.
@pytest.mark.no_lock_order_check
def test_the_check_sees_the_tags_of_a_several_row_insert(owner, offline_builder, row_locks):  # noqa: F811
    # bulk_create sends one array per column (INSERT ... SELECT * FROM UNNEST), not VALUES.
    brief_id = _ready_brief(owner)
    workspace = Workspace.objects.get()
    tags = [Tag.objects.create(workspace=workspace, name=n) for n in ("one", "two")]
    row_locks.broken.clear()
    with transaction.atomic():
        hold_workspace(workspace.id)
        Brief.objects.select_for_update().get(id=brief_id)
        BriefTag.objects.bulk_create([BriefTag(workspace=workspace, brief_id=brief_id, tag=t) for t in tags])
    expected = "briefs_tag locked at commit by a foreign key, after ['briefs_brief']"
    assert sum(b.startswith(expected) for b in row_locks.broken) == 2, row_locks.broken


# Skips the folder lock on purpose, so the suite-wide check (decision 0040) stands aside.
@pytest.mark.no_lock_order_check
def test_the_check_sees_the_folder_an_update_points_at(owner, offline_builder, row_locks):  # noqa: F811
    brief_id = _ready_brief(owner)
    workspace = Workspace.objects.get()
    folder = Folder.objects.create(workspace=workspace, name="Acme")
    row_locks.broken.clear()
    with transaction.atomic():
        Brief.objects.select_for_update().get(id=brief_id)
        Brief.objects.filter(id=brief_id).update(folder=folder)
        # Setting it to what it already is takes no lock at commit.
        Brief.objects.filter(id=brief_id).update(folder=folder)
    expected = "briefs_folder locked at commit by a foreign key, after ['briefs_brief']"
    assert sum(b.startswith(expected) for b in row_locks.broken) == 1, row_locks.broken


# Moves briefs by an expression on purpose, so the suite-wide check (decision 0040) stands aside.
@pytest.mark.no_lock_order_check
def test_the_check_refuses_a_folder_it_cannot_read(owner, offline_builder, row_locks):  # noqa: F811
    brief = Brief.objects.get(id=_ready_brief(owner))
    brief.folder = Folder.objects.create(workspace=brief.workspace, name="Acme")
    row_locks.broken.clear()
    with transaction.atomic():
        Brief.objects.select_for_update().get(id=brief.id)
        Brief.objects.bulk_update([brief], ["folder"])
    expected = "briefs_brief.folder_id set by an expression the check cannot read"
    assert any(b.startswith(expected) for b in row_locks.broken), row_locks.broken


# --- what each sensitive write must hold ---------------------------------------


def _held_now(row_locks: LockOrder) -> list[tuple[str, uuid.UUID]]:
    if not connection.in_atomic_block:
        return []
    return row_locks.current().held


def _watch_sends(row_locks: LockOrder, monkeypatch, answers=None) -> list[str]:
    """Each send must come from an attempt holding its job, of a delivery claimed under its lock."""
    sent: list[str] = []

    def post(url, body, headers, still_active):
        delivery_id = uuid.UUID(headers["OpenOptimize-Delivery"])
        sent.append(str(delivery_id))
        # Only the claim is read here, not the row, so this check is not a stale load itself.
        claimed_by = WebhookDelivery.objects.filter(id=delivery_id).values_list("claimed_by", flat=True).get()
        job_id = uuid.UUID(claimed_by.partition(":")[0])
        row_locks.sends.append((row_locks.transaction, len(row_locks.events), delivery_id, job_id))
        if ("briefs_job", job_id) not in _held_now(row_locks):
            row_locks.broken.append(f"a delivery sent without its job attempt held: {delivery_id}")
        # The claim is the last write to the delivery so far; its transaction must have locked it.
        claims = row_locks.locked("publicapi_webhookdelivery", delivery_id, kind="write")
        if not claims or claims[-1] not in row_locks.locked("publicapi_webhookdelivery", delivery_id):
            row_locks.broken.append(f"a delivery claimed without its lock: {delivery_id}")
        return next(answers) if answers is not None else httpx.Response(200)

    monkeypatch.setattr(webhooks, "_post", post)
    return sent


def _check_records(row_locks: LockOrder) -> None:
    """The transaction that held the job through a send also records it and finishes the job,
    so the queue cannot hand the delivery to another attempt between the answer and its record."""
    for tx, start, delivery_id, job_id in row_locks.sends:
        written = {(t, i) for n, k, t, i in row_locks.events[start:] if n == tx and k == "write"}
        if not {("publicapi_webhookdelivery", delivery_id), ("briefs_job", job_id)} <= written:
            row_locks.broken.append(
                f"a send recorded outside the transaction that held its job: {delivery_id}"
            )
    row_locks.sends.clear()


def _through_link(row_locks: LockOrder, link_id, call):
    """Each write through a share link holds the link in its own transaction, so a revoke
    either waits for the write or wins. A lock already given up protects nothing."""
    row_locks.through, row_locks.through_writes = ("briefs_sharelink", _uuid(link_id)), 0
    try:
        answer = call()
    finally:
        row_locks.through = None
    if row_locks.through_writes == 0:
        row_locks.broken.append(
            f"a write through a share link without the link held: nothing written ({link_id})"
        )
    return answer


# --- the check catches real regressions --------------------------------------


def _choosing_brief(owner: Client, monkeypatch) -> str:
    found = [
        {"rank": i + 1, "url": u, "domain": f"s{i}.example", "title": "T", "note": None, "suggested": True}
        | {"choosable": True}
        for i, u in enumerate(URLS)
    ]
    monkeypatch.setattr(
        build_mod,
        "find_pages",
        lambda keyword, country, language, device, also, **_: build_mod.Found(found, []),
    )
    made = send(
        owner, "post", "/api/briefs", {"keyword": "rye starter", "country": "AU", "choose_pages": True}
    )
    _work()
    return made.json()["id"]


def _without_locks_on(monkeypatch, model) -> None:
    real = QuerySet.select_for_update
    monkeypatch.setattr(
        QuerySet,
        "select_for_update",
        lambda self, *a, **k: self if self.model is model else real(self, *a, **k),
    )


def _public_page_choice(owner, row_locks, monkeypatch, mutate) -> None:
    brief_id = _choosing_brief(owner, monkeypatch)
    _, secret = ApiToken.issue(Workspace.objects.get(), "t", User.objects.get(email="sam@example.com"))
    mutate()
    picked = Client().post(
        f"/api/v1/briefs/{brief_id}/pages",
        {"urls": URLS[:3]},
        content_type="application/json",
        headers={"Authorization": f"Bearer {secret}"},
    )
    assert picked.status_code == 200, picked.content


def _brief_delete_with_links(owner, row_locks, monkeypatch, mutate) -> None:
    brief_id = _ready_brief(owner)
    for label in ("One", "Two", "Three"):
        assert send(owner, "post", f"/api/briefs/{brief_id}/links", {"label": label}).status_code == 201
    mutate()
    assert send(owner, "delete", f"/api/briefs/{brief_id}").status_code == 204


def _upload_to_brief(owner, row_locks, monkeypatch, mutate) -> None:
    brief_id = _ready_brief(owner)
    mutate()
    assert _upload(owner, f"/api/briefs/{brief_id}/uploads").status_code == 201


def _shared_save(owner, row_locks, monkeypatch, mutate) -> None:
    brief_id = _ready_brief(owner)
    link = send(owner, "post", f"/api/briefs/{brief_id}/links", {"label": "For Kim"}).json()
    mutate()
    saved = _through_link(
        row_locks,
        link["id"],
        lambda: send(
            Client(enforce_csrf_checks=True),
            "put",
            f"/api/shared/{link['token']}/draft",
            {"doc": DOC, "revision": 0},
        ),
    )
    assert saved.status_code == 200, saved.content


FACT = "Feed the starter twice a day."


def _with_a_fact(brief_id) -> None:
    brief = Brief.objects.get(id=brief_id)
    brief.data = {
        **brief.data,
        "ai": {"facts": [{"id": "fact-1", "text": FACT, "samples": [], "sources": []}]},
    }
    brief.save(update_fields=["data"])


def _shared_tick(owner, row_locks, monkeypatch, mutate) -> None:
    brief_id = _ready_brief(owner)
    _with_a_fact(brief_id)
    link = send(owner, "post", f"/api/briefs/{brief_id}/links", {"label": "For Kim"}).json()
    mutate()
    ticked = _through_link(
        row_locks,
        link["id"],
        lambda: send(
            Client(enforce_csrf_checks=True),
            "put",
            f"/api/shared/{link['token']}/draft/facts",
            {"fact": FACT, "ticked": True},
        ),
    )
    assert ticked.status_code == 200, ticked.content


def _duplicate(owner, row_locks, monkeypatch, mutate) -> None:
    source = _ready_brief(owner)
    mutate()
    assert send(owner, "post", f"/api/briefs/{source}/duplicate", {}).status_code == 201


def _new_brief(owner, row_locks, monkeypatch, mutate) -> None:
    mutate()
    made = send(owner, "post", "/api/briefs", {"keyword": "rye starter", "country": "AU"})
    assert made.status_code == 201, made.content


def _shared_upload(owner, row_locks, monkeypatch, mutate) -> None:
    brief_id = _ready_brief(owner)
    link = send(owner, "post", f"/api/briefs/{brief_id}/links", {"can_edit": True}).json()
    mutate()
    uploaded = _through_link(
        row_locks, link["id"], lambda: _upload(Client(), f"/api/shared/{link['token']}/uploads")
    )
    assert uploaded.status_code == 201, uploaded.content


def _webhook_send(owner, row_locks, monkeypatch, mutate) -> None:
    workspace = Workspace.objects.get()
    hook = Webhook.objects.create(
        workspace=workspace,
        url="https://a.example.com/h",
        events=[],
        secret="s",
        created_by=User.objects.get(),
    )
    sent = _watch_sends(row_locks, monkeypatch)
    webhooks.queue_event(workspace, "ping", None, only=hook)
    mutate()
    _work()
    _check_records(row_locks)
    assert len(sent) == 1


def _webhook_turned_off_with_deliveries_waiting(owner, row_locks, monkeypatch, mutate) -> None:
    workspace = Workspace.objects.get()
    hook = Webhook.objects.create(
        workspace=workspace,
        url="https://a.example.com/h",
        events=[],
        secret="s",
        created_by=User.objects.get(),
    )
    for _ in range(3):
        webhooks.queue_event(workspace, "ping", None, only=hook)
    mutate()
    assert send(owner, "delete", f"/api/automation/webhooks/{hook.id}").status_code == 204


def _expired_imports(workspace: Workspace, brief_id) -> None:
    """Two finished imports from two days ago, which starting another one clears away."""
    for _ in range(2):
        old = jobs.enqueue(workspace, "import_page", {"brief_id": str(brief_id), "url": "https://a.example/"})
        Job.objects.filter(id=old.id).update(
            status=Job.Status.DONE, finished=timezone.now() - timedelta(days=2)
        )


def _import_with_expired_imports(owner, row_locks, monkeypatch, mutate) -> None:
    brief_id = _ready_brief(owner)
    _expired_imports(Workspace.objects.get(), brief_id)
    mutate()
    started = send(
        owner, "post", f"/api/briefs/{brief_id}/draft/import", {"url": "https://article.example/a"}
    )
    assert started.status_code == 202, started.content
    assert Job.objects.filter(kind="import_page").count() == 1


def _record_after_commit(monkeypatch) -> None:
    real = webhooks._record
    monkeypatch.setattr(webhooks, "_record", lambda *args: transaction.on_commit(lambda: real(*args)))


def _no_page_choice_lock(monkeypatch) -> None:
    real = publicapi_api._workspace_brief
    monkeypatch.setattr(
        publicapi_api, "_workspace_brief", lambda workspace, brief_id, lock=False: real(workspace, brief_id)
    )


def _links_in_reverse(monkeypatch) -> None:
    real = QuerySet.order_by

    def reversed_links(self, *fields):
        if self.model is ShareLink and fields == ("id",):
            fields = ("-id",)
        return real(self, *fields)

    monkeypatch.setattr(QuerySet, "order_by", reversed_links)


def _quota_first(monkeypatch) -> None:
    real = uploads.store

    def quota_first(request, brief, user, hold=None):
        def hold_after_quota():
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT pg_advisory_xact_lock(%s, hashtext(%s))", [uploads._QUOTA_LOCK, str(brief.id)]
                )
            return hold()

        return real(request, brief, user, hold=hold_after_quota)

    monkeypatch.setattr(briefs_api.uploads, "store", quota_first)


def _link_lock_only(monkeypatch) -> None:
    # The link still locked and checked, but not the brief: the upload's foreign key then
    # locks the brief at commit, after the quota.
    real = briefs_api._lock

    def lock(brief, link=None):
        if link is None:
            return real(brief)
        briefs_api._hold(link)
        return brief

    monkeypatch.setattr(briefs_api, "_lock", lock)


def _upload_without_its_workspace(monkeypatch) -> None:
    # Checked, not held: the upload's foreign key then takes the workspace at commit, after the
    # brief and the quota, and waits behind a workspace delete that waits for the brief.
    monkeypatch.setattr(uploads, "hold_workspace", lambda w: Workspace.objects.filter(id=w).exists())
    # The access recheck holds the workspace too, so it goes the same way.
    monkeypatch.setattr(access, "hold_workspace", lambda w: Workspace.objects.filter(id=w).exists())


def _build_queue_for_update(monkeypatch) -> None:
    monkeypatch.setattr(
        briefs_api,
        "_lock_build_queue",
        lambda workspace: Workspace.objects.select_for_update().get(id=workspace.id),
    )


def _duplicate_without_its_workspace(monkeypatch) -> None:
    monkeypatch.setattr(briefs_api, "hold_workspace", lambda w: Workspace.objects.filter(id=w).exists())
    monkeypatch.setattr(access, "hold_workspace", lambda w: Workspace.objects.filter(id=w).exists())


def _no_link_lock(monkeypatch) -> None:
    def hold(link):
        # `_hold` as it would be without its lock: the permission is read, the row not held.
        can_edit = (
            ShareLink.objects.in_workspace(link.workspace)
            .filter(id=link.id, revoked__isnull=True)
            .values_list("can_edit", flat=True)
            .first()
        )
        if not can_edit:
            raise HttpError(404, "This link is no longer active")

    monkeypatch.setattr(briefs_api, "_hold", hold)


class _Undo(Exception):
    pass


def _link_lock_rolled_back(monkeypatch) -> None:
    real = briefs_api._hold

    def hold(link):
        # The link is checked under its lock, but in a savepoint that is then rolled back.
        try:
            with transaction.atomic():
                real(link)
                raise _Undo
        except _Undo:
            pass

    monkeypatch.setattr(briefs_api, "_hold", hold)


def _link_lock_released_early(monkeypatch) -> None:
    real_hold, real_link = briefs_api._hold, briefs_api._link

    def link(request, token, kind):
        found = real_link(request, token, kind)
        with transaction.atomic():  # checked under the lock, which goes before the write starts
            real_hold(found)
        return found

    monkeypatch.setattr(briefs_api, "_link", link)
    monkeypatch.setattr(briefs_api, "_hold", lambda link: None)


def _claim_from_an_unlocked_read(monkeypatch, separate: bool) -> None:
    def claim(job):
        # `_claim` as it would be with its decision made before the lock: the delivery is read
        # and checked without it, locked afterward, and the claim saved from the first read.
        if separate:
            delivery = webhooks._pending(job).select_related("webhook", "workspace").first()
        with transaction.atomic():
            if not webhooks._running(job.workspace, webhooks._owner(job)).select_for_update().exists():
                return None
            if not separate:
                delivery = webhooks._pending(job).select_related("webhook", "workspace").first()
            if delivery is None:
                return None
            if delivery.claimed_by and webhooks._running(delivery.workspace, delivery.claimed_by).exists():
                return None
            webhooks._pending(job).select_for_update(of=("self",)).filter(id=delivery.id).first()
            delivery.attempts += 1
            delivery.last_attempt = timezone.now()
            delivery.claimed_by = webhooks._owner(job)
            delivery.save(update_fields=["attempts", "last_attempt", "claimed_by"])
        body = json.dumps(delivery.payload).encode()
        return (
            delivery,
            body,
            {
                "OpenOptimize-Delivery": str(delivery.id),
                "OpenOptimize-Signature": webhooks.sign(delivery.webhook.secret, body, int(time.time())),
            },
        )

    monkeypatch.setattr(webhooks, "_claim", claim)


def _no_send_lock(monkeypatch) -> None:
    def deliver(job):
        claimed = webhooks._claim(job)
        if claimed is not None:
            webhooks._send_claimed(job, *claimed)

    monkeypatch.setitem(jobs.HANDLERS, webhooks.JOB_KIND, deliver)


REGRESSIONS = {
    "public page choice without its brief lock": (
        _public_page_choice,
        _no_page_choice_lock,
        "briefs_brief read before it was locked",
    ),
    "share links locked in reverse": (
        _brief_delete_with_links,
        _links_in_reverse,
        "briefs_sharelink rows out of id order",
    ),
    "upload quota locked before the brief": (
        _upload_to_brief,
        _quota_first,
        f"briefs_brief after ['{QUOTA}']",
    ),
    "shared upload holding its link but not its brief": (
        _shared_upload,
        _link_lock_only,
        "briefs_brief locked at commit by a foreign key",
    ),
    "build queue taken FOR UPDATE": (
        _new_brief,
        _build_queue_for_update,
        "accounts_workspace locked FOR UPDATE outside a delete",
    ),
    "duplicate without its workspace held": (
        _duplicate,
        _duplicate_without_its_workspace,
        "accounts_workspace locked at commit by a foreign key, not held first",
    ),
    "upload without its workspace held": (
        _upload_to_brief,
        _upload_without_its_workspace,
        "accounts_workspace locked at commit by a foreign key",
    ),
    "shared save without its link lock": (
        _shared_save,
        _no_link_lock,
        "a write through a share link without the link held",
    ),
    "shared save with its link lock rolled back": (
        _shared_save,
        _link_lock_rolled_back,
        "a write through a share link without the link held",
    ),
    "shared save with its link lock given up first": (
        _shared_save,
        _link_lock_released_early,
        "a write through a share link without the link held",
    ),
    "shared mark without its link lock": (
        _shared_tick,
        _no_link_lock,
        "a write through a share link without the link held",
    ),
    "shared mark with its link lock given up first": (
        _shared_tick,
        _link_lock_released_early,
        "a write through a share link without the link held",
    ),
    "shared mark with its draft read before its lock": (
        _shared_tick,
        lambda monkeypatch: _without_locks_on(monkeypatch, Draft),
        "briefs_draft read before it was locked",
    ),
    "delivery claimed from a read before its lock": (
        _webhook_send,
        lambda monkeypatch: _claim_from_an_unlocked_read(monkeypatch, separate=False),
        "publicapi_webhookdelivery written from a read made without its lock",
    ),
    "delivery claimed from a read in an earlier transaction": (
        _webhook_send,
        lambda monkeypatch: _claim_from_an_unlocked_read(monkeypatch, separate=True),
        "publicapi_webhookdelivery written from a read made without its lock",
    ),
    "delivery claimed without its lock": (
        _webhook_send,
        lambda monkeypatch: _without_locks_on(monkeypatch, WebhookDelivery),
        "a delivery claimed without its lock",
    ),
    "delivery sent without its job held": (
        _webhook_send,
        _no_send_lock,
        "a delivery sent without its job attempt held",
    ),
    "delivery recorded after its job was let go": (
        _webhook_send,
        _record_after_commit,
        "a send recorded outside the transaction that held its job",
    ),
    "expired imports cleared without an ordered lock": (
        _import_with_expired_imports,
        lambda monkeypatch: _without_locks_on(monkeypatch, Job),
        "writes 2 briefs_job rows not locked first",
    ),
    "waiting deliveries failed without an ordered lock": (
        _webhook_turned_off_with_deliveries_waiting,
        lambda monkeypatch: _without_locks_on(monkeypatch, WebhookDelivery),
        "writes 3 publicapi_webhookdelivery rows not locked first",
    ),
}


# Takes locks out of order on purpose, so the suite-wide check (decision 0040) stands aside.
@pytest.mark.no_lock_order_check
@pytest.mark.parametrize("name", list(REGRESSIONS))
def test_the_check_catches_an_injected_regression(owner, offline_builder, row_locks, monkeypatch, name):  # noqa: F811
    scenario, mutation, expected = REGRESSIONS[name]

    def mutate() -> None:
        mutation(monkeypatch)
        row_locks.broken.clear()

    scenario(owner, row_locks, monkeypatch, mutate)
    assert any(b.startswith(expected) for b in row_locks.broken), row_locks.broken


@pytest.mark.parametrize("name", list(REGRESSIONS))
def test_the_same_paths_pass_without_the_regression(owner, offline_builder, row_locks, monkeypatch, name):  # noqa: F811
    scenario, _, _ = REGRESSIONS[name]
    scenario(owner, row_locks, monkeypatch, lambda: row_locks.broken.clear())
    assert row_locks.broken == [], "\n".join(row_locks.broken)


# --- every path ----------------------------------------------------------------


def test_every_path_locks_in_one_order(owner, offline_builder, row_locks, monkeypatch):  # noqa: F811
    workspace = Workspace.objects.get()
    user = User.objects.get(email="sam@example.com")
    hook = Webhook.objects.create(
        workspace=workspace,
        url="https://a.example.com/hook",
        events=["brief.ready", "brief.failed", "brief.choosing", "draft.done"],
        secret="whsec_x",
        created_by=user,
    )
    sent = _watch_sends(row_locks, monkeypatch, iter([httpx.Response(500), *[httpx.Response(200)] * 50]))

    # Builds, their settlement and webhook deliveries, a failed one retried.
    brief_id = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter", "country": "AU"}).json()[
        "id"
    ]
    _work()
    Job.objects.filter(status=Job.Status.QUEUED).update(run_after=timezone.now() - timedelta(seconds=1))
    WebhookDelivery.objects.update(next_attempt=timezone.now() - timedelta(seconds=1))
    _work()

    # A page imported into the empty draft.
    monkeypatch.setattr(
        jobs,
        "fetch",
        lambda url, usable=None, for_import=False: Fetched(url, "<p>An imported page</p>", "direct", None),
    )
    monkeypatch.setattr(jobs, "extract_draft_html", lambda html, url: "<p>An imported page</p>")
    _expired_imports(workspace, brief_id)
    started = send(
        owner, "post", f"/api/briefs/{brief_id}/draft/import", {"url": "https://article.example/a"}
    )
    assert started.status_code == 202, started.content
    _work()

    # Saves, marks, renames, terms, retries, page choices and a duplicate in the app.
    assert send(owner, "put", f"/api/briefs/{brief_id}/draft", {"doc": DOC, "revision": 0}).status_code == 200
    _with_a_fact(brief_id)
    tick = {"fact": FACT, "ticked": True}
    assert send(owner, "put", f"/api/briefs/{brief_id}/draft/facts", tick).status_code == 200
    assert send(owner, "patch", f"/api/briefs/{brief_id}", {"title": "Starter"}).status_code == 200
    term = owner.get(f"/api/briefs/{brief_id}").json()["data"]["terms"][0]["term"]
    assert (
        send(owner, "put", f"/api/briefs/{brief_id}/terms", {"off": [term], "added": []}).status_code == 200
    )
    assert (
        send(owner, "put", f"/api/briefs/{brief_id}/terms", {"off": [], "added": ["rye flour"]}).status_code
        == 200
    )
    _work()
    assert send(owner, "post", f"/api/briefs/{brief_id}/pages", {"urls": URLS[:3]}).status_code == 200
    _work()
    Brief.objects.filter(id=brief_id).update(status=Brief.Status.FAILED)
    assert send(owner, "post", f"/api/briefs/{brief_id}/retry", {}).status_code == 200
    _work()
    uploaded = _upload(owner, f"/api/briefs/{brief_id}/uploads")
    assert uploaded.status_code == 201
    # The writer's brief shows the image, so the duplicate copies it into the new brief.
    shows = {"doc": draft_with(uploaded.json()["url"]), "revision": 0}
    assert send(owner, "put", f"/api/briefs/{brief_id}/writer-brief", shows).status_code == 200
    # Page properties save with the draft: one lock path, and a chosen image the duplicate copies too.
    revision = owner.get(f"/api/briefs/{brief_id}").json()["draft"]["revision"]
    properties = {
        "slug": "sourdough-starter",
        "properties": {
            "excerpt": "A short one",
            "featured": {"mode": "chosen", "image": uploaded.json()["id"]},
        },
    }
    saved = send(
        owner, "put", f"/api/briefs/{brief_id}/draft", {"doc": DOC, "revision": revision, **properties}
    )
    assert saved.status_code == 200, saved.content
    duplicated = send(owner, "post", f"/api/briefs/{brief_id}/duplicate", {})
    assert duplicated.status_code == 201
    # The image the text shows and the one chosen as featured is one image: copied once.
    assert Upload.objects.filter(brief_id=duplicated.json()["id"]).count() == 1

    # Folders and tags: made, renamed, a brief filed and tagged, and a duplicate that keeps them.
    folder = send(owner, "post", "/api/folders", {"name": "Acme"}).json()
    tags = [send(owner, "post", "/api/tags", {"name": name}).json() for name in ("Launch", "Evergreen")]
    assert send(owner, "patch", f"/api/folders/{folder['id']}", {"name": "Acme Co"}).status_code == 200
    assert send(owner, "patch", f"/api/tags/{tags[0]['id']}", {"name": "Launch 2027"}).status_code == 200
    filed = {"folder": folder["id"], "tags": [t["id"] for t in tags]}
    assert send(owner, "patch", f"/api/briefs/{brief_id}", filed).status_code == 200
    filed_copy = send(owner, "post", f"/api/briefs/{brief_id}/duplicate", {})
    assert filed_copy.status_code == 201 and filed_copy.json()["folder"]["id"] == folder["id"]
    assert send(owner, "patch", f"/api/briefs/{brief_id}", {"tags": [tags[0]["id"]]}).status_code == 200

    # Earlier versions: the draft named, the version renamed, then put back.
    at = f"/api/briefs/{brief_id}/versions"
    held = Draft.objects.get(brief_id=brief_id)
    named = send(owner, "post", at, {"name": "Ready", "revision": held.revision})
    assert named.status_code == 201, named.content
    one = f"{at}/{named.json()['id']}"
    assert send(owner, "put", f"{one}/name", {"name": "Set"}).status_code == 200
    back = {"parts": ["text", "facts"], "revision": held.revision}
    assert send(owner, "post", f"{one}/restore", back).status_code == 200

    # What a refused save held, kept beside the draft.
    late = {"doc": DOC, "revision": 0, "seo_title": "Late"}
    assert send(owner, "post", f"/api/briefs/{brief_id}/draft/unsaved", late).status_code == 200

    # Sites: two made, one edited and made the default, a brief given one, a copy that keeps it.
    site_body = {
        "name": "Acme AU",
        "home": "https://acme.example/au/",
        "markets": [{"country": "AU"}],
        "sitemaps": ["https://acme.example/sitemap.xml"],
    }
    site = send(owner, "post", "/api/sites", site_body).json()
    other_site = send(owner, "post", "/api/sites", {**site_body, "name": "Acme NZ"}).json()
    edited = {**site_body, "name": "Acme NZ", "is_default": True, "markets": [{"country": "NZ"}]}
    assert send(owner, "put", f"/api/sites/{other_site['id']}", edited).status_code == 200
    assert send(owner, "patch", f"/api/briefs/{brief_id}", {"site": site["id"]}).status_code == 200
    sited_copy = send(owner, "post", f"/api/briefs/{brief_id}/duplicate", {})
    assert sited_copy.status_code == 201 and sited_copy.json()["site"]["id"] == site["id"]

    # Finding pages for both overlapping sites, twice: pages made, found again, and one that
    # dropped out of the sitemap taken off both sites' lists. The sitemaps are read for nothing here.
    listed = [["https://acme.example/au/a", "https://acme.example/au/b"], ["https://acme.example/au/a"]]
    monkeypatch.setattr(sitemaps, "robots", lambda home: (None, [], None))
    monkeypatch.setattr(
        sitemaps,
        "discover",
        lambda wanted, allowed, tick: sitemaps.Found(addresses=list(listed[0]), sitemaps_read=1),
    )
    for found in listed:
        listed[0] = found
        for each in (site, other_site):
            assert send(owner, "post", f"/api/sites/{each['id']}/find-pages", {}).status_code == 202
            while jobs.run_next(("discover_site_pages",)):
                pass
    assert Page.objects.exclude(id__in=SitePage.objects.values("page_id")).count() == 1

    # Two pages said to be one, taken apart, and joined again, with both sites listing one of them.
    pair = {"moves": [{"old": "https://acme.example/au/b", "new": "https://acme.example/au/a"}]}
    assert send(owner, "post", f"/api/sites/{site['id']}/moves", pair).json()["joined"] == 1
    move = f"/api/sites/{site['id']}/moves/{Move.objects.get().id}"
    for to in ("apart", "together", "apart"):
        assert send(owner, "post", f"{move}/{to}", {}).status_code == 200

    # A page search through the public API, its choice there, and the build.
    found = [
        {
            "rank": i + 1,
            "url": u,
            "domain": f"site{i}.example",
            "title": f"T{i}",
            "note": None,
            "suggested": True,
            "choosable": True,
        }
        for i, u in enumerate(URLS)
    ]
    monkeypatch.setattr(
        build_mod,
        "find_pages",
        lambda keyword, country, language, device, also, **_: build_mod.Found(found, ["rye bread"]),
    )
    _, secret = ApiToken.issue(workspace, "test token", user)
    bearer = {"Authorization": f"Bearer {secret}"}
    made = Client().post(
        "/api/v1/briefs",
        {
            "keyword": "rye starter",
            "country": "AU",
            "choose_pages": True,
            "folder": folder["id"],
            "tags": [tags[1]["id"]],
        },
        content_type="application/json",
        headers=bearer,
    )
    assert made.status_code == 201, made.content
    chosen_id = made.json()["id"]
    _work()
    more = Client().post(
        f"/api/v1/briefs/{chosen_id}/also",
        {"also": ["rye bread"], "urls": URLS[:3]},
        content_type="application/json",
        headers=bearer,
    )
    assert more.status_code == 200, more.content
    _work()
    picked = Client().post(
        f"/api/v1/briefs/{chosen_id}/pages",
        {"urls": URLS[:3]},
        content_type="application/json",
        headers=bearer,
    )
    assert picked.status_code == 200, picked.content
    _work()

    # Share links: several, a shared save, a shared upload, the writer's brief, then revoking one.
    links = [
        send(owner, "post", f"/api/briefs/{brief_id}/links", {"label": label, "can_edit_brief": True}).json()
        for label in ("For Kim", "For Lee", "For Ash")
    ]
    link = links[0]
    writer = Client(enforce_csrf_checks=True)
    revision = Draft.objects.get(brief_id=brief_id).revision
    shared = _through_link(
        row_locks,
        link["id"],
        lambda: send(
            writer,
            "put",
            f"/api/shared/{link['token']}/draft",
            {"doc": DOC, "revision": revision, "slug": "from-a-writer", "properties": {"excerpt": "Hi"}},
        ),
    )
    assert shared.status_code == 200, shared.content
    instructions = _through_link(
        row_locks,
        link["id"],
        lambda: send(writer, "put", f"/api/shared/{link['token']}/writer-brief", {"doc": DOC, "revision": 1}),
    )
    assert instructions.status_code == 200
    _with_a_fact(brief_id)
    ticked = _through_link(
        row_locks,
        link["id"],
        lambda: send(
            writer, "put", f"/api/shared/{link['token']}/draft/facts", {"fact": FACT, "ticked": False}
        ),
    )
    assert ticked.status_code == 200, ticked.content
    # Own targets, in the app and through the public API.
    own = {"words": 900, "images": {"min": 0, "max": 4}}
    assert send(owner, "patch", f"/api/briefs/{brief_id}/targets", own).status_code == 200
    put_back = Client().patch(
        f"/api/v1/briefs/{brief_id}/targets",
        {"words": None, "images": None},
        content_type="application/json",
        headers=bearer,
    )
    assert put_back.status_code == 200, put_back.content
    # Marked done and undone in the app, through a link, and through the public API.
    assert send(owner, "put", f"/api/briefs/{brief_id}/done", {"done": True}).status_code == 200
    assert send(owner, "put", f"/api/briefs/{brief_id}/done", {"done": False}).status_code == 200
    marked = _through_link(
        row_locks,
        link["id"],
        lambda: send(writer, "put", f"/api/shared/{link['token']}/done", {"done": True}),
    )
    assert marked.status_code == 200, marked.content
    undone = Client().put(
        f"/api/v1/briefs/{brief_id}/done", {"done": False}, content_type="application/json", headers=bearer
    )
    assert undone.status_code == 200, undone.content
    assert (
        Client()
        .put(
            f"/api/v1/briefs/{brief_id}/done", {"done": True}, content_type="application/json", headers=bearer
        )
        .status_code
        == 200
    )
    uploaded = _through_link(
        row_locks, link["id"], lambda: _upload(writer, f"/api/shared/{link['token']}/uploads")
    )
    assert uploaded.status_code == 201
    assert send(owner, "delete", f"/api/links/{link['id']}").status_code == 204

    # A delivery whose webhook was turned off, and one whose last attempt was claimed by a worker
    # that died: both fail when claimed.
    for job_kind_state in ("off", "spent"):
        spare = Webhook.objects.create(
            workspace=workspace, url="https://b.example.com/h", events=[], secret="s"
        )
        (delivery,) = webhooks.queue_event(workspace, "ping", None, only=spare)
        if job_kind_state == "off":
            Webhook.objects.filter(id=spare.id).update(revoked=timezone.now())
        else:
            WebhookDelivery.objects.filter(id=delivery.id).update(
                attempts=webhooks.MAX_ATTEMPTS, claimed_by="00000000-0000-0000-0000-000000000000:1"
            )
        _work()
        assert WebhookDelivery.objects.get(id=delivery.id).status == WebhookDelivery.Status.FAILED

    # Recovery of several stale jobs at once, oldest first: a delivery, then a build, both out
    # of attempts. Failing the delivery must not leave its lock held while the build settles.
    webhooks.queue_event(workspace, "ping", None, only=hook)
    queued = send(owner, "put", f"/api/briefs/{brief_id}/terms", {"off": [], "added": ["spelt"]})
    assert queued.status_code == 200
    for job in Job.objects.filter(status=Job.Status.QUEUED):
        Job.objects.filter(id=job.id).update(
            status=Job.Status.RUNNING, attempts=jobs.MAX_ATTEMPTS, locked=timezone.now() - timedelta(days=1)
        )
    assert jobs.requeue_stale() >= 2

    # Removing someone whose webhooks, with deliveries waiting, are in two workspaces.
    second = Workspace.objects.create(organisation=workspace.organisation, name="Second")
    leaving = _member(workspace, "kim@example.com")
    for space in (workspace, second, workspace, second):
        theirs = Webhook.objects.create(
            workspace=space, url="https://c.example.com/h", events=[], secret="s", created_by=leaving
        )
        webhooks.queue_event(space, "ping", None, only=theirs)
    assert send(owner, "delete", f"/api/people/{leaving.id}").status_code == 204
    assert not Webhook.objects.filter(created_by=leaving, revoked__isnull=True).exists()

    # A tag and a folder deleted: their briefs stay, untagged and out of the folder.
    assert send(owner, "delete", f"/api/tags/{tags[1]['id']}").status_code == 204
    assert send(owner, "delete", f"/api/folders/{folder['id']}").status_code == 204
    # A site deleted: its briefs stay, written for no site; the other is the default.
    # It has two connections, which are disconnected.
    for name in ("Old", "Older"):
        PublishConnection.objects.create(
            workspace=workspace,
            site_id=site["id"],
            name=name,
            rest_root="https://x.example.com/",
            password="p",
        )
    assert send(owner, "delete", f"/api/sites/{site['id']}").status_code == 204
    assert send(owner, "delete", f"/api/sites/{other_site['id']}").status_code == 204

    # A brief sent to a website twice, with an image in its media library (decision 0068).
    live = PublishConnection.objects.create(
        workspace=workspace, name="Live", rest_root="https://a.example.com/wp-json/", password="p"
    )
    publication = Publication.objects.create(workspace=workspace, brief_id=brief_id, connection=live)
    for _ in range(2):
        PublishAttempt.objects.create(
            workspace=workspace, publication=publication, connection=live, action="create", status="draft"
        )
    PublishedMedia.objects.create(
        workspace=workspace,
        upload=Upload.objects.filter(brief_id=brief_id).first(),
        connection=live,
        media_id=1,
        address="https://a.example.com/a.png",
        bytes_hash="0" * 64,
    )

    # Turning the webhook off, then deleting a brief with its links, uploads, tags and draft,
    # and what was sent from it.
    assert send(owner, "delete", f"/api/automation/webhooks/{hook.id}").status_code == 204
    assert send(owner, "delete", f"/api/briefs/{brief_id}").status_code == 204

    assert len(sent) >= 5, "too few webhook sends to check their locks"
    _check_records(row_locks)
    assert row_locks.checked > 100, "the check saw too few locks to mean anything"
    assert row_locks.broken == [], "\n".join(row_locks.broken)
    assert row_locks.late == [], "\n".join(row_locks.late)


def test_a_workspace_delete_locks_in_one_order(owner, offline_builder, row_locks, monkeypatch):  # noqa: F811
    from briefs.models import ShareLink, Upload
    from publicapi.models import WebhookDelivery
    from workspaces.delete import delete_workspace, lock

    # The build below tells the webhook; it must never be looked up or sent for real.
    monkeypatch.setattr(webhooks, "_post", lambda url, body, headers, still_active: httpx.Response(200))

    def no_lookup(*args, **kwargs):
        raise AssertionError("a test looked up a real address")

    monkeypatch.setattr(webhooks.socket, "getaddrinfo", no_lookup)
    workspace = Workspace.objects.get()
    hook = Webhook.objects.create(
        workspace=workspace,
        url="https://a.example.com/hook",
        events=["brief.ready"],
        secret="whsec_x",
        created_by=User.objects.get(email="sam@example.com"),
    )
    brief_id = send(owner, "post", "/api/briefs", {"keyword": "sourdough starter", "country": "AU"}).json()[
        "id"
    ]
    call_command("runworker", "--once")
    ShareLink.objects.create(workspace=workspace, brief_id=brief_id)
    chosen = Upload.objects.create(
        workspace=workspace, brief_id=brief_id, name="a.png", kind="image/png", size=1, data=b"x"
    )
    # The draft's chosen featured image points at an upload the delete removes.
    Draft.objects.filter(brief_id=brief_id).update(
        featured_mode="chosen", featured_upload=chosen, social_mode="chosen", social_upload=chosen
    )
    WebhookDelivery.objects.create(workspace=workspace, webhook=hook, event="brief.ready", payload={})
    folder = Folder.objects.create(workspace=workspace, name="Acme")
    tag = Tag.objects.create(workspace=workspace, name="Launch")
    Brief.objects.filter(id=brief_id).update(folder=folder)
    BriefTag.objects.create(workspace=workspace, brief_id=brief_id, tag=tag)
    row_locks.broken.clear()
    row_locks.checked = 0

    with transaction.atomic():
        delete_workspace(lock(workspace.id))

    assert row_locks.checked >= 10, "the check saw too few locks to mean anything"
    assert row_locks.broken == [], "\n".join(row_locks.broken)


def test_removing_someone_locks_every_webhook_before_any_delivery(owner, row_locks):
    """Two workspaces of one organization, each with the leaver's webhooks and waiting deliveries."""
    workspace = Workspace.objects.get()
    second = Workspace.objects.create(organisation=workspace.organisation, name="Second")
    leaving = _member(workspace, "kim@example.com")
    for space in (workspace, second):
        hook = Webhook.objects.create(
            workspace=space, url="https://c.example.com/h", events=[], secret="s", created_by=leaving
        )
        webhooks.queue_event(space, "ping", None, only=hook)
    row_locks.broken.clear()
    assert send(owner, "delete", f"/api/people/{leaving.id}").status_code == 204
    assert row_locks.broken == [], "\n".join(row_locks.broken)
    assert set(WebhookDelivery.objects.values_list("status", flat=True)) == {WebhookDelivery.Status.FAILED}


@pytest.mark.parametrize("route", ["private", "public", "duplicate"])
def test_a_new_brief_is_answered_inside_its_transaction(
    owner,
    offline_builder,  # noqa: F811
    row_locks,
    monkeypatch,
    route,
):
    workspace = Workspace.objects.get()
    answered: list[bool] = []

    def inside(real):
        def answer(brief, *args):
            # Built by the transaction that made the brief, before it commits. A read after the
            # commit can come back empty (a new brief has no links), so the late-read check alone
            # would not see it.
            answered.append(
                connection.in_atomic_block and ("briefs_brief", brief.id) in row_locks.current().owned
            )
            return real(brief, *args)

        return answer

    monkeypatch.setattr(briefs_api, "_full", inside(briefs_api._full))
    monkeypatch.setattr(publicapi_api, "full", inside(publicapi_api.full))
    if route == "duplicate":
        source = _ready_brief(owner)
        made = send(owner, "post", f"/api/briefs/{source}/duplicate", {})
    elif route == "private":
        made = send(owner, "post", "/api/briefs", {"keyword": "rye starter", "country": "AU"})
    else:
        _, secret = ApiToken.issue(workspace, "t", User.objects.get(email="sam@example.com"))
        made = Client().post(
            "/api/v1/briefs",
            {"keyword": "rye starter", "country": "AU"},
            content_type="application/json",
            headers={"Authorization": f"Bearer {secret}"},
        )
    assert made.status_code == 201, made.content
    assert answered and answered[-1], "the new brief was answered after its transaction ended"
    assert row_locks.late == [], "\n".join(row_locks.late)


# The bare delete stands in for another request's; it is not a path under test.
@pytest.mark.no_lock_order_check
def test_a_public_brief_deleted_as_it_commits_is_still_answered(owner, monkeypatch):
    """The answer comes from the brief the request made, not from a read after the commit."""
    workspace = Workspace.objects.get()
    _, secret = ApiToken.issue(workspace, "t", User.objects.get(email="sam@example.com"))
    real = jobs.enqueue

    def enqueue_then_delete_on_commit(space, kind, payload):
        transaction.on_commit(lambda: Brief.objects.filter(id=payload["brief_id"]).delete())
        return real(space, kind, payload)

    monkeypatch.setattr(jobs, "enqueue", enqueue_then_delete_on_commit)
    made = Client().post(
        "/api/v1/briefs",
        {"keyword": "rye starter", "country": "AU"},
        content_type="application/json",
        headers={"Authorization": f"Bearer {secret}"},
    )
    assert made.status_code == 201, made.content
    assert made.json()["keyword"] == "rye starter"


def test_a_duplicate_and_a_workspace_delete_never_deadlock(owner, offline_builder):  # noqa: F811
    from workspaces.delete import delete_workspace, lock

    from .test_workspace_export_delete_races import Worker, blocked_by

    source = _ready_brief(owner)
    workspace = Workspace.objects.get()
    holding, go_on = threading.Event(), threading.Event()

    def delete() -> None:
        # A delete takes the workspace, then the people in it.
        with transaction.atomic():
            held = lock(workspace.id)
            holding.set()
            assert go_on.wait(10)
            delete_workspace(held)

    deleter = Worker(delete)
    deleter.start()
    assert holding.wait(10)
    duplicate = Worker(lambda: send(owner, "post", f"/api/briefs/{source}/duplicate", {}).status_code)
    duplicate.start()
    # The duplicate waits for the workspace before it makes anything. Without that, its commit
    # holds the person while it waits for the workspace, and the delete waits for the person.
    assert blocked_by(duplicate, deleter.pid)
    go_on.set()
    deleter.outcome()
    assert duplicate.outcome() == 404
    assert not Workspace.objects.filter(id=workspace.id).exists()
