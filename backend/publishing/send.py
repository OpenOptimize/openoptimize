"""The job that sends a draft to WordPress, or updates the post it made. See docs/decisions/0068.

Two things must never happen: a second post, or a second copy of an image, because an answer was
lost. So each change to the site is asked for while this attempt's job row is held, which keeps
the queue from handing the job to anyone else meanwhile, and what came back is saved in that same
transaction. What a lost answer leaves behind is looked for before the same thing is asked again:
an image by a file name no other has, a post by its title, slug, user and time.

A third is overwriting what someone wrote in WordPress. An update reads the post first, and stops
to ask if it isn't as the last send left it.
"""

from __future__ import annotations

import contextlib
import hashlib
import html
import logging
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from urllib.parse import unquote, urlsplit
from uuid import UUID, uuid4

from django.db import transaction
from django.utils import timezone

from accounts import access
from accounts.access import Action
from accounts.models import User, Workspace, hold_workspace
from briefs import history, jobs, properties, render, uploads
from briefs.models import FEATURED_NONE, SOCIAL_CHOSEN, Brief, Draft, Job, Upload

from . import connect, existing, posts, signals, times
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
FILING = ("post_type", "status", "date", "categories", "tags")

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


# A post people can see now. An update to it shows at once.
LIVE = "publish"
SCHEDULED = "future"
GOES_LIVE = (SCHEDULED, LIVE, "private")
# A post still being worked on, which an update may give any status.
UNPUBLISHED = ("draft", "pending")
# Those with an address someone may already use.
SEEN = (LIVE, "private")
STATUSES = (*UNPUBLISHED, *GOES_LIVE)


class Why:
    """What a send stops to ask about."""

    CHANGED = "changed"
    # Nothing says whether it was: the answer that would have told was lost.
    UNSURE = "unsure"
    TRASHED = "trashed"
    DELETED = "deleted"
    LIVE = "live"
    # A post is there already that this draft may be meant for.
    EXISTS = "exists"
    # Whether one is there already couldn't be told.
    UNCHECKED = "unchecked"


class Ask(Exception):
    """Someone has to choose before anything is written."""

    def __init__(
        self,
        why: str,
        post: Post | None = None,
        match: existing.Match | None = None,
        seen: Post | None = None,
    ) -> None:
        super().__init__(why)
        # `seen` is one that was found and couldn't be read.
        self.why, self.post, self.match, self.seen = why, post, match, seen


@dataclass
class Sending:
    """One run of one attempt."""

    job: Job
    attempt: PublishAttempt
    publication: Publication
    # SEO fields an update wrote without its answer reaching us, once it is known to have landed.
    heard_seo: dict = field(default_factory=dict)
    # Social fields found in the post that nobody has been asked about.
    unasked: dict = field(default_factory=dict)

    @property
    def workspace(self) -> Workspace:
        return self.job.workspace


# --- starting one -----------------------------------------------------------------------------


class Busy(Exception):
    """It can't be sent now. The message is for the person."""


class NotAllowed(Exception):
    """This person, or the site's own user, may not do this. The message is for the person."""


MOVED_ON = (
    "The draft was changed after this was pressed, so nothing went live. Look it over, then send it again."
)
PASSED = (
    "That time has passed on the site's clock, or is less than a minute away. Choose a later one, or "
    "publish it now."
)
NO_TOKENS = (
    "Access tokens can't publish live on this site, or change what is live there. An owner or admin can "
    "allow it in Settings → Integrations, by editing the site."
)
NEEDS_LIVE = "This would publish, schedule or change a live post. Send `live` as true to go ahead."
TOKEN_GONE = "The access token that sent this was revoked."
NOT_THEIRS = (
    "The WordPress user this site is connected as can't edit that post. Send a new draft, or reconnect "
    "as an Editor."
)
ONLY_ADMINS = "Only owners and admins can publish live on this site, or change what is live there."


def may_go_live(saved: PublishConnection, manages: bool) -> bool:
    """Whether someone who may send may also schedule, publish, or change what is live.
    `manages` is whether they are an owner or admin."""
    return manages or saved.who_publishes_live == PublishConnection.LivePublishers.MEMBERS


def can_publish(saved: PublishConnection, post_type: str) -> bool:
    """Whether the site's own user may, from what was found when it was connected. Only pages
    have a permission of their own here: another type's name isn't told, and WordPress decides."""
    return ("publish_pages" if post_type == "page" else "publish_posts") in saved.capabilities


def needs_leave(status: str) -> bool:
    """Whether only some may give a post this status, or change one that has it. A status a plugin
    made up counts, as it may well be public."""
    return status not in (*UNPUBLISHED, "trash", "deleted", "")


def check_live(saved: PublishConnection, manages: bool, post_type: str, *, by_token: bool = False) -> None:
    if by_token and not saved.tokens_publish_live:
        raise NotAllowed(NO_TOKENS)
    if not may_go_live(saved, manages):
        raise NotAllowed(ONLY_ADMINS)
    if not can_publish(saved, post_type):
        raise NotAllowed(
            # A token isn't told who signs in there.
            f"The WordPress user {'' if by_token else f'“{saved.login}” '}can't publish. Send it for "
            "review, or reconnect as an Editor."
        )


def becomes(wanted: str, current: str) -> str:
    """The status an update leaves a post with. What is published or private stays so: nothing is
    taken down from here. A scheduled one can be moved or published now."""
    if current in UNPUBLISHED or (current == SCHEDULED and wanted in (SCHEDULED, LIVE)):
        return wanted
    return current


def stands(publication: Publication) -> str:
    """The status its post has now, as far as can be told without asking. A scheduled one whose time
    has come is taken to be live: WordPress publishes it by itself, and tells nobody."""
    status, date = publication.post_status or "", publication.post_date
    return LIVE if status == SCHEDULED and date and date <= _now() else status


