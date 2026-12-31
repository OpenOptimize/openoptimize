"""Checks on the SQL the app runs, for the two rules in docs/decisions/0040.

`LockOrder` watches every statement a connection runs and records any transaction
that takes workspace locks out of the order delete takes them in. `Scope` records the
statements one operation runs and lists any that reads or changes a workspace table
without naming the workspace.
"""

from __future__ import annotations

import re
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from types import FunctionType

from django.contrib.auth import get_user_model
from django.db import connection, connections, transaction
from django.db.backends.signals import connection_created

from accounts.models import Membership, Organisation, Workspace
from workspaces.tenancy import tenant_models, user_fields, workspace_field

# Django quotes table names; raw SQL may not, may write them in capitals, or may name the
# schema. Every table name is read lower case (see `_reads` and `_written`).
_TABLE = r'(?:"?\w+"?\.)?"?(\w+)"?'
_READS = re.compile(rf"\b(?:FROM|JOIN)\s+{_TABLE}", re.I)
_WRITE = re.compile(rf"^\s*(INSERT\s+INTO|UPDATE|DELETE\s+FROM)\s+{_TABLE}", re.I)
_LOCKS = re.compile(r"\bFOR\s+(UPDATE|NO\s+KEY\s+UPDATE|SHARE|KEY\s+SHARE)\b", re.I)
_LOCKS_OF = re.compile(r"\bFOR\s+(?:UPDATE|NO\s+KEY\s+UPDATE|SHARE|KEY\s+SHARE)\s+OF\b", re.I)
# The tables a lock names with OF, which are the only ones it locks.
_LOCKED_OF = re.compile(
    r'\bFOR\s+(?:UPDATE|NO\s+KEY\s+UPDATE|SHARE|KEY\s+SHARE)\s+OF\s+((?:"?\w+"?\s*,\s*)*"?\w+"?)', re.I
)


def _locked_of(sql: str) -> list[str]:
    """Every table the statement's locking clauses name with OF, in every clause."""
    return [t.strip().strip('"').lower() for found in _LOCKED_OF.findall(sql) for t in found.split(",")]


def _reads(sql: str) -> list[str]:
    return [t.lower() for t in _READS.findall(sql)]


def _written(match: re.Match) -> str:
    return match.group(2).lower()


# Ordered by id, rising, however it is written: id, "id", users.id, "users"."id", or 1 when the
# first column selected is the id. Anything after but ASC (DESC, NULLS FIRST) is not in order.
_BY_ID = re.compile(
    r'ORDER BY\s+(?P<column>1|(?:"?(?P<table>\w+)"?\.)?"?id"?)(?:\s+ASC)?'
    r"(?=\s*$|\s*,|\s+(?:FOR|LIMIT|OFFSET)\b)",
    re.I,
)
_FIRST = re.compile(
    r'^\s*SELECT\s+(?:DISTINCT\s+)?(?:"?(?P<table>\w+)"?\.)?"?(?P<column>\w+)"?(?:\s+AS\s+"?\w+"?)?\s*(?:,|FROM\b)',
    re.I,
)
_JOINS = re.compile(r"\bJOIN\b", re.I)


def _outer(sql: str) -> str:
    """The statement with every bracketed part taken out: what is left is the outer query."""
    out, depth = [], 0
    for ch in sql:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        elif depth == 0:
            out.append(ch)
    return "".join(out)


def _by_id(sql: str, table: str) -> bool:
    """Whether the outer query takes `table`'s rows in rising id order. An id that could be
    another table's (a join with no table named) counts as not in order."""
    outer = _outer(sql)
    found = _BY_ID.search(outer)
    if found is None:
        return False

    def ours(named: str | None) -> bool:
        return named.lower() == table.lower() if named else not _JOINS.search(outer)

    if found["column"] != "1":
        return ours(found["table"])
    first = _FIRST.match(outer)
    return first is not None and first["column"].lower() == "id" and ours(first["table"])


def _scope_columns() -> dict[str, set[str]]:
    """Each workspace table and the columns that say whose its rows are."""
    found = {
        Workspace._meta.db_table: {"id", "organisation_id"},
        Organisation._meta.db_table: {"id"},
    }
    for model in tenant_models():
        if model in (Workspace, Organisation):
            continue
        name = workspace_field(model)
        if name is None:
            name = next(
                f.name
                for f in model._meta.concrete_fields
                if f.is_relation and f.related_model is Organisation
            )
        found[model._meta.db_table] = {model._meta.get_field(name).column}
    return found


