"""What a page said when it was read, beyond what the site index keeps: its description, what it
asks of robots, and the links in its text. For the record of how a page changed (decision 0172)."""

from __future__ import annotations

from dataclasses import dataclass, field

import httpx
from lxml import etree
from lxml import html as lxml_html

from . import pagefacts

# Bumped when what is taken from a page changes, so a new rule never passes for a changed page.
VERSION = 1
MAX_LINKS = 1_000
# The robots names a page can speak to. `googlebot` is the one whose answer decides its place in Google.
ROBOTS = ("robots", "googlebot")
_AROUND = ("nav", "header", "footer", "aside")
_ROLES = ("navigation", "banner", "contentinfo", "complementary")
_BLOCKS = frozenset(
    ("p", "li", "td", "th", "blockquote", "dd", "dt", "figcaption", "div", "section", "article", "main")
    + ("h1", "h2", "h3", "h4", "h5", "h6", "body")
)


@dataclass
class Extra:
    description: str = ""
    # As the page and its header say it, in one order and one spelling.
    robots: str = ""
    # [address, words], once each, in page order.
    links: list[list[str]] = field(default_factory=list)


def _said(name: str, value: str) -> list[str]:
    rules = [" ".join(part.lower().split()) for part in value.split(",")]
    return [rule if name == "robots" else f"{name}: {rule}" for rule in rules if rule]


def _letters(text: str) -> str:
    return "".join(filter(str.isalnum, text.casefold()))


def take(doc_html: str, address: str, robots: str, text: str) -> Extra:
    """`robots` is the page's `X-Robots-Tag` header, and `text` its main text, by which the links
    in it are told from those of menus, which change on every page at once."""
    out = Extra()
    # A header can carry a name of its own ("googlebot: noindex"), which is kept as it is.
    rules = set(_said("robots", robots))
    try:
        # Read without comments, so those in the middle of a sentence don't cut it.
        parser = lxml_html.HTMLParser(remove_comments=True, remove_pis=True)
        root = lxml_html.document_fromstring(pagefacts.undeclared(doc_html), parser=parser)
        base = httpx.URL(address)
    except (etree.ParserError, ValueError, httpx.InvalidURL):
        out.robots = ", ".join(sorted(rules))
        return out
    for el in root.iter("meta"):
        name = (el.get("name") or "").strip().lower()
        if name == "description" and not out.description:
            out.description = " ".join((el.get("content") or "").split())[:2000]
        elif name in ROBOTS:
            rules.update(_said(name, el.get("content") or ""))
    out.robots = ", ".join(sorted(rules))[:500]
    for el in root.iter("base"):
        given = pagefacts._join(base, el.get("href") or "")
        base = httpx.URL(given) if given else base
        break
    out.links = _links(root, base, text)
    return out


def _links(root, base: httpx.URL, text: str) -> list[list[str]]:
    lines = {_letters(part) for part in text.split("\n\n")} - {""}
    blocks: dict = {}
    found: dict[tuple[str, str], None] = {}
    for a in root.iter("a"):
        target = pagefacts._join(base, a.get("href") or "")
        words = pagefacts._words(a.text_content())
        if target is None or not words:
            continue
        block = None
        for el in a.iterancestors():
            if el.tag in _AROUND or (el.get("role") or "").strip().lower() in _ROLES:
                block = None
                break
            if block is None and el.tag in _BLOCKS:
                block = el
        if block is None:
            continue
        if block not in blocks:
            blocks[block] = _letters(block.text_content()) in lines
        if blocks[block]:
            found[(target[:2000], words)] = None
            if len(found) >= MAX_LINKS:
                break
    return [list(pair) for pair in found]
