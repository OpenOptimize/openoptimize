"""The cache and spend tally, so a rerun costs nothing.

Entries live on this machine's disk unless OPENOPTIMIZE_CACHE_BACKEND is "s3",
when they live in S3-compatible storage that several servers can share
(`engine/s3cache.py`, decision 0047). Every function here works with either.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import IO, TYPE_CHECKING, Any
from uuid import uuid4

if TYPE_CHECKING:
    from .s3cache import RemoteLock, Store


class CacheUnavailable(OSError):
    """The shared cache could not be reached or refused a request. An OSError, so
    every caller that already treats a full or read-only disk as "nothing was
    saved, so nothing is bought" treats this the same way."""


BACKENDS = ("disk", "s3")


def backend() -> str:
    """Where the cache lives: "disk" (the default) or "s3"."""
    chosen = os.environ.get("OPENOPTIMIZE_CACHE_BACKEND", "").strip().lower() or "disk"
    if chosen not in BACKENDS:
        raise CacheUnavailable("OPENOPTIMIZE_CACHE_BACKEND must be disk or s3")
    return chosen


def _remote() -> Store | None:
    if backend() == "disk":
        return None
    from . import s3cache

    return s3cache.store()


# Set while a caller is acting on a cache miss: each provider refuses to run
# without it, so no paid or outside call can skip the cache (decision 0047).
_missed: ContextVar[tuple[str, str] | None] = ContextVar("cache_missed", default=None)


@contextmanager
def missed(kind: str, key: str) -> Iterator[None]:
    """Mark the code inside as acting on a miss for this entry: the cache was read
    first and did not have it, so a provider may be asked."""
    token = _missed.set((kind, key))
    try:
        yield
    finally:
        _missed.reset(token)


def miss() -> tuple[str, str] | None:
    """The entry the running code is fetching after a cache miss, if any."""
    return _missed.get()


# The shared locks the running code holds, checked again just before it pays.
_holding: ContextVar[tuple[RemoteLock, ...]] = ContextVar("cache_holding", default=())


@contextmanager
def hold(handle: IO[str] | RemoteLock) -> Iterator[None]:
    """Note a lock just taken as held by the code inside, until it ends."""
    if hasattr(handle, "fileno"):
        yield
        return
    token = _holding.set((*_holding.get(), handle))  # type: ignore[arg-type]
    try:
        yield
    finally:
        _holding.reset(token)


def confirm_held() -> None:
    """Raise unless every shared lock the running code holds is still its own.
    A server that stalled long enough to have its lock taken over must not then
    pay for what the server that took it over has bought. A lock on disk is held
    until its process ends, so there is nothing to check."""
    for handle in _holding.get():
        if not handle.still_held():
            raise CacheUnavailable("A shared cache lock was taken over, so nothing was bought")


# Every lock in the cache is taken through these two functions, so a platform
# without one kind of lock never finds out only after a paid request.
if sys.platform == "win32":
    import msvcrt

    def _try_file_lock(handle: IO[str]) -> bool:
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True

    def _unlock_file(handle: IO[str]) -> None:
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)

else:
    try:
        import fcntl
    except ImportError:
        fcntl = None  # type: ignore[assignment]

    # Without file locks, a folder made beside the lock file stands in for one.
    # One left behind by a crash is taken over once it is clearly abandoned.
    _HELD_FOR_AT_MOST = 15 * 60

    def _try_file_lock(handle: IO[str]) -> bool:
        if fcntl is not None:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return False
            return True
        held = Path(f"{handle.name}.held")
        try:
            held.mkdir()
        except FileExistsError:
            try:
                if time.time() - held.stat().st_mtime > _HELD_FOR_AT_MOST:
                    held.rmdir()
            except FileNotFoundError:
                pass
            return False
        return True

    def _unlock_file(handle: IO[str]) -> None:
        if fcntl is not None:
            fcntl.flock(handle, fcntl.LOCK_UN)
        else:
            Path(f"{handle.name}.held").rmdir()


