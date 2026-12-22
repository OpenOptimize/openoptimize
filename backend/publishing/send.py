"""The job that sends a draft to WordPress for the first time. See docs/decisions/0068.

Two things must never happen: a second post, or a second copy of an image, because an answer was
lost. So each change to the site is asked for while this attempt's job row is held, which keeps
the queue from handing the job to anyone else meanwhile, and what came back is saved in that same
transaction. What a lost answer leaves behind is looked for before the same thing is asked again:
an image by a file name no other has, a post by its title, slug, user and time.
"""

from __future__ import annotations

import contextlib
import hashlib
import html
import logging
import re
import unicodedata
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID, uuid4

from django.utils import timezone

from accounts import access
from accounts.access import Action
from accounts.models import User, Workspace
from briefs import jobs, properties, render, uploads
from briefs.models import FEATURED_NONE, Brief, Draft, Job, Upload

from . import connect, posts
from .models import (
    Publication,
    PublishAttempt,
    PublishConnection,
    PublishedMedia,
    SeoPlugin,
    default_settings,
)
from .posts import Client, Media, Post, Refusal, SignedOut, TryAgain
from .requests import SignIn

log = logging.getLogger(__name__)

JOB_KIND = "publish"
# Three tries over about two minutes.
WAITS = (timedelta(seconds=30), timedelta(seconds=90))
TRIES = len(WAITS) + 1

# The choices made in the pane.
FILING = ("post_type", "status", "categories", "tags")

STOPPED = {
    "access": "This site needs reconnecting: the person who connected it no longer has access.",
    "unreadable": "OpenOptimize can't read this site's saved password. Reconnect it, then try again.",
    "refused": posts.SIGNED_OUT,
}
GONE = "This site was disconnected."
NO_ACCESS = "The person who sent this no longer has access to the brief."
BROKE = "Something went wrong while sending. Try again."
LOST_IMAGE = "An image in the draft is no longer here. Remove it or add it again, then send."
_EXTENSIONS = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/webp": "webp"}


@dataclass
class Sending:
    """One run of one attempt."""

    job: Job
    attempt: PublishAttempt
    publication: Publication

    @property
    def workspace(self) -> Workspace:
        return self.job.workspace


# --- starting one -----------------------------------------------------------------------------


class Busy(Exception):
    """It can't be sent now. The message is for the person."""


def start(
    workspace: Workspace, user: User, brief_id: UUID, connection_id: UUID, shown: dict | None = None
) -> Publication:
    """Queue a first send. Call it in a transaction, with the person's role held. Raises `Busy`,
    or `Brief.DoesNotExist` or `PublishConnection.DoesNotExist`. `shown` is how the person was
    told it would be filed, if they were: someone else may have changed that since."""
    attempt_id = uuid4()
    # First, as a job comes before the rest in the lock order. Undone with the transaction if not.
    job = jobs.enqueue(
        workspace,
        JOB_KIND,
        {"attempt_id": str(attempt_id), "brief_id": str(brief_id), "user_id": str(user.pk)},
    )
    saved = (
        PublishConnection.objects.in_workspace(workspace)
        .select_for_update()
        .get(id=connection_id, removed__isnull=True)
    )
    if why := connect.stopped(saved, workspace):
        raise Busy(STOPPED[why])
    brief = Brief.objects.in_workspace(workspace).select_for_update().get(id=brief_id)
    draft = Draft.objects.in_workspace(workspace).filter(brief=brief).first()
    if draft is None or draft.revision == 0:
        raise Busy("There's nothing in this draft to send yet.")
    rows = Publication.objects.in_workspace(workspace)
    found = rows.select_for_update().filter(brief=brief, connection=saved).first()
    if found is None:
        found = Publication.objects.create(workspace=workspace, brief=brief, connection=saved)
    if found.sending:
        raise Busy("This draft is already being sent.")
    if found.sent:
        raise Busy("This draft has already been sent to that site.")
    filing = {name: (default_settings() | found.settings)[name] for name in FILING}
    if shown is not None and _plainly(shown) != _plainly(filing):
        raise Busy("Someone has changed how this is filed. Check the choices, then send.")
    # What was agreed to is what goes, whatever is chosen while it waits its turn.
    job.payload = job.payload | {"filing": filing}
    job.save(update_fields=["payload"])
    status = filing["status"]
    if status not in ("draft", "pending"):
        raise Busy("Drafts can only be sent as a draft or for review for now.")
    PublishAttempt.objects.create(
        id=attempt_id,
        workspace=workspace,
        publication=found,
        connection=saved,
        user=user,
        action=PublishAttempt.Action.CREATE,
        status=status,
    )
    found.sending, found.progress, found.chosen = True, "Waiting to start", timezone.now()
    found.save(update_fields=["sending", "progress", "chosen"])
    return found