def start(
    workspace: Workspace,
    user: User,
    brief_id: UUID,
    connection_id: UUID,
    *,
    manages: bool,
    shown: dict | None = None,
    revision: int | None = None,
    overwrite: str = "",
    live: bool = False,
    as_new: bool = False,
    token_id: UUID | None = None,
    settings: dict | None = None,
) -> Publication:
    """Queue a send: a new post the first time, then an update of it. Call it in a transaction,
    with the person's role held. Raises `Busy`, `NotAllowed`, `Brief.DoesNotExist` or
    `PublishConnection.DoesNotExist`. `manages` is whether they are an owner or admin.
    `token_id` is the access token they sent it with, if they did: nothing was confirmed on
    screen then, so going live needs `live`. `settings` changes how it is filed first, and is kept
    only if the send is taken.

    `shown` is how the person was told it would be filed, if they were: someone else may have
    changed that since. `revision` is the draft they had on screen. Both are needed for anything
    live, which nobody should put on a site without having seen it.

    The last three are the person's answers to an `Ask`. `overwrite` is when the post was last
    changed, as they were shown it, so a change made after that is asked about again. After
    `Why.EXISTS` it links the draft to the post that was found. `as_new` makes a new draft whatever
    is there, and may be given before anything was asked."""
    attempt_id = uuid4()
    # First, as a job comes before the rest in the lock order. Undone with the transaction if not.
    job = jobs.enqueue(
        workspace,
        JOB_KIND,
        {
            "attempt_id": str(attempt_id),
            "brief_id": str(brief_id),
            "user_id": str(user.pk),
            "overwrite": overwrite,
            "live": live,
            "as_new": as_new,
        }
        | ({"token_id": str(token_id)} if token_id else {}),
    )
    saved = (
        PublishConnection.objects.in_workspace(workspace)
        .select_for_update()
        .get(id=connection_id, removed__isnull=True)
    )
    if why := connect.stopped(saved, workspace):
        raise Busy(STOPPED[why])
    if settings:
        from . import choices  # it is built on this module

        choices.keep(
            workspace, brief_id, connection_id, settings, manages=manages, by_token=token_id is not None
        )
    brief = Brief.objects.in_workspace(workspace).select_for_update().get(id=brief_id)
    draft = Draft.objects.in_workspace(workspace).filter(brief=brief).first()
    if draft is None or draft.revision == 0:
        raise Busy("There's nothing in this draft to send yet.")
    if revision is not None and revision != draft.revision:
        raise Busy(
            "Someone has changed this draft since that revision. Read it again, then send."
            if token_id
            else "Someone has changed this draft since you opened it. Reload the page to see it, then send."
        )
    rows = Publication.objects.in_workspace(workspace)
    found = rows.select_for_update().filter(brief=brief, connection=saved).first()
    if found is None:
        found = Publication.objects.create(workspace=workspace, brief=brief, connection=saved)
    if found.sending:
        raise Busy("This draft is already being sent.")
    why = found.asks.get("why")
    # The last two only for a send queued by an earlier version, which asked them of these as well.
    replaced = (Why.CHANGED, Why.UNSURE, Why.TRASHED, Why.DELETED, Why.EXISTS, Why.UNCHECKED)
    if as_new and found.sent and why not in replaced:
        raise Busy("This draft already has a post in WordPress. Update that post instead.")
    filing = {name: (default_settings() | found.settings)[name] for name in FILING}
    if shown is not None and _plainly(shown) != _plainly(filing):
        raise Busy("Someone has changed how this is filed. Check the choices, then send.")
    answered = not as_new and (overwrite == found.asks.get("version") or (live and why == Why.LIVE))
    # On screen the revision says it. A script is held to the address it was told of.
    shown_slug = found.asks.get("slug") if answered and token_id is not None else None
    if why == Why.EXISTS and not as_new and overwrite == found.asks["version"]:
        if not found.asks["found"]["can_update"]:
            raise Busy(NOT_THEIRS)
        link(found, _as_asked(found.asks))
        # It stays the type it is, and waiting for review if it was.
        filing |= {"post_type": found.post_type, "status": found.settings["status"]}
    # What was agreed to is what goes, whatever is chosen while it waits its turn.
    # Beside a post someone else has been working on, the new one starts as a draft. So does one
    # that would go live at an address nobody has been shown, or beside one found there.
    status, current = filing["status"], stands(found) if found.sent and not as_new else ""
    beside = why in (Why.CHANGED, Why.UNSURE, Why.EXISTS, Why.UNCHECKED)
    if as_new and (not found.sent or beside or status in GOES_LIVE):
        status = "draft"
    ends = becomes(status, current) if current else status
    if needs_leave(ends):
        kind = found.post_type if current else filing["post_type"]
        check_live(saved, manages, kind, by_token=token_id is not None)
        if token_id is not None and not live:
            raise Busy(NEEDS_LIVE)
        if token_id is None and (shown is None or revision is None):
            raise Busy("Reload the page to see what would go live, then send.")
    when = None
    if ends == SCHEDULED and status == SCHEDULED:
        when = _when(filing["date"], saved)
    job.payload = job.payload | {
        "filing": filing,
        "when": when.isoformat() if when else "",
        "revision": draft.revision,
    }
    if shown_slug is not None:
        job.payload["slug"] = shown_slug
    job.save(update_fields=["payload"])
    PublishAttempt.objects.create(
        id=attempt_id,
        workspace=workspace,
        publication=found,
        connection=saved,
        user=user,
        action=PublishAttempt.Action.UPDATE if found.sent and not as_new else PublishAttempt.Action.CREATE,
        status=status,
    )
    found.sending, found.progress, found.chosen = True, "Waiting to start", timezone.now()
    found.save(update_fields=["sending", "progress", "chosen"])
    return found


def link(row: Publication, post: dict) -> None:
    """Point a publication at a post that is there already. Nothing is written in WordPress. Call it
    with the row held. How the post was left isn't known, so the first update has to be agreed to."""
    for name, value in post.items():
        setattr(row, name, value)
    row.linked, row.left, row.filled, row.asks = True, {}, [], {}
    chosen = status_chosen(row.settings)
    kept = row.post_status if row.post_status in UNPUBLISHED else "draft"
    row.settings = default_settings() | row.settings
    row.settings |= {
        "post_type": row.post_type,
        "status": row.settings["status"] if chosen else kept,
        "status_chosen": chosen,
    }
    row.save(update_fields=[*post, "linked", "left", "filled", "asks", "settings"])
    # A post an earlier try may have made isn't the one that was picked.
    attempts = PublishAttempt.objects.in_workspace(row.workspace).filter(publication=row)
    attempts.update(create_began=None)


