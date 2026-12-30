"""Main content of a page as typed blocks, with navigation and boilerplate removed."""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from itertools import chain, islice
from urllib.parse import unquote, urljoin, urlsplit

import trafilatura
from lxml import etree
from lxml import html as lxml_html
from trafilatura import deduplication

_DRAFT_TAGS = {
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "p",
    "br",
    "ul",
    "ol",
    "li",
    "table",
    "tbody",
    "thead",
    "tr",
    "th",
    "td",
    "a",
    "img",
    "blockquote",
    "b",
    "strong",
    "i",
    "em",
    "u",
    "del",
    "s",
    "code",
    "pre",
    "hr",
}

# {"type": "h1" | "h2" | "h3" | "p" | "li" | "quote" | "other" | "image", "text": ...}
# An image block has no text: it is there to be counted.
Block = dict[str, str]

_SPACE = re.compile(r"\s+")
_WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)?", re.UNICODE)


@dataclass
class Page:
    title: str
    blocks: list[Block] = field(default_factory=list)
    # Words a reader sees anywhere on the page, for spotting a page read thinly. 0 when not known.
    visible_words: int = 0

    @property
    def words(self) -> int:
        return sum(len(_WORD.findall(b["text"])) for b in self.blocks)

    @property
    def subheadings(self) -> int:
        return sum(1 for b in self.blocks if b["type"] in ("h2", "h3"))

    @property
    def outline(self) -> list[dict]:
        """The subheadings in page order, each with its level (2 or 3). The title is not one."""
        return [
            {"level": int(b["type"][1]), "text": _clean(b["text"])}
            for b in self.blocks
            if b["type"] in ("h2", "h3")
        ]


def _clean(text: str | None) -> str:
    return _SPACE.sub(" ", text or "").strip()


# A line break in the page: <br> in HTML, <lb> in the extractor's output.
_BREAKS = ("br", "lb")
# Stands in for a line break while the text is gathered: the extractor's output
# is indented, so a new line in it is layout and not a break on the page.
_BREAK = "\x00"
# Elements that start on a line of their own. The extractor turns a line break
# in a table cell into one of these, with no space before it.
_BLOCKS = ("p", "list", "item", "head", "quote", "table", "row", "cell")


def _text(el) -> str:
    """An element's text, with a new line where the page breaks a line.

    Joined with nothing, the words either side of a break run together into one
    ("flour<br>and" read as "flourand"). The scorer reads a new line as a place
    a phrase cannot cross, the same as it does for a line break in a draft.
    """
    parts: list[str] = []

    def walk(node) -> None:
        parts.append(node.text or "")
        for child in node:
            if child.tag in _BREAKS:
                parts.append(_BREAK)
            elif child.tag in _BLOCKS:
                parts.append(" ")
                walk(child)
                parts.append(" ")
            elif isinstance(child.tag, str):
                walk(child)
            parts.append(child.tail or "")

    walk(el)
    lines = (_clean(line) for line in "".join(parts).split(_BREAK))
    return "\n".join(line for line in lines if line)


_UNSEEN = ("script", "style", "noscript", "template", "svg", "head")


_HIDDEN_STYLE = re.compile(r"(display\s*:\s*none|visibility\s*:\s*hidden)", re.I)


def _hidden(el: lxml_html.HtmlElement) -> bool:
    return (
        el.get("hidden") is not None
        or (el.get("aria-hidden") or "").strip().lower() == "true"
        or bool(_HIDDEN_STYLE.search(el.get("style") or ""))
    )


def _visible_words(doc_html: str) -> int:
    """Words in the page's text outside scripts, styles and other parts a reader never sees."""
    try:
        tree = lxml_html.fromstring(doc_html)
    except (etree.ParserError, ValueError):
        return 0
    for el in list(tree.iter(*_UNSEEN)):
        if el.getparent() is not None:
            el.drop_tree()
    # Parts the page marks as hidden are not seen either, so they cannot make
    # the page look as if most of it went unread.
    for el in list(tree.iter()):
        if isinstance(el.tag, str) and el.getparent() is not None and _hidden(el):
            el.drop_tree()
    # Each piece of text on its own: joined as they stand, the last word of a
    # heading runs into the first word of the next paragraph.
    return len(_WORD.findall(" ".join(tree.itertext())))


def _html_title(doc_html: str) -> tuple[str, str]:
    """(h1, <title>) straight from the HTML, as a fallback for the extractor."""
    try:
        tree = lxml_html.fromstring(doc_html)
    except (etree.ParserError, ValueError):
        return "", ""
    h1 = tree.find(".//h1")
    title = tree.find(".//title")
    return _clean(_text(h1) if h1 is not None else ""), _clean(
        title.text_content() if title is not None else ""
    )


