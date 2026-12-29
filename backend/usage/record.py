"""Records what each job's paid calls cost, against its workspace, brief and person (decision 0050).

A job that can pay (a build, a page search, a page import) runs inside `recording`. The
engine hands each call to the job's `Recorder` (`engine/meter.py`), which keeps it in
memory: it can be called from any of the builder's threads or inside an event loop, where
the database cannot be used. The records are written in their own short transaction as the
build reports progress and when the job ends, however it ends.

That transaction takes the workspace row first (decision 0040, rule 1) and then inserts.
It holds nothing else, so it fits between any of the job's other transactions. A workspace
deleted meanwhile took its records with it, and the ones still in memory are dropped.
"""

from __future__ import annotations

import logging
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from decimal import Decimal

from django.db import transaction
from django.utils import timezone

from accounts.models import hold_workspace
from engine import meter

from .models import CostRecord

log = logging.getLogger(__name__)

# The jobs that can pay for something.
METERED = ("build_brief", "find_pages", "import_page", "check_draft", "index_site", "score_pages")


class Recorder:
    def __init__(
        self,
        workspace_id: uuid.UUID,
        *,
        brief_id: uuid.UUID | None,
        brief_keyword: str = "",
        user_id: uuid.UUID | None = None,
        token_id: uuid.UUID | None = None,
        job_kind: str = "",
    ):
        self.workspace_id = workspace_id
        self.brief_id = brief_id
        self.brief_keyword = brief_keyword[:120]
        self.user_id = user_id
        self.token_id = token_id
        self.job_kind = job_kind
        self._pending: list[CostRecord] = []
        self._lock = threading.Lock()
        # Set when the job has ended. Work it started can still be paid for after that: a failed
        # build stops waiting for its AI answers, but answers already asked for still cost money.
        self._closed = False

    def __call__(self, charge: meter.Charge) -> None:
        record = CostRecord(
            workspace_id=self.workspace_id,
            at=timezone.now(),
            kind=charge.kind,
            provider=charge.provider[:40],
            usd=Decimal(str(round(max(charge.usd, 0.0), 6))),
            cached=charge.cached,
            units=charge.units,
            what=charge.what[:300],
            brief_id=self.brief_id,
            brief_keyword=self.brief_keyword,
            user_id=self.user_id,
            token_id=self.token_id,
            job_kind=self.job_kind,
        )
        with self._lock:
            self._pending.append(record)
            late = self._closed
        if late:
            # The job is gone, so nothing would flush it. Written on a thread of its own, since a
            # charge can arrive inside an event loop, where the database cannot be used.
            threading.Thread(target=self._write_late, name="usage-late", daemon=True).start()

    def _write_late(self) -> None:
        from django.db import connection

        try:
            self.flush()
        finally:
            connection.close()

    def close(self) -> None:
        """Write what the job spent; anything charged after this writes itself."""
        with self._lock:
            self._closed = True
        self.flush()

    def flush(self, strict: bool = False) -> None:
        """Write what has been recorded so far. A failure keeps them for the next flush, and
        with `strict` raises too, so a caller's transaction never commits without them."""
        with self._lock:
            rows, self._pending = self._pending, []
        if not rows:
            return
        try:
            with transaction.atomic():
                if not hold_workspace(self.workspace_id):
                    return  # the workspace was deleted, and with it what it spent
                CostRecord.objects.bulk_create(rows)
        except Exception:
            log.exception("Could not record what %s paid calls cost; tried again later", len(rows))
            with self._lock:
                self._pending[:0] = rows
            if strict:
                raise


_current: ContextVar[Recorder | None] = ContextVar("usage_recorder", default=None)


def _uuid(value: object) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value)) if value else None
    except ValueError:
        return None


@contextmanager
def recording(job) -> Iterator[None]:
    """Run a job with every paid call it makes recorded. Jobs that never pay run as they are."""
    if job.kind not in METERED:
        yield
        return
    from briefs.models import Brief

    brief_id = _uuid(job.payload.get("brief_id"))
    keyword = (
        Brief.objects.in_workspace(job.workspace)
        .filter(id=brief_id)
        .values_list("keyword", flat=True)
        .first()
        if brief_id
        else None
    )
    recorder = Recorder(
        job.workspace_id,
        brief_id=brief_id,
        brief_keyword=keyword or "",
        user_id=_uuid(job.payload.get("user_id")),
        token_id=_uuid(job.payload.get("token_id")),
        job_kind=job.kind,
    )
    token = _current.set(recorder)
    try:
        with meter.metering(recorder):
            yield
    finally:
        _current.reset(token)
        recorder.close()


def flush(strict: bool = False) -> None:
    """Write what the running job has spent so far, so the Usage screen keeps up with a long build.
    With `strict`, a failure to write raises (see `Recorder.flush`)."""
    recorder = _current.get()
    if recorder is not None:
        recorder.flush(strict)