def _plainly(filing: dict) -> dict:
    """How a post is filed, without what the terms are called or the order they are in."""
    return {
        name: sorted(term["id"] for term in filing[name]) if name in ("categories", "tags") else filing[name]
        for name in FILING
    }


# --- the job ----------------------------------------------------------------------------------


def run(job: Job) -> None:
    sending = _begin(job)
    if sending is None:
        return
    try:
        _send(sending)
    except SignedOut as e:
        _mark_refused(sending)
        raise jobs.JobFailed(str(e)) from e
    except Refusal as e:
        raise jobs.JobFailed(str(e)) from e
    except TryAgain as e:
        _later(sending, str(e))


def _rows(sending_or_job) -> tuple:
    """The attempt and its publication, as rows to change."""
    job = sending_or_job.job if isinstance(sending_or_job, Sending) else sending_or_job
    attempts = PublishAttempt.objects.in_workspace(job.workspace).filter(id=job.payload["attempt_id"])
    return Publication.objects.in_workspace(job.workspace), attempts


def _begin(job: Job) -> Sending | None:
    with jobs.leased(job):
        publications, attempts = _rows(job)
        publication_id = attempts.values_list("publication_id", flat=True).first()
        publication = publications.select_for_update().filter(id=publication_id).first()
        attempt = attempts.select_for_update().filter(finished__isnull=True).first()
        if publication is None or attempt is None:
            return None  # the brief was deleted, or it is over
        if attempt.tries >= TRIES:
            raise jobs.JobFailed(BROKE)
        attempt.tries += 1
        attempt.save(update_fields=["tries"])
    return Sending(job, attempt, publication)


def _ready(sending: Sending) -> PublishConnection:
    """The connection, read again, if this may still go ahead. Asked before every change to the
    site: access can end, or the site be disconnected, while a send is under way."""
    if not access.can(
        sending.job.payload.get("user_id"), Action.CHANGE, sending.workspace, sending.publication.brief_id
    ):
        raise jobs.JobFailed(NO_ACCESS)
    saved = (
        PublishConnection.objects.in_workspace(sending.workspace)
        .filter(id=sending.publication.connection_id)
        .first()
    )
    if saved is None or saved.removed is not None:
        raise jobs.JobFailed(GONE)
    if why := connect.stopped(saved, sending.workspace):
        raise jobs.JobFailed(STOPPED[why])
    return saved


def _say(sending: Sending, text: str) -> None:
    """Say what is happening now, and show this attempt is alive."""
    with jobs.leased(sending.job):
        jobs.heartbeat(sending.job)
        publications, _ = _rows(sending)
        if not publications.filter(id=sending.publication.id).update(progress=text[:200]):
            raise jobs.Gone


def _send(sending: Sending) -> None:
    saved = _ready(sending)
    password = saved.password
    if password is None:
        raise Refusal(STOPPED["unreadable"])
    client = Client(saved.rest_root, SignIn(saved.login, password))
    if not sending.publication.sent:
        _say(sending, "Signing in to WordPress")
        client.check()
        made = _found_earlier(sending, client, saved)
        if made is None:
            payload = sending.attempt.sent or _prepare(sending, client, saved)
            made = _create(sending, client, saved, payload)
    else:
        made = client.read(sending.attempt.sent["rest_base"], sending.publication.post_id)
    _finish(sending, client, made)


