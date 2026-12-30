"""A page's social title, description and image, sent to the site's SEO plugin.
See docs/decisions/0120."""
# ruff: noqa: F811

import pytest

from briefs.models import Draft
from publishing.models import Publication, PublishConnection

from .fake_wordpress import web_page
from .test_publishing_send import (  # noqa: F401 - fixtures, used by name
    brief,
    connected,
    image,
    paragraph,
    picture,
    sent,
    workspace,
    wp,
    write,
)
from .test_publishing_update import LOST, WRITES, again, asks

pytestmark = pytest.mark.django_db(transaction=True)

SOCIAL = ["social_title", "social_description", "social_image"]
# What each plugin is sent, with the image's address and id.
TAKES = {
    "yoast": lambda url, id: {
        "_yoast_wpseo_opengraph-title": "Share me",
        "_yoast_wpseo_opengraph-description": "Go on",
        "_yoast_wpseo_opengraph-image": url,
        "_yoast_wpseo_opengraph-image-id": str(id),
    },
    "seopress": lambda url, id: {
        "_seopress_social_fb_title": "Share me",
        "_seopress_social_fb_desc": "Go on",
        "_seopress_social_fb_img": url,
        "_seopress_social_fb_img_attachment_id": id,
    },
    "aioseo": lambda url, id: {
        "og_title": "Share me",
        "og_description": "Go on",
        "og_image_type": "custom_image",
        "og_image_custom_url": url,
    },
    "rank_math": lambda url, id: {
        "rank_math_facebook_title": "Share me",
        "rank_math_facebook_description": "Go on",
        "rank_math_facebook_image": url,
        "rank_math_facebook_image_id": id,
    },
}
EMPTIED = {
    "yoast": dict.fromkeys(TAKES["yoast"]("", ""), ""),
    "seopress": dict.fromkeys(TAKES["seopress"]("", 0), "") | {"_seopress_social_fb_img_attachment_id": 0},
    "aioseo": {
        "og_title": "",
        "og_description": "",
        "og_image_type": "default",
        "og_image_custom_url": "",
    },
    "rank_math": dict.fromkeys(TAKES["rank_math"]("", ""), ""),
}


def use(wp, plugin: str) -> None:
    PublishConnection.objects.update(seo_plugin=plugin)
    wp.seo = plugin


def held(wp, plugin: str) -> dict:
    """The social fields the post has, by the plugin's names."""
    if plugin == "rank_math":
        found = wp.rank_math.get(wp.posts[0]["id"], {})
    else:
        found = wp.posts[0]["aioseo_meta_data"] if plugin == "aioseo" else wp.posts[0]["meta"]
    return {name: found[name] for name in EMPTIED[plugin] if name in found}


def asked_for(wp, plugin: str) -> dict:
    body = wp.posts[0]["body"]
    return body.get("aioseo_meta_data" if plugin == "aioseo" else "meta", {})


@pytest.fixture
def card(brief):
    """An image that is only used for sharing."""
    made = picture(brief, "card.png", b"card")
    Draft.objects.update(
        social_title="Share me", social_description="Go on", social_mode="chosen", social_upload=made
    )
    return made


@pytest.mark.parametrize("plugin", list(TAKES))
def test_each_plugin_gets_them_by_its_own_names(owner, wp, connected, brief, card, plugin):
    use(wp, plugin)
    _, attempt = sent(owner, brief, connected)
    (media,) = wp.media
    assert held(wp, plugin) == TAKES[plugin](media["source_url"], media["id"])
    assert attempt.left_out == ({"seo_unconfirmed": True} if plugin == "rank_math" else {})
    # The page's own image is a separate matter.
    assert "featured_media" not in wp.posts[0]["body"]

    write(brief, paragraph("New words."), revision=4)
    _, attempt = again(owner, brief, connected)
    assert (attempt.asked, attempt.error) == ("", "") and len(wp.media) == 1

    Draft.objects.update(social_title="", social_description="", social_mode="featured", social_upload=None)
    _, attempt = again(owner, brief, connected)
    assert held(wp, plugin) == EMPTIED[plugin] and not attempt.left_out.get("seo_still")
    # Once: it may be filled in there by hand now.
    wp.rank_math.clear()
    _, attempt = again(owner, brief, connected)
    assert not set(EMPTIED[plugin]) & set(asked_for(wp, plugin)) and attempt.asked == ""
    assert not set(EMPTIED[plugin]) & set(wp.rank_math.get(wp.posts[0]["id"], {}))


