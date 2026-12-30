"""Keyword in, brief out."""

from __future__ import annotations

import contextlib
import math
import re
import threading
import time
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass
from urllib.parse import urlsplit

from . import BUILDER_VERSION, answers, meter, nlp, scorer, serp, terms
from .extract import Page, extract, shown_texts
from .fetch import fetch

SCHEMA_VERSION = 1
# Structure is a quarter of the score: 10 points for the draft's own shape and
# 15 for its SEO title and meta description. See docs/decisions/0029.
DEFAULT_WEIGHTS = {"coverage": 0.65, "usage": 0.1, "structure": 0.25}
# Check weights in a new brief, as points at the default split. The draft's
# title is worth as much as its other checks together.
TITLE_POINTS = 5
BODY_POINTS = 5
SEO_TITLE_POINTS = 6
SEO_TITLE_LENGTH_POINTS = 3
DESCRIPTION_POINTS = 3
DESCRIPTION_LENGTH_POINTS = 3
# Length ranges, in characters, when the search gave too few titles or
# descriptions to set one. The scorer's TITLE_GUIDE and DESCRIPTION_GUIDE.
TITLE_GUIDE = (30, 60)
DESCRIPTION_GUIDE = (120, 160)
PAGES_WANTED = 10
# Fetches per brief, so a run of unreadable pages cannot go on for ever.
MAX_FETCHES = 24
# The first search asks for this many results. When they give fewer than
# DEEPER_BELOW readable pages (one site filling the results, videos, social),
# one more search asks for DEEPER_DEPTH and reading carries on from there.
FIRST_DEPTH = 20
DEEPER_DEPTH = 50
DEEPER_BELOW = 8
MIN_WORDS = 200
# A page whose main content is under this share of its visible words is
# flagged as read thinly (a reviews widget, a list the extractor left out).
THIN_SHARE = 0.1
MIN_WEIGHT = 0.5
# A term the person asked for counts at least this much, however rare it is on the pages.
ADDED_WEIGHT = 2.0
# Each "also cover" keyword adds up to this many pages of its own. Fewer than
# the main keyword's ten, so the brief stays centered on the main keyword.
EXTRA_PAGES_WANTED = 5
SEARCHES_AT_ONCE = 4
NOT_AN_ARTICLE = "Not an article (video, social, forum or shop)"
SAME_SITE = "Second result from the same site"
UNRESOLVED = "Address could not be worked out"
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


class TooFewPages(BuildError):
    """Too few pages could be read. `unread` says why, for each one that was picked."""

    def __init__(self, message: str, unread: dict[str, str] | None = None) -> None:
        super().__init__(message)
        self.unread = unread or {}


@dataclass
class Source:
    rank: int
    url: str
    title: str
    domain: str
    page: Page | None = None
    excluded: str | None = None
    # Its address was typed in by a person: no search gave it (decision 0104).
    added: bool = False
    fetched: bool = False
    chosen: bool = False  # picked by the person, so read whatever the usual rules say
    keyword: str = ""  # the search that found it
    # The title and description the search results showed, if they came from a search.
    serp_title: str = ""
    description: str = ""


def quantile(values: list[float], q: float) -> float:
    """Linear-interpolated quantile (the common "type 7" definition)."""
    xs = sorted(values)
    if not xs:
        return 0.0
    pos = (len(xs) - 1) * q
    lo, hi = math.floor(pos), math.ceil(pos)
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def count_range(values: list[float]) -> tuple[int, int]:
    """The range a count should sit in, from that count on each ranking page.

    The bottom is the lower quartile. The top is the second-highest page, so
    one unusual page cannot set it and most ranking pages sit inside. The
    same rule as a term's range.
    """
    xs = sorted(values)
    if not xs:
        return 0, 0
    low = round(quantile(xs, 0.25))
    top = xs[-2] if len(xs) >= 3 else xs[-1]
    return low, max(low, round(top))


def half_up(value: float) -> int:
    """Round to a whole number with halves going up, as the browser rounds the draft's
    figures. Python's own round() sends halves to the even number: 12.5 would be 12
    on the page range and 13 for the same draft."""
    # A hair over a half, so an exact half the arithmetic left a hair under
    # (37.5 from a quartile can come out as 37.49999...) still goes up.
    return math.floor(value + 0.5 + 1e-9)


def reads_english(language: str) -> bool:
    """Whether a reading grade means anything: its formula was fitted to English."""
    return language.lower().split("-")[0] == "en"