# --- what is sent -----------------------------------------------------------------------------


def _prepare(sending: Sending, client: Client, saved: PublishConnection) -> dict:
    """Upload the images, then put together exactly what will be sent."""
    brief = (
        Brief.objects.in_workspace(sending.workspace)
        .select_related("draft")
        .filter(id=sending.publication.brief_id)
        .first()
    )
    if brief is None:
        raise jobs.Gone
    draft, choices = brief.draft, sending.job.payload["filing"]
    kind = _post_type(saved, choices.get("post_type", "post"))
    terms = _terms(client, kind, choices)

    try:
        plan = render.images(draft.doc, brief, "")
    except render.RenderError as e:
        raise _unrenderable(e) from e
    featured = _featured(brief, draft)
    wanted = list(plan["uploads"])
    if featured and featured["id"] and str(featured["id"]) not in wanted:
        wanted.append(str(featured["id"]))
    media = _upload_all(sending, client, saved, brief, wanted, _described(brief, draft, featured))

    try:
        given = {upload_id: {"id": m.id, "url": m.url} for upload_id, m in media.items()}
        post = render.wordpress(draft.doc, brief, "", given)
    except render.RenderError as e:
        raise _unrenderable(e) from e
    excerpt = draft.excerpt or (draft.description if saved.description_as_excerpt else "")
    return {
        "post_type": kind["type"],
        "rest_base": kind["rest_base"],
        "status": sending.attempt.status,
        "title": post["title_html"],
        "slug": draft.slug or properties.slug_of(brief.keyword),
        "excerpt": excerpt,
        "content": post["content"],
        "content_hash": hashlib.sha256(post["content"].encode()).hexdigest(),
        **terms,
        "featured_media": media[str(featured["id"])].id if featured and featured["id"] else None,
        "media": {upload_id: m.id for upload_id, m in media.items()},
        "seo": {
            "plugin": saved.seo_plugin_used,
            "title": draft.seo_title,
            "description": draft.description,
        },
        "outside_images": post["outside_images"],
        "featured_outside": bool(featured and not featured["id"]),
        "revision": draft.revision,
        "score": draft.score,
    }


def _unrenderable(error: render.RenderError) -> Exception:
    if error.code == "missing_uploads":
        return Refusal(LOST_IMAGE)
    if error.code == "no_title":
        return Refusal("The draft needs a heading at the top: it becomes the post's title.")
    return error


def _post_type(saved: PublishConnection, wanted: str) -> dict:
    found = next((kind for kind in saved.post_types if kind["type"] == wanted), None)
    if found is None:
        raise Refusal("That post type isn't on the site any more. Reconnect the site, or choose another.")
    return found


def _terms(client: Client, kind: dict, choices: dict) -> dict:
    """The ids to file it under, all of which WordPress still has."""
    found: dict = {"term_names": {}}
    for name, taxonomy in (("categories", "category"), ("tags", "post_tag")):
        chosen = choices.get(name) or []
        if taxonomy not in kind["taxonomies"]:
            chosen = []
        if chosen and (gone := client.missing_terms(name, chosen)):
            one = "category" if name == "categories" else "tag"
            raise Refusal(f"WordPress no longer has the {one} “{gone[0]}”. Choose another, then send again.")
        found[name] = [term["id"] for term in chosen]
        # For the history: what they were called when it was sent.
        found["term_names"][name] = [term["name"] for term in chosen]
    return found


def _featured(brief: Brief, draft: Draft) -> dict | None:
    if draft.featured_mode == FEATURED_NONE:
        return None
    return properties.out(brief, draft, "")["featured"]["resolved"]


