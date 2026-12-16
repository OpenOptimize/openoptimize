"""On-disk cache and spend tally, so a rerun costs nothing."""

from __future__ import annotations

import hashlib
import json
import os
import time
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any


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


def get(kind: str, key: str) -> Any | None:
    path = _path(kind, key)
    if not path.exists():
        return None
    return json.loads(path.read_text("utf-8"))["value"]


def put(kind: str, key: str, value: Any) -> None:
    path = _path(kind, key)
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent) as tmp:
        json.dump({"key": key, "saved": time.time(), "value": value}, tmp)
        tmp.flush()
        # A worker and a web request can write the same entry at the same time.
        Path(tmp.name).replace(path)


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
