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

from django.contrib.auth import get_user_model
from django.db import connection, transaction

from accounts.models import Membership, Organisation, Workspace
from workspaces.tenancy import tenant_models, user_fields, workspace_field

_TABLE = r'"(\w+)"'
_READS = re.compile(rf"\b(?:FROM|JOIN)\s+{_TABLE}", re.I)
_WRITE = re.compile(rf"^\s*(INSERT\s+INTO|UPDATE|DELETE\s+FROM)\s+{_TABLE}", re.I)
_LOCKS = re.compile(r"\bFOR\s+(UPDATE|NO\s+KEY\s+UPDATE|SHARE|KEY\s+SHARE)\b", re.I)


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


@dataclass
class _Txn:
    step: int = 0
    taken: set[int] = field(default_factory=set)
    holds_workspace: bool = False
    seen: list[str] = field(default_factory=list)


class LockOrder:
    """Fails a transaction that locks or writes workspace rows out of order:
    workspace, memberships, accounts, then everything else."""

    def __init__(self) -> None:
        self.workspace = Workspace._meta.db_table
        self.membership = Membership._meta.db_table
        self.user = get_user_model()._meta.db_table
        self.tenant = set(_scope_columns()) - {Organisation._meta.db_table}
        self.keyed = _with_workspace_key()
        self.problems: list[list[str]] = []
        self.base = len(connection.atomic_blocks)
        self.thread = threading.get_ident()
        self.txn = _Txn()

    def started(self) -> None:
        """A transaction at the level being watched begins (see `watching`)."""
        self.txn = _Txn()

    def _step(self, sql: str) -> tuple[int, bool]:
        """The lock step this statement takes, and whether it implicitly takes step 1."""
        write = _WRITE.match(sql)
        if write:
            verb, table = write.group(1).upper(), write.group(2)
            if verb.startswith("INSERT"):
                # A new row is no one else's to wait on. What an insert locks is the rows it
                # points at: a workspace (or organisation), key-shared by Postgres itself.
                return 0, table in self.keyed or table == self.membership
            if table == self.workspace:
                return 1, False
            if table == self.membership:
                return 2, False
            if table == self.user:
                return 3, False
            if table in self.tenant:
                return 4, False
            return 0, False
        if not _LOCKS.search(sql):
            return 0, False
        tables = _READS.findall(sql)
        if not tables:
            return 0, False
        first = tables[0]
        if first == self.workspace:
            return 1, False
        if first == self.membership:
            return 2, False
        if first == self.user:
            return 3, False
        if first in self.tenant:
            return 4, False
        return 0, False

    def __call__(self, execute, sql, params, many, context):
        if len(connection.atomic_blocks) > self.base:
            step, implicit = self._step(sql)
            txn = self.txn
            if step or implicit:
                txn.seen.append(sql[:160])
                # Going back to a step already taken touches rows already held.
                inserted_late = implicit and not txn.holds_workspace and txn.step > 1
                went_back = 0 < step < txn.step and step not in txn.taken
                if inserted_late or went_back:
                    self.problems.append([*txn.seen])
                if step == 1 or implicit:
                    txn.holds_workspace = True
                    txn.taken.add(1)
                txn.taken.add(step)
                txn.step = max(txn.step, step)
        return execute(sql, params, many, context)


@contextmanager
def watching(checker: LockOrder):
    """Run `checker` on every statement, starting afresh with each transaction opened at
    the level it watches. Atomic blocks are told apart as they open: one decorated
    function reuses a single block object for every call."""
    real = transaction.Atomic.__enter__

    def enter(self):
        # Other threads have connections of their own, which this checker does not watch.
        if threading.get_ident() == checker.thread and len(connection.atomic_blocks) == checker.base:
            checker.started()
        return real(self)

    transaction.Atomic.__enter__ = enter
    try:
        with connection.execute_wrapper(checker):
            yield checker
    finally:
        transaction.Atomic.__enter__ = real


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
        with connection.execute_wrapper(self):
            yield self

    def problems(self) -> list[str]:
        columns = _scope_columns()
        people = {m._meta.db_table: set(user_fields(m)) | {"id"} for m in tenant_models()}
        # With no workspace given (the worker's housekeeping across workspaces), each
        # statement must still name a workspace, whichever one it is.
        mine = (
            None if self.workspace is None else {str(self.workspace.id), str(self.workspace.organisation_id)}
        )
        bad = []
        for sql, params in self.statements:
            tables = {t for t in _READS.findall(sql) if t in columns}
            write = _WRITE.match(sql)
            if write and write.group(1).upper().startswith("INSERT"):
                continue  # the row carries its workspace; nothing else is read
            if write and write.group(2) in columns:
                tables.add(write.group(2))
            if not tables:
                continue
            if _ids_only(sql, tables, columns, people):
                continue
            named = all(_names(sql, t, columns[t], single=len(tables) == 1) for t in tables)
            ours = mine is None or any(str(p) in mine for p in params)
            if not (named and ours):
                bad.append(sql)
        return bad


def _names(sql: str, table: str, columns: set[str], *, single: bool) -> bool:
    for column in columns:
        qualified = rf'"{table}"\."{column}"'
        plain = rf'"{column}"' if single else qualified
        if re.search(rf"(?:{qualified}|{plain})\s*(?:=|IN\b)", sql) or re.search(rf"=\s*{qualified}", sql):
            return True
    return False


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