def _described(brief: Brief, draft: Draft, featured: dict | None) -> dict[str, tuple[str, str]]:
    """The alt text and caption of each image, from where the draft first shows it. The featured
    image's own alt text comes first: the post's blocks carry theirs, but WordPress shows the
    featured image with what the library says."""
    found: dict[str, tuple[str, str]] = {}
    for attrs in properties.images_in(uploads.kept_doc(draft.doc, "", brief)):
        upload_id = uploads.upload_of(attrs["src"], "")
        if upload_id is not None:
            found.setdefault(str(upload_id), (str(attrs.get("alt") or ""), str(attrs.get("caption") or "")))
    if featured and featured["id"]:
        alt, caption = found.get(str(featured["id"]), ("", ""))
        found[str(featured["id"])] = (featured["alt"] or alt, caption)
    return found


# --- images -----------------------------------------------------------------------------------


def _stem(name: str, upload_id: UUID) -> str:
    """The image's file name in WordPress: its own, and enough of its id that no other has it, so
    one whose answer was lost can be found."""
    plain = unicodedata.normalize("NFKD", name.rsplit(".", 1)[0]).encode("ascii", "ignore").decode()
    words = re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")[:80].strip("-")
    return f"{words or 'image'}-{upload_id.hex[:12]}"


def _upload_all(
    sending: Sending,
    client: Client,
    saved: PublishConnection,
    brief: Brief,
    wanted: list[str],
    described: dict[str, tuple[str, str]],
) -> dict[str, Media]:
    """Each image in the media library, sent only if it isn't there already."""
    if not wanted:
        return {}
    mine = Upload.objects.in_workspace(sending.workspace).filter(brief=brief)
    if mine.filter(id__in=wanted).count() != len(set(wanted)):
        raise Refusal(LOST_IMAGE)
    rows = PublishedMedia.objects.in_workspace(sending.workspace).filter(connection=saved)
    known = dict(rows.filter(upload_id__in=wanted).values_list("upload_id", "media_id"))
    # One deleted from the library since has to go again.
    there = client.media(list(known.values())) if known else {}
    found = {str(u): there[m] for u, m in known.items() if m in there}
    left = [upload_id for upload_id in wanted if upload_id not in found]
    for n, upload_id in enumerate(left, 1):
        _say(sending, f"Uploading {n} of {len(left)} images" if len(left) > 1 else "Uploading the image")
        found[upload_id] = _upload(sending, client, mine, upload_id, described.get(upload_id, ("", "")))
    return found


def _upload(sending: Sending, client: Client, mine, upload_id: str, words: tuple[str, str]) -> Media:
    image = mine.filter(id=upload_id).first()
    if image is None:
        raise Refusal(LOST_IMAGE)
    what = f"the image “{image.name}”" if image.name else "an image"
    stem = _stem(image.name, image.id)
    data = bytes(image.data)
    with jobs.leased(sending.job):
        saved = _ready(sending)
        media = client.find_media(stem) or client.upload(
            stem, _EXTENSIONS[image.kind], image.kind, data, what
        )
        client.describe(media, *words, what)
        # In the lock order, and its parents held before the row that points at them.
        connections = PublishConnection.objects.in_workspace(sending.workspace)
        connections.select_for_update().filter(id=saved.id).first()
        if not mine.select_for_update().filter(id=image.id).values_list("id", flat=True).first():
            raise jobs.Gone
        PublishedMedia.objects.update_or_create(
            upload_id=image.id,
            connection=saved,
            defaults={
                "workspace": sending.workspace,
                "media_id": media.id,
                "address": media.url,
                "bytes_hash": hashlib.sha256(data).hexdigest(),
            },
        )
    return media


# --- the post ---------------------------------------------------------------------------------


def _body(sent: dict) -> dict:
    """The request, from what is written down as sent."""
    body = {name: sent[name] for name in ("title", "slug", "status", "content")}
    # An excerpt is read as HTML too.
    body["excerpt"] = html.escape(sent["excerpt"], quote=False)
    for name in ("categories", "tags", "featured_media"):
        if sent[name]:
            body[name] = sent[name]
    seo = sent["seo"]
    return body | posts.seo_payload(seo["plugin"], seo["title"], seo["description"])