def _main_content(doc_html: str, url: str | None, images: bool, *, rich: bool = False) -> str | None:
    # The extractor counts every passage it has seen in this process and drops
    # one it meets a third time, whichever page or build it came from. Starting
    # each pass with nothing remembered makes a page read the same way every
    # time: the first read, a rebuild in a long-running worker, any page order.
    # Rich imports keep repeated passages from the original page.
    if not rich:
        deduplication.LRU_TEST.clear()
    return trafilatura.extract(
        doc_html,
        url=url,
        output_format="html" if rich else "xml",
        include_comments=False,
        include_tables=True,
        include_links=rich,
        include_formatting=rich,
        include_images=images,
        favor_recall=True,
        deduplicate=not rich,
    )


def _images(doc_html: str, url: str | None) -> int:
    """Images in the main content, each address once.

    A second pass of its own: asking the extractor for images also changes
    which text it keeps on some pages, and the text must not move.
    """
    xml = _main_content(doc_html, url, images=True)
    if not xml:
        return 0
    main = etree.fromstring(xml.encode("utf-8")).find("main")
    if main is None:
        return 0
    seen: set[str] = set()
    count = 0
    for el in main.iter("graphic"):
        src = (el.get("src") or "").strip()
        if src and src not in seen:
            seen.add(src)
            count += 1
    return count


def extract(doc_html: str, url: str | None = None) -> Page:
    xml = _main_content(doc_html, url, images=False)
    h1, title_tag = _html_title(doc_html)
    visible = _visible_words(doc_html)
    if not xml:
        return Page(title=h1 or title_tag, visible_words=visible)
    root = etree.fromstring(xml.encode("utf-8"))
    title = h1 or _clean(root.get("title")) or title_tag
    blocks: list[Block] = []
    main = root.find("main")
    for el in main.iter() if main is not None else []:
        tag = el.tag
        if tag == "head":
            level = el.get("rend", "h2")
            text = _text(el)
            # The page title is carried separately as the h1 block.
            if text and _clean(text).lower() != title.lower():
                blocks.append({"type": "h2" if level in ("h1", "h2") else "h3", "text": text})
        elif (
            tag == "p" and el.getparent() is not None and el.getparent().tag not in ("item", "quote", "cell")
        ):
            text = _text(el)
            if text:
                blocks.append({"type": "p", "text": text})
        elif tag == "item":
            text = _text(el)
            if text:
                blocks.append({"type": "li", "text": text})
        elif tag == "quote":
            text = _text(el)
            if text:
                blocks.append({"type": "quote", "text": text})
        elif tag == "cell":
            text = _text(el)
            if text:
                blocks.append({"type": "other", "text": text})
    if title:
        blocks.insert(0, {"type": "h1", "text": title})
    # Where an image sat among the text is not known, and does not matter to a count.
    blocks += [{"type": "image", "text": ""}] * _images(doc_html, url)
    return Page(title=title, blocks=blocks, visible_words=visible)


# Marks for `extract_draft_html`: an element to take out whole, and one to leave the words of.
_DROPPED = "oo-dropped"
_UNWRAPPED = "oo-unwrapped"


def _draft_address(base: str, value: str) -> str | None:
    if not value:
        return None
    try:
        address = urljoin(base, value)
        parts = urlsplit(address)
        if parts.scheme in ("http", "https") and parts.hostname and "@" not in parts.netloc:
            return address
    except ValueError:
        pass
    return None


# Characters XML does not allow, which lxml refuses to write.
_CONTROL = re.compile("[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")
# What splits a page's name from its site's in a <title>: "How to feed a starter | Bread Site".
_TITLE_PARTS = re.compile(r"\s+[|\-–—·:»]\s+|\s*｜\s*")
_XML_DECLARATION = re.compile(r"^\s*<\?xml[^>]*\?>")
# Far more than any real page has, so a broken one cannot hold the worker.
_MOST_H1S = 40
_MOST_LINKS = 20
_LONGEST_TITLE = 400
# A repeat of the title is looked for in this many blocks from the top. Further down it is a section.
_TITLE_REPEATS = 3
# An H1 in one of these is never the title of the page's article.
_NOT_ARTICLE = ("footer", "nav", "aside", "dialog", "noscript", "template", "svg", "head")


def _same(text: str) -> str:
    """Text as compared: letters, their marks and digits, so case, spaces and punctuation do not matter."""
    folded = unicodedata.normalize("NFC", text[:_LONGEST_TITLE].casefold())
    return "".join(ch for ch in folded if ch.isalnum() or unicodedata.category(ch).startswith("M"))


