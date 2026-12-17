"""On-disk cache and spend tally, so a rerun costs nothing."""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any
from uuid import uuid4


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
            from fcntl import LOCK_EX, flock

            # Match the saved timestamp so pruning can use file metadata without reading HTML.
            os.utime(tmp, (saved, saved))
            with (path.parent / ".lock").open("a") as lock:
                # Another writer must not replace an expired entry between stat and unlink.
                flock(lock, LOCK_EX)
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