def _found_earlier(sending: Sending, client: Client, saved: PublishConnection) -> Post | None:
    """A post an earlier request made without its answer reaching us, by this attempt or one
    before it. Nothing new is asked for until this has had an answer."""
    unsure = list(
        PublishAttempt.objects.in_workspace(sending.workspace)
        .filter(publication=sending.publication, create_began__isnull=False)
        .order_by("create_began")
    )
    if not unsure:
        return None
    _say(sending, "Checking whether the last try reached WordPress")
    same_site = PublishConnection.objects.in_workspace(sending.workspace).filter(rest_root=saved.rest_root)
    known = set(
        Publication.objects.in_workspace(sending.workspace)
        .filter(connection__in=same_site, post_id__isnull=False)
        .values_list("post_id", flat=True)
    )
    for attempt in unsure:
        sent = attempt.sent
        by = sent["as_user"]
        if by["id"] != saved.remote_user_id and "edit_others_posts" not in saved.capabilities:
            # Its list would leave the post out, which would read as "there is none".
            raise Refusal(
                f"An earlier try as “{by['login']}” may have made this post, and “{saved.login}” can't "
                f"see that user's posts. Reconnect the site as “{by['login']}” or as an Editor, "
                "then try again."
            )
        found = client.find(
            sent["rest_base"], by["id"], sent["title"], sent["slug"], attempt.create_began, known
        )
        if found is not None:
            with jobs.leased(sending.job):
                # What reached the site is what that request held, whichever attempt finds it.
                _record(sending, found, sent)
                if attempt.id != sending.attempt.id:
                    left_out = {"adopted": True} | ({"older": True} if _moved_on(sending, sent) else {})
                    publications, attempts = _rows(sending)
                    publications.filter(id=sending.publication.id).update(post_modified=None)
                    attempts.update(left_out=left_out)
                    sending.attempt.left_out = left_out
            return found
    return None


def _moved_on(sending: Sending, sent: dict) -> bool:
    """Whether the draft has been changed since this was sent."""
    drafts = Draft.objects.in_workspace(sending.workspace).filter(brief_id=sending.publication.brief_id)
    return not drafts.filter(revision=sent["revision"]).exists()


def _create(sending: Sending, client: Client, saved: PublishConnection, sent: dict) -> Post:
    _say(sending, "Creating the draft" if sent["status"] == "draft" else "Creating the post")
    _, attempts = _rows(sending)
    sent = sent | {"as_user": {"id": saved.remote_user_id, "login": saved.login}}
    began = sending.attempt.create_began or posts.since(client.clock)
    with jobs.leased(sending.job):
        # Written down before it is asked for, so a crash from here on is known about.
        if not attempts.update(sent=sent, create_began=began):
            raise jobs.Gone
    sending.attempt.sent = sent
    try:
        with jobs.leased(sending.job):
            _ready(sending)
            made = client.create(sent["rest_base"], _body(sent))
            _record(sending, made, sent)
        return made
    except Refusal as e:
        # It said no, but only some of its reasons come before it makes the post.
        if e.code not in posts.MADE_NOTHING and (made := _found_earlier(sending, client, saved)):
            return made
        with jobs.leased(sending.job):
            attempts.update(create_began=None)
        raise


def _record(sending: Sending, post: Post, sent: dict) -> None:
    """Write down the post, holding the job."""
    publications, attempts = _rows(sending)
    changed = publications.filter(id=sending.publication.id).update(
        **_as_reported(post),
        sent_revision=sent["revision"],
        sent_hash=sent["content_hash"],
        sent_score=sent["score"],
        sent_at=timezone.now(),
    )
    attempts.update(
        sent=sent,
        create_began=None,
        response_code=post.code,
        post_id=post.id,
        post_link=post.link,
        post_status=post.status,
    )
    if not changed:
        raise jobs.Gone
    sending.publication.post_id = post.id
    sending.attempt.sent = sent


def _as_reported(post: Post) -> dict:
    return {
        "post_id": post.id,
        "post_link": post.link,
        "post_type": post.type,
        "post_status": post.status,
        "post_slug": post.slug,
        "post_modified": post.modified,
    }


