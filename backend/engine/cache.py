"""On-disk cache and spend tally, so a rerun costs nothing."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import IO, Any
from uuid import uuid4

# Every lock in the cache is taken through these two functions, so a platform
# without one kind of lock never finds out only after a paid request.
if sys.platform == "win32":
    import msvcrt

    def try_lock(handle: IO[str]) -> bool:
        """Take an exclusive lock on an open lock file without waiting."""
        handle.seek(0)
        try:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
        return True

    def unlock(handle: IO[str]) -> None:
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

    def try_lock(handle: IO[str]) -> bool:
        """Take an exclusive lock on an open lock file without waiting."""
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

    def unlock(handle: IO[str]) -> None:
        if fcntl is not None:
            fcntl.flock(handle, fcntl.LOCK_UN)
        else:
            Path(f"{handle.name}.held").rmdir()


@contextmanager
def locked(path: Path) -> Iterator[None]:
    """Hold an exclusive lock on a lock file, waiting for it if need be."""
    with path.open("a+") as handle:
        while not try_lock(handle):
            time.sleep(0.02)
        try:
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
    """Where an entry is saved, for a caller that must tell a missing file from
    one that holds nothing."""
    return _path(kind, key)


def remove(kind: str, key: str) -> None:
    _path(kind, key).unlink(missing_ok=True)


def entry(kind: str, key: str) -> dict | None:
    """The whole entry, with the time it was saved, however old."""
    try:
        return json.loads(_path(kind, key).read_text("utf-8"))
    except FileNotFoundError:
        return None


def get(kind: str, key: str, *, max_age: float | None = None) -> Any | None:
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
    """Every entry of one kind, with the key it was written under."""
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
    path = _path(kind, key)
    tmp = path.with_suffix(f".{uuid4().hex}.tmp")
    try:
        with tmp.open("x", encoding="utf-8") as file:
            json.dump({"key": key, "saved": saved, "value": value}, file)
        os.utime(tmp, (saved, saved))
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def record_spend(provider: str, usd: float, what: str, units: float = 1) -> None:
    """Append one paid call to the tally. Cached calls never reach this."""
    line = {
        "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "provider": provider,
        "usd": usd,
        "units": units,
        "what": what,
    }
    with (cache_dir() / "spend.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(line) + "\n")


def spend_total() -> dict[str, float]:
    path = cache_dir() / "spend.jsonl"
    totals: dict[str, float] = {}
    if path.exists():
        for line in path.read_text("utf-8").splitlines():
            row = json.loads(line)
            totals[row["provider"]] = totals.get(row["provider"], 0.0) + row["usd"]
    totals["total"] = sum(totals.values())
    return totals
