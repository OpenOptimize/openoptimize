"""The server reads a page's HTML as the editor does: docs/decisions/0112. The pages, and what the
editor makes of each, are written by `frontend/test/draft-html.test.ts`."""

import json
import subprocess
from pathlib import Path

from engine import draftdoc

PAGES = json.loads((Path(__file__).parent / "fixtures" / "draft-html.json").read_text())
TIPTAP = Path(__file__).resolve().parents[2] / "packages" / "scorer" / "src" / "tiptap.ts"
FLATTEN = f"""
import {{ readFileSync }} from 'node:fs'
import {{ blocksFromDoc }} from {json.dumps(TIPTAP.as_uri())}
process.stdout.write(JSON.stringify(JSON.parse(readFileSync(0, 'utf8')).map(blocksFromDoc)))
"""


def test_every_page_gives_the_scorer_what_the_editor_gives_it():
    docs = [draftdoc.from_html(page["html"]) for page in PAGES]
    done = subprocess.run(
        ["node", "--input-type=module", "-e", FLATTEN],
        input=json.dumps(docs).encode(),
        capture_output=True,
        check=True,
        timeout=60,
    )
    assert len(PAGES) > 50
    for page, blocks in zip(PAGES, json.loads(done.stdout), strict=True):
        assert blocks == page["blocks"], page["html"]


def test_a_page_with_nothing_on_it_is_an_empty_document():
    assert draftdoc.from_html("") == draftdoc.from_html("<body> \n</body>") == {"type": "doc", "content": []}