def _with_workspace_key() -> set[str]:
    return {m._meta.db_table for m in tenant_models() if workspace_field(m) is not None}


# --- rule 1: lock order -------------------------------------------------------------

# Within step 4, the order decision 0038 sets for the rows it names. Other workspace
# tables have no place in it and may come at any point in step 4.
ORDER_0038 = (
    "briefs_job",
    "briefs_folder",
    "briefs_tag",
    "sharing_sitelink",
    "sharing_linkemail",
    "sharing_sitereport",
    "publishing_publishconnection",
    "briefs_brief",
    "briefs_sharelink",
    "briefs_brieftag",
    "briefs_draft",
    "briefs_upload",
    "publishing_publication",
    "publishing_publishattempt",
    "publishing_publishedmedia",
    "publicapi_webhook",
    "publicapi_webhookdelivery",
)
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def _ids(params) -> set[str]:
    """The row and workspace ids a statement names: how a statement is told apart from
    one that touches other rows of the same table."""
    found = set()
    for p in params or ():
        for value in p if isinstance(p, (list, tuple)) else (p,):
            text = str(value).lower()
            if _UUID.match(text):
                found.add(text)
    return found


@dataclass
class _Txn:
    step: int = 0
    rank: int = -1
    seen: list[str] = field(default_factory=list)
    # The ids each table was locked or written with so far in this transaction.
    held: dict[str, set[str]] = field(default_factory=dict)
    unnamed: set[str] = field(default_factory=set)
    # The workspaces (or organizations) whose rows each table was locked for as a whole.
    by_scope: dict[str, set[str]] = field(default_factory=dict)
    # Account ids locked so far, to check later ones come in id order.
    accounts: set[str] = field(default_factory=set)
    # Workspaces this transaction holds shared (FOR KEY SHARE or FOR SHARE).
    shared: set[str] = field(default_factory=set)
    # The workspaces it locked itself, and those it made: a workspace it made is no one else's.
    held_workspaces: set[str] = field(default_factory=set)
    made_workspaces: set[str] = field(default_factory=set)


@dataclass
class _Thread:
    base: int
    txn: _Txn = field(default_factory=_Txn)


