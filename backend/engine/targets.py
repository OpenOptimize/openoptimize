"""Targets a person sets in place of the ranking pages' own (docs/decisions/0097).

A changed target lives in the brief itself, where the scorer already looks: a range takes the
check's `min` and `max`, and what the ranking pages gave is kept beside it as `original`. The
word goal is `words.goal`, beside the pages' figures, and nothing scores it. So copying,
exporting or loading a brief carries its targets, and a brief nobody changed holds no trace
of any of this.
"""

from __future__ import annotations

RANGES = {
    "subheadings": "subheading_range",
    "paragraphs": "paragraph_range",
    "images": "image_range",
}
# The checks on the draft itself, in the order the builder writes them.
_ORDER = ("title", "intro", "subheadings", "heading-terms", "paragraphs", "images")
# Far more than any page has: a guard on the number, not a limit on the target.
MOST = 1_000_000


def _pages_own(check: dict) -> dict | None:
    """The check as the builder made it, or None if it made none."""
    if "original" not in check:
        return check
    original = check["original"]
    if original is None:
        return None
    own = {k: v for k, v in check.items() if k not in ("original", "min", "max")} | original
    if "max" not in original:
        # A brief from before ranges asked for a least number of subheadings only.
        own["kind"] = "min_subheadings"
    return own


def _add(checks: list[dict], check: dict) -> None:
    """Put a check the builder left out where it would have been, counting as much as each other
    check on the draft's body. The rest are left as they are, so taking it out undoes it all."""
    peer = next((c for c in checks if c["id"] in _ORDER[1:]), {})
    if "weight" in peer:
        check["weight"] = peer["weight"]
    before = _ORDER[: _ORDER.index(check["id"])]
    at = max((i + 1 for i, c in enumerate(checks) if c["id"] in before), default=0)
    checks.insert(at, check)


def set_targets(brief: dict, targets: dict) -> dict:
    """Put these targets in force, in place, and the ranking pages' own back for any not named.

    `targets` may hold `words`, a number, and a `{"min", "max"}` for each of `RANGES`.
    """
    if not any(targets.values()) and not targets_of(brief):
        return brief
    brief["words"].pop("goal", None)
    if targets.get("words"):
        brief["words"]["goal"] = targets["words"]
    # Always from the builder's own ranges, so any number of changes keeps the same original.
    checks = [own for c in brief["checks"] if (own := _pages_own(c)) is not None]
    for name, kind in RANGES.items():
        wanted = targets.get(name)
        if not wanted:
            continue
        mine = {"kind": kind, "min": wanted["min"], "max": wanted["max"]}
        at = next((i for i, c in enumerate(checks) if c["id"] == name), None)
        if at is None:
            _add(checks, {"id": name, **mine, "original": None})
        else:
            own = checks[at]
            original = {k: own[k] for k in ("min", "max") if k in own}
            checks[at] = {**own, **mine, "original": original}
    brief["checks"] = checks
    return brief


def targets_of(brief: dict | None) -> dict:
    """The targets a person has set on a brief, in the shape `set_targets` takes."""
    if not brief:
        return {}
    goal = (brief.get("words") or {}).get("goal")
    ranges = {
        c["id"]: {"min": c["min"], "max": c["max"]}
        for c in brief.get("checks", [])
        if "original" in c and c["id"] in RANGES
    }
    return {**({"words": goal} if goal else {}), **ranges}


def _whole(value: object, least: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and least <= value <= MOST


def problem_with(targets: dict) -> str | None:
    """Why these targets cannot be used, in words for the person setting them."""
    goal = targets.get("words")
    if goal is not None and not _whole(goal, 1):
        return "The word goal must be a whole number of 1 or more"
    for name in RANGES:
        wanted = targets.get(name)
        if wanted is None:
            continue
        if not _whole(wanted["min"], 0) or not _whole(wanted["max"], 0):
            return "A range must be two whole numbers"
        if wanted["min"] > wanted["max"]:
            return "A range cannot start above where it ends"
    return None


def targets_out(brief: dict | None) -> dict:
    """Each target for the public API: None where the ranking pages' own applies."""
    mine = targets_of(brief)
    if not mine:
        return dict.fromkeys(("words", *RANGES))
    checks = {c["id"]: c for c in brief["checks"]}
    pages = {k: brief["words"][k] for k in ("min", "max")}
    return {
        "words": {"goal": mine["words"], "original": pages} if "words" in mine else None,
        **{n: {**mine[n], "original": checks[n]["original"]} if n in mine else None for n in RANGES},
    }
