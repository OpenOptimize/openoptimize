"""A stored draft as WordPress block markup, from packages/render run under Node (decision 0066).

The shapes that go in and come out are in packages/render/README.md.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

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


def images(doc: dict, brief: Brief | None, host: str) -> dict[str, Any]:
    """The post's title and the images its text needs, before any of them is in WordPress."""
    return _call({"op": "images", "doc": uploads.kept_doc(doc, host, brief)})


def wordpress(doc: dict, brief: Brief | None, host: str, media: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """The draft as a WordPress post. `media` has each upload's WordPress `id` and `url`.

    Every address this install has for an image is first put back to the one the draft keeps,
    so none, nor the key or share link it may carry, is sent to someone else's site.
    """
    return _call({"op": "wordpress", "doc": uploads.kept_doc(doc, host, brief), "media": media})
