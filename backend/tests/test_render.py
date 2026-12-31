"""The WordPress renderer, called through Node as the app calls it (decision 0066). What each
node becomes is tested in packages/render; this is the door to it."""

import json
import time

import pytest

from briefs import render, uploads
from briefs.models import Brief, Upload

from .helpers import send
from .test_uploads import put, shared_link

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
        draft(words, image(f"/api/uploads/{UPLOAD}")), Brief(), HOST, {UPLOAD: {"id": 8, "url": PICTURE}}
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
    assert render.images(doc, Brief(), HOST) == {
        "title": "Café <guide>",
        "uploads": [UPLOAD],
        "outside_images": [],
    }
    with pytest.raises(render.RenderError) as e:
        render.wordpress(doc, Brief(), HOST, {})
    assert (e.value.code, e.value.uploads) == ("missing_uploads", [UPLOAD])
    content = render.wordpress(doc, Brief(), HOST, {UPLOAD: {"id": 8, "url": PICTURE}})["content"]
    assert HOST not in content and "secretkey" not in content and "sometoken" not in content


def test_a_draft_with_no_title_says_so():
    with pytest.raises(render.RenderError, match="needs a title") as e:
        render.images({"type": "doc", "content": []}, Brief(), HOST)
    assert (e.value.code, e.value.uploads) == ("no_title", [])


def test_a_renderer_that_cannot_run_is_an_error(monkeypatch):
    monkeypatch.setenv("OPENOPTIMIZE_RENDER_CLI", "/nowhere/cli.ts")
    with pytest.raises(render.RenderError) as e:
        render.images(draft(), Brief(), HOST)
    assert e.value.code == "failed"
    monkeypatch.setenv("NODE_BINARY", "/nowhere/node")
    with pytest.raises(render.RenderError, match="Could not run"):
        render.images(draft(), Brief(), HOST)


@pytest.fixture
def addresses(owner):
    """A brief with an image, and every address the install gives it, as someone could paste it."""
    brief_id = send(owner, "post", "/api/briefs", {"keyword": "gutter guards"}).json()["id"]
    put(owner, f"/api/briefs/{brief_id}/uploads")
    token = shared_link(owner, brief_id, can_edit=True)
    brief, upload = Brief.objects.get(id=brief_id), Upload.objects.get()
    keyed = f"{upload.id}/{upload.key}"
    return (
        brief,
        str(upload.id),
        (upload.key, token),
        [
            f"https://{HOST}/api/uploads/{keyed}",
            f"https:/{HOST}/api/uploads/{keyed}",
            f"https:{HOST}/api/uploads/{keyed}",
            f"https:///{HOST}/api/uploads/{keyed}",
            f"\ufeffhttps://{HOST}/api/uploads/{keyed}",
            f"https://{HOST}/\x7fapi/uploads/{keyed[:45]}\x7f{keyed[45:]}",
            f"https://{HOST}/api/shared/{token}/uploads/{upload.id}",
            f"https://{HOST}/api/shared/{token[:9]}\x01{token[9:]}/uploads/{upload.id}",
        ],
    )


@pytest.mark.django_db
def test_no_key_or_share_link_is_sent_from_anywhere_in_a_draft(addresses):
    brief, upload_id, secrets, forms = addresses
    media = {upload_id: {"id": 8, "url": PICTURE}}
    for src in forms:
        link = {"type": "link", "attrs": {"href": src}}
        nodes = {
            "image": image(src),
            "words on an image": {
                "type": "image",
                "attrs": {
                    "src": "https://a.example/b.png",
                    "alt": src,
                    "title": src,
                    "caption": f"See {src}",
                },
            },
            "text": {"type": "paragraph", "content": [text(f"See {src} there")]},
            "split text": {"type": "paragraph", "content": [text(src[:60]), text(src[60:])]},
            "link over two lines": {
                "type": "paragraph",
                "content": [text("one", link), {"type": "hardBreak", "marks": [link]}, text("two", link)],
            },
            "code": {"type": "codeBlock", "content": [text(src), {"type": "x", "text": src}]},
            "list": {
                "type": "bulletList",
                "content": [{"type": "listItem", "content": [{"type": "paragraph", "content": [text(src)]}]}],
            },
        }
        for where, node in nodes.items():
            sent = json.dumps(render.wordpress(draft(node), brief, HOST, media))
            assert not any(secret in sent for secret in secrets), (where, src)
        titled = {"type": "doc", "content": [{"type": "heading", "content": [text(f"T {src}")]}]}
        sent = json.dumps(render.wordpress(titled, brief, HOST, media))
        assert not any(secret in sent for secret in secrets), ("title", src)


