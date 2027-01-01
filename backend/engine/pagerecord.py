"""What a page said when it was read, beyond what the site index keeps: its description, what it
asks of robots, and the links in its text. For the record of how a page changed (decision 0172)."""

from __future__ import annotations

from dataclasses import dataclass, field

from lxml import etree
from lxml import html as lxml_html

from . import pagefacts

# Bumped when what is taken from a page changes, so a new rule never passes for a changed page.
# Which links are in the text is told by the site index, so its rules count too.
VERSION = 100 + pagefacts.LINKS_VERSION
MAX_LINKS = 1_000
# The robots names a page can speak to. `googlebot` is the one whose answer decides its place in Google.
ROBOTS = ("robots", "googlebot")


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


def take(doc_html: str, robots: str, links: list[pagefacts.Link]) -> Extra:
    """`robots` is the page's `X-Robots-Tag` header, and `links` all its links. Only those in its text are
    kept: a menu's change on every page at once."""
    within = [(link.address[:2000], link.anchor) for link in links if link.place == "text" and link.anchor]
    out = Extra(links=[list(pair) for pair in dict.fromkeys(within)][:MAX_LINKS])
    # A header can carry a name of its own ("googlebot: noindex"), which is kept as it is.
    rules = set(_said("robots", robots))
    try:
        # Read without comments, so those in the middle of a sentence don't cut it.
        parser = lxml_html.HTMLParser(remove_comments=True, remove_pis=True)
        root = lxml_html.document_fromstring(pagefacts.undeclared(doc_html), parser=parser)
    except (etree.ParserError, ValueError):
        out.robots = ", ".join(sorted(rules))
        return out
    for el in root.iter("meta"):
        name = (el.get("name") or "").strip().lower()
        if name == "description" and not out.description:
            out.description = " ".join((el.get("content") or "").split())[:2000]
        elif name in ROBOTS:
            rules.update(_said(name, el.get("content") or ""))
    out.robots = ", ".join(sorted(rules))[:500]
    return out
