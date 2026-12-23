"""The states, regions and cities a sentence names (decision 0043).

ChatGPT's and Gemini's websites can answer as if the reader were somewhere in
particular, so a question that names no place can get "In Melbourne, ...". `named` finds such
places, so the fact step can tell a guess from something the keyword asked.

The names are a fixed list, `data/areas.json`, not a model: the same sentence
always gives the same places, and a missing one is a one-line fix.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

# A name that is also an everyday word is a place only after one of these.
_PLACED = r"(?:in|near|around|across|outside|throughout)\s+(?:the\s+)?"


@lru_cache(maxsize=1)
def _data() -> dict:
    return json.loads((Path(__file__).parent / "data" / "areas.json").read_text("utf-8"))


def _key(name: str) -> str:
    """A name without what is spelled more than one way: "St. Paul", "Hawke’s Bay"."""
    return re.sub(r"\b(?:saint|st\.)(?=\s)", "st", re.sub(r"['’]", "", name.lower()))


def _spelling(name: str) -> str:
    any_saint = re.sub(r"^(?:Saint|St\\?\.)(?=\\? )", r"(?:Saint|St\\.?)", re.escape(name))
    return re.sub(r"['’]", "['’]?", any_saint)


@lru_cache(maxsize=32)
def _names(country: str, typed: bool) -> tuple[re.Pattern[str] | None, dict[str, frozenset[int]]]:
    """A pattern for every name in a country, and the areas each belongs to."""
    of: dict[str, set[int]] = {}
    spelled: set[str] = set()
    listed = _data()["areas"].get(country, [])
    for i, area in enumerate(listed):
        for name in area:
            of.setdefault(_key(name), set()).add(i)
            spelled.add(name)
    if not of:
        return None, {}
    if typed:
        for short, name in _data()["typed"].get(country, {}).items():
            of[_key(short)] = of[_key(name)]
            spelled.add(short)
    # The longest first, so "West Virginia" is not read as Virginia.
    names = "|".join(_spelling(n) for n in sorted(spelled, key=lambda n: (-len(n), n)))
    pattern = rf"(?<![\w-])(?:{names})(?!\w|-(?!(?:based|wide|area)\b))"
    return re.compile(pattern, re.I), {n: frozenset(a) for n, a in of.items()}


@lru_cache(maxsize=32)
def _everyday(country: str) -> frozenset[str]:
    return frozenset(w.lower() for w in _data()["words"]) - {
        w.lower() for w in _data()["always"].get(country, [])
    }


@lru_cache(maxsize=1)
def _things() -> re.Pattern[str]:
    return re.compile(r"\b(?:" + "|".join(map(re.escape, _data()["things"])) + r")\b", re.I)


def named(text: str, country: str, *, typed: bool = False) -> frozenset[frozenset[int]]:
    """The places `text` names, each as the areas it could be in.

    A keyword is `typed`: it may be in lower case, every name in it counts, and
    so do short forms ("tx"). In an answer a name needs its capital, and one
    that is also an everyday word ("Reading", "Orange") must follow a word such
    as "in", or be a short form in capitals ("WA").
    """
    pattern, of = _names(country, typed)
    if pattern is None:
        return frozenset()
    if not typed:
        text = _things().sub("", text)
    found = set()
    for m in pattern.finditer(text):
        name = m.group(0)
        if not typed:
            if not name[0].isupper():
                continue
            capitals = name.isupper() and len(name) <= 3
            if (
                name.lower() in _everyday(country)
                and not capitals
                and not re.search(_PLACED + r"\Z", text[: m.start()], re.I)
            ):
                continue
        found.add(of[_key(name)])
    return frozenset(found)
