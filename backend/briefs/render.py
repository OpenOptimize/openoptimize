"""A stored draft as WordPress block markup, from packages/render run under Node (decision 0066).

The shapes that go in and come out are in packages/render/README.md.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

from django.conf import settings
from django.http.request import split_domain_port

from . import uploads
from .models import Brief


class RenderError(RuntimeError):
    """A draft that can't be rendered. `code` says why, and the message can be shown.

    `failed` means the renderer itself could not run, so its message is for the log.
    """

    def __init__(self, message: str, code: str = "failed", missing: list[str] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.uploads = missing or []


def _cli() -> str:
    override = os.environ.get("OPENOPTIMIZE_RENDER_CLI")
    if override:
        return override
    return str(Path(__file__).resolve().parents[2] / "packages" / "render" / "src" / "cli.ts")


def _call(request: dict[str, Any]) -> dict[str, Any]:
    try:
        done = subprocess.run(
            [os.environ.get("NODE_BINARY", "node"), _cli()],
            input=json.dumps(request).encode("utf-8"),
            capture_output=True,
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as e:
        raise RenderError(f"Could not run the renderer: {e}") from e
    if done.returncode != 0:
        raise RenderError(done.stderr.decode("utf-8", "replace")[-500:] or "The renderer failed")
    answer = json.loads(done.stdout)
    if "error" in answer:
        error = answer["error"]
        raise RenderError(error["message"], error["code"], error.get("uploads"))
    return answer


# Dropped from an address by a browser or the renderer, so they go before it is checked.
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_ENDS = "".join(c for c in map(chr, range(0x10000)) if c.isspace()) + "\ufeff"
# What an image carries in words, which the renderer writes out.
_WORDS = ("alt", "title", "caption")


def _text(value: object) -> str:
    return _CONTROL.sub("", value) if isinstance(value, str) else ""


def _address(value: object) -> str:
    # A space is written as a browser sends it. `kept_doc` takes very long over a run of them.
    return re.sub(r"[\t\r\n]", "", _text(value)).strip(_ENDS).replace(" ", "%20")


def _shown(node: Any) -> Any:
    """A node with everything the renderer writes out where `kept_doc` looks for an address:
    in an image's `src`, in text, or in a link on text."""
    if not isinstance(node, dict):
        return None
    attrs = node.get("attrs") if isinstance(node.get("attrs"), dict) else {}
    if node.get("type") == "image":
        words = [{"type": "text", "text": _text(attrs.get(name))} for name in _WORDS]
        return {"type": "image", "attrs": {**attrs, "src": _address(attrs.get("src"))}, "content": words}
    shown = {"type": node.get("type"), "attrs": attrs}
    if isinstance(node.get("marks"), list):
        shown["marks"] = [
            {**mark, "attrs": {"href": _address((mark.get("attrs") or {}).get("href"))}}
            if mark.get("type") == "link" and isinstance(mark.get("attrs"), dict | None)
            else mark
            for mark in node["marks"]
            if isinstance(mark, dict)
        ]
    if node.get("type") == "text":
        return {**shown, "text": _text(node.get("text"))}
    if node.get("type") == "hardBreak":
        # A link over two lines is on the break between them too, and only text's links are read.
        return {**shown, "type": "text", "break": True}
    content: list[dict] = []
    for child in map(_shown, node["content"] if isinstance(node.get("content"), list) else []):
        if child is None:
            continue
        last = content[-1] if content else {}
        # Text split in two for no reason is one run of words, and is read as one.
        if (
            child["type"] == last.get("type") == "text"
            and "text" in child
            and "text" in last
            and child.get("marks") == last.get("marks")
        ):
            content[-1] = {**last, "text": last["text"] + child["text"]}
        else:
            content.append(child)
    return {**shown, "content": content}


def _restored(node: dict) -> dict:
    """The node as the renderer reads it, after `_shown` and `kept_doc`."""
    if node["type"] == "image":
        words = {name: text["text"] for name, text in zip(_WORDS, node["content"], strict=True)}
        return {"type": "image", "attrs": {**node["attrs"], **words}}
    if node.get("break"):
        return {"type": "hardBreak", "marks": node.get("marks", [])}
    if "content" in node:
        return {**node, "content": [_restored(child) for child in node["content"]]}
    return node


def _sendable(doc: dict, brief: Brief, host: str) -> Any:
    """The draft with no address of this install for an image left in anything that is sent."""
    shown = _shown(doc)
    kept = uploads.kept_doc(shown, host, brief) if shown else None
    return _restored(kept) if isinstance(kept, dict) else None


def _hosts(host: str) -> list[str]:
    """The names this install answers to, as `uploads.kept_doc` has them. The renderer checks
    each address against them again, read as a browser reads it, just before writing it."""
    return [name for name in (split_domain_port(host)[0], *settings.ALLOWED_HOSTS) if name and name != "*"]


def images(doc: dict, brief: Brief, host: str) -> dict[str, Any]:
    """The post's title and the images its text needs, before any of them is in WordPress."""
    return _call({"op": "images", "doc": _sendable(doc, brief, host), "hosts": _hosts(host)})


def wordpress(doc: dict, brief: Brief, host: str, media: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """The draft as a WordPress post. `media` has each upload's WordPress `id` and `url`.

    Every address this install has for an image is first put back to the one the draft keeps,
    so none, nor the key or share link it may carry, is sent to someone else's site.
    """
    request = {"op": "wordpress", "doc": _sendable(doc, brief, host), "hosts": _hosts(host)}
    return _call({**request, "media": media})