def reading_guide(measured: list[dict[str, float]], english: bool = True) -> dict | None:
    """The middle half of the ranking pages for sentence length: average words a
    sentence, the share of long sentences as a whole percent and, for English,
    the Flesch-Kincaid grade.

    A guide, never scored, so it uses the first to third quartile like the word
    guide. Pages with no sentences are left out; with fewer than three left
    there is no guide, as with the title and description lengths.
    """
    read = [m for m in measured if m["sentences"] > 0]
    if len(read) < 3:
        return None

    def span(values: list[float]) -> dict[str, int]:
        return {"min": half_up(quantile(values, 0.25)), "max": half_up(quantile(values, 0.75))}

    return {
        "average": span([m["average"] for m in read]),
        # From the counts: 100 * 0.575 is not quite 57.5 in floating point.
        "long": span([100 * m["long"] / m["sentences"] for m in read]),
        **({"grade": span([m["grade"] for m in read])} if english else {}),
    }


def _points(value: float) -> float | int:
    """A weight as a whole number when it is one, so a brief reads 1 rather than 1.0."""
    return int(value) if value == int(value) else value


def _length_range(texts: list[str], fallback: tuple[int, int]) -> tuple[int, int] | None:
    """The length in characters to aim for, from the titles or descriptions the search showed.

    The scorer measures them, as it measures the draft's. With fewer than three
    to go by, None: the caller uses the general guide.
    """
    texts = [t for t in texts if t.strip()]
    if len(texts) < 3:
        return None
    low, high = count_range([float(n) for n in scorer.chars(texts)])
    return max(1, low), max(1, high)


def _meta_checks(pages: list[Source]) -> list[dict]:
    """The SEO title and meta description checks, with lengths from the main keyword's pages."""

    def length(check_id: str, kind: str, texts: list[str], guide: tuple[int, int], weight: int) -> dict:
        found = _length_range(texts, guide)
        low, high = found or guide
        # `general` tells the editor the range is the general guide, not the search results'.
        return {
            "id": check_id,
            "kind": kind,
            "min": low,
            "max": high,
            "weight": weight,
            **({} if found else {"general": True}),
        }

    return [
        {"id": "seo-title", "kind": "keyword_in_seo_title", "weight": SEO_TITLE_POINTS},
        length(
            "seo-title-length",
            "seo_title_length",
            [s.serp_title for s in pages],
            TITLE_GUIDE,
            SEO_TITLE_LENGTH_POINTS,
        ),
        {"id": "description", "kind": "keyword_in_description", "weight": DESCRIPTION_POINTS},
        length(
            "description-length",
            "description_length",
            [s.description for s in pages],
            DESCRIPTION_GUIDE,
            DESCRIPTION_LENGTH_POINTS,
        ),
    ]


def _thin(page: Page) -> bool:
    return page.visible_words > 0 and page.words < THIN_SHARE * page.visible_words


def _domain(url: str) -> str:
    return (urlsplit(url).hostname or "").removeprefix("www.")


