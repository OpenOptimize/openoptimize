"""What the site index keeps about a page apart from its text: its canonical address, whether
it asks not to be indexed, and every link on it with its anchor text (issue #259)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import httpx
from lxml import etree
from lxml import html as lxml_html

# Links kept for one page: enough for any real page, a bound for a page made of links.
MAX_LINKS = 2_000
MAX_ANCHOR = 500
_SKIPPED_SCHEMES = ("javascript:", "mailto:", "tel:", "data:", "sms:", "ftp:")


@dataclass
class Link:
    address: str
    anchor: str
    nofollow: bool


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


_DECLARATION = re.compile(r"^\s*<\?xml\b[^>]*\?>", re.I)


def undeclared(doc_html: str) -> str:
    """Without an XML declaration at its top, which names the encoding of bytes that are text by now.
    lxml refuses the whole page for one."""
    return _DECLARATION.sub("", doc_html.removeprefix("\ufeff"), count=1)


def facts(doc_html: str, address: str) -> Facts:
    """The page's canonical address, whether it asks not to be indexed, and its links."""
    out = Facts()
    try:
        root = lxml_html.document_fromstring(undeclared(doc_html))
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
    for el in root.iter("a"):
        if len(out.links) >= MAX_LINKS:
            break
        target = _join(base, el.get("href") or "")
        if target is None:
            continue
        text = _words(el.text_content())
        if not text:
            # An image link is named by its image.
            text = _words(" ".join(img.get("alt") or "" for img in el.iter("img")))
        rel = (el.get("rel") or "").lower().split()
        out.links.append(Link(target, text, "nofollow" in rel))
    return out