class LockOrder:
    """Fails a transaction that locks or writes workspace rows out of order: workspace,
    memberships, accounts (by id), then everything else, with decision 0038's rows in
    0038's order. A step taken earlier may be taken again only for rows it already
    holds. Every thread's connection is watched, not only the one that set it up."""

    def __init__(self) -> None:
        self.workspace = Workspace._meta.db_table
        self.membership = Membership._meta.db_table
        self.user = get_user_model()._meta.db_table
        self.tenant = set(_scope_columns()) - {Organisation._meta.db_table}
        self.keyed = _with_workspace_key()
        self.rank = {table: n for n, table in enumerate(ORDER_0038)}
        self.columns = _scope_columns()
        self.problems: list[list[str]] = []
        self.thread = threading.get_ident()
        self.threads: dict[int, _Thread] = {self.thread: _Thread(base=len(connection.atomic_blocks))}
        self.guard = threading.Lock()

    def _state(self) -> _Thread:
        with self.guard:
            # A thread of the test's own starts with no transaction open.
            return self.threads.setdefault(threading.get_ident(), _Thread(base=0))

    def started(self) -> None:
        """A transaction at the level being watched begins (see `watching`)."""
        self._state().txn = _Txn()

    def _table(self, sql: str) -> tuple[str | None, bool]:
        """The table whose rows this statement locks or writes, and whether it implicitly
        takes step 1 (an insert pointing at a workspace)."""
        write = _WRITE.match(sql)
        if write:
            verb, table = write.group(1).upper(), _written(write)
            if verb.startswith("INSERT"):
                # A new row is no one else's to wait on. What an insert locks is the rows it
                # points at: a workspace (or organization), key-shared by Postgres itself.
                return "+" + table, table in self.keyed or table == self.membership
            return table, False
        if not _LOCKS.search(sql):
            return None, False
        # Only the tables OF names are locked, whichever the query starts from.
        tables = _locked_of(sql) or _reads(sql)
        return (tables[0] if tables else None), False

    def _step(self, table: str | None) -> int:
        if table == self.workspace:
            return 1
        if table == self.membership:
            return 2
        if table == self.user:
            return 3
        if table in self.tenant:
            return 4
        return 0

    def __call__(self, execute, sql, params, many, context):
        state = self._state()
        if len(context["connection"].atomic_blocks) > state.base:
            self._check(state.txn, sql, params)
        return execute(sql, params, many, context)

    def _check(self, txn: _Txn, sql: str, params) -> None:
        if len(_locked_of(sql)) > 1:
            # The guard follows one table a statement locks; two in one would go unchecked.
            self.problems.append(["Locks several tables in one statement; lock one at a time:", sql[:300]])
            return
        if _LOCKS.search(sql) and not _LOCKS_OF.search(sql) and len(set(_reads(sql))) > 1:
            # Postgres locks every table a join reads unless the lock names one: the guard
            # would see only the first, and the others would be taken out of order.
            self.problems.append(["Locks every table it joins; name one with of=(...):", sql[:300]])
            return
        table, implicit = self._table(sql)
        # Postgres locks the workspace an insert points at only when the transaction commits,
        # after every other row it holds, so it has to be held first (decision 0040, rule 1).
        ours = txn.held_workspaces | txn.made_workspaces
        if implicit and table is not None and table[1:] in self.keyed:
            # Its own workspace: a hold on another one does not cover it.
            unheld = not (_ids(params) & ours)
        else:
            # A membership points at an organization, which its workspace's hold stands in for.
            unheld = implicit and not ours
        if table == "+" + self.workspace:
            txn.made_workspaces.update(_ids(params))
        if table is not None and table.startswith("+"):
            # The new row is this transaction's from the start: writing it again later
            # waits on no one, whatever step the transaction has reached.
            txn.held.setdefault(table[1:], set()).update(_ids(params))
            table = None
        step = self._step(table)
        if not (step or implicit):
            return
        txn.seen.append(sql[:200])
        ids = _ids(params)
        # Going back to a table already held is fine only for rows it holds: the same
        # ids, or none to tell them apart by.
        # Rows a transaction locked by their workspace (all of that workspace's rows) may
        # be written again by id, as long as no other workspace is named.
        scoped = (
            _values(_bound(sql, params, {table}, self.columns, single=True).get(table, set()))
            if table in self.columns
            else set()
        )
        # A lock of a workspace's rows as a whole names that workspace and nothing else.
        # One that also names a row, or any other value, holds only those rows.
        whole = bool(scoped) and all(v in scoped for v in _flat(params))
        again = table in txn.held and (
            table in txn.unnamed
            or ids <= txn.held[table]
            or (table in txn.by_scope and bool(scoped) and scoped <= txn.by_scope[table])
        )
        rank = self.rank.get(table, -1)
        problem = unheld or (not again and (0 < step < txn.step or (step == 4 and 0 <= rank < txn.rank)))
        if step == 3 and _LOCKS.search(sql) and len(ids) > 1 and not _by_id(sql, table):
            problem = True  # several accounts, not taken in id order
        if step == 3 and table == self.user and (_LOCKS.search(sql) or _WRITE.match(sql)):
            # Accounts across statements too: one taken after another must have a higher id.
            new = ids - txn.held.get(table, set())
            if new and txn.accounts and min(new) < max(txn.accounts):
                problem = True
            txn.accounts.update(new)
        if step == 1 and (mode := _LOCKS.search(sql)):
            strength = re.sub(r"\s+", " ", mode.group(1).upper())
            if strength == "UPDATE" and (ids & txn.shared or len(txn.seen) > 1):
                # FOR UPDATE waits for every KEY SHARE, so two transactions that each hold a
                # workspace shared and then take it FOR UPDATE wait for each other. Only a
                # workspace delete takes it FOR UPDATE, and as its first lock.
                problem = True
            elif strength in ("KEY SHARE", "SHARE"):
                txn.shared.update(ids)
        if problem:
            self.problems.append([*txn.seen])
        if step == 1:
            txn.held_workspaces.update(ids)
        if table is not None:
            txn.held.setdefault(table, set()).update(ids)
            if not ids:
                # Rows found by something other than an id, such as an email: which rows
                # they were cannot be told from the statement, so later ones are trusted.
                txn.unnamed.add(table)
            if whole:
                txn.by_scope.setdefault(table, set()).update(scoped)
        txn.step = max(txn.step, step)
        if step == 4:
            txn.rank = max(txn.rank, rank)


# The checks in place now, the newest last.
_watching: list[LockOrder] = []
_real_enter = transaction.Atomic.__enter__


def _enter(self):
    for checker in reversed(_watching.copy()):
        state = checker._state()
        if len(transaction.get_connection(self.using).atomic_blocks) == state.base:
            checker.started()
    return _real_enter(self)