def unlink(row: Publication) -> None:
    """Undo `link`. Call it with the row held."""
    names = ("post_id", "post_link", "post_type", "post_status", "post_slug", "post_date", "post_modified")
    for name in names:
        setattr(row, name, None)
    row.linked, row.left, row.filled, row.asks = False, {}, [], {}
    if not status_chosen(row.settings):
        row.settings = row.settings | {"status": "draft"}
    row.save(update_fields=[*names, "linked", "left", "filled", "asks", "settings"])


def status_chosen(settings: dict) -> bool:
    """Whether someone picked the status, for this draft. One from before 1.9 doesn't say, and may
    only have been left at Draft."""
    return settings.get("status_chosen", settings.get("status", "draft") != "draft")


def status_for(settings: dict, current: str) -> str:
    """The status to ask for in the first update of a post that was there before the draft: its own,
    if nobody picked one. A page waiting for review shouldn't quietly stop waiting."""
    status = (default_settings() | settings)["status"]
    return current if current in UNPUBLISHED and not status_chosen(settings) else status


def only_linked(row: Publication) -> bool:
    """Whether it was linked to its post and nothing has gone there from here, or may have."""
    if not row.linked or row.sending or row.sent_at is not None:
        return False
    attempts = PublishAttempt.objects.in_workspace(row.workspace).filter(publication=row)
    return not attempts.filter(update_began__isnull=False).exists()


def _as_asked(asks: dict) -> dict:
    """The post a question was about, as it was found."""
    found = asks["found"]
    return {
        "post_id": found["id"],
        "post_link": asks["link"],
        "post_type": found["type"],
        "post_status": found["status"],
        "post_slug": found["slug"],
        "post_date": datetime.fromisoformat(found["date"]) if found["date"] else None,
        "post_modified": None,
    }


def _now() -> datetime:
    return timezone.now()


def _when(wall: str | None, saved: PublishConnection) -> datetime:
    if not wall:
        raise Busy("Choose when it should go live.")
    try:
        when = times.moment(wall, saved.time_zone)
    except times.NoSuchTime as e:
        raise Busy(str(e)) from e
    if when <= _now() + timedelta(minutes=1):
        # WordPress would publish it at once.
        raise Busy(PASSED)
    return when


def _plainly(filing: dict) -> dict:
    """How a post is filed, without what the terms are called, the order they are in, or a date
    that isn't used."""
    plain = {name: filing[name] for name in FILING}
    for name in ("categories", "tags"):
        plain[name] = sorted(term["id"] for term in filing[name])
    if filing["status"] != SCHEDULED:
        plain["date"] = None
    return plain


# --- the job ----------------------------------------------------------------------------------


def run(job: Job) -> None:
    sending = _begin(job)
    if sending is None:
        return
    try:
        _send(sending)
    except Ask as e:
        _stop(sending, e)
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
    token_id = sending.job.payload.get("token_id")
    if token_id and not _token_works(sending.workspace, token_id):
        raise jobs.JobFailed(TOKEN_GONE)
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


def _token_works(workspace: Workspace, token_id: str) -> bool:
    # Here, as the public API is built on this module.
    from publicapi.models import ApiToken

    return ApiToken.objects.in_workspace(workspace).filter(id=token_id, revoked__isnull=True).exists()


class Barred(jobs.JobFailed):
    """Whoever sent it may not change what is live."""


def _ready_for(sending: Sending, status: str) -> PublishConnection:
    """The same, for a change that leaves the post with this status."""
    saved = _ready(sending)
    if needs_leave(status):
        manages = access.can(sending.job.payload.get("user_id"), Action.MANAGE, sending.workspace)
        if not may_go_live(saved, manages):
            raise Barred(ONLY_ADMINS)
        if sending.job.payload.get("token_id") and not saved.tokens_publish_live:
            raise Barred(NO_TOKENS)
        # The post may turn out to be scheduled or private when a draft was expected.
        if sending.job.payload.get("token_id") and not sending.job.payload.get("live"):
            raise Barred(NEEDS_LIVE)
    return saved


def _as_agreed(sending: Sending, status: str, revision: int) -> None:
    """Refuse to put on a live page words that were saved after someone agreed to it: a guest, or
    whoever has an editing link, may have written them."""
    if needs_leave(status) and revision != sending.job.payload["revision"]:
        raise Refusal(MOVED_ON)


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
    if sending.attempt.post_id is None:
        _say(sending, "Signing in to WordPress")
        client.check()
        made = _found_earlier(sending, client, saved)
        if made is None and sending.attempt.action == PublishAttempt.Action.UPDATE:
            made = _update(sending, client, saved)
        elif made is None:
            _look(sending, client, saved)
            payload = sending.attempt.sent or _prepare(sending, client, saved, sending.attempt.status)
            if payload["media"]:
                # The images can take minutes, and someone may have made it since.
                _look(sending, client, saved)
            made = _create(sending, client, saved, payload)
    else:
        made = client.read(sending.attempt.sent["rest_base"], sending.attempt.post_id)
        if _by_rank_math(sending.attempt.sent):
            # It stopped part way, and this plugin shows nothing of its fields: they may have been
            # changed there since.
            sending.attempt.left_out = sending.attempt.left_out | {"recovered": True}
    _finish(sending, client, made)


def _look(sending: Sending, client: Client, saved: PublishConnection) -> None:
    """Stop to ask if the post this would make seems to be there already. A person is asked before
    they send, but a script isn't, and someone else can make it meanwhile."""
    # It has a post when this makes one in its place, whatever the job says of that.
    if sending.job.payload.get("as_new") or sending.publication.sent:
        return

    def alive() -> None:
        _say(sending, "Looking for the post on the site")

    alive()
    brief = (
        Brief.objects.in_workspace(sending.workspace)
        .select_related("draft", "page")
        .filter(id=sending.publication.brief_id)
        .first()
    )
    if brief is None:
        raise jobs.Gone
    slug = brief.draft.slug or properties.slug_of(brief.keyword)
    kind = sending.job.payload["filing"].get("post_type", "post")
    found = existing.look(client, saved, existing.came_from(brief), slug, first=kind, alive=alive)
    if found.match is not None:
        raise Ask(Why.EXISTS, found.match.post, found.match)
    if found.unchecked:
        if found.again and sending.attempt.tries < TRIES:
            raise TryAgain("OpenOptimize couldn't look through the site.")
        raise Ask(Why.UNCHECKED, seen=found.seen)


