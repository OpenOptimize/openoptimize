"""Keyword in, brief out."""

from __future__ import annotations

import math
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urlsplit

from . import BUILDER_VERSION, scorer, serp, terms
from .extract import Page, extract
from .fetch import fetch

SCHEMA_VERSION = 1
DEFAULT_WEIGHTS = {"coverage": 0.7, "usage": 0.2, "structure": 0.1}
PAGES_WANTED = 10
# Fetches per brief, so a run of unreadable pages cannot go on for ever.
TITLE_CHECK_WEIGHT = 3
MAX_FETCHES = 24
# The first search asks for this many results. When they give fewer than
# DEEPER_BELOW readable pages (one site filling the results, videos, social),
# one more search asks for DEEPER_DEPTH and reading carries on from there.
FIRST_DEPTH = 20
DEEPER_DEPTH = 50
DEEPER_BELOW = 8
MIN_WORDS = 200
MIN_WEIGHT = 0.5
# How strongly a page's length scales its term counts before ranges are set.
# 0 ignores length, 1 is fully proportional. BM25's usual b.
LENGTH_NORM = 0.75
# Results that are not articles. They rank for other reasons and their text
# (comments, listings, transcripts) says little about what an article needs.
NOT_ARTICLES = {
    "youtube.com",
    "reddit.com",
    "facebook.com",
    "instagram.com",
    "pinterest.com",
    "pinterest.com.au",
    "tiktok.com",
    "x.com",
    "twitter.com",
    "quora.com",
    "linkedin.com",
    "amazon.com",
    "amazon.com.au",
    "ebay.com",
    "ebay.com.au",
}


class BuildError(RuntimeError):
    pass


@dataclass
class Source:
    rank: int
    url: str
    title: str
    domain: str
    page: Page | None = None
    excluded: str | None = None
    fetched: bool = False


def quantile(values: list[float], q: float) -> float:
    """Linear-interpolated quantile (the common "type 7" definition)."""
    xs = sorted(values)
    if not xs:
        return 0.0
    pos = (len(xs) - 1) * q
    lo, hi = math.floor(pos), math.ceil(pos)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def _domain(url: str) -> str:
    return (urlsplit(url).hostname or "").removeprefix("www.")