def try_lock(handle: IO[str] | RemoteLock) -> bool:
    """Take an exclusive lock on an open lock handle without waiting."""
    if hasattr(handle, "fileno"):
        return _try_file_lock(handle)  # type: ignore[arg-type]
    return handle.try_acquire()  # type: ignore[union-attr]


def unlock(handle: IO[str] | RemoteLock) -> None:
    if hasattr(handle, "fileno"):
        _unlock_file(handle)  # type: ignore[arg-type]
    else:
        handle.release()  # type: ignore[union-attr]


@contextmanager
def lock_handle(name: str) -> Iterator[IO[str] | RemoteLock]:
    """An exclusive lock, named like a file in the cache folder, ready to take
    with `try_lock` and give back with `unlock`. On a shared cache every server
    sees the same lock."""
    remote = _remote()
    if remote is not None:
        with remote.lock(name) as handle:
            yield handle
        return
    path = cache_dir() / name
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+") as handle:
        yield handle


@contextmanager
def locked(path: Path | str) -> Iterator[None]:
    """Hold an exclusive lock, waiting for it if need be. A name is a path in
    the cache folder, so it is shared when the cache is; a path is always a
    file on this machine."""
    handles = path.open("a+") if isinstance(path, Path) else lock_handle(path)
    with handles as handle:
        while not try_lock(handle):
            time.sleep(0.02)
        try:
            with hold(handle):
                yield
        finally:
            unlock(handle)


def cache_dir() -> Path:
    root = os.environ.get("OPENOPTIMIZE_CACHE_DIR")
    path = Path(root) if root else Path(__file__).resolve().parents[2] / ".cache"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _path(kind: str, key: str) -> Path:
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]
    folder = cache_dir() / kind
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{digest}.json"


def path_for(kind: str, key: str) -> Path:
    """Where an entry is saved on disk. Disk only: use `read_text` and `age` to
    work with either backend."""
    return _path(kind, key)


def remove(kind: str, key: str) -> None:
    if (remote := _remote()) is not None:
        remote.remove(kind, key)
        return
    _path(kind, key).unlink(missing_ok=True)


def read_text(kind: str, key: str) -> str | None:
    """An entry as it was saved, or None when there is none, for a caller that
    must tell an entry it cannot read from a missing one."""
    if (remote := _remote()) is not None:
        return remote.read_text(kind, key)
    try:
        return _path(kind, key).read_text("utf-8")
    except FileNotFoundError:
        return None


def age(kind: str, key: str) -> float:
    """Seconds since an entry was saved, readable or not; infinite when there is none.
    Raises CacheUnavailable when shared storage cannot say: that is not "none"."""
    if (remote := _remote()) is not None:
        return remote.age(kind, key)
    try:
        return time.time() - _path(kind, key).stat().st_mtime
    except OSError:
        return float("inf")


def has_flag(name: str) -> bool:
    """Whether a one-off job has been marked done in this cache."""
    if (remote := _remote()) is not None:
        return remote.has_flag(name)
    return (cache_dir() / name).exists()


def set_flag(name: str) -> None:
    if (remote := _remote()) is not None:
        remote.set_flag(name)
        return
    (cache_dir() / name).touch()


def entry(kind: str, key: str) -> dict | None:
    """The whole entry, with the time it was saved, however old."""
    if (remote := _remote()) is not None:
        return remote.entry(kind, key)
    try:
        return json.loads(_path(kind, key).read_text("utf-8"))
    except FileNotFoundError:
        return None


def get(kind: str, key: str, *, max_age: float | None = None) -> Any | None:
    if (remote := _remote()) is not None:
        found = remote.entry(kind, key)
        if found is None or (max_age is not None and time.time() - found["saved"] >= max_age):
            return None
        return found["value"]
    path = _path(kind, key)
    try:
        entry = json.loads(path.read_text("utf-8"))
    except FileNotFoundError:
        return None
    if max_age is not None and time.time() - entry["saved"] >= max_age:
        return None
    return entry["value"]