# --- what is sent -----------------------------------------------------------------------------


def _prepare(
    sending: Sending, client: Client, saved: PublishConnection, ends: str, last: list[dict] | None = None
) -> dict:
    """Upload the images, then put together exactly what will be sent, which leaves the post with
    the status `ends`. For an update, `last` is
    what the post was last sent, then anything sent since that may have reached it."""
    brief = (
        Brief.objects.in_workspace(sending.workspace)
        .select_related("draft")
        .filter(id=sending.publication.brief_id)
        .first()
    )
    if brief is None:
        raise jobs.Gone
    draft, choices = brief.draft, sending.job.payload["filing"]
    _as_agreed(sending, ends, draft.revision)
    kept = _keep_draft(sending, draft)
    # A post there keeps its type.
    wanted_type = choices.get("post_type", "post") if last is None else sending.publication.post_type
    kind = _post_type(saved, wanted_type)
    terms = _terms(client, kind, choices)

    try:
        plan = render.images(draft.doc, brief, "")
    except render.RenderError as e:
        raise _unrenderable(e) from e
    featured = _featured(brief, draft)
    wanted = list(plan["uploads"])
    if featured and featured["id"] and str(featured["id"]) not in wanted:
        wanted.append(str(featured["id"]))
    social = _social_image(draft, saved)
    if social and social not in wanted:
        wanted.append(social)
    described = _described(brief, draft, featured)
    media = _upload_all(sending, client, saved, brief, wanted, described)
    # The library's words are what WordPress shows a featured image with.
    if featured and featured["id"]:
        _describe_again(sending, client, saved, str(featured["id"]), described)

    try:
        given = {upload_id: {"id": m.id, "url": m.url} for upload_id, m in media.items()}
        post = render.wordpress(draft.doc, brief, "", given)
    except render.RenderError as e:
        raise _unrenderable(e) from e
    # Spaces alone are nothing, and would empty the one in WordPress.
    excerpt = draft.excerpt.strip() or (draft.description.strip() if saved.description_as_excerpt else "")
    sent = {
        "post_type": kind["type"],
        "rest_base": kind["rest_base"],
        "status": sending.attempt.status,
        # The moment, not the site's clock: that way nothing depends on its zone staying the same.
        "date_gmt": sending.job.payload.get("when", ""),
        "title": post["title_html"],
        "slug": slug_for(sending.publication, draft.slug, brief.keyword),
        "excerpt": excerpt,
        "content": post["content"],
        "content_hash": hashlib.sha256(post["content"].encode()).hexdigest(),
        **terms,
        "featured_media": media[str(featured["id"])].id if featured and featured["id"] else None,
        "media": {upload_id: m.id for upload_id, m in media.items()},
        "seo": {
            "plugin": saved.seo_plugin_used,
            **_seo_of(draft, media),
        },
        "outside_images": post["outside_images"],
        "featured_outside": bool(featured and not featured["id"]),
        "revision": draft.revision,
        "score": draft.score,
        # The version of the draft in its history that this is (decision 0132).
        "kept": kept,
    }
    if last is not None:
        sent |= {
            "cleared": _to_clear(sending, sent),
            "slug_kept": all(slug == sent["slug"] for slug in _slugs_asked(sending.publication, last)),
        }
    return sent


def _held(sending: Sending) -> Brief | None:
    """The brief, locked before its versions are written, with its workspace first (decision 0040)."""
    if not hold_workspace(sending.workspace.id):
        return None
    briefs = Brief.objects.in_workspace(sending.workspace).select_for_update()
    return briefs.filter(id=sending.publication.brief_id).first()


def _keep_draft(sending: Sending, draft: Draft) -> str | None:
    """Keep the draft just as this send read it. In a transaction of its own: the job's row is never
    held while waiting for a brief."""
    with transaction.atomic():
        brief = _held(sending)
        if brief is None:
            raise jobs.Gone
        version = history.keep_sent(brief, draft)
    return str(version.id) if version else None


def _label_kept(sending: Sending) -> None:
    """Say in the draft's history that this version reached WordPress."""
    kept = sending.attempt.sent.get("kept")
    if not kept:
        return  # sent before there was history
    with transaction.atomic():
        if (brief := _held(sending)) is not None:
            history.mark_sent(brief, kept, history.Saver.person(sending.attempt.user))


def slug_for(publication: Publication | None, slug: str, keyword: str) -> str:
    """The slug to ask for. A post that was there before the draft keeps its own unless the draft has
    one: the keyword's would move a live page."""
    there = (publication.post_slug or "") if publication is not None and publication.linked else ""
    return slug or there or properties.slug_of(keyword)


def moves(post: Post, slug: str) -> dict | None:
    """From where to where a published or private post would move if it were given this slug.
    None if it wouldn't, as on a site whose addresses don't have the slug in them."""
    if post.status not in SEEN or not slug or slug == post.slug or not post.link:
        return None
    parts = urlsplit(post.link)
    path = [unquote(part) for part in parts.path.split("/")]
    # The last, as a page can be under one with the same slug. Some end in `.html`.
    at = next((n for n in reversed(range(len(path))) if path[n].partition(".")[0] == post.slug), None)
    if at is None:
        return None
    was = "/".join(path)
    path[at] = slug + path[at].removeprefix(post.slug)
    site = f"{parts.scheme}://{parts.netloc}"
    return {"was": site + was, "now": site + "/".join(path)}


def _slug_to_give(sending: Sending, post: Post, match: existing.Match | None = None) -> str:
    """The slug the post would have once this updated it."""
    brief = (
        Brief.objects.in_workspace(sending.workspace)
        .select_related("draft")
        .filter(id=sending.publication.brief_id)
        .first()
    )
    if brief is None:
        raise jobs.Gone
    if match is not None:
        return brief.draft.slug or post.slug
    publication = sending.publication
    slug = slug_for(publication, brief.draft.slug, brief.keyword)
    last = [last_sent(publication), *(one.sent for one in _unheard(sending))]
    return post.slug if all(asked == slug for asked in _slugs_asked(publication, last)) else slug