# Put in once and left in, doing nothing while no check is in place. Were it put in for each
# check and taken out after, a test's own patch over it, undone later than that, would put a
# finished check back for the rest of the run (issue #314).
transaction.Atomic.__enter__ = _enter


@contextmanager
def watching(checker: LockOrder):
    """Run `checker` on every statement on every thread's connection, starting afresh
    with each transaction opened at the level it watches. Atomic blocks are told apart
    as they open: one decorated function reuses a single block object for every call."""

    def created(sender, connection, **kwargs):
        # A connection a test's thread opens, or the main one opened again.
        if checker not in connection.execute_wrappers:
            connection.execute_wrappers.append(checker)

    _watching.append(checker)
    connection_created.connect(created, weak=False)
    try:
        with connection.execute_wrapper(checker):
            yield checker
    finally:
        connection_created.disconnect(created)
        _watching.remove(checker)
        for conn in connections.all(initialized_only=True):
            if checker in conn.execute_wrappers:
                conn.execute_wrappers.remove(checker)


@dataclass
class Wrapped:
    transactions: int  # how many times over the start of a transaction is wrapped
    checks: int  # how many checks that runs
    connection: int  # how many checks this thread's connection runs on each statement


def wrapped() -> Wrapped:
    """How far the lock order check is wrapped now, looking under any other patch over it."""
    layers, below = 0, [transaction.Atomic.__enter__]
    while below:
        function = below.pop()
        layers += function is _enter
        cells = [c.cell_contents for c in function.__closure__ or ()]
        below += [found for found in cells if isinstance(found, FunctionType)]
    on_connection = sum(isinstance(w, LockOrder) for w in connection.execute_wrappers)
    return Wrapped(layers, len(_watching), on_connection)


# --- rule 2: every statement names the workspace -------------------------------------


@dataclass
class Scope:
    """The statements run inside `watch`, and which of them break rule 2."""

    workspace: Workspace | None
    statements: list[tuple[str, tuple]] = field(default_factory=list)

    def __call__(self, execute, sql, params, many, context):
        self.statements.append((sql, tuple(params or ())))
        return execute(sql, params, many, context)

    @contextmanager
    def watch(self):
        """Every statement on every thread's connection, not only this one's."""

        def created(sender, connection, **kwargs):
            if self not in connection.execute_wrappers:
                connection.execute_wrappers.append(self)

        connection_created.connect(created, weak=False)
        for conn in connections.all(initialized_only=True):
            created(None, conn)
        try:
            yield self
        finally:
            connection_created.disconnect(created)
            for conn in connections.all(initialized_only=True):
                while self in conn.execute_wrappers:
                    conn.execute_wrappers.remove(self)

    def problems(self) -> list[str]:
        columns = _scope_columns()
        people = {m._meta.db_table: set(user_fields(m)) | {"id"} for m in tenant_models()}
        # With no workspace given (the worker's housekeeping across workspaces), each
        # statement must still name a workspace, whichever one it is.
        # A workspace column must be held to the workspace's id, an organization column
        # to its organization's: the two are never taken for each other.
        mine = (
            None
            if self.workspace is None
            else {
                "workspace": str(self.workspace.id).lower(),
                "organisation": str(self.workspace.organisation_id).lower(),
            }
        )
        bad = []
        for sql, params in self.statements:
            tables = {t for t in _reads(sql) if t in columns}
            write = _WRITE.match(sql)
            if write and write.group(1).upper().startswith("INSERT"):
                continue  # the row carries its workspace; nothing else is read
            if write and _written(write) in columns:
                tables.add(_written(write))
            if not tables:
                continue
            if _ids_only(sql, tables, columns, people):
                continue
            bound = _bound(sql, params, tables, columns, single=len(tables) == 1)
            ok = all(
                bound.get(t) and (mine is None or all(value == mine[kind] for kind, value in bound[t]))
                for t in tables
            )
            if not ok:
                bad.append(sql)
        return bad


def _flat(params) -> list[str]:
    out = []
    for p in params or ():
        for value in p if isinstance(p, (list, tuple)) else (p,):
            out.append(str(value).lower())
    return out


def _values(bound: set[tuple[str, str]]) -> set[str]:
    return {value for _, value in bound}


def _kind(table: str, column: str) -> str:
    """Whether a scope column holds organization ids or workspace ids."""
    if column == "organisation_id" or table == Organisation._meta.db_table:
        return "organisation"
    return "workspace"