@pytest.mark.django_db
@pytest.mark.parametrize(
    "start",
    [
        "https://",
        "https:/",
        "https:",
        "https:///",
        "https:\\\\",
        "https://\n/",
        "ht\ntps:/",
        "///",
        "https://[@",
    ],
)
def test_a_misspelled_address_with_another_briefs_key_is_not_sent(addresses, start):
    brief, _, _, _ = addresses
    src = f"{start}{HOST}/api/uploads/{UPLOAD}/anotherbriefskey"
    with pytest.raises(render.RenderError) as e:
        render.wordpress(draft(image(src)), brief, HOST, {})
    assert e.value.uploads == [UPLOAD]
    link = {"type": "link", "attrs": {"href": src}}
    post = render.wordpress(draft({"type": "paragraph", "content": [text("x", link)]}), brief, HOST, {})
    assert "<p>x</p>" in post["content"] and "anotherbriefskey" not in json.dumps(post)


@pytest.mark.django_db
def test_a_link_to_an_image_over_two_lines_stays_one_link(addresses):
    brief, upload_id, _, forms = addresses
    link = {"type": "link", "attrs": {"href": forms[0]}}
    words = [text("one", link), {"type": "hardBreak", "marks": [link]}, text("two", link)]
    media = {upload_id: {"id": 8, "url": PICTURE}}
    post = render.wordpress(draft({"type": "paragraph", "content": words}), brief, HOST, media)
    assert f'<p><a href="{PICTURE}">one<br>two</a></p>' in post["content"]


def test_what_the_cleaning_passes_on_is_the_draft_as_it_was():
    nodes = [
        {"type": "paragraph", "content": [text("a "), text("b", {"type": "bold"}), {"type": "hardBreak"}]},
        {
            "type": "image",
            "attrs": {"src": f"/api/uploads/{UPLOAD}", "alt": "A", "title": "", "caption": "C", "width": 50},
        },
        {"type": "orderedList", "attrs": {"start": 3}, "content": [{"type": "listItem", "content": []}]},
    ]
    sent = render._sendable(draft(*nodes), Brief(), HOST)
    assert sent["content"][1]["content"][2]["type"] == "hardBreak"
    assert sent["content"][1]["content"][:2] == [{"attrs": {}, **node} for node in nodes[0]["content"][:2]]
    assert sent["content"][2] == nodes[1]
    assert sent["content"][3]["attrs"] == {"start": 3}


@pytest.mark.parametrize("doc", [None, [], "x", {}, {"type": "paragraph"}, {"type": "doc", "content": 5}])
def test_something_that_is_not_a_draft_is_refused(doc):
    with pytest.raises(render.RenderError) as e:
        render.images(doc, Brief(), HOST)
    assert e.value.code in ("bad_request", "no_title")


def test_a_long_run_of_spaces_in_an_address_is_quick(monkeypatch):
    monkeypatch.setattr(uploads._Credentials, "_load", lambda self: (set(), set(), {}))
    start = time.monotonic()
    assert render._address("\ufeff \u00a0a b\u2003\n") == "a%20b"
    src = f"a{' ' * 500_000}b"
    link = {"type": "link", "attrs": {"href": src}}
    words = {"type": "paragraph", "content": [text("x", link)]}
    render._sendable(draft(image(f"/api/uploads/{UPLOAD}{src}"), words), Brief(), HOST)
    assert time.monotonic() - start < 5
