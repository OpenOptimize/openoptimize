"""A page's profile for the site index: the phrases that name it, and the terms that set it
apart from the rest of its site (issue #259, docs/methodology/site-index.md).

Plain Python with no Django imports, like the rest of the engine. Candidates are picked in
Python, the way `terms.py` picks a brief's. Every count and every match goes through the
scorer: two phrases are the same when the scorer gives them the same key, and a term's uses
on a page are the ones the scorer counts. Nothing here reads a clock, the network or chance,
so the same pages give the same profiles every run.
"""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field
from urllib.parse import unquote, urlsplit

from . import scorer, terms
from .extract import Page

# Bumped whenever a rule below changes what a profile holds.
PROFILE_VERSION = 1

# The candidates kept for each page, most used first, before the site weighs them.
MAX_CANDIDATES = 40
# The distinctive terms a profile shows.
MAX_TERMS = 10
# A phrase longer than this is a sentence, not a way to name a page.
MAX_ANCHOR_CHARS = 120
# Phrases longer than this are rarely what a page is about.
MAX_TERM_WORDS = 4
# Pages profiled in one call to the scorer: enough to keep the calls few, small enough
# to keep each one quick.
SCORER_BATCH = 25
# The separators a site puts between a page's own title and the site's name.
SEPARATORS = (" | ", " - ", " – ", " — ", " · ", " :: ", " » ", " / ")
# A title end is the site's suffix when this share of titled pages, and at least two, share it.
SUFFIX_SHARE = 0.3
# An end longer than this is part of the titles, not the site's name (and what a site stores).
MAX_SUFFIX_CHARS = 200
# On a site this big or bigger, a term on more than half its pages is the site's, not the page's.
COMMON_FROM_PAGES = 4
_EXTENSIONS = (".html", ".htm", ".php", ".aspx", ".asp", ".jsp")


@dataclass
class Read:
    """What a read page gives the profile: its title and headings, and its text as blocks."""

    address: str
    title: str
    h1: str
    headings: list[dict] = field(default_factory=list)  # [{"level": 2, "text": ...}]
    blocks: list[dict] = field(default_factory=list)


def title_suffix(titles: list[str]) -> str:
    """The end most of the site's titles share, such as " | Example", or "" when there is none.

    Only the text after a title's last separator counts, separator included, so a page whose
    title has no separator never adds one. Ties go to the alphabetically first, so the answer
    never depends on the order the pages were read in.
    """
    ends: Counter = Counter()
    titled = 0
    for title in titles:
        title = title.strip()
        if not title:
            continue
        titled += 1
        at = max((title.rfind(sep), sep) for sep in SEPARATORS)
        if at[0] > 0 and len(title) - at[0] <= MAX_SUFFIX_CHARS:
            ends[title[at[0] :]] += 1
    if not ends:
        return ""
    end, n = min(ends.items(), key=lambda kv: (-kv[1], kv[0]))
    return end if n >= 2 and n >= SUFFIX_SHARE * titled else ""


def strip_suffix(title: str, suffix: str) -> str:
    title = title.strip()
    if suffix and title.endswith(suffix) and len(title) > len(suffix):
        return title[: -len(suffix)].strip()
    return title


def slug_words(address: str) -> str:
    """The last part of the address as words: `/au/cheap-flights.html` gives "cheap flights".
    An identifier such as `/p/12345` gives nothing."""
    path = unquote(urlsplit(address).path).rstrip("/")
    slug = path.rsplit("/", 1)[-1]
    lowered = slug.lower()
    for ext in _EXTENSIONS:
        if lowered.endswith(ext):
            slug = slug[: -len(ext)]
            break
    words = " ".join(slug.replace("-", " ").replace("_", " ").replace("+", " ").split())
    return words if any(ch.isalpha() for ch in words) else ""


def anchor_sources(read: Read, suffix: str) -> list[tuple[str, str]]:
    """Each phrase that could name the page, with where it came from, in a fixed order."""
    found = [("title", strip_suffix(read.title, suffix)), ("h1", read.h1.strip())]
    found += [("h2", h["text"].strip()) for h in read.headings if h.get("level") == 2]
    found.append(("slug", slug_words(read.address)))
    return [(source, text) for source, text in found if text and len(text) <= MAX_ANCHOR_CHARS]


def _forms(c: terms.Candidate) -> list[str]:
    """Every way the page writes the candidate: the most used first (the alphabetically first
    on a tie), then the rest in order. Inflections merged here are all counted by the scorer."""
    ranked = sorted(c.forms.items(), key=lambda kv: (-kv[1], kv[0]))
    return [form for form, _ in ranked]


