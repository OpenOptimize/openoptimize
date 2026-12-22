"""The WordPress renderer, called through Node as the app calls it (decision 0066). What each
node becomes is tested in packages/render; this is the door to it."""

import pytest

from briefs import render

UPLOAD = "0b9c5c0e-6a8e-4d0c-9f53-0d8f1f6f2a10"
HOST = "app.example.test"
PICTURE = "https://wp.example.test/wp-content/uploads/a.png"


def text(words, *marks):
    return {"type": "text", "text": words, **({"marks": list(marks)} if marks else {})}


def image(src):
    return {"type": "image", "attrs": {"src": src, "alt": "Plans", "caption": None}}


def draft(*nodes):
    title = {"type": "heading", "attrs": {"level": 1}, "content": [text("Café <guide>")]}
    return {"type": "doc", "content": [title, *nodes]}


def test_a_draft_becomes_blocks():
    words = {"type": "paragraph", "content": [text("Hé "), text("there", {"type": "bold"})]}
    post = render.wordpress(
        draft(words, image(f"/api/uploads/{UPLOAD}")), None, HOST, {UPLOAD: {"id": 8, "url": PICTURE}}
    )
    assert (post["title"], post["title_html"]) == ("Café <guide>", "Café &lt;guide&gt;")
    assert "<!-- wp:paragraph -->\n<p>Hé <strong>there</strong></p>" in post["content"]
    assert f'<img src="{PICTURE}" alt="Plans" class="wp-image-8"/>' in post["content"]
    assert post["uploads"] == [UPLOAD]
    assert post["left_out"] == {"images": [], "links": []}


@pytest.mark.parametrize(
    "src",
    [
        f"https://{HOST}/api/uploads/{UPLOAD}",
        f"https://{HOST}/api/uploads/{UPLOAD}/secretkey",
        f"/api/shared/sometoken/uploads/{UPLOAD}",
        f"/api/uploads/{UPLOAD.replace('-', '').upper()}",
    ],
)
def test_an_address_of_this_install_is_the_upload_it_is(src):
    doc = draft(image(src))
    assert render.images(doc, None, HOST) == {
        "title": "Café <guide>",
        "uploads": [UPLOAD],
        "outside_images": [],
    }
    with pytest.raises(render.RenderError) as e:
        render.wordpress(doc, None, HOST, {})
    assert (e.value.code, e.value.uploads) == ("missing_uploads", [UPLOAD])
    content = render.wordpress(doc, None, HOST, {UPLOAD: {"id": 8, "url": PICTURE}})["content"]
    assert HOST not in content and "secretkey" not in content and "sometoken" not in content


def test_a_draft_with_no_title_says_so():
    with pytest.raises(render.RenderError, match="needs a title") as e:
        render.images({"type": "doc", "content": []}, None, HOST)
    assert (e.value.code, e.value.uploads) == ("no_title", [])


def test_a_renderer_that_cannot_run_is_an_error(monkeypatch):
    monkeypatch.setenv("OPENOPTIMIZE_RENDER_CLI", "/nowhere/cli.ts")
    with pytest.raises(render.RenderError) as e:
        render.images(draft(), None, HOST)
    assert e.value.code == "failed"
    monkeypatch.setenv("NODE_BINARY", "/nowhere/node")
    with pytest.raises(render.RenderError, match="Could not run"):
        render.images(draft(), None, HOST)