@pytest.mark.parametrize("plugin", ["yoast", "seopress", "aioseo"])
def test_blank_ones_are_never_written(owner, wp, connected, brief, plugin):
    use(wp, plugin)
    own = picture(brief, "roof.png")
    write(brief, image(f"/api/uploads/{own.id}", alt="Roof"))
    sent(owner, brief, connected)
    # The plugin uses the featured image by itself.
    assert not set(EMPTIED[plugin]) & set(asked_for(wp, plugin)) and len(asked_for(wp, plugin)) == 2


def test_an_image_the_page_uses_too_is_uploaded_once(owner, wp, connected, brief, card):
    write(brief, image(f"/api/uploads/{card.id}", alt="A card"))
    sent(owner, brief, connected)
    (media,) = wp.media
    assert wp.posts[0]["body"]["featured_media"] == media["id"] and media["alt_text"] == "A card"
    assert wp.posts[0]["meta"]["_yoast_wpseo_opengraph-image"] == media["source_url"]


@pytest.mark.parametrize("plugin", ["none", "seo_framework"])
def test_a_site_with_nowhere_for_them_is_said_and_gets_no_image(owner, wp, connected, brief, card, plugin):
    PublishConnection.objects.update(seo_plugin=plugin)
    wp.seo = "none"
    Draft.objects.update(seo_title="", description="")
    publication, attempt = sent(owner, brief, connected)
    assert attempt.left_out == {"seo": SOCIAL, "seo_nowhere": True}
    assert not wp.media and publication.sent
    shown = owner.get(f"/api/publishing/briefs/{brief.id}/history/{attempt.id}").json()
    assert (shown["social_title"], shown["social_description"]) == ("Share me", "Go on")


@pytest.mark.parametrize("plugin", ["yoast", "seopress", "aioseo"])
def test_ones_the_site_drops_are_listed(owner, wp, connected, brief, card, plugin):
    """Such as Yoast with its Open Graph setting off."""
    use(wp, plugin)
    wp.seo = "none"
    _, attempt = sent(owner, brief, connected)
    assert attempt.left_out == {"seo": ["title", "description", *SOCIAL]}


@pytest.mark.parametrize(
    ("plugin", "name"),
    [
        ("yoast", "_yoast_wpseo_opengraph-title"),
        ("yoast", "_yoast_wpseo_opengraph-image"),
        ("seopress", "_seopress_social_fb_desc"),
        ("aioseo", "og_title"),
    ],
)
def test_one_written_in_wordpress_is_not_gone_over(owner, wp, connected, brief, plugin, name):
    use(wp, plugin)
    sent(owner, brief, connected)
    post = wp.posts[0]
    where = "aioseo_meta_data" if plugin == "aioseo" else "meta"
    wp.edit(post, **{where: post[where] | {name: "https://theirs.example/a.png"}})
    _, attempt = again(owner, brief, connected)
    assert attempt.asked == "changed" and post[where][name] == "https://theirs.example/a.png"
    again(owner, brief, connected, overwrite=asks(owner, brief)["version"])
    # Blank here, so theirs stays, and is known from then on.
    assert post[where][name] == "https://theirs.example/a.png"
    _, attempt = again(owner, brief, connected)
    assert attempt.asked == ""


def from_before(publication: Publication) -> None:
    """How a send by the version before this one left things."""
    publication.left.pop("social")
    publication.save(update_fields=["left"])
    for attempt in publication.attempts.all():
        for name in SOCIAL:
            attempt.sent["seo"].pop(name, None)
        attempt.save(update_fields=["sent"])


