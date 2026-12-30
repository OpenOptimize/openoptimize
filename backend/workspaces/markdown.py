"""Turn a stored draft (Tiptap JSON) into Markdown for a workspace export.

This follows the editor's own Markdown download in `frontend/src/lib/export.ts`, so a
draft reads the same whichever way it left the app. Only the images differ: here an
uploaded image points at its copy inside the archive.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable

_SCHEME = re.compile(r"^([a-z][a-z0-9+.-]*):", re.IGNORECASE)
_CONTROL = re.compile(r"[\u0000- ]")


def safe_link(href: str) -> bool:
    """A draft can be written through a share link, so an address that would run as code is dropped."""
    found = _SCHEME.match(_CONTROL.sub("", href))
    return not found or found.group(1).lower() in {"http", "https", "mailto", "tel"}


def _escape_text(text: str) -> str:
    return re.sub(r"([\\`*_\[\]])", r"\\\1", text)


def _longest_backticks(text: str) -> int:
    return max((len(run) for run in re.findall("`+", text)), default=0)


def _code_span(code: str) -> str:
    """A backslash means nothing inside a code span, so the fence is what has to be longer.

    A space each side keeps a backtick at either end off the fence; a reader takes one such space
    from each side, so code that really starts and ends with one is given another to lose.
    """
    fence = "`" * (_longest_backticks(code) + 1)
    edged = code.startswith("`") or code.endswith("`")
    spaced = code.startswith(" ") and code.endswith(" ") and code.strip() != ""
    pad = " " if edged or spaced else ""
    return f"{fence}{pad}{code}{pad}{fence}"


def _escape_line_start(line: str) -> str:
    line = re.sub(r"^(\s*)(\d+)([.)]\s)", r"\1\2\\\3", line)
    return re.sub(r"^(\s*)(#{1,6}\s|>|[-+]\s|-{3,}\s*$)", r"\1\\\2", line)


def _edges(text: str) -> tuple[str, str, str]:
    """Leading space, the text, trailing space. In time linear in the text: a regular
    expression for this backtracks over every run of inner spaces."""
    core = text.strip()
    if not core:
        return text, "", ""
    start = len(text) - len(text.lstrip())
    return text[:start], core, text[start + len(core) :]


# A draft can be written through a share link, so its shape is never trusted. These
# keep the Markdown in proportion to the JSON it comes from: no deeper than the editor
# ever nests, and no bigger in all than any real draft.
MAX_DEPTH = 40
MAX_OUTPUT = 32 * 1024 * 1024


class _TooBig(Exception):
    pass


class _Writer:
    def __init__(self, image_src: Callable[[str], str]) -> None:
        self.image_src = image_src
        self.depth = 0
        # Characters made so far, counted at every level they pass through. That
        # overcounts by the nesting depth at most, and stops any one string growing
        # past the limit before it is made.
        self.made = 0

    def _enter(self) -> None:
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise _TooBig("nested too deep")

    def _spend(self, text: str) -> str:
        self.made += len(text)
        if self.made > MAX_OUTPUT:
            raise _TooBig("too long")
        return text

    def inline(self, nodes: list | None) -> str:
        self._enter()
        try:
            return self._spend(self._inline(nodes))
        finally:
            self.depth -= 1

    def _inline(self, nodes: list | None) -> str:
        out = []
        for node in nodes or []:
            if not isinstance(node, dict):
                continue
            if node.get("type") == "hardBreak":
                out.append("  \n")
                continue
            marks = [m for m in node.get("marks") or [] if isinstance(m, dict)]
            code = any(m.get("type") == "code" for m in marks)
            if node.get("type") == "text":
                text = str(node.get("text") or "")
                raw = text
                text = _escape_text(text)
            else:
                # Already Markdown, escaped where it was made: escaping it again would
                # double every backslash at each level.
                text = raw = self.inline(node.get("content"))
            if code:
                out.append(_code_span(raw))
                continue
            if not text.strip():
                out.append(text)
                continue
            lead, core, trail = _edges(text)
            # Each kind of mark once: a node carrying the same mark thousands of times
            # would otherwise rebuild its text once for each.
            once = {}
            for mark in marks:
                once.setdefault(mark.get("type"), mark)
            for mark in once.values():
                kind = mark.get("type")
                href = (mark.get("attrs") or {}).get("href")
                if kind == "bold":
                    core = f"**{core}**"
                elif kind == "italic":
                    core = f"*{core}*"
                elif kind == "strike":
                    core = f"~~{core}~~"
                elif kind == "highlight":
                    core = f"=={core}=="
                elif kind == "link" and isinstance(href, str) and safe_link(href):
                    core = f"[{core}]({href})"
            out.append(f"{lead}{core}{trail}")
        return "".join(out)

    def blocks(self, nodes: list | None, gap: str = "\n\n") -> str:
        parts = [self.block(n) for n in nodes or [] if isinstance(n, dict)]
        return self._spend(gap.join(p for p in parts if p != ""))

    def block(self, node: dict) -> str:
        self._enter()
        try:
            return self._spend(self._block(node))
        finally:
            self.depth -= 1

    def _block(self, node: dict) -> str:
        kind = node.get("type")
        attrs = node.get("attrs") or {}
        content = node.get("content")
        if kind == "heading":
            return "#" * _number(attrs.get("level"), 2, 1, 6) + " " + self.inline(content)
        if kind == "paragraph":
            return _escape_line_start(self.inline(content))
        if kind == "bulletList":
            return "\n".join(
                "- " + _indent(self.blocks(item.get("content"), "\n"), "  ") for item in content or []
            )
        if kind == "orderedList":
            start = _number(attrs.get("start"), 1, 0, 1_000_000)
            lines = []
            for i, item in enumerate(content or []):
                mark = f"{start + i}. "
                lines.append(mark + _indent(self.blocks(item.get("content"), "\n"), " " * len(mark)))
            return "\n".join(lines)
        if kind == "blockquote":
            return "\n".join(f"> {line}" if line else ">" for line in self.blocks(content).split("\n"))
        if kind == "codeBlock":
            language = attrs.get("language") if isinstance(attrs.get("language"), str) else ""
            body = "".join(str(n.get("text") or "") for n in content or [] if isinstance(n, dict))
            # Longer than any run of backticks inside, so a line of them can't close the block early.
            fence = "`" * max(3, _longest_backticks(body) + 1)
            return f"{fence}{re.sub(r'[`\\s]', '', language)}\n{body}\n{fence}"
        if kind == "horizontalRule":
            return "---"
        if kind == "table":
            return self.table(content or [])
        if kind == "image":
            src = attrs.get("src")
            src = self.image_src(src) if isinstance(src, str) and safe_link(src) else ""
            if not src:
                return ""
            alt = attrs.get("alt") if isinstance(attrs.get("alt"), str) else ""
            caption = attrs.get("caption")
            caption = (
                f"\n*{_escape_text(caption.strip())}*" if isinstance(caption, str) and caption.strip() else ""
            )
            src = re.sub(r"[()\s]", lambda m: f"%{ord(m.group(0)):02X}", src)
            return f"![{_escape_text(alt)}]({src}){caption}"
        return self.blocks(content) if content else ""

    def table(self, rows_in: list) -> str:
        def cell_text(cell: dict) -> str:
            pieces = []
            for n in cell.get("content") or []:
                if n.get("type") in ("paragraph", "heading"):
                    pieces.append(self.inline(n.get("content")).replace("  \n", "<br>"))
                else:
                    pieces.append(re.sub(r"\n+", " ", self.block(n)))
            return "<br>".join(p for p in pieces if p.strip()).replace("|", "\\|")

        rows = [
            [cell_text(c) for c in row.get("content") or [] if isinstance(c, dict)]
            for row in rows_in
            if isinstance(row, dict)
        ]
        width = max((len(r) for r in rows), default=0)
        if not width:
            return ""

        def line(cells: list[str]) -> str:
            return "| " + " | ".join(cells) + " |"

        # Only the header and its rule are padded to the widest row. A Markdown table
        # fills a short row with empty cells itself, and padding every row could turn
        # one wide row into a file many times the size of the draft.
        header = rows[0] + [""] * (width - len(rows[0]))
        return "\n".join([line(header), line(["---"] * width), *(line(r) for r in rows[1:])])


def _number(value, default: int, low: int, high: int) -> int:
    """A whole number from a stored attribute, kept in range. A draft can be written
    through a share link, so its attributes are never trusted to be sensible."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return default
    try:
        number = int(value)
    except (ValueError, OverflowError):
        return default
    return max(low, min(high, number))


