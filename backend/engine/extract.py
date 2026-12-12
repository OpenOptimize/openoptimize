"""Main content of a page as typed blocks, with navigation and boilerplate removed."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import trafilatura
from lxml import etree
from lxml import html as lxml_html

Block = dict[str, str]  # {"type": "h1" | "h2" | "h3" | "p" | "li" | "quote" | "other", "text": ...}

_SPACE = re.compile(r"\s+")
_WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)?", re.UNICODE)


@dataclass
class Page:
    title: str
    blocks: list[Block] = field(default_factory=list)

    @property
    def words(self) -> int:
        return sum(len(_WORD.findall(b["text"])) for b in self.blocks)

    @property
    def subheadings(self) -> int:
        return sum(1 for b in self.blocks if b["type"] in ("h2", "h3"))


def _clean(text: str | None) -> str:
    return _SPACE.sub(" ", text or "").strip()


def _html_title(doc_html: str) -> tuple[str, str]:
    """(h1, <title>) straight from the HTML, as a fallback for the extractor."""
    try:
        tree = lxml_html.fromstring(doc_html)
    except (etree.ParserError, ValueError):
        return "", ""
    h1 = tree.find(".//h1")
    title = tree.find(".//title")
    return _clean(h1.text_content() if h1 is not None else ""), _clean(
        title.text_content() if title is not None else ""
    )


def extract(doc_html: str, url: str | None = None) -> Page:
    xml = trafilatura.extract(
        doc_html,
        url=url,
        output_format="xml",
        include_comments=False,
        include_tables=True,
        include_links=False,
        include_images=False,
        favor_recall=True,
        deduplicate=True,
    )
    h1, title_tag = _html_title(doc_html)
    if not xml:
        return Page(title=h1 or title_tag)
    root = etree.fromstring(xml.encode("utf-8"))
    title = h1 or _clean(root.get("title")) or title_tag
    blocks: list[Block] = []
    main = root.find("main")
    for el in main.iter() if main is not None else []:
        tag = el.tag
        if tag == "head":
            level = el.get("rend", "h2")
            text = _clean("".join(el.itertext()))
            # The page title is carried separately as the h1 block.
            if text and text.lower() != title.lower():
                blocks.append({"type": "h2" if level in ("h1", "h2") else "h3", "text": text})
        elif (
            tag == "p" and el.getparent() is not None and el.getparent().tag not in ("item", "quote", "cell")
        ):
            text = _clean("".join(el.itertext()))
            if text:
                blocks.append({"type": "p", "text": text})
        elif tag == "item":
            text = _clean("".join(el.itertext()))
            if text:
                blocks.append({"type": "li", "text": text})
        elif tag == "quote":
            text = _clean("".join(el.itertext()))
            if text:
                blocks.append({"type": "quote", "text": text})
        elif tag == "cell":
            text = _clean("".join(el.itertext()))
            if text:
                blocks.append({"type": "other", "text": text})
    if title:
        blocks.insert(0, {"type": "h1", "text": title})
    return Page(title=title, blocks=blocks)