@pytest.mark.parametrize("ours", [False, True])
def test_one_filled_in_there_before_this_version(owner, wp, connected, brief, ours):
    """No send looked at it, so it is not an edit, but one of ours may not go over it unasked."""
    publication, _ = sent(owner, brief, connected)
    wp.posts[0]["meta"]["_yoast_wpseo_opengraph-title"] = "Theirs"
    from_before(publication)
    if ours:
        Draft.objects.update(social_title="Ours")
    _, attempt = again(owner, brief, connected)
    assert attempt.asked == ("changed" if ours else "")
    assert wp.posts[0]["meta"]["_yoast_wpseo_opengraph-title"] == "Theirs"


TITLE = "_yoast_wpseo_opengraph-title"


def test_one_found_but_not_asked_about_is_remembered(owner, wp, connected, brief):
    publication, _ = sent(owner, brief, connected)
    meta = "_yoast_wpseo_opengraph-description"
    wp.posts[0]["meta"] |= {TITLE: "Theirs", meta: "Theirs too"}
    from_before(publication)
    # Blank here: nothing to ask, however often it is sent.
    for _ in range(2):
        _, attempt = again(owner, brief, connected)
        assert attempt.asked == ""
    # The one that would be written over is asked about, and only then.
    Draft.objects.update(social_title="Ours")
    publication, attempt = again(owner, brief, connected)
    assert attempt.asked == "changed" and wp.posts[0]["meta"][TITLE] == "Theirs"
    _, attempt = again(owner, brief, connected, overwrite=asks(owner, brief)["version"])
    assert attempt.asked == "" and wp.posts[0]["meta"][TITLE] == "Ours"
    assert wp.posts[0]["meta"][meta] == "Theirs too"
    Draft.objects.update(social_title="Ours again")
    _, attempt = again(owner, brief, connected)
    assert attempt.asked == "" and wp.posts[0]["meta"][TITLE] == "Ours again"


def test_writing_one_field_does_not_ask_about_another(owner, wp, connected, brief):
    publication, _ = sent(owner, brief, connected)
    wp.posts[0]["meta"][TITLE] = "Theirs"
    from_before(publication)
    Draft.objects.update(social_description="Ours")
    _, attempt = again(owner, brief, connected)
    assert attempt.asked == "" and wp.posts[0]["meta"][TITLE] == "Theirs"
    Draft.objects.update(social_title="Ours")
    _, attempt = again(owner, brief, connected)
    assert attempt.asked == "changed" and wp.posts[0]["meta"][TITLE] == "Theirs"


def lose_the_next(wp) -> None:
    """The next update lands, and WordPress is down before that can be found out."""
    wp.fails("POST", WRITES, LOST, after=True)
    wp.fails("GET", "wp/v2/users/me", web_page(503), times=2)
    down = wp._faults.pop(), wp._faults.pop()
    update = wp._update

    def landed(post_id, body):
        wp._faults += down
        wp._update = update
        return update(post_id, body)

    wp._update = landed


@pytest.mark.parametrize("theirs", ["", "Theirs"])
def test_one_under_a_lost_update_from_before_this_version(owner, wp, connected, brief, theirs):
    publication, _ = sent(owner, brief, connected)
    wp.posts[0]["meta"][TITLE] = theirs
    from_before(publication)
    write(brief, paragraph("New words."), revision=4)
    lose_the_next(wp)
    publication, attempt = again(owner, brief, connected)
    assert attempt.error and attempt.update_began and "social" not in publication.left
    for attempt in publication.attempts.all():
        for name in SOCIAL:
            attempt.sent["seo"].pop(name, None)
        attempt.save(update_fields=["sent"])
    Draft.objects.update(social_title="Ours")
    _, attempt = again(owner, brief, connected)
    assert attempt.asked == ("changed" if theirs else "") and not attempt.error
    assert wp.posts[0]["meta"][TITLE] == (theirs or "Ours")