def _seen_text(el: lxml_html.HtmlElement) -> str:
    """An element's text as read on the page: no scripts, styles or drawings, and a space between blocks."""
    parts: list[str] = []

    def walk(node) -> None:
        parts.append(node.text or "")
        for child in node:
            if isinstance(child.tag, str) and child.tag not in _UNSEEN and not _hidden(child):
                block = child.tag in ("div", "p", "br", "section")
                parts.append(" " if block else "")
                walk(child)
                parts.append(" " if block else "")
            parts.append(child.tail or "")

    walk(el)
    return _clean(_CONTROL.sub("", "".join(parts)))


def _links_home(el: lxml_html.HtmlElement, url: str) -> bool:
    """Whether a link around or inside this goes to the site's home page, as a logo's does.

    A link to a place on the same page does not: many sites put one in every heading.
    """
    for a in islice(chain(el.iterancestors("a"), el.iter("a")), _MOST_LINKS):
        try:
            here, link = urlsplit(url), urlsplit(_clean(a.get("href")))
        except ValueError:
            continue
        if link.netloc and link.netloc.removeprefix("www.") != here.netloc.removeprefix("www."):
            continue
        if not link.query and (link.path == "/" or (link.netloc and not link.path)):
            return True
    return False


def shown_texts(doc_html: str) -> tuple[str, str]:
    """A page's own <title> and meta description, for a page no search described."""
    try:
        # lxml refuses text that names its own encoding, as an XHTML page does.
        tree = lxml_html.fromstring(_XML_DECLARATION.sub("", doc_html, count=1))
    except (ValueError, etree.LxmlError):
        return "", ""
    described = tree.xpath("//meta[translate(@name, 'DESCRIPTON', 'descripton') = 'description']/@content")
    return _clean(tree.findtext(".//title")), _clean(described[0] if described else "")


# What a file name ends in on sites that show it in the address.
_FILE_ENDING = re.compile(r"\.(?:html?|php|aspx?|jsp|cfm)$", re.IGNORECASE)


def _has_title(doc_html: str) -> bool:
    try:
        tree = lxml_html.fromstring(_XML_DECLARATION.sub("", doc_html, count=1))
    except (ValueError, etree.LxmlError):
        return False
    first = tree.find(".//title")
    return first is not None and not any(el.tag == "svg" for el in first.iterancestors())


def _shared_texts(doc_html: str) -> tuple[str, str]:
    """What a page says of itself when it is shared: its og:title and og:description."""
    try:
        tree = lxml_html.fromstring(_XML_DECLARATION.sub("", doc_html, count=1))
    except (ValueError, etree.LxmlError):
        return "", ""

    def said(name: str) -> str:
        # Some sites write these with `name`, and link previews read that too.
        found = tree.xpath("//meta[@property=$name or @name=$name]/@content", name=name)
        return _CONTROL.sub("", _clean(found[0])) if found else ""

    return said("og:title"), said("og:description")


def page_fields(doc_html: str, url: str) -> dict[str, str]:
    """A published page's own search title, meta description and the last part of its address, and
    what it says when it is shared where that is something else.

    A shared text with no title or description of the page's own to differ from is not brought: SEO
    plugins fill it in by themselves, often with the start of the page."""
    title, description = (_CONTROL.sub("", text) for text in shown_texts(doc_html))
    # A page with no title of its own may still have a drawing with one, such as "Close menu".
    if title and not _has_title(doc_html):
        title = ""
    try:
        parts = [part for part in urlsplit(url).path.split("/") if part]
    except ValueError:
        parts = []
    # "/guides/index.html" is the guides page.
    if parts and re.fullmatch(r"(?:index|default)\.\w+", parts[-1], re.IGNORECASE):
        parts.pop()
    slug = _CONTROL.sub("", unquote(_FILE_ENDING.sub("", parts[-1]))) if parts else ""
    social_title, social_description = _shared_texts(doc_html)
    return {
        "title": title,
        "description": description,
        "slug": slug,
        "social_title": social_title if title and social_title != title else "",
        "social_description": social_description if description and social_description != description else "",
    }