def _slugs_asked(publication: Publication, last: list[dict]) -> list[str | None]:
    """The slugs these sends asked for. A linked post nothing was sent to has the one it came with."""
    slugs = [one.get("slug") for one in last]
    return [publication.post_slug, *slugs[1:]] if publication.linked and not last[0] else slugs


def _to_clear(sending: Sending, sent: dict) -> list[str]:
    """What was filled in from here before and is empty now, so it has to be emptied there. Anything
    else empty here may have been filled in by hand in WordPress, and is left alone."""
    unheard = (name for one in _unheard(sending) for name in _filled(one.sent))
    return sorted({*sending.publication.filled, *unheard}.difference(_filled(sent)))


def _filled(sent: dict) -> list[str]:
    names = [name for name in ("excerpt", "categories", "tags", "featured_media") if sent.get(name)]
    return names + [f"seo_{name}" for name in posts.seo_given(sent.get("seo", {}))]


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


def _social_image(draft: Draft, saved: PublishConnection) -> str | None:
    """The image chosen for sharing, if this site has somewhere to put it. Without one chosen the SEO
    plugin uses the featured image by itself."""
    takes = saved.seo_plugin_used not in (SeoPlugin.NONE, SeoPlugin.SEO_FRAMEWORK)
    chosen = draft.social_mode == SOCIAL_CHOSEN and draft.social_upload_id
    return str(draft.social_upload_id) if takes and chosen else None


def _seo_of(draft: Draft, media: dict[str, Media]) -> dict:
    return {
        "title": draft.seo_title,
        "description": draft.description,
        "social_title": draft.social_title,
        "social_description": draft.social_description,
        "social_image": _as_media(draft, media),
    }


def _as_media(draft: Draft, media: dict[str, Media]) -> dict | None:
    if draft.social_mode != SOCIAL_CHOSEN or not draft.social_upload_id:
        return None
    found = media.get(str(draft.social_upload_id))
    return {
        "upload": str(draft.social_upload_id),
        "id": found.id if found else None,
        "url": found.url if found else "",
    }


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


def _describe_again(
    sending: Sending,
    client: Client,
    saved: PublishConnection,
    upload_id: str,
    described: dict[str, tuple[str, str]],
) -> None:
    """Bring an image's words in the library up to date with those that changed here."""
    rows = PublishedMedia.objects.in_workspace(sending.workspace)
    row = rows.filter(connection=saved, upload_id=upload_id).first()
    if row is None:
        raise jobs.Gone  # the image was deleted here meanwhile
    words = dict(zip(("alt", "caption"), described[upload_id], strict=True))
    changed = {name: text for name, text in words.items() if text != row.words.get(name, "")}
    if not changed:
        return
    with jobs.leased(sending.job):
        _ready(sending)
        client.describe(Media(row.media_id, row.address), changed, "the featured image")
        rows.filter(id=row.id).update(words=words)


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
        given = {name: text for name, text in zip(("alt", "caption"), words, strict=True) if text}
        if given:
            client.describe(media, given, what)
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
                "words": given,
            },
        )
    return media


# --- the post ---------------------------------------------------------------------------------


def _body(sent: dict, post: Post | None = None, clock: datetime | None = None) -> dict:
    """The request, from what is written down as sent. `post` is the one it updates, and `clock`
    the site's own."""
    body = {name: sent[name] for name in ("title", "slug", "status", "content")}
    if sent["status"] == SCHEDULED and sent["date_gmt"]:
        body["date_gmt"] = _plain_utc(datetime.fromisoformat(sent["date_gmt"]))
    cleared = sent.get("cleared", [])
    if post is not None:
        # Asked for again, a slug WordPress had to change could take another turn, and the
        # address of a live page with it.
        if sent["slug_kept"]:
            del body["slug"]
        # Said again, it could take a post someone is publishing at this moment back to a draft, or
        # out of the Trash.
        if post.status == sent["status"] and "date_gmt" not in body:
            del body["status"]
        elif sent["status"] == LIVE and post.date and post.date > (now := clock or timezone.now()):
            # Published with a date to come, it would be scheduled. A draft can have one too.
            body["date_gmt"] = _plain_utc(now - timedelta(seconds=1))
    # An excerpt is read as HTML too.
    if post is None or sent["excerpt"] or "excerpt" in cleared:
        body["excerpt"] = html.escape(sent["excerpt"], quote=False)
    for name, nothing in (("categories", []), ("tags", []), ("featured_media", 0)):
        if sent[name] or name in cleared:
            body[name] = sent[name] or nothing
    seo = sent["seo"]
    return body | posts.seo_payload(seo["plugin"], seo, _seo_cleared(sent))


def _plain_utc(when: datetime) -> str:
    return when.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S")


def _seo_cleared(sent: dict) -> list[str]:
    return [name for name in posts.SEO_FIELDS if f"seo_{name}" in sent.get("cleared", [])]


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
    # Whatever a publication or an earlier send already has, one since replaced by a new post too.
    known = {
        post_id
        for rows in (Publication, PublishAttempt)
        for post_id in rows.objects.in_workspace(sending.workspace)
        .filter(connection__in=same_site, post_id__isnull=False)
        .values_list("post_id", flat=True)
    }
    for attempt in unsure:
        sent = attempt.sent
        by = sent["as_user"]
        if by["id"] != saved.remote_user_id and "edit_others_posts" not in saved.capabilities:
            # Its list would leave the post out, which would read as "there is none".
            raise Refusal(
                # No names: this goes to webhooks too, and a login can be someone's email address.
                "An earlier try, as another WordPress user, may have made this post, and the user "
                "connected now can't see that user's posts. Reconnect the site as the earlier user or "
                "as an Editor, then try again."
            )
        since = attempt.create_began
        if sent.get("date_gmt"):
            # Dated for when it goes live, which has passed if the request was a late one.
            since = min(since, datetime.fromisoformat(sent["date_gmt"]))
        found = client.find(sent["rest_base"], by["id"], sent["title"], sent["slug"], since, known)
        if found is not None:
            with jobs.leased(sending.job):
                # What reached the site is what that request held, whichever attempt finds it.
                _record(sending, found, sent)
                publications, attempts = _rows(sending)
                # Someone may have changed it in WordPress since the try that made it, and nothing
                # there tells. With nothing to go by, an update has to ask.
                publications.filter(id=sending.publication.id).update(post_modified=None, left={})
                left_out = {"recovered": True}
                if attempt.id != sending.attempt.id:
                    left_out = {"adopted": True} | ({"older": True} if _moved_on(sending, sent) else {})
                attempts.update(left_out=left_out)
                sending.attempt.left_out = left_out
            return found
    return None