def test_our_own_lost_update_is_not_asked_about(owner, wp, connected, brief):
    publication, _ = sent(owner, brief, connected)
    from_before(publication)
    Draft.objects.update(social_title="Ours")
    lose_the_next(wp)
    _, attempt = again(owner, brief, connected)
    assert attempt.error and wp.posts[0]["meta"][TITLE] == "Ours"
    Draft.objects.update(social_title="Ours again")
    _, attempt = again(owner, brief, connected)
    assert (attempt.asked, attempt.error) == ("", "") and wp.posts[0]["meta"][TITLE] == "Ours again"


@pytest.mark.parametrize("plugin", ["yoast", "seopress", "aioseo", "rank_math"])
def test_spaces_alone_are_not_sent(owner, wp, connected, brief, plugin):
    use(wp, plugin)
    Draft.objects.update(seo_title=" ", description="\n", social_title=" ", social_description="  ")
    publication, attempt = sent(owner, brief, connected)
    assert asked_for(wp, plugin) == {} and not wp.rank_math
    assert (attempt.left_out, publication.filled) == ({}, [])


@pytest.mark.parametrize(("field", "name"), [("social_title", TITLE), ("seo_title", "_yoast_wpseo_title")])
def test_spaces_alone_do_not_empty_theirs(owner, wp, connected, brief, field, name):
    Draft.objects.update(**{field: ""})
    sent(owner, brief, connected)
    wp.edit(wp.posts[0], meta=wp.posts[0]["meta"] | {name: "Theirs"})
    again(owner, brief, connected)
    again(owner, brief, connected, overwrite=asks(owner, brief)["version"])
    Draft.objects.update(**{field: " "})
    _, attempt = again(owner, brief, connected)
    assert attempt.asked == "" and wp.posts[0]["meta"][name] == "Theirs"


@pytest.mark.parametrize("source", ["featured", "attach"])
def test_an_image_source_chosen_in_aioseo_is_an_edit(owner, wp, connected, brief, source):
    use(wp, "aioseo")
    sent(owner, brief, connected)
    # Still on its default.
    _, attempt = again(owner, brief, connected)
    assert attempt.asked == ""
    post = wp.posts[0]
    # In the same second as the send, so its modified time says nothing.
    post["aioseo_meta_data"]["og_image_type"] = source
    made = picture(brief, "card.png", b"card")
    Draft.objects.update(social_mode="chosen", social_upload=made)
    _, attempt = again(owner, brief, connected)
    assert attempt.asked == "changed" and post["aioseo_meta_data"]["og_image_type"] == source
    # Once agreed to, it is ours.
    _, attempt = again(owner, brief, connected, overwrite=asks(owner, brief)["version"])
    assert attempt.asked == "" and post["aioseo_meta_data"]["og_image_type"] == "custom_image"
    _, attempt = again(owner, brief, connected)
    assert attempt.asked == ""


def test_a_known_image_source_written_over_by_a_lost_update(owner, wp, connected, brief):
    use(wp, "aioseo")
    sent(owner, brief, connected)
    post = wp.posts[0]
    wp.edit(post, aioseo_meta_data=post["aioseo_meta_data"] | {"og_image_type": "featured"})
    again(owner, brief, connected)
    again(owner, brief, connected, overwrite=asks(owner, brief)["version"])
    made = picture(brief, "card.png", b"card")
    Draft.objects.update(social_mode="chosen", social_upload=made)
    lose_the_next(wp)
    _, attempt = again(owner, brief, connected)
    assert attempt.error and post["aioseo_meta_data"]["og_image_type"] == "custom_image"
    _, attempt = again(owner, brief, connected)
    assert (attempt.asked, attempt.error) == ("", "")


def test_an_image_source_a_move_to_aioseo_filled_in(owner, wp, connected, brief):
    """Its import from another plugin sets one on every post, so by itself it is not an edit."""
    sent(owner, brief, connected)
    wp.switch_seo("aioseo")
    wp.posts[0]["aioseo_meta_data"] = {
        "title": "Gutter guards compared",
        "description": "Which guards are worth it?",
        "og_image_type": "content",
    }
    use(wp, "aioseo")
    for _ in range(2):
        _, attempt = again(owner, brief, connected)
        assert (attempt.asked, attempt.error) == ("", "")
    made = picture(brief, "card.png", b"card")
    Draft.objects.update(social_mode="chosen", social_upload=made)
    _, attempt = again(owner, brief, connected)
    assert attempt.asked == "changed"


