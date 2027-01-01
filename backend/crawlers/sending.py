"""What a site installs to send its crawlers' requests here, with its own details filled in. See
docs/decisions/0188.

Each is a file in `data/senders`, as it runs. Which user agents are crawlers comes from the list this
app itself goes by, so nothing is told apart in two ways.
"""

from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path

from . import known

FOLDER = Path(__file__).parent / "data" / "senders"
PLUGIN = "openoptimize-crawlers"


@dataclass(frozen=True, slots=True)
class Sender:
    file: str
    type: str


SENDERS = {
    "worker": Sender("cloudflare-worker.js", "text/javascript; charset=utf-8"),
    "script": Sender("send-crawlers.py", "text/x-python; charset=utf-8"),
    "wordpress": Sender(f"{PLUGIN}.zip", "application/zip"),
}


def named() -> str:
    """The crawlers in the list, as one pattern that means the same in Python, JavaScript and PHP."""
    tokens = sorted({t for c in known.everyone().values() for t in c.match}, key=lambda t: (-len(t), t))
    return "(?<![a-z0-9])(?:" + "|".join(re.sub(r"([^A-Za-z0-9 _-])", r"\\\1", t) for t in tokens) + ")"


def _filled(text: str, address: str, secret: str) -> str:
    # An address comes from the request's own host and a secret is made here, but both go into code.
    for value in (address, secret):
        if re.search(r"""[\s'"\\<>`$]""", value):
            raise ValueError("That can't be put into code")
    return text.replace("__ADDRESS__", address).replace("__SECRET__", secret).replace("__NAMED__", named())


def made(what: str, address: str, secret: str) -> bytes:
    if what != "wordpress":
        text = (FOLDER / SENDERS[what].file).read_text("utf-8")
        return _filled(text, address, secret).encode()
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as packed:
        for file in sorted((FOLDER / "wordpress").rglob("*")):
            if file.is_file():
                name = file.relative_to(FOLDER / "wordpress").as_posix()
                packed.writestr(name, _filled(file.read_text("utf-8"), address, secret))
    return out.getvalue()