def _moved_on(sending: Sending, sent: dict) -> bool:
    """Whether the draft has been changed since this was sent."""
    drafts = Draft.objects.in_workspace(sending.workspace).filter(brief_id=sending.publication.brief_id)
    return not drafts.filter(revision=sent["revision"]).exists()


DOING = {"draft": "Creating the draft", SCHEDULED: "Scheduling the post", LIVE: "Publishing the post"}


def _create(sending: Sending, client: Client, saved: PublishConnection, sent: dict) -> Post:
    _say(sending, DOING.get(sent["status"], "Creating the post"))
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
            _ready_for(sending, sent["status"])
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


def _update(sending: Sending, client: Client, saved: PublishConnection) -> Post:
    """Send the draft again to the post it made, if that is as the last send left it."""
    publication, attempt = sending.publication, sending.attempt
    # Then what else may have reached it since.
    last = [last_sent(publication), *(one.sent for one in _unheard(sending))]
    rest_base = last[0].get("rest_base") or _post_type(saved, publication.post_type or "post")["rest_base"]
    # Before the images, so nothing at all is written if there is something to ask.
    _say(sending, "Checking the post")
    before = _as_left(sending, client, saved, rest_base)
    ends = becomes(attempt.status, before.status)
    if ends == SCHEDULED != before.status and not sending.job.payload["when"]:
        # Its time came, so it was taken to be live, but it was taken off the calendar there.
        raise Refusal(PASSED)
    # Someone may have published it in WordPress since this was allowed.
    _ready_for(sending, ends)
    sent = attempt.sent or _prepare(sending, client, saved, ends, last)
    # Put together by an earlier try, it may have been for a draft.
    _as_agreed(sending, ends, sent["revision"])
    _say(sending, "Updating the post")
    _, attempts = _rows(sending)
    # The version stands if this follows a lost answer.
    sent = {"version": before.revision} | sent | {"status": ends}
    began = attempt.update_began or posts.since(client.clock)
    with jobs.leased(sending.job):
        # Written down before it is asked for, as for a new post.
        # A try after a lost answer finds the post as the first try left it, so the first one's stands.
        was = attempt.post_was or before.status
        if not attempts.update(sent=sent, update_began=began, post_was=was):
            raise jobs.Gone
    attempt.sent, attempt.update_began, attempt.post_was = sent, began, was
    refused = None
    with jobs.leased(sending.job):
        _ready_for(sending, ends)
        # Again, as the images can take minutes. WordPress has no way to say "only if unchanged",
        # so an edit in the moment left is looked for afterward, among the post's old versions.
        now = _as_left(sending, client, saved, rest_base)
        if posts.version(now) != posts.version(before) or now.status != before.status:
            raise Ask(Why.CHANGED, now)
        try:
            made = client.update(rest_base, now.id, _body(sent, now, client.clock))
        except Refusal as e:
            if e.code == "rest_post_invalid_id":
                raise Ask(Why.DELETED) from e
            if e.code in posts.MADE_NOTHING or e.code == "rest_cannot_edit":
                raise
            refused = e
        else:
            if made.status == "trash":
                raise Ask(Why.TRASHED, made)
            _record(sending, made, sent, now)
            # Until its old versions have been counted, below.
            attempt.left_out = attempt.left_out | {"unchecked": True}
            attempts.update(left_out=attempt.left_out)
    if refused is not None:
        return _written_anyway(sending, client, rest_base, now, refused)
    # A scheduled one can go live by itself.
    raced = made.status not in (sent["status"], LIVE if sent["status"] == SCHEDULED else "")
    if sent["version"] is not None:
        try:
            # One is ours. None, if the text was the same.
            raced = raced or client.versions_since(rest_base, made.id, sent["version"]) > 1
        except (Refusal, TryAgain):
            return made
    attempt.left_out = {name: value for name, value in attempt.left_out.items() if name != "unchecked"}
    if raced:
        attempt.left_out |= {"raced": True}
    with jobs.leased(sending.job):
        attempts.update(left_out=attempt.left_out)
    return made


def _written_anyway(sending: Sending, client: Client, rest_base: str, was: Post, refused: Refusal) -> Post:
    """WordPress said no, but it stores a post before its terms and fields, and a firewall can
    block the answer alone. Saying "not sent" would be wrong if the page has changed."""
    sent = sending.attempt.sent
    made = client.read(rest_base, was.id)
    now = posts.as_it_is(made)
    if now == posts.as_it_is(was) or not posts.says(made, sent["title"], sent["content"]):
        raise refused
    with jobs.leased(sending.job):
        _record(sending, made, sent, was)
        sending.attempt.left_out = sending.attempt.left_out | {"unchecked": True}
        _rows(sending)[1].update(left_out=sending.attempt.left_out)
    return made


def _as_left(sending: Sending, client: Client, saved: PublishConnection, rest_base: str) -> Post:
    """The post as it is now, if it may be written over. Raises `Ask` if not."""
    publication, answers = sending.publication, sending.job.payload
    try:
        post = client.read(rest_base, publication.post_id)
    except Refusal as e:
        if e.code == "rest_post_invalid_id":
            raise Ask(Why.DELETED) from e
        raise
    if post.status == "trash":
        raise Ask(Why.TRASHED, post)
    untouched = publication.left and posts.unchanged(post, publication.left, last_sent(publication))
    agreed = posts.version(post) == answers.get("overwrite")
    ours = not agreed and not untouched and _by_a_lost_update(sending, client, rest_base, post)
    if not (agreed or untouched or ours):
        raise Ask(Why.CHANGED if publication.left else Why.UNSURE, post)
    if publication.left:
        found = posts.unasked(post, publication.left, sending.heard_seo)
        if not agreed and posts.goes_over(post, _seo_to_write(sending, saved), found):
            raise Ask(Why.CHANGED, post)
        # A yes was to what could be seen.
        sending.unasked = posts.out_of_sight(post, found) if agreed else found
    # A script has to have been told of the address it would have now. On screen it is shown.
    if post.status in SEEN and answers.get("token_id"):
        slug = _slug_to_give(sending, post)
        if slug != answers.get("slug") and moves(post, slug):
            raise Ask(
                Why.LIVE if untouched or ours else Why.CHANGED if publication.left else Why.UNSURE, post
            )
    # Not when it is this send that published it, before its answer was lost.
    if post.status == LIVE and not answers.get("live") and not (ours and sending.attempt.status == LIVE):
        raise Ask(Why.LIVE, post)
    return post