def _indent(text: str, pad: str) -> str:
    return "\n".join(line if i == 0 or not line else pad + line for i, line in enumerate(text.split("\n")))


def to_markdown(
    doc: dict | None,
    *,
    title: str = "",
    description: str = "",
    social_title: str = "",
    social_description: str = "",
    social_image: str = "",
    image_src: Callable[[str], str] = str,
) -> str:
    """The draft as Markdown, with the page fields that were written as front matter."""
    writer = _Writer(image_src)
    fields = {
        "title": title.strip(),
        "description": description.strip(),
        "social_title": social_title.strip(),
        "social_description": social_description.strip(),
        "social_image": image_src(social_image) if social_image else "",
    }
    # A JSON string is a valid YAML double-quoted string, so any title survives.
    lines = [f"{name}: {json.dumps(value, ensure_ascii=False)}\n" for name, value in fields.items() if value]
    front = f"---\n{''.join(lines)}---\n\n" if lines else ""
    try:
        body = writer.blocks(doc.get("content")) if isinstance(doc, dict) else ""
    except (_TooBig, RecursionError, TypeError, AttributeError, ValueError):
        # A document too deep or too odd to convert still goes out as JSON beside this file.
        body = UNCONVERTED
    return f"{front}{body}\n"


UNCONVERTED = "*This document could not be turned into Markdown. Its JSON is in the archive.*"
