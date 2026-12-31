"""What the site index keeps about a page apart from its text: its canonical address, whether
it asks not to be indexed, and every link on it with its anchor text (issue #259)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import httpx
from lxml import etree
from lxml import html as lxml_html

# Links kept for one page, counted apart for those in its main text and the rest, so a huge menu
# never pushes the text's links out: enough for any real page, a bound for a page made of links.
MAX_LINKS = 2_000
# Bumped when what is kept about a link changes, so pages are read in full again.
LINKS_VERSION = 1
MAX_ANCHOR = 500
_SKIPPED_SCHEMES = ("javascript:", "mailto:", "tel:", "data:", "sms:", "ftp:")


@dataclass
class Link:
    address: str
    anchor: str
    nofollow: bool
    # Where on the page: "text", "nav", "header", "footer", "aside" or "other". See `_place`.
    place: str = "other"


@dataclass
class Facts:
    title: str = ""
    h1: str = ""
    canonical: str = ""
    noindex: bool = False
    links: list[Link] = field(default_factory=list)


def _join(base: httpx.URL, href: str) -> str | None:
    href = href.strip()
    if not href or href.startswith("#") or href.lower().startswith(_SKIPPED_SCHEMES):
        return None
    try:
        joined = base.join(href)
    except (httpx.InvalidURL, ValueError):
        return None
    if joined.scheme not in ("http", "https") or not joined.host:
        return None
    return str(joined.copy_with(fragment=None, username=None, password=None))


def _words(text: str) -> str:
    return " ".join(text.split())[:MAX_ANCHOR]


def noindex_in(value: str, agent: str = "openoptimizebot") -> bool:
    """Whether a robots meta tag or `X-Robots-Tag` header says not to index. A header may name
    a bot first (`googlebot: noindex`); only rules for every bot or for ours count."""
    for part in value.split(","):
        part = part.strip().lower()
        if ":" in part:
            name, _, rule = part.partition(":")
            if name.strip() not in (agent, "*") or not rule.strip():
                continue
            part = rule.strip()
        if part in ("noindex", "none"):
            return True
    return False


_DECLARATION = re.compile(r"^\s*<\?xml\b[^>]*>", re.I)


def undeclared(doc_html: str) -> str:
    """Without an XML declaration at its top, which names the encoding of bytes that are text by now.
    lxml refuses the whole page for one."""
    return _DECLARATION.sub("", doc_html.removeprefix("\ufeff"), count=1)


# What marks a part of a page as around its text, by element and by ARIA role.
_AROUND = {"nav": "nav", "header": "header", "footer": "footer", "aside": "aside"}
_ROLES = {"navigation": "nav", "banner": "header", "contentinfo": "footer", "complementary": "aside"}
_BLOCKS = frozenset(
    {"p", "li", "td", "th", "blockquote", "dd", "dt", "figcaption", "caption", "div", "section"}
    | {"h1", "h2", "h3", "h4", "h5", "h6", "article", "main", "body"}
)
# How much of the text either side of a link has to be in the main text with it.
_BESIDE = 30


def _letters(text: str) -> str:
    """Letters and digits alone, so spacing and punctuation never decide a match."""
    return "".join(filter(str.isalnum, text.casefold()))


class _MainText:
    """Which links sit in a page's main text: the text the site index keeps, one block a paragraph."""

    def __init__(self, text: str) -> None:
        lines = [_letters(part) for part in text.split("\n\n")]
        self.lines = frozenset(filter(None, lines))
        self.whole = "\n".join(lines)
        self._seen: dict = {}

    def _spelled(self, block) -> tuple[str, dict]:
        """A block's letters, and where in them each of its links starts and ends."""
        if block not in self._seen:
            parts: list[str] = []
            spans: dict = {}
            size = 0

            def add(text: str | None) -> None:
                nonlocal size
                found = _letters(text or "")
                parts.append(found)
                size += len(found)

            # Walked without recursion: a broken page can nest thousands deep.
            walk = etree.iterwalk(block, events=("start", "end"))
            for event, el in walk:
                if event == "start":
                    if el.tag == "a":
                        spans[el] = size
                    if el.tag not in ("script", "style", "noscript") and isinstance(el.tag, str):
                        add(el.text)
                    elif isinstance(el.tag, str):
                        walk.skip_subtree()
                else:
                    if el.tag == "a":
                        spans[el] = (spans[el], size)
                    if el is not block:
                        add(el.tail)
            self._seen[block] = ("".join(parts), spans)
        return self._seen[block]

    def holds(self, a) -> bool:
        block = next((el for el in a.iterancestors() if el.tag in _BLOCKS), None)
        if block is None:
            return False
        text, spans = self._spelled(block)
        span = spans.get(a)
        if not isinstance(span, tuple) or span[0] == span[1]:
            return False  # a picture on its own has no words in the text
        if text in self.lines:
            return True
        start, end = span
        # A link that is all of its block has to be a whole paragraph: a lone word such as
        # "Contact" turns up somewhere in most texts.
        return end - start < len(text) and text[max(0, start - _BESIDE) : end + _BESIDE] in self.whole


def _place(a, main: _MainText) -> str:
    """Where a link is. In a menu, header, footer or sidebar when the page marks it so (the
    closest mark wins). Otherwise "text" when the words around it are part of the main text."""
    for el in a.iterancestors():
        if el.tag in ("body", "html"):
            break
        found = _AROUND.get(el.tag) or _ROLES.get((el.get("role") or "").strip().lower())
        if found:
            return found
    return "text" if main.holds(a) else "other"


def facts(doc_html: str, address: str, text: str = "") -> Facts:
    """The page's canonical address, whether it asks not to be indexed, and its links. `text`
    is the page's main text, by which links in it are told from the rest."""
    out = Facts()
    try:
        # Comments and instructions are dropped as it is read, so the words around them stay
        # together: many pages are served with `<!-- -->` in the middle of a sentence.
        parser = lxml_html.HTMLParser(remove_comments=True, remove_pis=True)
        root = lxml_html.document_fromstring(undeclared(doc_html), parser=parser)
    except (etree.ParserError, ValueError):
        return out
    try:
        base = httpx.URL(address)
    except (httpx.InvalidURL, ValueError):
        return out
    for el in root.iter("title"):
        out.title = " ".join(el.text_content().split())[:1000]
        break
    for el in root.iter("h1"):
        out.h1 = " ".join(el.text_content().split())[:1000]
        break
    for el in root.iter("base"):
        given = _join(base, el.get("href") or "")
        if given:
            base = httpx.URL(given)
        break
    for el in root.iter("link"):
        rel = (el.get("rel") or "").lower().split()
        if "canonical" in rel and not out.canonical:
            out.canonical = _join(base, el.get("href") or "") or ""
    for el in root.iter("meta"):
        name = (el.get("name") or "").strip().lower()
        if name in ("robots", "openoptimizebot") and noindex_in(el.get("content") or ""):
            out.noindex = True
    main = _MainText(text)
    kept = {True: 0, False: 0}
    for el in root.iter("a"):
        target = _join(base, el.get("href") or "")
        if target is None:
            continue
        if min(kept.values()) >= MAX_LINKS:
            break
        place = _place(el, main)
        kept[place == "text"] += 1
        if kept[place == "text"] > MAX_LINKS:
            continue
        anchor = _words(el.text_content())
        if not anchor:
            # An image link is named by its image.
            anchor = _words(" ".join(img.get("alt") or "" for img in el.iter("img")))
        rel = (el.get("rel") or "").lower().split()
        out.links.append(Link(target, anchor, "nofollow" in rel, place))
    return out