def _seo_to_write(sending: Sending, saved: PublishConnection) -> dict:
    """The SEO part of what this sends, and what it empties, before the rest is put together."""
    if sent := sending.attempt.sent:
        return sent
    drafts = Draft.objects.in_workspace(sending.workspace).filter(brief_id=sending.publication.brief_id)
    draft = drafts.first()
    if draft is None:
        raise jobs.Gone
    # Where an image sent before went, so one that is there already is known as the same.
    rows = PublishedMedia.objects.in_workspace(sending.workspace)
    known = rows.filter(connection=saved, upload_id=draft.social_upload_id)
    media = {str(row.upload_id): Media(row.media_id, row.address) for row in known}
    sent = {"seo": {"plugin": saved.seo_plugin_used, **_seo_of(draft, media)}}
    return sent | {"cleared": _to_clear(sending, sent)}


def _unheard(sending: Sending) -> list[PublishAttempt]:
    """Updates whose answer never reached us, newest first."""
    rows = PublishAttempt.objects.in_workspace(sending.workspace)
    found = rows.filter(publication=sending.publication, update_began__isnull=False)
    return list(found.order_by("-update_began"))


def _by_a_lost_update(sending: Sending, client: Client, rest_base: str, post: Post) -> bool:
    """Whether the post differs only because of an update whose answer never reached us."""
    left = sending.publication.left
    for attempt in _unheard(sending) if left else []:
        if not posts.holds(post, attempt.sent, left):
            continue
        # Someone else's edit just before it would be under it.
        version = attempt.sent["version"]
        if version is not None and client.versions_since(rest_base, post.id, version) > 1:
            continue
        if attempt.sent["seo"]["plugin"] == SeoPlugin.RANK_MATH:
            # It shows nothing of its fields, so they may have been changed.
            sending.attempt.left_out = sending.attempt.left_out | {"recovered": True}
        written = dict.fromkeys(posts.seo_written(attempt.sent), "")
        sending.heard_seo = written | posts.seo_sent(attempt.sent)
        return True
    return False


def last_sent(publication: Publication) -> dict:
    """What its post was last sent, or nothing if that isn't known."""
    rows = PublishAttempt.objects.in_workspace(publication.workspace).filter(
        publication=publication, post_id=publication.post_id
    )
    return rows.order_by("-created", "-id").values_list("sent", flat=True).first() or {}


def last_asked(publication: Publication) -> str:
    """The slug that was last asked for."""
    return last_sent(publication).get("slug", "")


# What a question updates here. Not the time it was changed: that is what the question is about.
FOUND = ("post_status", "post_link", "post_slug", "post_date")


def _stop(sending: Sending, ask: Ask) -> None:
    """End the attempt with a question. What was found is kept, for the person to choose by."""
    post = ask.post
    asks = {"why": ask.why}
    if post is not None:
        asks |= as_asked(post)
        # What an update would do to its address, and which slug the answer will be about.
        asks["slug"] = _slug_to_give(sending, post, ask.match)
        if moved := moves(post, asks["slug"]):
            asks["moves"] = moved
        found = {name: value for name, value in as_reported(post).items() if name in FOUND}
        if ask.match is not None:
            # It isn't this draft's post, or not yet.
            asks["found"], found = as_found(ask.match), {}
    elif ask.why == Why.UNCHECKED:
        found = {}
        if ask.seen is not None:
            asks["seen"] = as_seen(ask.seen)
    else:
        found = {"post_status": ask.why}
    with jobs.leased(sending.job):
        publications, attempts = _rows(sending)
        publications.filter(id=sending.publication.id).update(asks=asks, sending=False, progress="", **found)
        attempts.update(finished=timezone.now(), asked=ask.why)
        _settled(attempts)
        jobs.finish(sending.job)


def as_asked(post: Post) -> dict:
    """What someone needs to know to agree to writing over it, and to say which version they saw."""
    return {
        "version": posts.version(post),
        "link": post.link,
        # Without any, what is there now can't be got back.
        "keeps_versions": bool(post.revisions),
    }


def as_seen(post: Post) -> dict:
    """A post that was found and couldn't then be read, for the person to look at themselves."""
    return {"title": posts.title(post), "link": post.link}


def as_found(match: existing.Match) -> dict:
    """A post that is there already, for the person to know it by."""
    post = match.post
    return {
        "id": post.id,
        "type": post.type,
        "title": posts.title(post),
        "status": post.status,
        "slug": post.slug,
        # Under another page, a slug is taken only there.
        "nested": bool(post.data.get("parent")),
        "date": post.date.isoformat() if post.date and post.status == SCHEDULED else "",
        "by": match.by,
        "can_update": match.can_update,
    }


