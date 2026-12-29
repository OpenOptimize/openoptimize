"""Choose candidate terms from the ranking pages and weigh them.

The method and its sources are in docs/methodology. In short: a term must be
used by several of the pages (consensus), must be more particular to this
topic than to English in general (specificity), and is weighed by TF-IDF: how
often the pages use it, against how rare it is in English in general. Nothing
here is random.
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

import spacy

from . import nlp, scorer
from .extract import Page

MAX_N = 4
# A phrase needs at least one word this much more common on these pages than
# in everyday English.
MIN_SPECIFICITY = 0.4
# Single words must clear a higher bar, and verbs and adjectives higher still:
# "need", "add" and "ready" are everywhere in how-to writing without being topics.
MIN_SINGLE_NOUN = 0.45
MIN_SINGLE_OTHER = 0.65
# Everyday nouns ("type", "price", "property") are over-used on any page of a
# given kind, so a single one needs a stronger case than a rarer word does.
EVERYDAY_PER_MILLION = 22.0
MIN_SINGLE_EVERYDAY = 0.65
# A phrase usually followed by another noun is the front of a longer name
# ("maintaining a sourdough ..."), not a term of its own.
MAX_CONTINUED = 0.6
MIN_SAME_NEIGHBOUR = 0.5
# A phrase that adds an everyday word to a stronger term is kept when that
# word is mostly used in this phrase ("paper wasp"), and dropped when the word
# turns up everywhere ("large nest").
MIN_SET_PHRASE = 0.5
# A single word must be used on its own, outside the longer terms that
# contain it, at least this share of the time.
MIN_ALONE = 0.3
# Long tail: phrases that only two pages use. Listed after the main terms, at
# the lowest weight, so they prompt without steering the score.
LONG_TAIL_PAGES = 2
LONG_TAIL_LIMIT = 20
# A dropped word is kept, with its reason, when the scorer finds it on this many pages.
LEFT_OUT_PAGES = 3
# A word Google recognises is added when it finds the word on this many pages.
GOOGLE_PAGES = 3
# Per-page cap on counted uses, so one page that repeats a word cannot carry it.
PAGE_CAP = 10
NOTIONAL_PAGE_WORDS = 1500
HEAD_POS = {"NOUN", "PROPN"}
LEAD_POS = {"NOUN", "PROPN", "ADJ"}
SINGLE_POS = {"NOUN", "PROPN", "VERB", "ADJ"}
FIRST_POS = {"NOUN", "PROPN", "ADJ", "NUM"}
MIDDLE_POS = {"NOUN", "PROPN", "ADJ", "ADP", "DET", "CCONJ", "PART", "NUM", "VERB"}
# Words spaCy lists as stop words that are ordinary first words of a name.
PLAIN_ADJECTIVES = {"whole", "full", "top", "bottom", "front", "back", "side", "empty"}
FUNCTION_POS = {"ADP", "DET", "CCONJ", "PART"}
# The tagger reads many "-ing" and "-ed" words as verbs when they name a thing
# ("floor sanding", "pipe relining") or describe one ("existing pipe",
# "damaged pipes"). How a word is used across all the pages settles it:
# - an "-ing" word that mostly follows a noun with no object after it is the
#   end of a name;
# - an "-ing" or "-ed" word that mostly sits right before a noun describes it.
# Each needs this many uses before the pages are trusted to say so.
MIN_PARTICIPLE_USES = 3
MIN_NAME_ENDING = 0.4
MIN_DESCRIBING = 0.6
# "-ing" and "-ed" words that work as prepositions: "including GST" is not a name.
PREPOSITIONAL = {
    "according",
    "concerning",
    "considering",
    "depending",
    "excluding",
    "following",
    "including",
    "regarding",
}
OBJECT_POS = {"DET", "PRON", "NUM"}
# A phrase from the pieces-of-a-longer-name rule is kept when more than this
# share of the pages use it on its own ("hot water" beside "hot water system").
MIN_ALONE_PAGES = 0.5
# The longest part of a keyword over four words is kept when this many pages use it.
MIN_PART_PAGES = 3
_WORDLIKE = re.compile(r"^[a-z0-9][a-z0-9'’-]*$")


@lru_cache(maxsize=1)
def _nlp():
    return spacy.load("en_core_web_sm", disable=["parser", "ner"])


@lru_cache(maxsize=1)
def _places() -> frozenset[str]:
    """Place names that say where a page's business is, not what the topic is."""
    path = Path(__file__).parent / "data" / "places.txt"
    lines = (line.strip() for line in path.read_text(encoding="utf-8").splitlines())
    return frozenset(line for line in lines if line and not line.startswith("#"))


@lru_cache(maxsize=1)
def _background() -> tuple[dict[str, float], float]:
    """Word -> uses per million in general English, and the rate assumed for unlisted words."""
    path = Path(__file__).parent / "data" / "en_1grams.tsv"
    lines = path.read_text("utf-8").splitlines()
    total = float(lines[0].split("\t")[1])
    table: dict[str, float] = {}
    for line in lines[1:]:
        word, freq = line.split("\t")
        table[word] = table.get(word, 0.0) + float(freq) * 1e6 / total
    return table, min(table.values()) / 2


@dataclass
class Tok:
    text: str
    lemma: str
    pos: str
    stop: bool
    joined: bool = False  # hyphenated to the previous token ("all-purpose")
    describing: bool = False  # an "-ing" or "-ed" word re-read as describing the next word


@dataclass
class Candidate:
    key: tuple[str, ...]
    forms: Counter = field(default_factory=Counter)
    pages: dict[int, int] = field(default_factory=dict)  # page index -> uses
    heading_pages: set[int] = field(default_factory=set)
    pos: Counter = field(default_factory=Counter)
    uses: int = 0
    continued: int = 0  # uses followed directly by another noun
    following: Counter = field(default_factory=Counter)  # which nouns follow
    preceded: int = 0  # uses that directly follow a noun or adjective
    leading: Counter = field(default_factory=Counter)  # which ones
    alone_pages: set[int] = field(default_factory=set)  # pages with a use neither continued nor preceded
    linked: bool = False  # has a function word in the middle

    @property
    def df(self) -> int:
        return len(self.pages)


