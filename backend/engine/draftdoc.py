"""A page's draft HTML as the document the editor makes of it. See docs/decisions/0112.

An imported page is parsed by the editor, in the browser. Scoring a page without opening it needs
the same document on the server, or the two would give different scores. This reads HTML the way a
browser does, then follows the editor's own rules for where text, breaks and images go. It keeps
only what the scorer reads: blocks, their words and images, not links or bold.

`tests/fixtures/draft-html.json` holds pages with the document the editor made of each. The
frontend's tests make it from the editor itself and the backend's hold this to it.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

import html5lib

_SPACE = " \t\r\n\x0c"
_RUN = re.compile(rf"[{_SPACE}]+")
# The editor drops the line breaks between tags that make a file readable, and only these.
_LAYOUT = re.compile(r"\n(\s\s)?")
_HEADINGS = {f"h{n}": n for n in range(1, 7)}
_LISTS = {"ul": "bulletList", "ol": "orderedList"}
_CELLS = {"td": "tableCell", "th": "tableHeader"}
_HOLDERS = {**_LISTS, **_CELLS, "li": "listItem", "blockquote": "blockquote", "table": "table"}


class _Writer:
    """Builds the document. `open` is the paragraph or heading text is going into, if any."""

    def __init__(self) -> None:
        self.doc: dict = {"type": "doc", "content": []}
        self.into: list[dict] = [self.doc]
        self.open: dict | None = None
        # Lists made for items whose own list was left. They hold nothing but items.
        self.made: list[dict] = []

    def start(self, node: dict) -> dict:
        self.alone(node)
        self.open = node
        return node

    def end(self, trim: bool = True) -> None:
        """Finish the open block, without the space at its end."""
        node, self.open = self.open, None
        if node is None or not trim:
            return
        content = node["content"]
        if content and content[-1]["type"] == "text":
            content[-1]["text"] = content[-1]["text"].rstrip(_SPACE)
            if not content[-1]["text"]:
                content.pop()

    def text(self, text: str, after_break: bool = False) -> None:
        text = _RUN.sub(" ", text)
        if self.open is None and text == " ":
            return
        content = (self.open or self.into[-1])["content"]
        last = content[-1] if content else None
        if text.startswith(" ") and (last is None or after_break or last.get("text", "").endswith(" ")):
            text = text[1:]
        if not text:
            return
        if self.open is None:
            content = self.start({"type": "paragraph", "content": []})["content"]
        if content and content[-1]["type"] == "text":
            content[-1]["text"] += text
        else:
            content.append({"type": "text", "text": text})

    def line_break(self) -> None:
        if self.open is None:
            self.start({"type": "paragraph", "content": []})
        assert self.open is not None
        self.open["content"].append({"type": "hardBreak"})

    def alone(self, node: dict) -> None:
        """Put a block where the editor would, ending the text before it."""
        kind = node["type"]
        # The editor keeps the space before a code block, which only shows inside a table.
        self.end(trim=kind != "codeBlock")
        # A list item has to start with a paragraph. Anything else that comes first, a heading
        # say, is moved out of the list, and so is the rest of the item after it.
        while any(self.into[-1] is each for each in self.made) and kind != "listItem":
            self.into.pop()
        while kind not in ("paragraph", "listItem") and (
            self.into[-1]["type"] in _LISTS.values()
            or (self.into[-1]["type"] == "listItem" and not self.into[-1]["content"])
        ):
            self.into.pop()
        in_list = self.into[-1]["type"] in _LISTS.values()
        if kind == "listItem" and not in_list:
            made: dict = {"type": "bulletList", "content": []}
            self.made.append(made)
            self.into[-1]["content"].append(made)
            self.into.append(made)
        elif kind == "paragraph" and in_list:
            item = {"type": "listItem", "content": []}
            self.into[-1]["content"].append(item)
            self.into.append(item)
        self.into[-1]["content"].append(node)

    def leave(self, node: dict) -> None:
        """Go back to where things were before `node` was opened, unless it was left already."""
        for depth, each in enumerate(self.into):
            if each is node:
                self.end()
                del self.into[depth:]
                return


def _tag(el) -> str:
    return el.tag if isinstance(el.tag, str) else ""


def _kept(text: str | None) -> str:
    return "" if not text or _LAYOUT.fullmatch(text) else text


def _all_text(el) -> Iterator[str]:
    yield _kept(el.text)
    for child in el:
        yield "\n" if _tag(child) == "br" else ""
        yield from _all_text(child)
        yield _kept(child.tail)


def _read(el, out: _Writer) -> None:
    out.text(_kept(el.text))
    for child in el:
        _element(child, out)
        out.text(_kept(child.tail), after_break=_tag(child) == "br")


def _element(el, out: _Writer) -> None:
    tag = _tag(el)
    if tag == "br":
        out.line_break()
    elif tag == "img":
        if el.get("src") and not el.get("src").startswith("data:"):
            out.alone({"type": "image"})
    elif tag == "hr":
        out.alone({"type": "horizontalRule"})
    elif tag == "p" or tag in _HEADINGS:
        node: dict = {"type": "paragraph", "content": []}
        if tag != "p":
            node = {"type": "heading", "attrs": {"level": _HEADINGS[tag]}, "content": []}
        out.start(node)
        _read(el, out)
        # Text after an image went into a paragraph of its own, which what follows continues.
        if out.open is node:
            out.end()
    elif tag == "pre":
        # Kept as it is written, spaces and all.
        text = "".join(_all_text(el))
        out.alone({"type": "codeBlock", "content": [{"type": "text", "text": text}] if text else []})
        for image in el.iter("img"):
            _element(image, out)
    elif tag in _HOLDERS:
        node = {"type": _HOLDERS[tag], "content": []}
        out.alone(node)
        out.into.append(node)
        _read(el, out)
        out.leave(node)
    elif tag:
        _read(el, out)


def from_html(html: str) -> dict:
    """The document the editor would make of `html`."""
    root = html5lib.parse(html, treebuilder="etree", namespaceHTMLElements=False)
    out = _Writer()
    body = root.find("body")
    if body is not None:
        _read(body, out)
        out.end()
    return out.doc


def title_of(doc: dict) -> str:
    """The words of the document's first level 1 heading, or nothing."""
    for node in doc.get("content") or []:
        if node.get("type") == "heading" and (node.get("attrs") or {}).get("level") == 1:
            words = "".join(child.get("text", "") for child in node.get("content") or [])
            if words.strip():
                return " ".join(words.split())
    return ""