def _finish(sending: Sending, client: Client, made: Post) -> None:
    """The post is there. Whatever goes wrong from here is said beside it, not instead of it."""
    sent = sending.attempt.sent
    seo = sent["seo"]
    left_out: dict = dict(sending.attempt.left_out)
    wanted = [name for name in ("title", "description") if seo[name]]
    plugin = seo["plugin"]
    _say(sending, "Checking the post")
    if wanted and plugin == SeoPlugin.RANK_MATH and "adopted" in left_out:
        # Someone may have written their own in WordPress since the try that made it.
        left_out["seo"] = wanted
    elif wanted and plugin == SeoPlugin.RANK_MATH:
        try:
            with jobs.leased(sending.job):
                _ready(sending)
                client.rank_math(made.id, seo["title"], seo["description"])
            # It says yes to anything and shows nothing back.
            left_out["seo_unconfirmed"] = True
        except (Refusal, TryAgain):
            left_out["seo"] = wanted
    # If it can't be read back, what it said when it made the post stands.
    with contextlib.suppress(Refusal, TryAgain):
        made = client.read(sent["rest_base"], made.id)
    if wanted and plugin in (SeoPlugin.YOAST, SeoPlugin.AIOSEO, SeoPlugin.SEOPRESS):
        if missing := posts.seo_missing(plugin, made.data, seo["title"], seo["description"]):
            left_out["seo"] = missing
    elif wanted and plugin != SeoPlugin.RANK_MATH:
        left_out["seo"] = wanted
    if sent["featured_outside"]:
        left_out["featured"] = True
    with jobs.leased(sending.job):
        publications, attempts = _rows(sending)
        reported = _as_reported(made)
        if "adopted" in left_out:
            # Someone may have changed it in WordPress since the try that made it, and nothing
            # there tells. With no time to go by, an update has to ask before it overwrites.
            reported["post_modified"] = None
        publications.filter(id=sending.publication.id).update(**reported, sending=False, progress="")
        attempts.update(
            finished=timezone.now(),
            left_out=left_out,
            post_link=made.link,
            post_status=made.status,
            error="",
        )
        jobs.finish(sending.job)


# --- when it doesn't work -----------------------------------------------------------------------


def _later(sending: Sending, why: str) -> None:
    """Try again soon with a new job, or give up after the last try."""
    if sending.attempt.tries >= TRIES:
        raise jobs.JobFailed(f"{why} OpenOptimize tried {TRIES} times. Try again later.")
    with jobs.leased(sending.job):
        again = jobs.enqueue(sending.workspace, JOB_KIND, sending.job.payload)
        Job.objects.in_workspace(sending.workspace).filter(id=again.id).update(
            run_after=timezone.now() + WAITS[sending.attempt.tries - 1]
        )
        publications, _ = _rows(sending)
        publications.filter(id=sending.publication.id).update(progress=f"{why} Trying again soon"[:200])
        jobs.finish(sending.job)


def _mark_refused(sending: Sending) -> None:
    with jobs.leased(sending.job):
        connect.mark_refused(
            sending.workspace, sending.publication.connection_id, sending.job.locked or timezone.now()
        )


def failed(job: Job) -> None:
    """End the attempt with the job. Called holding the job, by whatever ends it."""
    publications, attempts = _rows(job)
    message = job.result["error"] if isinstance(job.result, dict) and "error" in job.result else BROKE
    publication_id = attempts.values_list("publication_id", flat=True).first()
    # The publication before its attempt, as everywhere.
    publications.filter(id=publication_id).update(sending=False, progress="")
    going, now = attempts.filter(finished__isnull=True), timezone.now()
    # Once the post is there, it was sent, even if the last checks on it never got to run.
    made = going.filter(post_id__isnull=False)
    if (left_out := made.values_list("left_out", flat=True).first()) is not None:
        made.update(finished=now, left_out=left_out | {"unchecked": True})
    else:
        going.update(finished=now, error=message[:500])