def test_clearing_ours_asks_before_it_changes_their_image_source(owner, wp, connected, brief, card):
    sent(owner, brief, connected)
    wp.switch_seo("aioseo")
    wp.posts[0]["aioseo_meta_data"] = {
        "title": "Gutter guards compared",
        "description": "Which guards are worth it?",
        "og_title": "Share me",
        "og_description": "Go on",
        "og_image_type": "featured",
        "og_image_custom_url": None,
    }
    use(wp, "aioseo")
    Draft.objects.update(social_mode="featured", social_upload=None)
    _, attempt = again(owner, brief, connected)
    assert attempt.asked == "changed"
    assert wp.posts[0]["aioseo_meta_data"]["og_image_type"] == "featured"
    _, attempt = again(owner, brief, connected, overwrite=asks(owner, brief)["version"])
    assert attempt.asked == "" and wp.posts[0]["aioseo_meta_data"]["og_image_type"] == "default"
    _, attempt = again(owner, brief, connected)
    assert attempt.asked == ""


def test_clearing_a_title_a_lost_update_wrote_asks_about_theirs(owner, wp, connected, brief):
    publication, _ = sent(owner, brief, connected)
    from_before(publication)
    Draft.objects.update(social_title="Ours")
    lose_the_next(wp)
    _, attempt = again(owner, brief, connected)
    assert attempt.error
    wp.switch_seo("aioseo")
    wp.posts[0]["aioseo_meta_data"] = {
        "title": "Gutter guards compared",
        "description": "Which guards are worth it?",
        "og_title": "Theirs",
    }
    use(wp, "aioseo")
    Draft.objects.update(social_title="")
    _, attempt = again(owner, brief, connected)
    assert attempt.asked == "changed" and wp.posts[0]["aioseo_meta_data"]["og_title"] == "Theirs"


def test_the_same_words_as_theirs_are_not_asked_about(owner, wp, connected, brief):
    publication, _ = sent(owner, brief, connected)
    wp.posts[0]["meta"][TITLE] = "Tom &amp; theirs"
    from_before(publication)
    Draft.objects.update(social_title="Tom & theirs ")
    _, attempt = again(owner, brief, connected)
    assert (attempt.asked, attempt.error) == ("", "")


@pytest.mark.parametrize("same", [True, False])
def test_the_image_that_is_there_already_is_not_asked_about(owner, wp, connected, brief, same):
    own, other = picture(brief, "roof.png"), picture(brief, "gutter.png")
    write(brief, image(f"/api/uploads/{own.id}"), image(f"/api/uploads/{other.id}"))
    publication, _ = sent(owner, brief, connected)
    there = next(m for m in wp.media if "roof" in m["source_url"])
    wp.posts[0]["meta"] |= {
        "_yoast_wpseo_opengraph-image": there["source_url"],
        "_yoast_wpseo_opengraph-image-id": str(there["id"]),
    }
    from_before(publication)
    Draft.objects.update(social_mode="chosen", social_upload=own if same else other)
    _, attempt = again(owner, brief, connected)
    assert (attempt.asked, attempt.error) == ("" if same else "changed", "")
    assert len(wp.media) == 2


def test_a_new_plugin_with_a_copy_of_them_is_not_an_edit(owner, wp, connected, brief, card):
    sent(owner, brief, connected)
    url = wp.media[0]["source_url"]
    wp.switch_seo("aioseo")
    wp.posts[0]["aioseo_meta_data"] = {
        "title": "Gutter guards compared",
        "description": "Which guards are worth it?",
        **TAKES["aioseo"](url, 0),
    }
    use(wp, "aioseo")
    _, attempt = again(owner, brief, connected)
    assert (attempt.asked, attempt.error) == ("", "")