def _record(sending: Sending, post: Post, sent: dict, before: Post | None = None) -> None:
    """Write down the post, holding the job. `before` is what it was, if this updated it."""
    publications, attempts = _rows(sending)
    # Rank Math's are emptied after this, and may not be.
    filled = {*_filled(sent), *(posts.still_filled(post, sent, before) if before else [])}
    if _by_rank_math(sent):
        filled |= {f"seo_{name}" for name in _seo_cleared(sent)}
    refiled = {}
    replaced = sending.publication.sent and post.id != sending.publication.post_id
    if replaced:
        refiled["linked"] = False
    if replaced or sending.job.payload.get("as_new"):
        # A new post in place of another, or beside one. Left at Published, say, Status would have
        # the next update put it live.
        refiled["settings"] = sending.publication.settings | {"status": sent["status"]}
    written = posts.seo_written(sent)
    left = posts.as_it_is(post) | {
        "social": True,
        "plugin": sent["seo"]["plugin"],
        "unasked": {name: words for name, words in sending.unasked.items() if name not in written},
    }
    if post.id == sending.publication.post_id and sending.publication.left:
        # A plugin switched off now may be switched on again, with its fields as they were.
        held = sending.publication.left["seo"] | sending.heard_seo
        gone = posts.out_of_sight(post, held)
        left["seo"] = {name: words for name, words in gone.items() if words} | left["seo"]
    changed = publications.filter(id=sending.publication.id).update(
        **as_reported(post),
        **refiled,
        left=left,
        filled=sorted(filled),
        asks={},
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
        **_as_left_there(post),
    )
    if not changed:
        raise jobs.Gone
    # Whatever went before, this is now the post, and how it was left is known.
    PublishAttempt.objects.in_workspace(sending.workspace).filter(publication=sending.publication).update(
        create_began=None, update_began=None
    )
    sending.publication.post_id = sending.attempt.post_id = post.id
    sending.attempt.sent = sent
    sending.publication.filled = [] if _by_rank_math(sent) else sorted(filled)
    sending.publication.settings = refiled.get("settings", sending.publication.settings)
    sending.publication.linked = refiled.get("linked", sending.publication.linked)


def _by_rank_math(sent: dict) -> bool:
    return sent["seo"]["plugin"] == SeoPlugin.RANK_MATH


def _as_left_there(post: Post) -> dict:
    """How the send left the post, for the history."""
    waits = post.status == SCHEDULED
    return {
        "post_link": post.link,
        "post_status": post.status,
        "post_due": post.date if waits else None,
        "post_address": posts.address_when_live(post) if waits else "",
    }


def as_reported(post: Post) -> dict:
    # In the Trash a post's slug is renamed `…__trashed` by WordPress. It isn't one to keep.
    slug = {} if post.status == "trash" else {"post_slug": post.slug}
    return slug | {
        "post_id": post.id,
        "post_link": post.link,
        "post_type": post.type,
        "post_status": post.status,
        "post_modified": post.modified,
        "post_date": post.date if post.status == SCHEDULED else None,
    }


def _not_taken(wanted: list[str], cleared: list[str]) -> dict:
    """The SEO fields to put in, or to empty, by hand."""
    return {name: fields for name, fields in (("seo", wanted), ("seo_still", cleared)) if fields}


def _finish(sending: Sending, client: Client, made: Post) -> None:
    """The post is there. Whatever goes wrong from here is said beside it, not instead of it."""
    # First, as what follows can stop part way with the post there. Doing it again changes nothing.
    _label_kept(sending)
    sent = sending.attempt.sent
    seo = sent["seo"]
    left_out: dict = dict(sending.attempt.left_out)
    wanted = posts.seo_given(seo)
    cleared = _seo_cleared(sent)
    plugin = seo["plugin"]
    _say(sending, "Checking the post")
    emptied = False
    if (wanted or cleared) and plugin == SeoPlugin.RANK_MATH and left_out.keys() & {"adopted", "recovered"}:
        # Someone may have written their own in WordPress since the try that made it.
        left_out |= _not_taken(wanted, cleared)
    elif (wanted or cleared) and plugin == SeoPlugin.RANK_MATH:
        try:
            with jobs.leased(sending.job):
                # A write of its own, to a page that may have gone live since.
                _ready_for(sending, client.read(sent["rest_base"], made.id).status)
                client.rank_math(made.id, seo, cleared)
            # It says yes to anything and shows nothing back.
            left_out["seo_unconfirmed"] = emptied = True
        except (Refusal, TryAgain, Barred):
            left_out |= _not_taken(wanted, cleared)
    # If it can't be read back, what it said when it made the post stands.
    with contextlib.suppress(Refusal, TryAgain):
        made = client.read(sent["rest_base"], made.id)
    if wanted and plugin in (SeoPlugin.YOAST, SeoPlugin.AIOSEO, SeoPlugin.SEOPRESS):
        if missing := posts.seo_missing(plugin, made.data, seo):
            left_out["seo"] = missing
    elif wanted and plugin != SeoPlugin.RANK_MATH:
        left_out |= {"seo": wanted, "seo_nowhere": True}
    if still := [name for name in cleared if f"seo_{name}" in sending.publication.filled]:
        left_out["seo_still"] = still
    if sent["featured_outside"]:
        left_out["featured"] = True
    with jobs.leased(sending.job):
        publications, attempts = _rows(sending)
        reported = as_reported(made)
        # How it was when this wrote to it stands. Anything since is someone's edit, made while this
        # was finishing, and an update has to ask about it.
        del reported["post_modified"]
        if emptied:
            reported["filled"] = _filled(sent)
        publications.filter(id=sending.publication.id).update(**reported, sending=False, progress="")
        attempts.update(
            finished=timezone.now(),
            left_out=left_out,
            **_as_left_there(made),
            error="",
        )
        _settled(attempts)
        jobs.finish(sending.job)


def _settled(attempts) -> None:
    """Tell listeners, such as webhooks, how this ended, in the transaction that ends it."""
    attempt = attempts.select_related("publication__brief__draft").first()
    if attempt is not None:
        # Not `send_robust`: a delivery that failed to be queued would be lost for good.
        signals.send_settled.send(sender=PublishAttempt, attempt=attempt)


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


def failed(job: Job) -> Callable[[], None] | None:
    """End the attempt with the job. Called holding the job, by whatever ends it. Returns how to
    tell its listeners, which is left out when they have failed for too long (0038, rule 5)."""
    publications, attempts = _rows(job)
    message = job.result["error"] if isinstance(job.result, dict) and "error" in job.result else BROKE
    publication_id = attempts.values_list("publication_id", flat=True).first()
    # The publication before its attempt, as everywhere.
    publications.filter(id=publication_id).update(sending=False, progress="")
    going, now = attempts.filter(finished__isnull=True), timezone.now()
    ending = going.exists()
    # Once the post is there, it was sent, even if the last checks on it never got to run.
    made = going.filter(post_id__isnull=False)
    if (left_out := made.values_list("left_out", flat=True).first()) is not None:
        made.update(finished=now, left_out=left_out | {"unchecked": True})
    else:
        going.update(finished=now, error=message[:500])
    return (lambda: _settled(attempts)) if ending else None