def _slug(text: str, taken: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "term"
    slug, n = base, 2
    while slug in taken:
        slug, n = f"{base}-{n}", n + 1
    taken.add(slug)
    return slug


def _not_article(domain: str) -> bool:
    return domain in NOT_ARTICLES or any(domain.endswith("." + d) for d in NOT_ARTICLES)


def read_pages(
    sources: list[Source],
    progress: Callable[[str], None] = lambda _: None,
    wanted: int = PAGES_WANTED,
    taken: set[str] | None = None,
    still_wanted: Callable[[], None] = lambda: None,
    for_keyword: str = "",
) -> int:
    """Fetch and extract sources in rank order until enough are readable.

    Returns how many are readable. Safe to call again after adding sources:
    it carries on from what has already been read. When any source is marked
    as chosen, exactly the chosen ones are read and the usual rules are skipped.
    `taken` names sites already read for another keyword. `still_wanted` runs before
    any read that would be paid for, and raises to stop the build. `for_keyword` ends
    each progress message, where the pages are counted for one keyword of several.
    """
    picking = any(s.chosen for s in sources)
    to_read = sum(1 for s in sources if s.chosen and not s.excluded)
    seen_domains = {s.domain for s in sources if s.page is not None} | (taken or set())
    usable = sum(1 for s in sources if s.page is not None)
    fetches = sum(1 for s in sources if s.fetched)
    for at, src in enumerate(sources):
        if src.excluded or src.page is not None:
            continue
        if picking:
            if not src.chosen:
                src.excluded = "Not chosen"
                continue
        elif usable >= wanted or fetches >= MAX_FETCHES:
            src.excluded = "Not needed: enough pages were read"
            continue
        elif _not_article(src.domain):
            src.excluded = NOT_AN_ARTICLE
            continue
        elif src.domain in seen_domains:
            src.excluded = SAME_SITE
            continue
        if picking:
            place = f"page {fetches + 1} of {to_read}"
        else:
            # A page that cannot be read is made up for by the next, so what is counted is the
            # pages the brief will have, and never more than the results left can give.
            left = _could_read(sources[at:], seen_domains)
            place = f"page {usable + 1} of {min(wanted, usable + min(left, MAX_FETCHES - fetches))}"
        progress(f"Reading {src.domain}, {place}{for_keyword}")
        src.fetched = True
        fetches += 1
        got = fetch(
            src.url,
            usable=lambda html, _url, u=src.url: extract(html, u).words >= MIN_WORDS,
            before_paying=still_wanted,
            strict=src.added,
        )
        if got.html is None:
            src.excluded = f"Could not be read ({got.error or 'unknown error'})"
            continue
        src.page = extract(got.html, src.url)
        if src.page.words < MIN_WORDS:
            src.excluded, src.page = "Too little readable text", None
            continue
        if not src.title:
            src.title = src.page.title
        if src.added:
            # No search described it, so its own score goes by what the page says of itself.
            src.serp_title, src.description = shown_texts(got.html)
        seen_domains.add(src.domain)
        usable += 1
    return usable


def _could_read(sources: list[Source], seen_domains: set[str]) -> int:
    """How many of these a build would still try: articles not left out, one from each site."""
    return len(
        {s.domain for s in sources if not s.excluded and s.page is None and not _not_article(s.domain)}
        - seen_domains
    )


def _sources(found: serp.Serp, known: set[str], keyword: str) -> list[Source]:
    return [
        Source(
            r.rank,
            r.url,
            r.title,
            r.domain,
            excluded=UNRESOLVED if r.unresolved else None,
            keyword=keyword,
            serp_title=r.title,
            description=r.description,
        )
        for r in found.results
        if r.url not in known
    ]


def _keywords(keyword: str, also: list[str] | None) -> list[str]:
    """The main keyword, then the "also cover" keywords, tidied and without repeats."""
    keyword = " ".join(keyword.split())
    if not keyword:
        raise BuildError("Enter a keyword")
    return [keyword, *terms.clean_also(also, keyword)]


def _search_all(
    keywords: list[str],
    country: str,
    language: str,
    device: str,
    still_wanted: Callable[[], None] = lambda: None,
    on_failure: Callable[[], None] = lambda: None,
    main_first: bool = True,
) -> list[serp.Serp]:
    """One search per keyword, side by side: each takes a minute or more when it is not cached.
    The first is the main keyword, unless `main_first` is off.

    A search starts only once there is room for it and `still_wanted` has passed, so a
    brief deleted part way through pays for no search not already under way.
    """
    at_once = min(SEARCHES_AT_ONCE, len(keywords))
    found: dict[int, serp.Serp] = {}
    running: dict[Future[serp.Serp], int] = {}
    left = iter(range(len(keywords)))
    stopped = threading.Event()

    def stop() -> None:
        stopped.set()
        on_failure()

    def search_wanted() -> None:
        # Another search failing stops this one paying, as well as a deleted brief.
        if stopped.is_set():
            raise _Failed
        still_wanted()
        # The check above can wait on the database while another search fails.
        if stopped.is_set():
            raise _Failed

    first_failure: list[tuple[int, BaseException]] = []
    noting = threading.Lock()

    def search_one(i: int) -> serp.Serp:
        try:
            return serp.search(
                keywords[i],
                country,
                language,
                device,
                depth=FIRST_DEPTH,
                # Only the main keyword's AI Overview goes into the brief.
                ai_overview=main_first and i == 0,
                before_paying=search_wanted,
            )
        except BaseException as e:
            # Noted, then said by the search itself, before the build hears
            # of it, so nothing more is paid for in the meantime, and the
            # build reports this failure, not a search it stopped.
            if not isinstance(e, _Failed):
                with noting:
                    if not first_failure:
                        first_failure.append((i, e))
            stop()
            raise

    with ThreadPoolExecutor(max_workers=at_once) as pool:

        def start_next() -> None:
            i = next(left, None)
            if i is None or stopped.is_set():
                return  # a search has failed: the loop below raises it
            try:
                search_wanted()
            except _Failed:
                return  # a search has failed: the loop below reports it
            except BaseException:
                # Said before the running searches are waited for.
                stop()
                raise
            running[pool.submit(meter.carry(search_one), i)] = i

        for _ in range(at_once):
            start_next()
        while running:
            done, _ = wait(running, return_when=FIRST_COMPLETED)
            # Every finished search is looked at before another starts: a
            # failure among them stops the build, whatever order they come in.
            # A search stopped because another failed says less than the
            # failure itself, which is the one raised.
            failures: list[tuple[int, BaseException]] = []
            for job in sorted(done, key=running.__getitem__):
                i = running.pop(job)
                try:
                    found[i] = job.result()
                except BaseException as e:  # noqa: BLE001 - raised below
                    failures.append((i, e))
            if failures:
                stop()
                failures.sort(key=lambda f: isinstance(f[1], _Failed))
                with noting:
                    i, e = first_failure[0] if first_failure else failures[0]
                if isinstance(e, serp.SerpError):
                    k = keywords[i]
                    raise BuildError(str(e) if main_first and i == 0 else f'{e} (searching for "{k}")') from e
                raise e
            for _ in done:
                start_next()
    return [found[i] for i in range(len(keywords))]


def pages_read(brief: dict) -> list[str]:
    """The addresses of the pages a built brief was made from."""
    return [c["url"] for c in brief["competitors"] if c["excluded"] is None]


def _searched_before(
    keywords: list[str], country: str, language: str, device: str, saved: dict
) -> tuple[list[serp.Serp], bool]:
    """Each keyword's results without searching: from the cache, or as the built brief lists them.

    Also says whether the main keyword's had to come from the brief.
    """
    # A brief built from addresses had no search, and so no titles or descriptions as Google shows them.
    searched = any(c.get("description") for c in saved["competitors"])
    found: list[serp.Serp] = []
    from_brief = False
    for i, k in enumerate(keywords):
        kept = None
        with contextlib.suppress(serp.SerpError):
            kept = serp.search(k, country, language, device, depth=FIRST_DEPTH, cache_only=True)
        if kept is None:
            from_brief = from_brief or i == 0
            results = [
                serp.SerpResult(
                    c["rank"],
                    c["url"],
                    c["domain"],
                    c["title"] if searched else "",
                    c.get("description", ""),
                    unresolved=c["excluded"] == UNRESOLVED,
                )
                for c in saved["competitors"]
                # A page the person added by address was never a search result.
                if c.get("keyword", keywords[0]) == k and not c.get("added")
            ]
            questions = saved.get("questions", []) if i == 0 else []
            kept = serp.Serp(k, country, language, device, results, questions, [], cached=True)
        found.append(kept)
    return found, from_brief


def _gather(keywords: list[str], found: list[serp.Serp]) -> list[Source]:
    """Every search's results as one list, main keyword first.

    A page is listed once, under the first keyword that found it.
    """
    sources: list[Source] = []
    for k, serp_ in zip(keywords, found, strict=True):
        sources += _sources(serp_, {s.url for s in sources}, k)
    return sources


def _read_extra(
    sources: list[Source],
    keyword: str,
    results: list[str],
    progress: Callable[[str], None],
    still_wanted: Callable[[], None] = lambda: None,
) -> None:
    """Read an "also cover" keyword's pages.

    Pages already read for an earlier keyword count toward its share.
    """
    by_url = {s.url: s for s in sources}
    shared = sum(1 for u in results if by_url[u].page is not None)
    read_pages(
        [s for s in sources if s.keyword == keyword],
        progress,
        wanted=max(0, EXTRA_PAGES_WANTED - shared),
        taken={s.domain for s in sources if s.page is not None},
        still_wanted=still_wanted,
        for_keyword=f" for “{keyword}”",
    )


@dataclass
class Found:
    """What the search step alone gives: the results to pick from, and what else could be searched."""

    pages: list[dict]
    # The main keyword's related searches, without any the brief already covers.
    related: list[str]


def find_pages(
    keyword: str,
    country: str = "AU",
    language: str = "en",
    device: str = "desktop",
    also: list[str] | None = None,
    still_wanted: Callable[[], None] = lambda: None,
) -> Found:
    """The search step on its own: each keyword's results, and which of them a build would read by default."""
    keywords = _keywords(keyword, also)
    found = _search_all(keywords, country, language, device, still_wanted)
    related = [r for r in terms.clean_also(found[0].related, keywords[0]) if r not in keywords]
    return Found(_offer(keywords, found, [], keywords[0]), related)


def find_more_pages(
    more: list[str],
    before: list[dict],
    country: str,
    language: str,
    device: str,
    still_wanted: Callable[[], None] = lambda: None,
) -> list[dict]:
    """The results of more "also cover" keywords, to list after those the search step gave `before`.

    Only these are searched, so nothing already found is bought again or changes."""
    found = _search_all(more, country, language, device, still_wanted, main_first=False)
    return _offer(more, found, before)


def _offer(
    keywords: list[str], found_all: list[serp.Serp], before: list[dict], main: str | None = None
) -> list[dict]:
    """Each keyword's results as rows to pick from, given the rows listed `before` them."""
    out: list[dict] = []
    first_under: dict[str, str] = {}
    for f in before:
        first_under.setdefault(f["url"], f["keyword"])
    suggested = {f["url"] for f in before if f["suggested"]}
    seen = {f["domain"] for f in before if f["note"] is None}
    for k, found in zip(keywords, found_all, strict=True):
        wanted = PAGES_WANTED if k == main else EXTRA_PAGES_WANTED
        left = wanted - sum(1 for r in found.results if r.url in suggested)
        for r in found.results:
            note = None
            if r.unresolved:
                note = UNRESOLVED
            elif r.url in first_under:
                note = f'Already listed under "{first_under[r.url]}"'
            elif _not_article(r.domain):
                note = NOT_AN_ARTICLE
            elif r.domain in seen:
                note = SAME_SITE
            suggest = note is None and left > 0
            if note is None:
                seen.add(r.domain)
            if suggest:
                suggested.add(r.url)
                left -= 1
            out.append(
                {
                    "keyword": k,
                    "rank": r.rank,
                    "url": r.url,
                    "domain": r.domain,
                    "title": r.title,
                    "note": note,
                    "suggested": suggest,
                    "choosable": not r.unresolved and r.url not in first_under,
                }
            )
            first_under.setdefault(r.url, k)
    return out


def leave_out(brief: dict, off: list[str]) -> dict:
    """Set the named terms aside, in place, and bring back any no longer named.

    A term set aside moves from `terms` to `off`, so the scorer never sees it,
    and remembers its place in the list so it can go back where it was.
    """
    held = {t["at"]: t for t in brief.get("off", [])}
    kept = iter(brief["terms"])
    full = [held[i] if i in held else next(kept) for i in range(len(brief["terms"]) + len(held))]
    names = set(off)
    brief["terms"] = [{k: v for k, v in t.items() if k != "at"} for t in full if t["term"] not in names]
    aside = [{**t, "at": i} for i, t in enumerate(full) if t["term"] in names]
    brief.pop("off", None)
    if aside:
        brief["off"] = aside
    return brief


class _Failed(Exception):
    """The build failed, so no more of its AI answers are bought."""


def build(
    keyword: str,
    country: str = "AU",
    language: str = "en",
    device: str = "desktop",
    urls: list[str] | None = None,
    weights: dict[str, float] | None = None,
    term_limit: int = 60,
    progress: Callable[[str], None] = lambda _: None,
    only: list[str] | None = None,
    also: list[str] | None = None,
    add: list[str] | None = None,
    off: list[str] | None = None,
    still_wanted: Callable[[], None] = lambda: None,
    given_answers: answers.Asked | None = None,
    use_google: bool = True,
    saved: dict | None = None,
    added: list[str] | None = None,
) -> dict:
    """Build a brief.

    `still_wanted` runs before each search and each paid page read, and raises to
    stop the build: the brief may have been deleted since it began.

    Terms in `add` are kept as terms without a search of their own. Terms
    named in `off` are chosen as usual, then set aside (see `leave_out`).

    With `urls`, skip the search and read those pages. With `only`, search as
    usual but read only those results. `added` are addresses typed in by a person:
    listed after the results, and read when `only` has them too. Each keyword in `also` gets its own
    search, its pages join the brief, and it is kept as a term.

    AI engines are asked the main keyword while the pages are read, and stop
    being asked as soon as the build fails. `given_answers` stands in for them,
    so nothing is asked (the sample brief uses it). `use_google` off leaves Google's
    language data out even with a key set, for the same reason.

    `saved` is the brief as it was built, for a change to its terms: nothing is searched for
    again. A search that is not in the cache is taken from that brief, and when the main
    keyword's is not, so are the AI answers. Give `only` with it.
    """
    main = _keywords(keyword, also)[0]
    if urls is None and country not in serp.LOCATIONS:
        # The search would refuse it: say so before any answer is bought.
        raise BuildError(f"Unsupported country: {country}")
    searched: list[serp.Serp] | None = None
    if saved is not None:
        searched, from_brief = _searched_before(_keywords(keyword, also), country, language, device, saved)
        if from_brief:
            ai = saved.get("ai", {})
            given_answers = answers.Asked(ai.get("samples", []), ai.get("failed", []), ai.get("cost", 0.0))
    failed = threading.Event()

    def answers_wanted() -> None:
        if failed.is_set():
            raise _Failed
        try:
            still_wanted()
        except BaseException:
            # The other answers stop too, not only this one.
            failed.set()
            raise
        # The check above can wait on the database while a search fails.
        if failed.is_set():
            raise _Failed

    asking: Future[answers.Asked] = Future()
    if given_answers is not None:
        asking.set_result(given_answers)
    else:
        # The answers take as long as the slowest engine, so they are asked for
        # first and collected once the pages are read. Each is cached as it comes.
        background = ThreadPoolExecutor(max_workers=1)
        asking = background.submit(meter.carry(answers.ask), main, country, language, device, answers_wanted)
        background.shutdown(wait=False)
    try:
        return _build(
            keyword,
            country,
            language,
            device,
            urls,
            weights,
            term_limit,
            progress,
            only,
            also,
            add,
            off,
            still_wanted,
            asking=asking,
            on_failure=failed.set,
            use_google=use_google,
            searched=searched,
            added=added,
        )
    except BaseException:
        failed.set()
        raise


def _build(
    keyword: str,
    country: str = "AU",
    language: str = "en",
    device: str = "desktop",
    urls: list[str] | None = None,
    weights: dict[str, float] | None = None,
    term_limit: int = 60,
    progress: Callable[[str], None] = lambda _: None,
    only: list[str] | None = None,
    also: list[str] | None = None,
    add: list[str] | None = None,
    off: list[str] | None = None,
    still_wanted: Callable[[], None] = lambda: None,
    *,
    asking: Future[answers.Asked],
    on_failure: Callable[[], None] = lambda: None,
    use_google: bool = True,
    searched: list[serp.Serp] | None = None,
    added: list[str] | None = None,
) -> dict:
    """The build itself. `asking` gives the AI answers, asked for by `build`."""
    keywords = _keywords(keyword, also)
    keyword, also = keywords[0], keywords[1:]
    questions: list[str] = []
    overview: dict | None = None
    if urls:
        sources = [Source(i + 1, u, "", _domain(u), keyword=keyword) for i, u in enumerate(urls)]
        read_pages(sources, progress, still_wanted=still_wanted)
    else:
        if searched is None:
            progress("Searching" if not also else f"Searching for {len(keywords)} keywords")
            found = _search_all(keywords, country, language, device, still_wanted, on_failure)
        else:
            found = searched
        sources = _gather(keywords, found)
        questions = list(dict.fromkeys(q for f in found for q in f.questions))
        overview = found[0].ai_overview
        if only:
            # The searches are the ones the person chose from, served from the
            # cache. A page they no longer list is still read, after the others.
            for s in sources:
                s.chosen = s.url in only and not s.excluded
            listed = {s.url for s in sources}
            typed = [u for u in dict.fromkeys(added or []) if u not in listed]
            missing = [u for u in dict.fromkeys(only) if u not in listed and u not in typed]
            if missing:
                # A page chosen from deeper down the results was found by the
                # deeper search. Its cached copy keeps the page's rank, title
                # and description; a rebuild never pays for it again.
                deeper = serp.search(keyword, country, language, device, depth=DEEPER_DEPTH, cache_only=True)
                if deeper is not None:
                    more = [s for s in _sources(deeper, listed, keyword) if s.url in missing]
                    for s in more:
                        s.chosen = not s.excluded
                    sources += more
                    missing = [u for u in missing if u not in {s.url for s in more}]
            sources += [
                Source(
                    0 if u in typed else len(found[0].results) + i + 1,
                    u,
                    "",
                    _domain(u),
                    chosen=u in only,
                    keyword=keyword,
                    added=u in typed,
                )
                for i, u in enumerate([*missing, *typed])
            ]
            read_pages(sources, progress, still_wanted=still_wanted)
        else:
            main = [s for s in sources if s.keyword == keyword]
            named = f" for “{keyword}”" if also else ""
            if read_pages(main, progress, still_wanted=still_wanted, for_keyword=named) < DEEPER_BELOW:
                progress("Searching further down the results")
                still_wanted()
                try:
                    deeper = serp.search(
                        keyword, country, language, device, depth=DEEPER_DEPTH, before_paying=still_wanted
                    )
                except serp.SerpError:
                    deeper = None  # Build from what was read; too few pages still fails below.
                if deeper is not None:
                    more = _sources(deeper, {s.url for s in sources}, keyword)
                    sources += more
                    read_pages(main + more, progress, still_wanted=still_wanted, for_keyword=named)
            for k, f in zip(also, found[1:], strict=True):
                _read_extra(
                    sources, k, [r.url for r in f.results if not r.unresolved], progress, still_wanted
                )
    used = [s for s in sources if s.page is not None]
    # The main keyword's own pages set the length and structure to aim for.
    main_pages = [i for i, s in enumerate(used) if s.keyword == keyword]
    if len(main_pages) < 3 and not only:
        raise TooFewPages(
            f"Only {len(main_pages)} of the ranking pages could be read. A brief needs at least 3."
        )
    if len(used) < 3:
        # An added page is one the person can fix or swap, so say what was wrong with it.
        unread = "".join(f" {s.url}: {s.excluded}." for s in sources if s.added and s.chosen and s.excluded)
        which = "chosen pages" if only else "ranking pages"
        raise TooFewPages(
            f"Only {len(used)} of the {which} could be read. A brief needs at least 3.{unread}",
            {s.url: s.excluded for s in sources if only and s.chosen and s.excluded},
        )

    pages = [s.page for s in used]
    google = None
    if use_google and nlp.ready(language):
        progress("Reading Google's language data")
        google = nlp.ask(pages, still_wanted)
    progress("Choosing terms")
    looked = terms.Looked()
    chosen = terms.choose(
        pages,
        [s.url for s in used],
        keyword,
        limit=term_limit,
        also=also,
        add=add,
        google=google.words if google else None,
        looked=looked,
    )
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
    main_words = [float(words[i]) for i in main_pages] or [float(w) for w in words]
    typical = quantile(main_words, 0.5)

    # The scorer has the last word on what counts as a use. A term it finds on too few
    # pages is not kept, and is left out before the rest are weighed and ranked.
    # A term the person asked for is kept even when no page uses it.
    # So are the keyword and the longest part of a long one.
    found_on = [sum(1 for page in counts if page[i] > 0) for i in range(len(chosen))]
    shared = min(3, len(pages))

    def asked_for(c: terms.Chosen) -> bool:
        return c.added or c.keyword or c.keyword_part

    kept = [
        i
        for i, c in enumerate(chosen)
        if asked_for(c) or found_on[i] >= (terms.LONG_TAIL_PAGES if c.long_tail else shared)
    ]

    # Weights follow TF-IDF (docs/decisions/0075), as a share of the highest among the
    # keyword and the terms the pages share. A term someone typed in that the pages do
    # not share cannot set the top, so adding one never moves the others' weights.
    frequency = [terms.tf([page[i] for page in counts], words) for i in range(len(chosen))]
    tfidf = [f * c.idf for f, c in zip(frequency, chosen, strict=True)]
    top_tfidf = max(
        (
            tfidf[i]
            for i in kept
            if chosen[i].keyword or chosen[i].keyword_part or (chosen[i].from_pages and found_on[i] >= shared)
        ),
        default=0.0,
    )

    # Terms merged across spellings gained uses after they were ranked, so the terms
    # from the pages are put in order again. Asked-for terms stay first, the long tail last.
    def place(i: int) -> tuple[int, float]:
        c = chosen[i]
        if asked_for(c):
            return (0, 0.0)
        return (2, 0.0) if c.long_tail else (1, -tfidf[i])

    taken: set[str] = set()
    out_terms = []
    n_terms = sum(1 for i in kept if not chosen[i].long_tail)
    for rank, t_i in enumerate(sorted(kept, key=place)):
        c = chosen[t_i]
        uses = [counts[d][t_i] for d in range(len(pages))]
        scaled = sorted(u * (typical / w) ** LENGTH_NORM for u, w in zip(uses, words, strict=True) if u > 0)
        # The keyword's range starts at once: few pages repeat it word for word.
        low = 1 if c.keyword else max(1, round(quantile(scaled, 0.25)))
        # The top of the range is the second-highest page, so one heavy user
        # cannot set it and most ranking pages are not flagged as overusing.
        # With no page to go by, the range is once or twice.
        top = scaled[-2] if len(scaled) >= 3 else scaled[-1] if scaled else 2
        high = max(low, round(top))
        rank_share = rank / max(1, n_terms)
        used_by = found_on[t_i]
        in_headings = sum(1 for d in range(len(pages)) if heading_counts[d][t_i] > 0)
        signals = c.signals
        share = min(1.0, tfidf[t_i] / top_tfidf) if top_tfidf else 0.0
        if c.counted_later:
            # Use the scorer's counts when candidate evidence is missing or
            # split across spellings, so the reasons match the uses.
            signals = {**signals, "prevalence": used_by / len(pages), "headings": in_headings / len(pages)}
        if c.long_tail:
            tier = "longtail"
        elif c.keyword or c.keyword_part:
            tier = "essential"
        else:
            tier = "essential" if rank_share < 0.25 else "important" if rank_share < 0.65 else "nice"
        out_terms.append(
            {
                "id": _slug(c.term, taken),
                "term": c.term,
                "variants": c.variants,
                "tier": tier,
                # Long-tail terms sit at the lowest weight whatever their TF-IDF.
                "weight": MIN_WEIGHT
                if c.long_tail
                else max(
                    ADDED_WEIGHT if asked_for(c) else 0.0,
                    round(MIN_WEIGHT + 2.5 * math.sqrt(share), 1),
                ),
                "min": low,
                "max": high,
                "uses": uses,
                "usedBy": used_by,
                "inHeadings": in_headings,
                "signals": {k: round(v, 3) for k, v in signals.items()},
                "tfidf": {
                    "tf": round(frequency[t_i], 6),
                    "idf": round(c.idf, 2),
                    "share": round(share, 3),
                },
                **({"added": True} if c.added else {}),
            }
        )

    # Evidence only: the words let go, and why (docs/decisions/0102).
    # A term dropped just above needs no reason: it is on too few pages to be listed.
    dropped = terms.left_out(looked, [chosen[i] for i in kept], pages, google.words if google else None)

    structure_from = main_pages or list(range(len(pages)))
    shapes = scorer.shapes(docs)
    terms_in_heads = [
        float(sum(1 for t_i in range(len(chosen)) if heading_counts[d][t_i] > 0)) for d in structure_from
    ]

    def ranged(check_id: str, kind: str, what: str) -> dict:
        low, high = count_range([float(shapes[d][what]) for d in structure_from])
        return {"id": check_id, "kind": kind, "min": low, "max": high}

    checks = [
        {"id": "intro", "kind": "keyword_in_intro"},
        ranged("subheadings", "subheading_range", "subheadings"),
        {
            "id": "heading-terms",
            "kind": "terms_in_subheadings",
            "min": max(1, min(8, round(quantile(terms_in_heads, 0.25)))),
        },
        ranged("paragraphs", "paragraph_range", "paragraphs"),
        ranged("images", "image_range", "images"),
    ]
    # A range of nought to nought asks for nothing a writer can act on: when
    # the ranking pages have no images to speak of, images are not checked.
    checks = [c for c in checks if c.get("max", 1) > 0]
    # The title is the strongest placement in the draft, so it counts as much
    # as the other checks on the draft together. See docs/decisions/0016.
    for c in checks:
        c["weight"] = _points(BODY_POINTS / len(checks))
    checks.insert(0, {"id": "title", "kind": "keyword_in_title", "weight": TITLE_POINTS})
    # Only the main keyword's results set the lengths: with fewer than three,
    # the general guides (decision 0029), never another keyword's results.
    # Lengths are what the search results show, so an added page has none to give.
    checks += _meta_checks([used[d] for d in main_pages if not used[d].added])
    # How long the pages' sentences run. Measured by the scorer, never scored.
    # Only the main keyword's pages set it: with none of those, there is no guide.
    measured = scorer.readings(docs)
    guide = reading_guide([measured[d] for d in main_pages], reads_english(language))
    brief = {
        "schema": SCHEMA_VERSION,
        "builder": BUILDER_VERSION,
        "keyword": keyword,
        "keywordTokens": terms.keyword_tokens(keyword),
        "locale": {"country": country, "language": language, "device": device},
        "fetchedAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "weights": weights or DEFAULT_WEIGHTS,
        "terms": out_terms,
        "checks": checks,
        "words": {
            "min": round(quantile(main_words, 0.25)),
            "max": round(quantile(main_words, 0.75)),
            "median": round(typical),
        },
        "competitors": [],
        "questions": questions,
        **({"also": also} if also else {}),
        **({"reading": guide} if guide else {}),
        "dropped": dropped,
    }
    brief["competitors"] = [
        {
            "rank": s.rank,
            "url": s.url,
            "domain": s.domain,
            "title": s.title or (s.page.title if s.page else ""),
            **({"description": s.description} if s.description and not s.added else {}),
            "words": 0,
            "subheadings": s.page.subheadings if s.page else 0,
            "paragraphs": 0,
            "images": 0,
            "excluded": s.excluded,
            "score": None,
            # The extractor kept a small share of the words on the page: its
            # terms and counts may be missing much of what the page says.
            **({"thin": True} if s.page is not None and _thin(s.page) else {}),
            **({"keyword": s.keyword} if also else {}),
            **({"added": True} if s.added else {}),
        }
        for s in sources
    ]
    progress("Collecting AI answers")
    asked = asking.result()
    # AI Mode before the engines, so samples always come in the same order.
    failed = list(asked.failed)
    try:
        first = [s for s in [answers.overview_sample(overview)] if s]
    except Exception as e:  # noqa: BLE001 - an odd overview must not cost the person their brief
        first = []
        failed.insert(0, {"id": "ai_overview", "error": f"Unreadable answer: {type(e).__name__}"})
    # Answers taken from a built brief can hold its overview, which stays first.
    samples = first + sorted(asked.samples, key=lambda s: {"ai_overview": 0, "ai_mode": 1}.get(s["id"], 2))
    # Evidence for the AI search score. Nothing scores against it yet.
    brief["ai"] = answers.summary(samples, failed, keyword, asked.cost, country, asked.unanswered)
    if google:
        # Words, or why there are none. A brief built without a key says nothing of Google.
        brief["google"] = (
            {"error": google.error}
            if google.words is None
            else nlp.summary(google.words, out_terms, len(pages))
        )
    # Before the pages are scored, so their scores are against the terms in force.
    leave_out(brief, off or [])
    # `uses` lists follow the order of the pages that were read.
    progress("Scoring the ranking pages")
    read = [(c, s) for c, s in zip(brief["competitors"], sources, strict=True) if c["excluded"] is None]
    for (comp, src), page, w, shape, m in zip(read, pages, words, shapes, measured, strict=True):
        comp["words"] = w
        comp["paragraphs"], comp["images"] = shape["paragraphs"], shape["images"]
        # Evidence for the readability guide. Nothing reads these to score.
        comp["reading"] = {
            "sentences": m["sentences"],
            "average": half_up(10 * m["average"]) / 10,
            "long": half_up(100 * m["long"] / m["sentences"]) if m["sentences"] else 0,
            **({"grade": half_up(m["grade"])} if reads_english(brief["locale"]["language"]) else {}),
        }
        # Evidence for the outline view. Nothing reads these to score.
        comp["headings"] = page.outline
        # Scored with what the search showed for it, as a draft is with its fields.
        comp["score"] = scorer.score_blocks(brief, page.blocks, src.serp_title, src.description)["score"]
    return brief