def candidates(page: Page) -> list[list[str]]:
    """The phrases on one page worth weighing, most used first, each as all the ways the page
    writes it: noun phrases of up to four words that say something more specific than everyday
    English. Picked from this page alone, so a page's candidates never change while its text
    does not."""
    if not page.blocks:
        return []
    cands, word_counts = terms.collect([page])
    terms._merge_inflections(cands)
    words = word_counts[0] if word_counts else Counter()
    total = max(sum(words.values()), terms.NOTIONAL_PAGE_WORDS)
    kept: list[tuple[int, tuple[str, ...], list[str]]] = []
    for key, c in cands.items():
        if len(key) > MAX_TERM_WORDS or terms._is_fragment(c):
            continue
        content = [w for w in key if w not in terms._STOPISH]
        if not content or c.pos.most_common(1)[0][0] not in terms.HEAD_POS:
            continue
        if " ".join(key) in terms._places():
            continue
        spec = max(terms.specificity(w, min(words[w], terms.PAGE_CAP) * 1e6 / total) for w in content)
        if spec < terms.MIN_SPECIFICITY:
            continue
        kept.append((c.uses, key, _forms(c)))
    kept.sort(key=lambda row: (-row[0], row[1]))
    return [form for _, _, form in kept[:MAX_CANDIDATES]]


def measure(reads: list[Read], picked: list[list[list[str]]], suffix: str) -> list[dict]:
    """Each page's anchors and candidates, keyed and counted by the scorer.

    One call for every key and one for every count, for a batch of pages at a time. Returns,
    for each page, {"words", "anchors", "candidates"}: a candidate is {"text", "key", "uses"}.
    """
    out: list[dict] = []
    for start in range(0, len(reads), SCORER_BATCH):
        batch = reads[start : start + SCORER_BATCH]
        forms = picked[start : start + SCORER_BATCH]
        anchors = [anchor_sources(r, suffix) for r in batch]
        texts = sorted({t for row in anchors for _, t in row} | {c[0] for row in forms for c in row})
        keyed = dict(zip(texts, scorer.keys(texts), strict=True)) if texts else {}
        # One term per key, the key of the way the page writes it most: candidates the scorer
        # reads the same are one term, counted with every way the page writes them.
        grouped: list[dict[str, list[str]]] = []
        for row in forms:
            by_key: dict[str, list[str]] = {}
            for cand in row:
                by_key.setdefault(keyed[cand[0]], []).extend(cand)
            grouped.append(by_key)
        # Each page's term is counted with that page's own ways of writing it only, so a
        # page's counts never depend on which other pages share its batch.
        terms = sorted({tuple(sorted(set(v))) for g in grouped for v in g.values()})
        at = {t: i for i, t in enumerate(terms)}
        # The page's text already holds its headings, the H1 included.
        docs = [r.blocks for r in batch]
        counts, words = scorer.count([{"variants": list(t)} for t in terms], docs)
        for i in range(len(batch)):
            merged: dict[str, dict] = {}
            for source, text in anchors[i]:
                key = keyed[text]
                if key in merged:
                    if source not in merged[key]["sources"]:
                        merged[key]["sources"].append(source)
                elif key:
                    merged[key] = {"text": text, "sources": [source]}
            found = []
            for k, g in grouped[i].items():
                uses = counts[i][at[tuple(sorted(set(g)))]]
                if k and uses > 0:
                    found.append({"text": g[0], "key": k, "uses": uses})
            out.append({"words": words[i], "anchors": list(merged.values()), "candidates": found})
    return out


def distinctive(candidates_by_page: list[list[dict]]) -> list[list[dict]]:
    """Each page's terms weighed against the whole site: used often on the page and on few
    other pages. A term on more than half of a site of four or more pages is the site's own,
    such as its name, and is left out. Ties go to the alphabetically first key."""
    n = len(candidates_by_page)
    df: Counter = Counter()
    for row in candidates_by_page:
        df.update({c["key"] for c in row})
    out: list[list[dict]] = []
    for row in candidates_by_page:
        scored = []
        for c in row:
            pages = df[c["key"]]
            if n >= COMMON_FROM_PAGES and pages > n / 2:
                continue
            weight = round(c["uses"] * math.log(1 + n / pages), 6)
            scored.append((-weight, c["key"], c["text"], c["uses"], pages))
        scored.sort()
        out.append(
            [
                {"text": text, "key": key, "uses": uses, "pages": pages, "weight": -w}
                for w, key, text, uses, pages in scored[:MAX_TERMS]
            ]
        )
    return out