def _article_title(doc_html: str, url: str) -> str:
    """The H1 that names the page's article, or "" when none clearly does.

    A page can have others: a logo, a menu, a cookie notice. They are told apart by how
    well each agrees with the page's own og:title and <title>.
    """
    try:
        # lxml refuses text that names its own encoding, as an XHTML page does.
        tree = lxml_html.document_fromstring(_XML_DECLARATION.sub("", doc_html, count=1))
    except (etree.ParserError, ValueError):
        return ""

    def meta(name: str) -> str:
        found = tree.xpath("//meta[@property=$name]/@content", name=name)
        return _clean(found[0][:_LONGEST_TITLE]) if found else ""

    title_tag = _clean((tree.findtext(".//title") or "")[:_LONGEST_TITLE])
    site = _same(meta("og:site_name"))
    parts = [_same(part) for part in _TITLE_PARTS.split(title_tag)]
    names = [name for name in (_same(meta("og:title")), _same(title_tag)) if name]

    def agrees(said: str) -> int:
        """3: is the page's name. 2: is one part of it. 1: shares most of it. 0: does not."""
        if said in names:
            return 3
        if said in parts:
            return 2
        return int(any((said in n or n in said) and 2 * min(len(said), len(n)) >= len(n) for n in names))

    seen: list[tuple[int, int, str]] = []
    for h1 in list(tree.iter("h1"))[:_MOST_H1S]:
        around = [h1, *h1.iterancestors()]
        if any(el.tag in _NOT_ARTICLE or el.get("role") == "dialog" or _hidden(el) for el in around):
            continue
        text = _seen_text(h1)
        said = _same(text)
        rank = agrees(said)
        # A home page has its site's name as its title. On any other page that is the logo.
        if not said or (rank < 3 and (said == site or _links_home(h1, url))):
            continue
        # The end of a <title> is usually the site, and shorter than the page's own name.
        if rank == 2 and said == parts[-1] and said != parts[0] and len(said) < len("".join(parts[:-1])):
            continue
        seen.append((rank, len(said), text))
    if not seen:
        return ""
    best = max(seen, key=lambda one: one[:2])
    # Two that are each a part of the <title>: a logo and the article, and nothing says which is which.
    if best[0] == 2 and len({_same(text) for rank, _, text in seen if rank == 2}) > 1:
        return ""
    # Nothing agrees with the page's name. One H1 alone is still its title; of several, none is clearly it.
    return best[2] if best[0] or len(seen) == 1 else ""


def _keep_title(body: lxml_html.HtmlElement, title: str) -> None:
    """Put the page's H1 at the top when the extractor left it out.

    Many sites set it in a banner above the article, where the extractor does not look.
    """
    if not title or body.find(".//h1") is not None:
        return
    # The extractor may have kept it as something else: a lower heading, or the first line.
    said = [el for el in body if isinstance(el.tag, str) and _clean(el.text_content())][:_TITLE_REPEATS]
    for i, el in enumerate(said):
        if (el.tag in ("h2", "h3", "h4", "h5", "h6") or i == 0) and _same(el.text_content()) == _same(title):
            images = list(el.iter("img"))
            if images:
                # Only its words are a repeat.
                kept = body.makeelement("p")
                for image in images:
                    image.tail = None
                    kept.append(image)
                el.addprevious(kept)
            el.drop_tree()
            break
    h1 = body.makeelement("h1")
    h1.text = title
    # Text set straight in the body stays after the title.
    h1.tail, body.text = body.text, None
    body.insert(0, h1)


def extract_draft_html(doc_html: str, url: str) -> str | None:
    """Readable main content for the editor's HTML parser."""
    html = _main_content(doc_html, url, images=True, rich=True)
    if not html:
        return None
    body = lxml_html.document_fromstring(html).find("body")
    if body is None:
        return None
    # The paste parser receives only supported structure and inert attributes. What goes is marked
    # here and taken out in one pass: taken out one at a time, the text left behind is copied each
    # time, and a page of many such elements would hold the worker for minutes.
    etree.strip_tags(body, etree.Comment, etree.ProcessingInstruction)
    for el in list(body.iterdescendants()):
        attrs = dict(el.attrib)
        el.attrib.clear()
        if el.tag not in _DRAFT_TAGS:
            el.tag = _DROPPED
        elif el.tag == "a":
            href = _draft_address(url, attrs.get("href", ""))
            if href:
                el.set("href", href)
            else:
                el.tag = _UNWRAPPED
        elif el.tag == "img":
            src = _draft_address(url, attrs.get("src", ""))
            if src:
                el.set("src", src)
                for attr in ("alt", "title"):
                    if attr in attrs:
                        el.set(attr, attrs[attr])
            else:
                el.tag = _DROPPED
    etree.strip_elements(body, _DROPPED, with_tail=False)
    etree.strip_tags(body, _UNWRAPPED)
    if not _clean(body.text_content()):
        return None
    _keep_title(body, _article_title(doc_html, url))
    return lxml_html.tostring(body, encoding="unicode", method="html")
