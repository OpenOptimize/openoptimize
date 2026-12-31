"""The workspace's name, logo and color on links and reports (docs/decisions/0235)."""

import base64
import io

import pytest
from django.test import Client
from PIL import Image, ImageCms, PngImagePlugin

from accounts.models import Workspace
from sharing.models import Brand

from .helpers import send
from .test_performance_screen import fake, site  # noqa: F401 - fixtures
from .test_site_links import seen
from .test_site_reports import read, share, write

pytestmark = pytest.mark.django_db(transaction=True)


def logo(color=(20, 40, 90, 255), size=(900, 300), kind="PNG", **more) -> str:
    """A mark in the middle of an empty picture."""
    picture = Image.new("RGBA", size, (0, 0, 0, 0))
    for corner in ((100, 100), (500, 100)):
        picture.paste(color, (*corner, corner[0] + 200, corner[1] + 100))
    out = io.BytesIO()
    (picture if kind != "JPEG" else picture.convert("RGB")).save(out, kind, **more)
    return f"data:image/{kind.lower()};base64,{base64.b64encode(out.getvalue()).decode()}"


def put(client, **given):
    return send(client, "put", "/api/brand", {"name": "Example Agency", "accent": "#0A66C2", **given})


def test_it_is_on_links_and_reports_and_only_once_it_is_set(client, site):  # noqa: F811
    report = write(client, site, sections=[{"kind": "totals"}], fixed=True)
    link = share(client, site, report)
    shows = {"screens": ["chart"], "measures": ["clicks"]}
    figures = send(client, "post", f"/api/sites/{site}/links", {"shows": shows}).json()
    assert seen(link, "/report")["brand"] is None and read(client, report)["brand"] is None
    assert put(client, logo=logo()).json()["accent"] == "#0a66c2"
    # A report with fixed figures shows the brand as it is now.
    for said in (seen(link, "/report"), seen(figures), read(client, report)):
        assert said["brand"]["name"] == "Example Agency" and said["brand"]["logo"].startswith(
            "data:image/png"
        )
    # Left out, the logo stays. Empty takes it away.
    assert put(client, name="Other").json()["logo"]
    assert put(client, name="", accent="", logo="").json()["logo"] == ""
    assert seen(figures)["brand"] is None


def test_a_locked_link_does_not_say_whose_it_is(client, site):  # noqa: F811
    put(client, logo=logo())
    report = write(client, site, sections=[{"kind": "totals"}])
    token = share(client, site, report, password="a long enough one")["token"]
    said = Client().get(f"/api/view/{token}").json()
    assert said["locked"] and said["brand"] is None and "Example Agency" not in str(said)


def test_a_logo_is_drawn_again_small_and_with_nothing_else_in_it(client, site):  # noqa: F811
    note = PngImagePlugin.PngInfo()
    note.add_text("Author", "someone@example.com")
    said = put(client, logo=logo(pnginfo=note)).json()
    raw = base64.b64decode(said["logo"].partition(",")[2])
    with Image.open(io.BytesIO(raw)) as kept:
        # The empty edges are cut off.
        assert kept.format == "PNG" and kept.size == (600, 100)
        assert not kept.info.get("Author")
    assert b"someone" not in raw
    assert said["logo_light"] is False
    assert put(client, logo=logo(color=(250, 250, 250, 255))).json()["logo_light"] is True
    # One that brings its own background needs nothing behind it.
    white = io.BytesIO()
    Image.new("RGB", (100, 40), "white").save(white, "PNG")
    whole = "data:image/png;base64," + base64.b64encode(white.getvalue()).decode()
    assert put(client, logo=whole).json()["logo_light"] is False
    for kind in ("JPEG", "WEBP"):
        assert put(client, logo=logo(kind=kind)).status_code == 200