# A write takes moments, so a temporary file this old was left by a crash.
ABANDONED_AGE = 24 * 60 * 60


def _prune_abandoned(folder: Path) -> None:
    cutoff = time.time() - ABANDONED_AGE
    for entry in folder.glob("*.tmp"):
        try:
            if entry.stat().st_mtime <= cutoff:
                entry.unlink(missing_ok=True)
        except FileNotFoundError:
            continue


def put(kind: str, key: str, value: Any, *, max_age: float | None = None) -> None:
    if (remote := _remote()) is not None:
        # Reads already ignore an entry past its age: shared storage is pruned by
        # its own expiry rules, not by every writer listing the folder.
        remote.put(kind, key, value, time.time())
        return
    path = _path(kind, key)
    # A worker and a web request can write the same entry at the same time.
    tmp = path.with_suffix(f".{uuid4().hex}.tmp")
    file = tmp.open("x", encoding="utf-8")
    try:
        with file:
            saved = time.time()
            json.dump({"key": key, "saved": saved, "value": value}, file)
        if max_age is None:
            tmp.replace(path)
            _prune_abandoned(path.parent)
        else:
            # Match the saved timestamp so pruning can use file metadata without reading HTML.
            os.utime(tmp, (saved, saved))
            # Another writer must not replace an expired entry between stat and unlink.
            with locked(path.parent / ".lock"):
                cutoff = time.time() - max_age
                for entry in path.parent.iterdir():
                    if entry.suffix not in (".json", ".tmp"):
                        continue
                    try:
                        if entry.stat().st_mtime <= cutoff:
                            entry.unlink(missing_ok=True)
                    except FileNotFoundError:
                        # Another writer can remove its temporary file before taking the lock.
                        continue
                tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def entries(kind: str) -> Iterator[tuple[Path, dict]]:
    """Every entry of one kind, with the key it was written under. What comes
    with each can be `unlink`ed, like a path."""
    if (remote := _remote()) is not None:
        yield from remote.entries(kind)  # type: ignore[misc]
        return
    folder = cache_dir() / kind
    if not folder.is_dir():
        return
    for path in sorted(folder.glob("*.json")):
        try:
            entry = json.loads(path.read_text("utf-8"))
        except (FileNotFoundError, ValueError):
            continue
        if isinstance(entry, dict) and isinstance(entry.get("key"), str):
            yield path, entry


def put_saved(kind: str, key: str, value: Any, saved: float) -> None:
    """Write an entry keeping the time it was first saved, so it expires when it would have."""
    if (remote := _remote()) is not None:
        remote.put(kind, key, value, saved)
        return
    path = _path(kind, key)
    tmp = path.with_suffix(f".{uuid4().hex}.tmp")
    try:
        with tmp.open("x", encoding="utf-8") as file:
            json.dump({"key": key, "saved": saved, "value": value}, file)
        os.utime(tmp, (saved, saved))
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def record_spend(provider: str, usd: float, what: str, units: float = 1, *, kind: str) -> None:
    """Append one paid call to the tally. Cached calls never reach this.

    `kind` is search, answers or pages. The call is also handed to whoever is
    metering the work (decision 0050) first, so a tally that cannot be written
    never loses it from the workspace's records."""
    from . import meter

    meter.charge(kind, provider, usd, what, units=units)
    line = {
        "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "provider": provider,
        "usd": usd,
        "units": units,
        "what": what,
    }
    if (remote := _remote()) is not None:
        remote.record_spend(line)
        return
    with (cache_dir() / "spend.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(line) + "\n")


def spend_total() -> dict[str, float]:
    totals: dict[str, float] = {}
    remote = _remote()
    if remote is not None:
        rows: Iterator[dict] = remote.spend_rows()
    elif (path := cache_dir() / "spend.jsonl").exists():
        rows = (json.loads(line) for line in path.read_text("utf-8").splitlines())
    else:
        rows = iter(())
    for row in rows:
        totals[row["provider"]] = totals.get(row["provider"], 0.0) + row["usd"]
    totals["total"] = sum(totals.values())
    return totals