@dataclass
class Looked:
    """What `choose` looked at, and why it let each word go (decision 0102).

    Only ever written to while terms are chosen, so keeping it cannot change which are.
    """

    candidates: dict[tuple[str, ...], Candidate] = field(default_factory=dict)
    # Words that were never candidates on their own, by lemma, with how the pages write them.
    others: dict[str, Counter] = field(default_factory=lambda: defaultdict(Counter))
    why: dict[tuple[str, ...], str] = field(default_factory=dict)

    def drop(self, key: tuple[str, ...], why: str) -> None:
        """A word dropped for two reasons keeps the first."""
        self.why.setdefault(key, why)


def _tokens(doc) -> list[Tok | None]:
    """Tokens of one block, with None where a phrase must not continue."""
    out: list[Tok | None] = []
    hyphen = False
    for t in doc:
        if t.is_space:
            # A new line is a line break on the page: a phrase stops there, as it does in the scorer.
            if "\n" in t.text:
                out.append(None)
                hyphen = False
            continue
        text = t.text.lower()
        if t.is_punct or not _WORDLIKE.match(text):
            # Hyphens and apostrophes join words; any other punctuation ends a phrase.
            if text in ("-", "'", "’"):
                hyphen = text == "-" and bool(out) and out[-1] is not None
                continue
            out.append(None)
            hyphen = False
            continue
        lemma = t.lemma_.lower() if t.pos_ in ("NOUN", "VERB", "ADJ") else text
        # The lemmatiser sometimes strips a real word to a stub ("pest" read as
        # a superlative becomes "p"). A stub is never the dictionary form.
        if len(lemma) < 3 <= len(text):
            lemma = text
        out.append(Tok(text, lemma, t.pos_, t.is_stop, joined=hyphen))
        hyphen = False
    return out


def _spans(toks: list[Tok | None]):
    """Every 1 to 4 token span that has the shape of a term, with its neighbours."""
    n_toks = len(toks)
    for i in range(n_toks):
        first = toks[i]
        # A span never starts or ends inside a hyphenated compound.
        if first is None or first.joined:
            continue
        for n in range(1, MAX_N + 1):
            if i + n > n_toks:
                break
            span = toks[i : i + n]
            if any(t is None for t in span):
                break
            after = toks[i + n] if i + n < n_toks else None
            if after is not None and after.joined:
                continue
            before = toks[i - 1] if i > 0 else None
            if any(len(t.text) < 2 and not t.text.isdigit() for t in span):
                continue
            last = span[-1]
            if n == 1:
                # "damaged" on its own says nothing; "damaged pipes" does.
                if (
                    not first.describing
                    and first.pos in SINGLE_POS
                    and not first.stop
                    and len(first.text) >= 3
                    and not first.text.isdigit()
                ):
                    yield span, before, after
                continue
            compound = span[1].joined  # "all-purpose flour": the stop word is part of the name
            if last.stop or len(last.text) < 3 or last.pos not in HEAD_POS:
                continue
            verb_phrase = n == 3 and first.pos == "VERB" and span[1].pos == "ADP"  # "double in size"
            if not verb_phrase and (
                (first.stop and not compound and first.text not in PLAIN_ADJECTIVES)
                or first.pos not in FIRST_POS | ({"DET", "ADV", "PRON"} if compound else set())
            ):
                continue
            if any(t.pos not in MIDDLE_POS for t in span[1:-1]):
                continue
            # Four words only as a plain name ("gas hot water system"), never
            # with a joining word inside.
            if n == 4 and any(t.pos in FUNCTION_POS or t.pos == "VERB" for t in span[1:-1]):
                continue
            yield span, before, after


def keyword_tokens(keyword: str) -> list[str]:
    """Content words of the keyword, as written. Falls back to every word."""
    doc = _nlp()(keyword)
    words = [t.text.lower() for t in doc if not t.is_punct and not t.is_space]
    content = [t.text.lower() for t in doc if not t.is_punct and not t.is_space and not t.is_stop]
    return content or words