# `NOT` right before a condition or its bracket (what `exclude()` writes).
_NEGATED = re.compile(r"\bNOT\s*$", re.I)


def _unconditional(sql: str, position: int) -> bool:
    """Whether a condition at `position` must hold for every row: no `OR` beside it, at
    its own level of brackets or any level around it, and no `NOT` before it or before
    any bracket around it. `a = %s OR b = %s` holds no row to either, and
    `NOT (a = %s)` holds rows to everything else."""
    if _NEGATED.search(sql, 0, position):
        return False
    depth_at = []
    depth = 0
    for ch in sql:
        if ch == "(":
            depth += 1
        depth_at.append(depth)
        if ch == ")":
            depth -= 1
    # The brackets around the condition, innermost first, and the statement as a whole.
    spans = []
    level = depth_at[position]
    start = position
    while level > 0:
        while start > 0 and not (sql[start] == "(" and depth_at[start] == level):
            start -= 1
        end = position
        while end < len(sql) - 1 and not (sql[end] == ")" and depth_at[end] == level):
            end += 1
        spans.append((start + 1, end, level))
        level -= 1
    if any(_NEGATED.search(sql, 0, begin - 1) for begin, _, _ in spans):
        return False
    spans.append((0, len(sql), 0))
    for begin, end, lvl in spans:
        for m in re.finditer(r"\bOR\b", sql[begin:end], re.I):
            if depth_at[begin + m.start()] == lvl:
                return False
    return True


def _bound(
    sql: str, params: tuple, tables: set[str], columns, *, single: bool
) -> dict[str, set[tuple[str, str]]]:
    """For each table, the ids its scope columns are held to in this statement, each with
    whether it is a workspace's or an organization's: compared with a parameter, or
    joined on a scope column to a table that is itself held, by a condition no `OR` can
    bypass. A table missing from the answer is held to nothing."""
    # Each parameter's place in the statement, so a comparison finds its own value.
    marks = [m.start() for m in re.finditer(r"(?<!%)%s", sql)]
    values = _flat(params)

    def at(position: int) -> str | None:
        n = sum(1 for m in marks if m < position)
        return values[n] if n < len(values) else None

    bound: dict[str, set[tuple[str, str]]] = {}
    links: list[tuple[str, str]] = []
    for table in tables:
        for column in columns[table]:
            names = [rf'"{table}"\."{column}"'] + ([rf'(?<![.\w])"{column}"'] if single else [])
            for name in names:
                for m in re.finditer(rf"{name}\s*=\s*%s", sql):
                    if _unconditional(sql, m.start()) and (v := at(m.end() - 2)) is not None:
                        bound.setdefault(table, set()).add((_kind(table, column), v))
                for m in re.finditer(rf"{name}\s+IN\s*\(([^()]*)\)", sql):
                    if not _unconditional(sql, m.start()):
                        continue
                    for p in re.finditer(r"%s", m.group(1)):
                        if (v := at(m.start(1) + p.start())) is not None:
                            bound.setdefault(table, set()).add((_kind(table, column), v))
            for other in tables - {table}:
                for other_column in columns[other]:
                    x, y = rf'"{table}"\."{column}"', rf'"{other}"\."{other_column}"'
                    for m in re.finditer(rf"{x}\s*=\s*\(?{y}|{y}\s*=\s*\(?{x}", sql):
                        if _unconditional(sql, m.start()):
                            links.append((table, other))
    changed = True
    while changed:
        changed = False
        for table, other in links:
            for x, y in ((table, other), (other, table)):
                if y in bound and x not in bound:
                    bound[x] = set(bound[y])
                    changed = True
    return bound


def _ids_only(sql: str, tables: set[str], columns: dict[str, set[str]], people: dict[str, set[str]]) -> bool:
    """A read that returns only ids of people or workspaces, not row content."""
    if not sql.lstrip().upper().startswith("SELECT") or _LOCKS.search(sql):
        return False
    head = re.match(r"\s*SELECT\s+(?:DISTINCT\s+)?(.*?)\s+FROM\s", sql, re.I | re.S)
    if head is None:
        return False
    for item in head.group(1).split(","):
        found = re.fullmatch(r'\s*"(\w+)"\."(\w+)"(?:\s+AS\s+"\w+")?\s*', item, re.I)
        if found is None:
            return False
        table, column = found.groups()
        if table not in tables or column not in (people.get(table, set()) | columns[table]):
            return False
        if column == "id" and "id" not in columns[table]:
            return False
    return True
