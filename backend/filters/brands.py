"""Telling branded searches from the rest by a site's own list of brand words. See docs/decisions/0162.

The rule is one pattern for all the brands, made here from fixed text. It is run in Python: every
letter that could be wrong makes it long, and Postgres took three seconds a brand on 100,000 searches
where this takes a fraction of one. Nothing is stored for each search, so a change to the list counts
at once, for every day there is."""

from __future__ import annotations

import re
import sys
import unicodedata
from collections.abc import Iterable
from urllib.parse import urlsplit

# Shorter words are too close to others: one letter turns "nike" into "like".
SPELLED_FROM = 5
# A pattern grows with the square of a word's length.
SPELLED_TO = 30
# With more words than this, each could be off by a letter in so many ways at once that a search made to
# fit could keep the pattern busy for minutes. Longer names have to be spelled right.
SPELLED_WORDS = 3
_ANY = r"[^\W_]"
# "example flights", "example-flights" and "exampleflights" are one brand, and so is "h & m".
_BETWEEN = r"[\W_]{0,3}"
_COMPANY = {"co", "company", "corp", "gmbh", "inc", "limited", "llc", "ltd", "plc", "pty", "sa", "the"}
# What sits between a name and its country, as in example.co.uk.
_SECOND = {"ac", "co", "com", "edu", "gov", "net", "or", "org"}


# Accents and vowel signs written apart from their letter are part of the word, and Python's patterns
# say they aren't. Each is read as a letter nobody searches with.
_MARKS = {
    code: chr(0x17000 + n)
    for n, code in enumerate(c for c in range(sys.maxunicode) if unicodedata.category(chr(c))[0] == "M")
}


def small(text: str) -> str:
    """As searches and brands are both read."""
    text = text.lower()
    return text if text.isascii() else unicodedata.normalize("NFC", text).translate(_MARKS)


def words_of(brand: str) -> list[str]:
    return re.findall(r"[^\W_]+", small(brand))


def _joined(brand: str) -> str:
    return "".join(words_of(brand))


def _spellings(word: str) -> str:
    """The word, or it with one letter missing, added, wrong or swapped with the next. Never the
    first letter, which people get right and which tells most words apart."""
    if not SPELLED_FROM <= len(word) <= SPELLED_TO:
        return word
    found = {word}
    for n in range(1, len(word)):
        before, rest = word[:n], word[n:]
        found.add(before + rest[1:])
        found.add(before + _ANY + rest[1:])
        found.add(before + _ANY + rest)
        if len(rest) > 1:
            found.add(before + rest[1] + rest[0] + rest[2:])
    found.add(word + _ANY)
    return f"(?:{'|'.join(sorted(found))})"


def _unspaced(word: str) -> bool:
    """Chinese, Japanese and Thai put no space between words, so there is no edge to look for."""
    return bool(re.search(r"[\u0e00-\u0e7f\u3040-\u30ff\u3400-\u9fff]", word))


def pattern(brands: Iterable[str], *, spellings: bool = True) -> re.Pattern[str] | None:
    """Found anywhere in a search in small letters. None without a brand to look for."""
    edged, anywhere = [], []
    for brand in brands:
        if words := words_of(brand):
            loose = spellings and len(words) <= SPELLED_WORDS
            body = _BETWEEN.join(_spellings(word) if loose else word for word in words)
            end = "" if _unspaced(words[-1]) else r"(?![^\W_])"
            (anywhere if _unspaced(words[0]) else edged).append(body + end)
    # Said once for them all, so that most of a search is passed over at once.
    found = [rf"(?<![^\W_])(?:{'|'.join(edged)})"] if edged else []
    found += anywhere
    return re.compile("|".join(found)) if found else None


def matched(queries: Iterable[tuple[int, str]], words: Iterable[str], never: Iterable[str]) -> list[int]:
    """The ids of the branded ones. Those never to count are read as they are written."""
    wanted, not_wanted = pattern(words), pattern(never, spellings=False)
    if wanted is None:
        return []
    return [
        id_
        for id_, text in queries
        if wanted.search(said := small(text)) and not (not_wanted and not_wanted.search(said))
    ]


def cleaned(brands: Iterable[str]) -> list[str]:
    """Each once, as it was typed. "North Wind" finds more than "Northwind", so they are two."""
    found: dict[str, str] = {}
    for brand in brands:
        text = " ".join(brand.replace("\x00", "").encode("utf-8", "replace").decode().split())
        if key := " ".join(words_of(text)):
            found.setdefault(key, text)
    return list(found.values())


def suggested(name: str, home: str) -> list[str]:
    """What the site is called, and its address without what every address has."""
    words = name.split()
    while len(words) > 1 and _joined(words[-1]) in _COMPANY:
        words.pop()
    named = " ".join(words)
    host = (urlsplit(home).hostname or "").removeprefix("www.")
    # A site named after its address is only the address.
    if "." in named and " " not in named:
        host, named = host or named.lower(), ""
    parts = host.split(".")[:-1]
    if len(parts) > 1 and parts[-1] in _SECOND:
        parts.pop()
    return cleaned([named, parts[-1] if parts else ""])