def _keyword_runs(keyword: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """The keyword's words in order, as written and as lemmas, to find a phrase inside it."""
    toks = [t for t in _nlp()(keyword.lower()) if not t.is_punct and not t.is_space]
    return tuple(t.text for t in toks), tuple(t.lemma_.lower() for t in toks)


def _within(key: tuple[str, ...], runs: tuple[tuple[str, ...], ...]) -> bool:
    return any(key == run or _contains(run, key) for run in runs)


def _keyword_lemmas(keyword: str) -> set[str]:
    return {t.lemma_.lower() for t in _nlp()(keyword) if not t.is_punct and not t.is_stop} | set(
        keyword_tokens(keyword)
    )


def collect(
    pages: list[Page], looked: Looked | None = None
) -> tuple[dict[tuple[str, ...], Candidate], list[Counter]]:
    """All candidate terms across the pages, and each page's word (lemma) counts."""
    nlp = _nlp()
    # Pass one: tag everything. The tagger makes mistakes on short text such
    # as headings ("starter" read as an adjective), so each word then takes
    # the part of speech and lemma it has most often across all the pages.
    tagged: list[list[tuple[dict, list[Tok | None]]]] = []
    votes: dict[str, Counter] = defaultdict(Counter)
    for page in pages:
        docs = nlp.pipe([b["text"] for b in page.blocks], batch_size=64)
        rows = []
        for block, doc in zip(page.blocks, docs, strict=True):
            toks = _tokens(doc)
            for t in toks:
                if t is not None:
                    votes[t.text][(t.pos, t.lemma)] += 1
            rows.append((block, toks))
        tagged.append(rows)
    majority = {text: min(v.items(), key=lambda kv: (-kv[1], kv[0]))[0] for text, v in votes.items()}

    for rows in tagged:
        for _, toks in rows:
            for t in toks:
                if t is not None:
                    t.pos, t.lemma = majority[t.text]
    _read_participles([toks for rows in tagged for _, toks in rows])

    cands: dict[tuple[str, ...], Candidate] = {}
    word_counts: list[Counter] = []
    for p_i, rows in enumerate(tagged):
        words: Counter = Counter()
        for block, toks in rows:
            for t in toks:
                if t is not None:
                    words[t.lemma] += 1
                    if (
                        looked is not None
                        and not t.stop
                        and len(t.text) > 1
                        and any(map(str.isalpha, t.text))
                    ):
                        looked.others[t.lemma][t.text] += 1
            heading = block["type"] in ("h1", "h2", "h3")
            for span, before, after in _spans(toks):
                key = tuple(t.lemma for t in span)
                c = cands.get(key)
                if c is None:
                    c = cands[key] = Candidate(key)
                c.forms[" ".join(t.text for t in span)] += 1
                c.pages[p_i] = c.pages.get(p_i, 0) + 1
                c.pos[span[-1].pos] += 1
                c.uses += 1
                c.linked = (
                    len(span) == 3
                    and span[1].pos in FUNCTION_POS
                    and not span[1].joined
                    and not span[2].joined
                )
                if after is not None and after.pos in HEAD_POS and not after.stop:
                    c.continued += 1
                    c.following[after.lemma] += 1
                if before is not None and before.pos in LEAD_POS and not before.stop:
                    c.preceded += 1
                    c.leading[before.lemma] += 1
                elif after is None or after.pos not in HEAD_POS or after.stop:
                    c.alone_pages.add(p_i)
                if heading:
                    c.heading_pages.add(p_i)
        word_counts.append(words)
    return cands, word_counts


def _read_participles(blocks: list[list[Tok | None]]) -> None:
    """Re-read "-ing" and "-ed" words the tagger called verbs, by how the pages use them.

    Changes the tokens in place: a name ending ("relining" after "pipe")
    becomes a noun, and a describing word ("existing" before "pipe") an
    adjective. Each keeps its own spelling as its lemma, so "existing pipe"
    is not folded into "exist".
    """
    uses: Counter = Counter()
    ending: Counter = Counter()
    describing: Counter = Counter()

    def around(toks: list[Tok | None], i: int) -> tuple[Tok | None, Tok | None]:
        return (toks[i - 1] if i > 0 else None), (toks[i + 1] if i + 1 < len(toks) else None)

    def ends_name(before: Tok | None, after: Tok | None) -> bool:
        # The noun in front of a name is singular ("pipe relining"). A plural
        # one is doing the verb ("wasps flying").
        noun_before = (
            before is not None
            and before.pos in HEAD_POS
            and not before.stop
            and (before.pos == "PROPN" or before.text == before.lemma)
        )
        return noun_before and (after is None or after.pos not in OBJECT_POS)

    def describes(after: Tok | None) -> bool:
        return after is not None and after.pos in HEAD_POS | {"ADJ"} and not after.joined

    def names_a_thing(toks: list[Tok | None], i: int) -> bool:
        # Other describing words may stand between it and the noun ("damaged old pipes").
        j = i + 1
        while j < len(toks) and toks[j] is not None and toks[j].pos == "ADJ" and not toks[j].joined:
            j += 1
        nxt = toks[j] if j < len(toks) else None
        return nxt is not None and nxt.pos in HEAD_POS

    def participle(t: Tok | None) -> bool:
        return (
            t is not None
            and t.pos == "VERB"
            and len(t.text) >= 5
            and t.text.endswith(("ing", "ed"))
            and t.text not in PREPOSITIONAL
        )

    for toks in blocks:
        for i, t in enumerate(toks):
            if not participle(t):
                continue
            before, after = around(toks, i)
            uses[t.text] += 1
            ending[t.text] += ends_name(before, after)
            describing[t.text] += describes(after)
    names = {
        w
        for w, n in uses.items()
        if n >= MIN_PARTICIPLE_USES and w.endswith("ing") and ending[w] >= MIN_NAME_ENDING * n
    }
    describers = {
        w for w, n in uses.items() if n >= MIN_PARTICIPLE_USES and describing[w] >= MIN_DESCRIBING * n
    }
    for toks in blocks:
        for i, t in enumerate(toks):
            if not participle(t):
                continue
            before, after = around(toks, i)
            if t.text in describers and names_a_thing(toks, i):
                t.pos, t.lemma, t.describing = "ADJ", t.text, True
            elif t.text in names and ends_name(before, after):
                t.pos, t.lemma = "NOUN", t.text


def _fold(cands: dict[tuple[str, ...], Candidate], key: tuple[str, ...], into: tuple[str, ...]) -> None:
    source, target = cands.pop(key), cands[into]
    target.forms.update(source.forms)
    for p, n in source.pages.items():
        target.pages[p] = target.pages.get(p, 0) + n
    target.heading_pages |= source.heading_pages
    target.pos.update(source.pos)
    target.uses += source.uses
    target.continued += source.continued
    target.following.update(source.following)
    target.preceded += source.preceded
    target.leading.update(source.leading)
    target.alone_pages |= source.alone_pages


def _singulars(word: str) -> list[str]:
    if len(word) < 4 or not word.endswith("s") or word.endswith("ss"):
        return []
    out = [word[:-1]]
    if word.endswith("ies"):
        out.append(word[:-3] + "y")
    elif word.endswith("es"):
        out.append(word[:-2])
    return out


def _merge_inflections(cands: dict[tuple[str, ...], Candidate]) -> None:
    """Fold "feeding" into "feed", and a plural the tagger left alone into its
    singular, when both are candidates, so they are one term.

    The tagger reads a capitalised heading word ("Repairs") as a name and
    keeps its plural, which would otherwise give "computer repair" and
    "computer repairs" as two terms.
    """
    for key in sorted(cands):
        if key not in cands:
            continue
        for last in _singulars(key[-1]):
            into = (*key[:-1], last)
            target = cands.get(into)
            if target is not None and target.pos.most_common(1)[0][0] in HEAD_POS:
                _fold(cands, key, into)
                break
    for key in sorted(cands):
        if len(key) != 1 or key not in cands:
            continue
        word = key[0]
        for suffix in ("ing", "ed"):
            if not word.endswith(suffix) or len(word) - len(suffix) < 3:
                continue
            stem = word[: -len(suffix)]
            for base in (stem, stem + "e", stem[:-1] if len(stem) > 3 and stem[-1] == stem[-2] else stem):
                if (base,) in cands and (base,) != key:
                    _fold(cands, key, (base,))
                    break
            if key not in cands:
                break


def specificity(word: str, fg_per_million: float) -> float:
    """0 to 1: how much more common a word is on these pages than in general
    English. A smoothed ratio of rates (Kilgarriff's "simple maths"), on a log
    scale, clipped. A ratio of 64 or more is fully specific."""
    table, floor = _background()
    bg = table.get(word, floor)
    ratio = (fg_per_million + 100.0) / (bg + 100.0)
    return max(0.0, min(1.0, math.log2(ratio) / 6.0))


def idf(words: Sequence[str]) -> float:
    """How rare a term is in general English: the natural log of one over the word's
    share of all words. A phrase takes the average of its words."""
    table, floor = _background()
    return sum(math.log(1e6 / table.get(w, floor)) for w in words) / len(words)


def tf(uses: Sequence[int], words: Sequence[int]) -> float:
    """How often the pages use a term: its share of each page's words, averaged over
    every page, so a page that never uses it counts as nought."""
    return sum(u / max(1, w) for u, w in zip(uses, words, strict=True)) / len(words)


def _is_fragment(c: Candidate) -> bool:
    """True for a piece of a longer name ("all purpose" from "all purpose flour").

    A term that usually sits next to another noun is a piece of something
    longer only when it is mostly the same neighbour. "Pest control" is
    followed by company, service, expert and so on, which makes it a term in
    its own right; "water system" nearly always follows "hot".
    """
    cut_end = (
        c.continued > MAX_CONTINUED * c.uses
        and max(c.following.values(), default=0) >= MIN_SAME_NEIGHBOUR * c.uses
    )
    cut_start = (
        len(c.key) > 1
        and c.preceded > MAX_CONTINUED * c.uses
        and max(c.leading.values(), default=0) >= MIN_SAME_NEIGHBOUR * c.uses
    )
    return cut_end or cut_start


def _contains(longer: tuple[str, ...], shorter: tuple[str, ...]) -> bool:
    n, m = len(longer), len(shorter)
    return n > m and any(longer[i : i + m] == shorter for i in range(n - m + 1))


def _brand_labels(urls: list[str]) -> list[str]:
    labels = []
    for url in urls:
        host = (urlsplit(url).hostname or "").removeprefix("www.")
        label = host.split(".")[0]
        if len(label) >= 5:
            labels.append(re.sub(r"[^a-z0-9]", "", label.lower()))
    return labels


@dataclass
class Chosen:
    key: tuple[str, ...]
    term: str
    variants: list[str]
    idf: float
    signals: dict[str, float]
    tfidf: float = 0.0  # set for the terms the pages share, to rank them
    from_pages: bool = False  # passed every test on the pages, whoever else asked for it
    long_tail: bool = False
    added: bool = False  # asked for by the person, not chosen from the pages
    keyword: bool = False  # the keyword: always kept
    keyword_part: bool = False  # the longest part of a keyword over four words: always kept
    # Candidate evidence is missing or split across spellings. Use the scorer's counts instead.
    counted_later: bool = False
    google: bool = False  # only here because Google recognises it (decision 0078)


def _without_repeats(
    scored: list[Chosen],
    kept: dict[tuple[str, ...], Candidate],
    word_totals: Counter,
    word_spec: Callable[[str], float],
    kw_lemmas: set[str],
    min_df: int,
    named: Collection[tuple[str, ...]] = (),
) -> dict[tuple[str, ...], Chosen]:
    """The terms left once pieces and padded versions of one another are taken out.

    Google reads each word in `named` as a thing of its own on enough pages, so one that is
    mostly used inside a phrase ("yeast" beside "wild yeast") is not a piece of it. It must
    still turn up outside its longer terms on enough pages, as every term must.
    """
    # Nested terms (C-value's idea): a shorter term survives only if enough
    # pages use it outside the longer terms that contain it.
    by_key = {s.key: s for s in scored}
    longer_of: dict[tuple[str, ...], list[tuple[str, ...]]] = defaultdict(list)
    for a in by_key:
        for b in by_key:
            if _contains(b, a):
                longer_of[a].append(b)
    for a, longers in longer_of.items():
        maximal = [b for b in longers if not any(_contains(x, b) for x in longers)]
        residual = sum(
            1 for p, n in kept[a].pages.items() if n > sum(kept[b].pages.get(p, 0) for b in maximal)
        )
        if residual < min_df:
            by_key.pop(a, None)
    # A single word that nearly always appears inside one phrase is covered by
    # it ("water" under "hot water"). One used widely on its own ("wasp") stays.
    phrases_with: dict[str, list[tuple[str, ...]]] = defaultdict(list)
    for k in kept:
        if len(k) > 1:
            for w in set(k):
                phrases_with[w].append(k)
    for a in [k for k in by_key if len(k) == 1 and k not in named]:
        around = phrases_with.get(a[0])
        if not around:
            continue
        alone = sum(
            max(0, n - max(kept[b].pages.get(p, 0) for b in around)) for p, n in kept[a].pages.items()
        )
        if alone < MIN_ALONE * kept[a].uses:
            by_key.pop(a)
    # And the other way: a longer phrase that only adds a filler word to a
    # stronger shorter term is that term again, not a new one.
    for b in list(by_key):
        for a in by_key:
            if _contains(b, a) and by_key[a].tfidf >= by_key[b].tfidf:
                extra = [w for w in b if w not in a and w not in _STOPISH]
                filler = all(word_spec(w) < MIN_SPECIFICITY and w not in kw_lemmas for w in extra)
                set_phrase = extra and all(
                    kept[b].uses >= MIN_SET_PHRASE * max(1, word_totals[w]) for w in extra
                )
                if filler and not set_phrase:
                    by_key.pop(b, None)
                    break
    return by_key


def _rate(key: Sequence[str]) -> float:
    """Uses per million in general English. A phrase cannot be more common than its rarest word."""
    table = _background()[0]
    return min(table.get(w, 0.0) for w in key)


def _recognised(
    google: list[nlp.Word],
    cands: dict[tuple[str, ...], Candidate],
    kept: dict[tuple[str, ...], Candidate],
    pages: list[Page],
    n_pages: int,
    brands: list[str],
    kw_lemmas: set[str],
    word_spec: Callable[[str], float],
) -> dict[tuple[str, ...], tuple[nlp.Word, Chosen]]:
    """Google's words that pass every test but the one for repeats, by candidate key.

    Words that are forms of one candidate ("glove", "gloves") are joined, in place. A word
    the pages use that never had the shape of a candidate ("PC") is given one, in `kept`.
    """
    ordered = sorted(cands.values(), key=lambda c: (-c.uses, c.key))
    forms = list(dict.fromkeys(form for c in ordered for form in c.forms))
    by_match: dict[str, Candidate] = {}
    match_keys = dict(zip(forms, scorer.keys(forms), strict=True))
    for c in ordered:
        for form in c.forms:
            by_match.setdefault(match_keys[form], c)

    joined: dict[tuple[str, ...], nlp.Word] = {}
    for word in list(google):
        found = next((by_match[k] for k in sorted(word.keys) if k in by_match), None)
        key = found.key if found else tuple(word.name.lower().split())
        if key in joined:
            joined[key].add(word)
            google.remove(word)
        else:
            joined[key] = word

    out: dict[tuple[str, ...], tuple[nlp.Word, Chosen]] = {}
    fresh: list[tuple[tuple[str, ...], list[str]]] = []
    for key, word in joined.items():
        c = cands.get(key)
        content = [w for w in key if w not in _STOPISH] or list(key)
        overlap = sum(1 for w in content if w in kw_lemmas) / len(content)
        spelled = "".join(key)
        df = len(word.pages)
        singular = [*key[:-1], *(_singulars(key[-1]) or [key[-1]])[:1]] if c is None else content
        if df < GOOGLE_PAGES:
            word.out = "pages"
        elif max(map(_rate, (content, singular, word.name.lower().split()))) > EVERYDAY_PER_MILLION:
            # As written as well as its base form: "circumstances" is common, "circumstance" is not.
            word.out = "common"
        elif overlap < 1 and (
            " ".join(key) in _places() or (word.type == "LOCATION" and 2 * word.proper > word.mentions)
        ):
            word.out = "place"
        elif len(spelled) >= 5 and df <= n_pages / 2 and any(spelled in b or b in spelled for b in brands):
            word.out = "brand"
        elif c is None and len(key) > 1:
            # Longer than a term can be, or a string of words with no shape of a name.
            word.out = "repeat"
        elif c is not None and len(key) > 1 and (_is_fragment(c) or c.linked):
            word.out = "repeat"
        else:
            if c is None:
                fresh.append(
                    (key, [f for f, _ in sorted(Counter(f.lower() for f in word.forms.elements()).items())])
                )
                c = Candidate(key)
                c.forms.update({f.lower(): n for f, n in word.forms.items()})
            signals = {
                "prevalence": c.df / n_pages,
                "specificity": min(1.0, max(word_spec(w) for w in content) + 0.1 * (len(key) - 1)),
                "headings": len(c.heading_pages) / n_pages,
                "relevance": overlap,
            }
            names = [f for f, _ in sorted(c.forms.items(), key=lambda kv: (-kv[1], kv[0]))]
            kept[key] = c
            out[key] = (word, Chosen(key, names[0], names[:8], idf(key), signals))
    if fresh:
        counts, _ = scorer.count([{"variants": f} for _, f in fresh], [p.blocks for p in pages])
        for i, (key, _) in enumerate(fresh):
            c = kept[key]
            c.pages = {p: page[i] for p, page in enumerate(counts) if page[i]}
            c.uses = sum(c.pages.values())
            out[key][1].counted_later = True
    return out


def _merge_equivalent(picked: list[Chosen], match_keys: dict[str, str]) -> list[Chosen]:
    """Keep the first term in each group of candidates that share scorer keys."""
    owners: dict[str, int] = {}
    parents = list(range(len(picked)))

    def root(i: int) -> int:
        while parents[i] != i:
            i = parents[i]
        return i

    # A term can link two earlier terms through different variants. Find all
    # groups before merging so the earliest term always supplies the name.
    for i, term in enumerate(picked):
        for variant in term.variants:
            if key := match_keys[variant]:
                first, last = sorted((root(i), root(owners.setdefault(key, i))))
                parents[last] = first

    out: list[Chosen] = []
    for i, term in enumerate(picked):
        first = root(i)
        if first == i:
            out.append(term)
            continue
        kept = picked[first]
        kept.variants = list(dict.fromkeys([*kept.variants, *term.variants]))
        kept.keyword |= term.keyword
        kept.keyword_part |= term.keyword_part
        kept.added |= term.added
        kept.from_pages |= term.from_pages
        kept.counted_later = True
    return out


def clean_also(also: list[str] | None, keyword: str) -> list[str]:
    """The "also cover" keywords as they will be used: lower case, no repeats, not the keyword."""
    out: list[str] = []
    main = " ".join(keyword.lower().split())
    for phrase in also or []:
        text = " ".join(phrase.lower().split())
        if text and text != main and text not in out:
            out.append(text)
    return out


def _other_number(text: str) -> list[str]:
    """The phrase with its last word made singular or plural, for a term no page uses."""
    head, _, last = text.rpartition(" ")
    # Only the plain "add an s" plural is guessed; "loaf" and "box" are left alone.
    plain = len(last) >= 3 and last[-1] not in "sxzhfoy"
    lasts = _singulars(last) or ([last + "s"] if plain else [])
    return [f"{head} {w}".strip() for w in lasts[:1]]


def choose(
    pages: list[Page],
    urls: list[str],
    keyword: str,
    limit: int = 60,
    also: list[str] | None = None,
    add: list[str] | None = None,
    google: list[nlp.Word] | None = None,
    looked: Looked | None = None,
) -> list[Chosen]:
    """The brief's terms, best first.

    Terms from `also` (keywords) and `add` (terms the person typed in) are
    always kept and come first. Only `also` counts as a keyword.

    Words in `google` that pass the tests are added after the limit, so they never take
    another term's place. The rest are told why, in `Word.out`.

    `looked` is filled in with every word considered and why the others went.
    """
    looked = looked or Looked()
    n_pages = len(pages)
    min_df = 3 if n_pages >= 6 else 2
    cands, word_counts = collect(pages, looked)
    _merge_inflections(cands)
    looked.candidates = cands

    # Short pages count as at least this long when working out how often a
    # word is used, so a single mention on a 300-word page does not look dense.
    total_words = sum(max(sum(w.values()), NOTIONAL_PAGE_WORDS) for w in word_counts) or 1
    capped: Counter = Counter()
    for words in word_counts:
        for word, n in words.items():
            capped[word] += min(n, PAGE_CAP)
    word_totals: Counter = Counter()
    for words in word_counts:
        word_totals.update(words)
    # A term close to any of the keywords is relevant, not only to the main one.
    kw_lemmas = _keyword_lemmas(keyword).union(*(_keyword_lemmas(a) for a in clean_also(also, keyword)))
    brands = _brand_labels(urls)

    def word_spec(word: str) -> float:
        return specificity(word, capped[word] * 1e6 / total_words)

    # A piece of a longer name is still a term when most pages use it on its
    # own as well, or when it is part of a keyword and enough pages use it on
    # its own to count as a term ("hot water" for "hot water system
    # installation cost"). "water system", which always follows "hot", is
    # still a piece, even though it is part of that keyword too.
    runs = tuple(run for k in [keyword, *clean_also(also, keyword)] for run in _keyword_runs(k))

    def _stands_alone(key: tuple[str, ...], c: Candidate) -> bool:
        alone = len(c.alone_pages)
        return alone > MIN_ALONE_PAGES * n_pages or (_within(key, runs) and alone >= min_df)

    kept: dict[tuple[str, ...], Candidate] = {k: c for k, c in cands.items() if c.df >= min_df}

    # A competitor's own name is not a topic. Drop a term that spells out part
    # of a domain unless most pages use it (then it is the topic, not a brand).
    for key in list(kept):
        joined = "".join(key)
        if (
            len(joined) >= 5
            and kept[key].df <= n_pages / 2
            and any(joined in b or b in joined for b in brands)
        ):
            del kept[key]
            looked.drop(key, "brand")

    scored: list[Chosen] = []
    for key, c in kept.items():
        content = [w for w in key if w not in _STOPISH]
        specs = [word_spec(w) for w in content] or [0.0]
        # A phrase is as specific as its most specific word, plus a little
        # for being a phrase. Phrases made only of everyday words get nothing.
        spec = min(1.0, max(specs) + 0.1 * (len(key) - 1)) if max(specs) >= MIN_SPECIFICITY else 0.0
        overlap = sum(1 for w in content if w in kw_lemmas) / max(1, len(content))
        noun = c.pos.most_common(1)[0][0] in HEAD_POS
        if overlap < 1 and " ".join(key) in _places():
            # Local pages each name the area they serve. On its own that is
            # not something to cover; inside a phrase it still counts.
            looked.drop(key, "place")
            continue
        if len(key) == 1 and not noun:
            # A lone verb or adjective is rarely something to "cover", even
            # when it is a word of the keyword ("rid", "hot").
            everyday = _background()[0].get(key[0], 0.0) > EVERYDAY_PER_MILLION
            if overlap == 1 or everyday or spec < MIN_SINGLE_OTHER:
                looked.drop(key, "keyword" if overlap == 1 else "common")
                continue
        elif len(key) > 1 and _is_fragment(c) and not _stands_alone(key, c):
            looked.drop(key, "piece")
            continue
        elif overlap < 1:
            if len(key) == 1:
                everyday = _background()[0].get(key[0], 0.0) > EVERYDAY_PER_MILLION
                if spec < (MIN_SINGLE_EVERYDAY if everyday else MIN_SINGLE_NOUN):
                    looked.drop(key, "common")
                    continue
            elif spec < MIN_SPECIFICITY:
                looked.drop(key, "common")
                continue
            elif c.linked and c.df < n_pages / 2:
                # "cup of flour" is two terms joined by a function word unless
                # most pages write it as a set phrase ("cost of living").
                looked.drop(key, "joined")
                continue
        signals = {
            "prevalence": c.df / n_pages,
            "specificity": spec,
            "headings": len(c.heading_pages) / n_pages,
            "relevance": overlap,
        }
        forms = [f for f, _ in sorted(c.forms.items(), key=lambda kv: (-kv[1], kv[0]))]
        scored.append(Chosen(key, forms[0], forms[:8], idf(key), signals, from_pages=True))

    ours = list(scored)
    # Google's words go in a copy, so they are never weighed up against our own terms.
    wider = dict(kept)
    recognised = (
        _recognised(google, cands, wider, pages, n_pages, brands, kw_lemmas, word_spec) if google else {}
    )
    known = {s.key for s in ours}
    scored += [c for key, (_, c) in recognised.items() if key not in known]

    # The scorer counts the uses, so a term is ranked on the same counts the brief shows.
    if scored:
        counts, lengths = scorer.count([{"variants": s.variants} for s in scored], [p.blocks for p in pages])
        for i, s in enumerate(scored):
            s.tfidf = tf([page[i] for page in counts], lengths) * s.idf
    found_on = {s.key: sum(1 for page in counts if page[i]) for i, s in enumerate(scored)} if scored else {}
    shared = min(GOOGLE_PAGES, n_pages)

    by_key = _without_repeats(ours, kept, word_totals, word_spec, kw_lemmas, min_df)
    for s in ours:
        if s.key not in by_key:
            looked.drop(s.key, "repeat")

    def with_added(picked: list[Chosen]) -> list[Chosen]:
        # A term the person asked for is kept whatever the pages say. When the
        # pages do use it, its forms and signals come from them as usual.
        ordered = sorted(cands.values(), key=lambda c: (-c.uses, c.key))
        by_form: dict[str, Candidate] = {}
        for c in ordered:
            for form in c.forms:
                by_form.setdefault(form, c)
        main = " ".join(keyword.lower().split())
        requested = clean_also([*(also or []), *(add or [])], keyword)
        words = main.split()
        # A keyword this long can never be a candidate of its own, so its
        # longest part that enough pages use is kept as well.
        parts = (
            [" ".join(words[i : i + n]) for n in range(MAX_N, 1, -1) for i in range(len(words) - n + 1)]
            if len(words) > MAX_N
            else []
        )
        # Use the scorer's keys for observed forms and for requested terms,
        # including the guessed forms of terms with no candidate on the pages.
        guesses = {text: _other_number(text) for text in [main, *requested]}
        texts = list(
            dict.fromkeys(
                [
                    main,
                    *parts,
                    *requested,
                    *by_form,
                    *(v for vs in guesses.values() for v in vs),
                ]
            )
        )
        match_keys = dict(zip(texts, scorer.keys(texts), strict=True))
        by_match: dict[str, dict[tuple[str, ...], Candidate]] = defaultdict(dict)
        for c in ordered:
            for form in c.forms:
                by_match[match_keys[form]][c.key] = c

        def find(text: str) -> list[Candidate]:
            matches = by_match[match_keys[text]]
            exact = by_form.get(text)
            if exact is not None:
                return [exact, *(c for c in matches.values() if c is not exact)]
            if matches:
                return list(matches.values())
            candidate = cands.get(tuple(text.split()))
            return [candidate] if candidate is not None else []

        pinned = [main]
        found = []
        for part in parts:
            matches = find(part)
            df = len({page for c in matches for page in c.pages})
            if df >= MIN_PART_PAGES:
                found.append((-len(part.split()), -df, -sum(c.uses for c in matches), part))
        if found:
            pinned.append(min(found)[-1])
        added: list[Chosen] = []
        for text in [*pinned, *requested]:
            matches = find(text)
            if not matches:
                key = tuple(text.split())
                lemmas = [t.lemma_.lower() for t in _nlp()(text) if not t.is_punct]
                content = [w for w in lemmas if w not in _STOPISH] or lemmas
                # No page uses it as a candidate: its prevalence and headings
                # are filled in once the scorer has counted it.
                signals = {
                    "prevalence": 0.0,
                    "specificity": min(1.0, max(word_spec(w) for w in content) + 0.1 * (len(key) - 1)),
                    "headings": 0.0,
                    "relevance": sum(1 for w in content if w in kw_lemmas) / len(content),
                }
                chosen = Chosen(
                    key, text, [text, *guesses[text]], idf(lemmas or key), signals, counted_later=True
                )
            else:
                c = matches[0]
                content = [w for w in c.key if w not in _STOPISH] or list(c.key)
                signals = {
                    "prevalence": c.df / n_pages,
                    "specificity": min(1.0, max(word_spec(w) for w in content) + 0.1 * (len(c.key) - 1)),
                    "headings": len(c.heading_pages) / n_pages,
                    "relevance": sum(1 for w in content if w in kw_lemmas) / len(content),
                }
                seen_forms: Counter = Counter()
                for match in matches:
                    seen_forms.update(match.forms)
                forms = [
                    f for f, _ in sorted(seen_forms.items(), key=lambda kv: (-kv[1], kv[0])) if f != text
                ]
                chosen = Chosen(
                    c.key, text, [text, *forms[:7]], idf(c.key), signals, counted_later=len(matches) > 1
                )
            chosen.keyword = text == main
            chosen.keyword_part = text in pinned[1:]
            chosen.added = text in requested
            added.append(chosen)
        return _merge_equivalent(added + picked, match_keys)

    in_order = sorted(by_key.values(), key=lambda s: (-s.tfidf, s.key))
    ranked = in_order[:limit]
    for s in in_order[limit:]:
        looked.drop(s.key, "limit")
    joining: list[Chosen] = []
    if recognised:
        have = {s.key for s in ranked}
        for key, (word, _) in list(recognised.items()):
            # Google can join words over a line break. What the scorer cannot find is no term.
            if found_on[key] < shared:
                word.out = "pages"
                if key not in have:
                    del recognised[key]
        # Judged beside the terms that will be in the brief, which are settled already and
        # never change for it. One that will not be cannot make a word a repeat.
        beside = [s for s in ranked if found_on[s.key] >= shared]
        beside += [s for s in scored if s.key in recognised and s.key not in have]
        everything = _without_repeats(
            beside, wider, word_totals, word_spec, kw_lemmas, min_df, named=recognised
        )
        for key, (word, _) in recognised.items():
            if key in have:
                continue
            if key in everything:
                # Never the brief's highest value, so a key does not lower the other weights.
                chosen = everything[key]
                chosen.google, chosen.from_pages, chosen.counted_later = True, False, True
                joining.append(chosen)
            else:
                word.out = "repeat"

    def with_google(ours: list[Chosen]) -> list[Chosen]:
        """Google's words after our own. One that is matched as a term already here is that term:
        it is left alone, so its weight, spellings and place do not change."""
        if not joining:
            return ours
        texts = list(dict.fromkeys(v for c in [*ours, *joining] for v in c.variants))
        match = dict(zip(texts, scorer.keys(texts), strict=True))
        taken = {match[v] for c in ours for v in c.variants}
        out = list(ours)
        for chosen in joining:
            keys = {match[v] for v in chosen.variants}
            if taken.isdisjoint(keys):
                out.append(chosen)
                taken |= keys
        return out

    if min_df <= LONG_TAIL_PAGES:
        return with_google(with_added(ranked))

    # The long tail. A phrase on two pages is weak evidence, so the test is
    # about the words instead: it must be a phrase, and name something that
    # is not everyday English ("terracotta tiles", not "whole thing").
    everyday = _background()[0]
    main = [c.key for c in ranked]
    tail: dict[tuple[str, ...], Chosen] = {}
    for key, c in cands.items():
        if c.df != LONG_TAIL_PAGES or len(key) < 2:
            continue
        if c.linked or _is_fragment(c):
            looked.drop(key, "joined" if c.linked else "piece")
            continue
        if " ".join(key) in _places():
            looked.drop(key, "place")
            continue
        if c.pos.most_common(1)[0][0] not in HEAD_POS:
            continue
        content = [w for w in key if w not in _STOPISH]
        if not any(everyday.get(w, 0.0) <= EVERYDAY_PER_MILLION and w not in kw_lemmas for w in content):
            looked.drop(key, "common")
            continue
        joined = "".join(key)
        if len(joined) >= 5 and any(joined in b or b in joined for b in brands):
            looked.drop(key, "brand")
            continue
        # Not a piece of a main term, and not a main term with a word added.
        if any(_contains(m, key) or _contains(key, m) for m in main if len(m) > 1):
            looked.drop(key, "repeat")
            continue
        signals = {
            "prevalence": c.df / n_pages,
            "specificity": min(1.0, max(word_spec(w) for w in content) + 0.1 * (len(key) - 1)),
            "headings": len(c.heading_pages) / n_pages,
            "relevance": sum(1 for w in content if w in kw_lemmas) / max(1, len(content)),
        }
        forms = [f for f, _ in sorted(c.forms.items(), key=lambda kv: (-kv[1], kv[0]))]
        tail[key] = Chosen(key, forms[0], forms[:8], idf(key), signals, long_tail=True)
    # Of two nested phrases used equally often, the longer one is the term.
    for a in list(tail):
        if any(_contains(b, a) and cands[b].uses >= cands[a].uses for b in tail if b != a):
            del tail[a]
            looked.drop(a, "repeat")
    tail_ranked = sorted(tail.values(), key=lambda s: (-cands[s.key].uses, -s.idf, s.key))
    for s in tail_ranked[LONG_TAIL_LIMIT:]:
        looked.drop(s.key, "limit")
    return with_google(with_added(ranked + tail_ranked[:LONG_TAIL_LIMIT]))


def left_out(
    looked: Looked, terms: list[Chosen], pages: list[Page], google: list[nlp.Word] | None = None
) -> list[dict]:
    """The words on enough pages that are not among the brief's `terms`, each with its pages and
    one reason, most useful first.

    The scorer counts the pages, with the spellings the word would have as a term, so the
    figure is the one a person sees if they add it.
    """
    cands = looked.candidates
    have = {t.key for t in terms}

    def by_use(forms: Counter) -> list[str]:
        return [f for f, _ in sorted(forms.items(), key=lambda kv: (-kv[1], kv[0]))]

    # (key, how the pages write it, reason), our own candidates first: their reason came first.
    rows = [
        (c.key, by_use(c.forms), looked.why.get(c.key, "few"))
        for c in sorted(cands.values(), key=lambda c: (-c.uses, c.key))
        if c.key not in have
    ]
    # A word folded into its base form ("feeding" into "feed") is one of that candidate's forms.
    spelled = {form for c in cands.values() for form in c.forms}
    rows += [
        ((word,), by_use(forms), "shape")
        for word, forms in sorted(looked.others.items())
        if (word,) not in cands and spelled.isdisjoint(forms)
    ]
    google_said: set[str] = set()
    for word in google or []:
        # "On too few pages" is what Google found. One listed here is on enough by the scorer's count.
        why = "few" if word.out == "pages" else word.out or "repeat"
        google_said.add(word.name.lower())
        rows.append((tuple(word.name.lower().split()), [word.name.lower()], why))
    if not rows:
        return []

    texts = [v for t in terms for v in t.variants] + [f for c in cands.values() for f in c.forms]
    texts = list(dict.fromkeys([*texts, *(forms[0] for _, forms, _ in rows)]))
    match = dict(zip(texts, scorer.keys(texts), strict=True))
    taken = {match[v] for t in terms for v in t.variants}
    matched: dict[str, dict[tuple[str, ...], Candidate]] = defaultdict(dict)
    for c in cands.values():
        for form in c.forms:
            matched[match[form]][c.key] = c
    seen: set[str] = set()
    found: list[tuple[tuple[str, ...], list[str], str]] = []
    for key, forms, why in rows:
        name = forms[0]
        if not match[name] or match[name] in seen:
            continue
        # A phrase of Google's that was never a candidate was refused for its shape, whatever it repeats.
        if why == "repeat" and name in google_said and len(key) > 1 and not matched[match[name]]:
            why = "phrase"
        # Spelled as `choose` spells a term someone adds: with every candidate the scorer
        # matches it with, or its plural guessed when there is none.
        alike: Counter = Counter()
        for c in matched[match[name]].values():
            alike.update(c.forms)
        others = [f for f in by_use(alike) if f != name][:7] if alike else _other_number(name)
        # One that shares a spelling with a term is that term.
        if not taken.isdisjoint(match[v] for v in [name, *others] if v in match):
            continue
        seen.add(match[name])
        found.append((key, [name, *others], why))
    if not found:
        return []

    counts, words = scorer.count([{"variants": v} for _, v, _ in found], [p.blocks for p in pages])
    out: list[tuple[int, float, dict]] = []
    for i, (key, variants, why) in enumerate(found):
        uses = [page[i] for page in counts]
        on = sum(1 for n in uses if n)
        if on < LEFT_OUT_PAGES:
            continue
        # What it repeats can have been dropped in turn, so there is no such term to point to.
        if why == "repeat" and not any(_contains(t, key) or _contains(key, t) for t in have):
            why = "piece"
        # The nearest misses first, and words that are rarely a topic last. Within each, the
        # measure terms are ranked on.
        group = 0 if why == "limit" else 2 if why in ("common", "shape") else 1
        out.append((group, -tf(uses, words) * idf(key), {"term": variants[0], "pages": on, "out": why}))
    return [row for *_, row in sorted(out, key=lambda r: (r[0], r[1], r[2]["term"]))]


_STOPISH = {
    "a",
    "an",
    "the",
    "of",
    "in",
    "on",
    "for",
    "to",
    "and",
    "or",
    "with",
    "at",
    "by",
    "from",
    "your",
    "my",
    "per",
}