def _slug(text: str, taken: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "term"
    slug, n = base, 2
    while slug in taken:
        slug, n = f"{base}-{n}", n + 1
    taken.add(slug)
    return slug


def read_pages(sources: list[Source], progress: Callable[[str], None] = lambda _: None) -> int:
    """Fetch and extract sources in rank order until enough are readable.

    Returns how many are readable. Safe to call again after adding sources:
    it carries on from what has already been read.
    """
    seen_domains = {s.domain for s in sources if s.page is not None}
    usable = len(seen_domains)
    fetches = sum(1 for s in sources if s.fetched)
    for src in sources:
        if src.excluded or src.page is not None:
            continue
        if usable >= PAGES_WANTED or fetches >= MAX_FETCHES:
            src.excluded = "Not needed: enough pages were read"
            continue
        if src.domain in NOT_ARTICLES or any(src.domain.endswith("." + d) for d in NOT_ARTICLES):
            src.excluded = "Not an article (video, social, forum or shop)"
            continue
        if src.domain in seen_domains:
            src.excluded = "Second result from the same site"
            continue
        progress(f"Reading {src.domain}")
        src.fetched = True
        fetches += 1
        got = fetch(src.url, usable=lambda html, u=src.url: extract(html, u).words >= MIN_WORDS)
        if got.html is None:
            src.excluded = f"Could not be read ({got.error or 'unknown error'})"
            continue
        src.page = extract(got.html, src.url)
        if src.page.words < MIN_WORDS:
            src.excluded, src.page = "Too little readable text", None
            continue
        if not src.title:
            src.title = src.page.title
        seen_domains.add(src.domain)
        usable += 1
    return usable


def _sources(found: serp.Serp, known: set[str]) -> list[Source]:
    return [
        Source(
            r.rank,
            r.url,
            r.title,
            r.domain,
            excluded="Address could not be worked out" if r.unresolved else None,
        )
        for r in found.results
        if r.url not in known
    ]


def build(
    keyword: str,
    country: str = "AU",
    language: str = "en",
    device: str = "desktop",
    urls: list[str] | None = None,
    weights: dict[str, float] | None = None,
    term_limit: int = 60,
    progress: Callable[[str], None] = lambda _: None,
) -> dict:
    """Build a brief. With `urls`, skip the search and read those pages."""
    keyword = " ".join(keyword.split())
    if not keyword:
        raise BuildError("Enter a keyword")
    questions: list[str] = []
    if urls:
        sources = [Source(i + 1, u, "", _domain(u)) for i, u in enumerate(urls)]
    else:
        progress("Searching")
        try:
            found = serp.search(keyword, country, language, device, depth=FIRST_DEPTH)
        except serp.SerpError as e:
            raise BuildError(str(e)) from e
        sources = _sources(found, set())
        questions = found.questions

    readable = read_pages(sources, progress)
    if not urls and readable < DEEPER_BELOW:
        progress("Searching further down the results")
        try:
            deeper = serp.search(keyword, country, language, device, depth=DEEPER_DEPTH)
        except serp.SerpError:
            deeper = None  # Build from what was read; too few pages still fails below.
        if deeper is not None:
            sources += _sources(deeper, {s.url for s in sources})
            read_pages(sources, progress)
    used = [s for s in sources if s.page is not None]
    if len(used) < 3:
        raise BuildError(f"Only {len(used)} of the ranking pages could be read. A brief needs at least 3.")

    progress("Choosing terms")
    pages = [s.page for s in used]
    chosen = terms.choose(pages, [s.url for s in used], keyword, limit=term_limit)
    if not chosen:
        raise BuildError("No shared terms were found across the ranking pages")

    # All counting is done by the scorer, so ranges and draft counts agree.
    progress("Counting")
    probes = [{"variants": c.variants} for c in chosen]
    docs = [p.blocks for p in pages]
    counts, words = scorer.count(probes, docs)
    heading_counts, _ = scorer.count(
        probes, [[b for b in p.blocks if b["type"] in ("h1", "h2", "h3")] for p in pages]
    )
    typical = quantile([float(w) for w in words], 0.5)

    taken: set[str] = set()
    out_terms = []
    n_terms = sum(1 for c in chosen if not c.long_tail)
    for t_i, c in enumerate(chosen):
        uses = [counts[d][t_i] for d in range(len(pages))]
        scaled = sorted(u * (typical / w) ** LENGTH_NORM for u, w in zip(uses, words, strict=True) if u > 0)
        # The scorer has the last word on what counts as a use. If it finds
        # the term on too few pages, the term is not kept.
        if len(scaled) < (terms.LONG_TAIL_PAGES if c.long_tail else min(3, len(pages))):
            continue
        low = max(1, round(quantile(scaled, 0.25)))
        # The top of the range is the second-highest page, so one heavy user
        # cannot set it and most ranking pages are not flagged as overusing.
        high = max(low, round(scaled[-2] if len(scaled) >= 3 else scaled[-1]))
        rank_share = t_i / max(1, n_terms)
        if c.long_tail:
            tier = "longtail"
        else:
            tier = "essential" if rank_share < 0.25 else "important" if rank_share < 0.65 else "nice"
        out_terms.append(
            {
                "id": _slug(c.term, taken),
                "term": c.term,
                "variants": c.variants,
                "tier": tier,
                # Long-tail terms sit at the lowest weight whatever their signals.
                "weight": MIN_WEIGHT if c.long_tail else round(MIN_WEIGHT + 2.5 * c.raw, 1),
                "min": low,
                "max": high,
                "uses": uses,
                "usedBy": sum(1 for u in uses if u > 0),
                "inHeadings": sum(1 for d in range(len(pages)) if heading_counts[d][t_i] > 0),
                "signals": {k: round(v, 3) for k, v in c.signals.items()},
            }
        )

    subheads = [float(p.subheadings) for p in pages]
    terms_in_heads = [
        float(sum(1 for t_i in range(len(chosen)) if heading_counts[d][t_i] > 0)) for d in range(len(pages))
    ]
    brief = {
        "schema": SCHEMA_VERSION,
        "builder": BUILDER_VERSION,
        "keyword": keyword,
        "keywordTokens": terms.keyword_tokens(keyword),
        "locale": {"country": country, "language": language, "device": device},
        "fetchedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "weights": weights or DEFAULT_WEIGHTS,
        "terms": out_terms,
        "checks": [
            # The title is the strongest placement, so it counts for half of
            # the structure part. See docs/decisions/0009.
            {"id": "title", "kind": "keyword_in_title", "weight": TITLE_CHECK_WEIGHT},
            {"id": "intro", "kind": "keyword_in_intro"},
            {
                "id": "subheadings",
                "kind": "min_subheadings",
                "min": max(2, min(12, round(quantile(subheads, 0.25)))),
            },
            {
                "id": "heading-terms",
                "kind": "terms_in_subheadings",
                "min": max(1, min(8, round(quantile(terms_in_heads, 0.25)))),
            },
        ],
        "words": {
            "min": round(quantile([float(w) for w in words], 0.25)),
            "max": round(quantile([float(w) for w in words], 0.75)),
            "median": round(typical),
        },
        "competitors": [],
        "questions": questions,
    }
    brief["competitors"] = [
        {
            "rank": s.rank,
            "url": s.url,
            "domain": s.domain,
            "title": s.title or (s.page.title if s.page else ""),
            "words": 0,
            "subheadings": s.page.subheadings if s.page else 0,
            "excluded": s.excluded,
            "score": None,
        }
        for s in sources
    ]
    # `uses` lists follow the order of the pages that were read.
    progress("Scoring the ranking pages")
    read = [c for c in brief["competitors"] if c["excluded"] is None]
    for comp, page, w in zip(read, pages, words, strict=True):
        comp["words"] = w
        comp["score"] = scorer.score_blocks(brief, page.blocks)["score"]
    return brief