def test_a_logo_looks_as_it_did_where_it_was_made(client, site):  # noqa: F811
    def kept(address: str) -> Image.Image:
        said = put(client, logo=address)
        assert said.status_code == 200, said.content
        return Image.open(io.BytesIO(base64.b64decode(said.json()["logo"].partition(",")[2]))).convert("RGBA")

    # On its side, with a note of which way is up.
    turned, out = Image.Exif(), io.BytesIO()
    turned[0x0112] = 6
    Image.new("RGB", (300, 100), "navy").save(out, "JPEG", exif=turned)
    assert (upright := kept(data(out.getvalue()))).height > upright.width
    # Sixteen bits of gray.
    out = io.BytesIO()
    Image.new("I;16", (60, 40), 20000).save(out, "PNG")
    assert kept(data(out.getvalue())).getpixel((5, 5)) == (78, 78, 78, 255)
    # One like a photograph is still small enough to go with every answer.
    out = io.BytesIO()
    Image.effect_noise((900, 300), 90).convert("RGB").save(out, "PNG")
    put(client, logo=data(out.getvalue()))
    assert len(Brand.objects.get().logo) < 150_000
    # And one with nothing on it is no logo.
    out = io.BytesIO()
    Image.new("RGBA", (60, 40), (0, 0, 0, 0)).save(out, "PNG")
    assert put(client, logo=data(out.getvalue())).status_code == 400


def test_a_logo_leaves_its_color_profile_and_what_was_rubbed_out_behind(client, site):  # noqa: F811
    real = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    for profile in (b"someone@example.com" * 9000, real, real + b"someone@example.com" * 9000):
        image, out = Image.new("RGBA", (300, 100), (200, 100, 50, 0)), io.BytesIO()
        image.paste((10, 60, 200, 255), (0, 0, 150, 100))
        image.paste((10, 60, 200, 255), (290, 0, 300, 100))
        image.save(out, "PNG", icc_profile=profile)
        said = put(client, logo=data(out.getvalue()))
        assert said.status_code == 200, said.content
        raw = base64.b64decode(said.json()["logo"].partition(",")[2])
        assert len(raw) < 5000 and b"someone" not in raw
        with Image.open(io.BytesIO(raw)) as kept:
            assert "icc_profile" not in kept.info
            shown = kept.convert("RGBA")
        assert shown.getpixel((200, 50)) == (0, 0, 0, 0)
        assert all(abs(a - b) < 3 for a, b in zip(shown.getpixel((20, 50)), (10, 60, 200, 255), strict=True))


def test_a_color_that_was_see_through_stays_so(client, site):  # noqa: F811
    image, out = Image.new("RGB", (100, 40), (255, 0, 255)), io.BytesIO()
    image.paste((10, 60, 200), (0, 0, 40, 40))
    image.paste((10, 60, 200), (90, 0, 100, 40))
    profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    image.save(out, "PNG", transparency=(255, 0, 255), icc_profile=profile)
    said = put(client, logo=data(out.getvalue())).json()["logo"]
    kept = Image.open(io.BytesIO(base64.b64decode(said.partition(",")[2]))).convert("RGBA")
    assert kept.getpixel((60, 20)) == (0, 0, 0, 0) and kept.getpixel((10, 20))[3] == 255


def data(raw: bytes, said="image/png") -> str:
    return f"data:{said};base64,{base64.b64encode(raw).decode()}"


@pytest.mark.parametrize(
    "bad",
    [
        "https://example.com/logo.png",
        "data:image/png;base64,***",
        data(b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>", "image/svg+xml"),
        data(b"<script>alert(1)</script>"),
        data(b"\x89PNG\r\n\x1a\n" + b"\x00" * 50),
    ],
)
def test_what_is_not_a_picture_is_refused(client, site, bad):  # noqa: F811
    assert put(client, logo=bad).status_code == 400
    assert not Brand.objects.exists()


def test_a_picture_too_large_to_open_is_refused(client, site):  # noqa: F811
    wide = io.BytesIO()
    Image.new("1", (5000, 10)).save(wide, "PNG")
    assert put(client, logo=data(wide.getvalue())).status_code == 400


@pytest.mark.parametrize("accent", ["red", "#fff", "#12345g", "#123456;background:url(x)", "#123456\n"])
def test_a_color_is_only_a_color(client, site, accent):  # noqa: F811
    assert put(client, accent=accent).status_code == 422


def test_it_is_the_workspace_s_own(client, site):  # noqa: F811
    own = Workspace.objects.get()
    other = Workspace.objects.create(organisation=own.organisation, name="Other")
    Brand.objects.create(workspace=other, name="Not yours")
    assert client.get("/api/brand").json()["name"] == ""
    put(client)
    assert Brand.objects.get(workspace=other).name == "Not yours"
