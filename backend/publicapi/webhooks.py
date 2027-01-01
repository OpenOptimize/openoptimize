"""Signed webhooks, sent from the Postgres job queue with retries. See docs/decisions/0033."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import socket
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from functools import reduce
from operator import or_
from urllib.parse import urlsplit
from uuid import UUID

import httpx
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from accounts import access, throttle
from accounts.access import Action
from accounts.models import Membership, Workspace, hold_workspace
from briefs import jobs
from briefs.models import Brief, Job, WorkspaceQuerySet
from engine.fetch import is_public, pinned_request
from publishing.models import PublishAttempt

from .models import Webhook, WebhookDelivery
from .shapes import publication_event, summary

log = logging.getLogger(__name__)

JOB_KIND = "deliver_webhook"
# Wait before each retry, in seconds. The first try plus these is every attempt a delivery gets.
BACKOFF = (60, 5 * 60, 30 * 60, 2 * 3600, 6 * 3600, 12 * 3600)
MAX_ATTEMPTS = len(BACKOFF) + 1
TIMEOUT_SECONDS = 10
USER_AGENT = "OpenOptimize-Webhooks/1"
# A new host can take a while to appear in DNS. Its first tries are retried before giving up.
NOT_FOUND_ATTEMPTS = 4
# A pending delivery with no retry time, tried more recently than this, is being sent now.
# asyncio.run waits for its default executor at shutdown, so a stuck lookup gets its own pool.
_DNS = ThreadPoolExecutor(max_workers=8, thread_name_prefix="webhook-dns")


NO_ACCESS = "The person who made the webhook no longer has access"
# The history line for an attempt whose worker stopped before it recorded an answer.
INTERRUPTED = "Interrupted before it finished, for example by a restart"


class Refused(ValueError):
    """An address a webhook may not send to. The message is written for the person who set it."""


class NotFound(Refused):
    """A host that does not exist, or not yet."""


class TurnedOff(Refused):
    """The webhook was turned off after the attempt started."""


def sign(secret: str, body: bytes, timestamp: int) -> str:
    """The signature header: a timestamp, and an HMAC-SHA256 of the timestamp and the exact body."""
    mac = hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={timestamp},v1={mac}"


def _private_allowed() -> bool:
    return settings.WEBHOOKS_ALLOW_PRIVATE


def check_url(url: str) -> None:
    """What an address must look like before it is saved."""
    try:
        parts = urlsplit(url)
        port = parts.port
        httpx.URL(url)
    except (ValueError, httpx.InvalidURL) as e:
        raise Refused("Enter a full web address, starting with https://") from e
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise Refused("Enter a full web address, starting with https://")
    if parts.username is not None or parts.password is not None:
        raise Refused("Leave the sign-in out of the address. Each delivery is signed instead.")
    if port == 0:
        raise Refused("Enter a valid port in the address")
    if parts.scheme != "https" and not _private_allowed():
        raise Refused("Use an https:// address")


def _resolve(host: str) -> list[str]:
    addresses = {info[4][0]: None for info in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)}
    return sorted(addresses, key=lambda address: ":" in address)


def check_destination(url: str) -> list[str]:
    """Refuse addresses inside the server's own network, so a webhook cannot be used to reach them.

    The install owner can allow them, for a receiver on the same network.
    """
    check_url(url)
    host = httpx.URL(url).raw_host.decode("ascii")
    try:
        addresses = _resolve(host)
    except socket.gaierror as e:
        if e.errno == socket.EAI_NONAME:
            raise NotFound("The address could not be found") from e
        raise
    if not _private_allowed():
        for address in addresses:
            if not is_public(address.split("%")[0]):
                raise Refused("That address is inside a private network")
    return addresses


TOO_MANY_TESTS = "That is a lot of tests in a short time. Wait a few minutes before the next."


def may_test(workspace_id: UUID, person_id: UUID | None = None) -> bool:
    """Whether one more test message may be sent, counted if so. A test can reach a person who didn't
    ask for it, or a server that is slow to answer, so they can't be sent without end."""
    limits = {f"test:{workspace_id}": (10, timedelta(minutes=1))}
    if person_id:
        limits[f"test-to:{person_id}"] = (5, timedelta(minutes=10))
    return throttle.take(limits)


def event_for(brief: Brief) -> str | None:
    """What a finished job means for the brief, as an event name."""
    if brief.status == Brief.Status.READY:
        # A rebuild that failed keeps the brief it had, with the reason in `error`.
        return "brief.failed" if brief.error else "brief.ready"
    if brief.status == Brief.Status.FAILED:
        return "brief.failed"
    if brief.status == Brief.Status.CHOOSING:
        # Choosing again after a failed build or extra search, with the reason in `error`.
        return "brief.failed" if brief.error else "brief.choosing"
    return None


def _payload(
    delivery: WebhookDelivery, event: str, workspace: Workspace, brief: Brief | None, more: dict
) -> dict:
    return {
        "id": str(delivery.id),
        "event": event,
        "created": delivery.created.isoformat(),
        "workspace": str(workspace.id),
        "brief": None if brief is None else json.loads(json.dumps(summary(brief), default=str)),
        **more,
    }


def _queue(delivery: WebhookDelivery, run_after=None) -> None:
    job = jobs.enqueue(delivery.workspace, JOB_KIND, {"delivery_id": str(delivery.id)})
    if run_after is not None:
        # `run_after` is stamped on create, so a later time is set after.
        Job.objects.in_workspace(delivery.workspace).filter(id=job.id).update(run_after=run_after)


def queue_event(
    workspace: Workspace,
    event: str,
    brief: Brief | None,
    only: Webhook | None = None,
    more: dict | None = None,
) -> list[WebhookDelivery]:
    """Make a delivery for each live webhook of this workspace that wants the event. `more` is
    what the body holds beside the brief."""
    hooks = Webhook.objects.in_workspace(workspace).filter(revoked__isnull=True)
    if only is not None:
        hooks = hooks.filter(id=only.id)
    made = []
    with transaction.atomic():
        # The workspace before its hooks (decision 0040, rule 1).
        if not hold_workspace(workspace.id):
            return made
        for hook in hooks.select_for_update(no_key=True).order_by("id"):
            if only is None and event not in hook.events:
                continue
            delivery = WebhookDelivery.objects.create(
                workspace=workspace,
                webhook=hook,
                event=event,
                brief_id=None if brief is None else brief.id,
                payload={},
            )
            delivery.payload = _payload(delivery, event, workspace, brief, more or {})
            delivery.save(update_fields=["payload"])
            _queue(delivery)
            made.append(delivery)
    return made


def on_brief_settled(sender, brief: Brief, **kwargs) -> None:
    event = event_for(brief)
    if event is not None:
        queue_event(brief.workspace, event, brief)


def on_draft_done(sender, brief: Brief, **kwargs) -> None:
    queue_event(brief.workspace, "draft.done", brief)


def on_send_settled(sender, attempt: PublishAttempt, **kwargs) -> None:
    event = "publication.failed" if attempt.error or attempt.asked else "publication.sent"
    more = {"publication": publication_event(attempt)}
    queue_event(attempt.workspace, event, attempt.publication.brief, more=more)


def disable(workspace: Workspace, hooks: WorkspaceQuerySet) -> None:
    _disable([hooks.filter(workspace=workspace)])


@transaction.atomic
def _disable(hook_sets: list[WorkspaceQuerySet]) -> None:
    """Turn webhooks off and fail their pending deliveries.

    Every hook is locked, in id order, before any delivery: the order queue_event takes, even
    when the hooks span several workspaces. Going back to a hook after a delivery could deadlock.
    """
    if not hook_sets:
        return
    live = reduce(or_, hook_sets).filter(revoked__isnull=True)
    # Each workspace before its hooks, in id order (decision 0040, rule 1). Found without locks
    # first; a workspace deleted meanwhile took its hooks with it.
    found = sorted(set(live.values_list("workspace_id", flat=True)))
    live = live.filter(workspace_id__in=[w for w in found if hold_workspace(w)])
    held = list(live.select_for_update(no_key=True).order_by("id").values_list("workspace_id", "id"))
    by_workspace: dict = {}
    for workspace_id, hook_id in held:
        by_workspace.setdefault(workspace_id, []).append(hook_id)
    if not by_workspace:
        return
    # Each in one statement across the workspaces, every part read through its own workspace.
    workspaces = {w: Workspace(id=w) for w in by_workspace}
    hooks = reduce(
        or_,
        (Webhook.objects.in_workspace(workspaces[w]).filter(id__in=ids) for w, ids in by_workspace.items()),
    )
    hooks.update(revoked=timezone.now())
    pending = reduce(
        or_,
        (
            WebhookDelivery.objects.in_workspace(workspaces[w]).filter(webhook_id__in=ids)
            for w, ids in by_workspace.items()
        ),
    ).filter(status=WebhookDelivery.Status.PENDING)
    # Locked in id order first: an UPDATE takes its rows in whatever order the scan finds them.
    waiting = list(pending.select_for_update().order_by("id").values_list("id", flat=True))
    pending.filter(id__in=waiting).update(
        status=WebhookDelivery.Status.FAILED, next_attempt=None, error="The webhook was turned off"
    )


# Those that hold a site's figures, which only owners and admins see (decision 0214).
WITH_FIGURES = ("alerts.changed", "summary.ready")


def _may_hear(hook: Webhook, delivery: WebhookDelivery) -> bool:
    """Whether the webhook's maker may still hear about every brief in the workspace: a
    guest, who sees only their own, may not (decision 0051)."""
    action = Action.MANAGE if delivery.event in WITH_FIGURES else Action.SEE_ALL
    return access.can(hook.created_by_id, action, delivery.workspace)


def on_member_removed(sender, instance: Membership, **kwargs) -> None:
    # Every workspace of the organization in one transaction, all hooks before any delivery.
    _disable(
        [
            Webhook.objects.in_workspace(workspace).filter(created_by_id=instance.user_id)
            for workspace in Workspace.objects.filter(organisation_id=instance.organisation_id)
        ]
    )


def _post(
    url: str, body: bytes, headers: dict[str, str], still_active: Callable[[], bool] = lambda: True
) -> httpx.Response:
    """Look up, check and send within one deadline. `still_active` is asked before
    each address is tried, so a webhook turned off, or whose creator lost access, meanwhile
    sends nothing more."""
    deadline = time.monotonic() + TIMEOUT_SECONDS
    addresses = asyncio.run(_within(deadline, _lookup(url)))
    if not addresses:
        raise httpx.ConnectError("No address to connect to")
    for index, address in enumerate(addresses):
        # Asked here, outside the event loop, because it reads the database.
        if not still_active():
            raise TurnedOff("The webhook was turned off")
        try:
            return asyncio.run(_within(deadline, _send(url, address, body, headers)))
        except (httpx.ConnectError, httpx.ConnectTimeout):
            if index == len(addresses) - 1:
                raise
    raise httpx.ConnectError("No address to connect to")


async def _within(deadline: float, work):
    async with asyncio.timeout(max(deadline - time.monotonic(), 0)):
        return await work


async def _lookup(url: str) -> list[str]:
    return await asyncio.get_running_loop().run_in_executor(_DNS, check_destination, url)


async def _send(url: str, address: str, body: bytes, headers: dict[str, str]) -> httpx.Response:
    # HTTPX's read timeout resets as bytes arrive. The caller bounds the whole
    # exchange; close the response as soon as there is a status, without reading its body.
    async with httpx.AsyncClient(follow_redirects=False, trust_env=False, timeout=TIMEOUT_SECONDS) as client:
        target, host, extensions = pinned_request(url, address)
        request = client.build_request(
            "POST", target, content=body, headers=headers | host, extensions=extensions
        )
        response = await client.send(request, stream=True)
        await response.aclose()
        return response


def _delivery(job: Job) -> WorkspaceQuerySet:
    return WebhookDelivery.objects.in_workspace(job.workspace).filter(id=job.payload.get("delivery_id"))


def _pending(job: Job) -> WorkspaceQuerySet:
    return _delivery(job).filter(status=WebhookDelivery.Status.PENDING)


def _owner(job: Job) -> str:
    return f"{job.id}:{job.attempts}"


def _running(workspace, owner: str) -> WorkspaceQuerySet:
    """The queue job attempt named by an owner, in this workspace, while it still runs."""
    job_id, _, attempt = owner.partition(":")
    if not attempt.isdigit():
        return Job.objects.none()
    return Job.objects.in_workspace(workspace).filter(
        id=job_id, attempts=int(attempt), status=Job.Status.RUNNING
    )


def _interrupted(delivery: WebhookDelivery) -> None:
    """Note in the history that the claimed attempt stopped before its answer was recorded.

    Recording an answer clears the claim in the same transaction, so a claim still on the
    delivery after its owner stopped running belongs to an attempt that never recorded one.
    A claim left on a delivery settled before that rule had its answer recorded, so it is only
    released.
    """
    if not any(entry.get("number") == delivery.attempts for entry in delivery.history):
        delivery.history.append(
            {
                "number": delivery.attempts,
                "at": (delivery.last_attempt or timezone.now()).isoformat(),
                "response_code": None,
                "error": INTERRUPTED,
            }
        )
    delivery.claimed_by = ""


@transaction.atomic
def fail_delivery(job: Job) -> None:
    # A worker can die after it has committed the next retry but before it marks its
    # own job done. Then a newer job owns the delivery, whether or not it has claimed it.
    # A claim by this attempt, or an earlier one of the same job, is abandoned: the job is
    # failing as this attempt, so none of those runs. A later attempt's claim is left alone.
    # Locked before it is read; the job is already held (decision 0038, rule 1).
    delivery = _delivery(job).select_for_update().first()
    if delivery is None:
        return
    abandoned = {f"{job.id}:{attempt}" for attempt in range(1, job.attempts + 1)}
    fields = []
    if delivery.claimed_by in abandoned:
        _interrupted(delivery)
        fields += ["history", "claimed_by"]
    if (
        delivery.status == WebhookDelivery.Status.PENDING
        and not delivery.claimed_by
        and (delivery.next_attempt is None or delivery.next_attempt <= job.run_after)
    ):
        delivery.status = WebhookDelivery.Status.FAILED
        delivery.next_attempt = None
        delivery.error = "The delivery job stopped before it finished"
        fields += ["status", "next_attempt", "error"]
    if fields:
        delivery.save(update_fields=fields)


def deliver(job: Job) -> None:
    """Send one due attempt.

    The delivery is locked to claim the attempt and again to record it, but not while sending,
    so turning a webhook off never waits for a receiver. The job attempt's own row is held from
    before the send until the attempt is recorded: stale recovery skips a locked job, so the
    queue cannot hand the delivery to another attempt between the last check and the send.
    """
    claimed = _claim(job)
    if claimed is None:
        return
    delivery, body, headers = claimed
    with transaction.atomic():
        # The workspace before the job (decision 0040, rule 1); gone, it took the job with it.
        if (
            not hold_workspace(delivery.workspace_id)
            or not _running(delivery.workspace, delivery.claimed_by).select_for_update().exists()
        ):
            # Replaced after its claim was committed: this attempt sends nothing and records nothing.
            raise jobs.LeaseLost
        _send_claimed(job, delivery, body, headers)


def _send_claimed(job: Job, delivery: WebhookDelivery, body: bytes, headers: dict[str, str]) -> None:
    hook = delivery.webhook

    lost_access = False

    def still_active() -> bool:
        nonlocal lost_access
        lost_access = False
        # In a savepoint: a failed read here aborts only the savepoint, so the attempt can still be
        # recorded and retried like any other send error, in the transaction that holds the job.
        with transaction.atomic():
            # Turned off, or the attempt replaced, is the cause that counts; access is asked last so a
            # send stopped by a removal signal logs the same reason that signal wrote on the delivery.
            if not (
                Webhook.objects.in_workspace(delivery.workspace)
                .filter(id=hook.id, revoked__isnull=True)
                .exists()
                and WebhookDelivery.objects.in_workspace(delivery.workspace)
                .filter(id=delivery.id, status=WebhookDelivery.Status.PENDING, claimed_by=delivery.claimed_by)
                .exists()
                # The queue may have replaced this attempt before its replacement claimed the delivery.
                and _running(delivery.workspace, delivery.claimed_by).exists()
            ):
                return False
            # Access may end between the claim and the send, with no signal to turn the webhook off.
            lost_access = not _may_hear(hook, delivery)
            if (
                lost_access
                and not Webhook.objects.in_workspace(delivery.workspace)
                .filter(id=hook.id, revoked__isnull=True)
                .exists()
            ):
                # The removal's own signal turned the webhook off between the two reads.
                lost_access = False
                return False
            return not lost_access

    code, error, retry = None, "", True
    try:
        response = _post(hook.url, body, headers, still_active)
    except Refused as e:
        error = NO_ACCESS if lost_access else str(e)
        retry = isinstance(e, NotFound) and delivery.attempts < NOT_FOUND_ATTEMPTS
    except TimeoutError:
        error = "The receiver took too long to answer"
    except (httpx.HTTPError, OSError) as e:
        error = f"Could not connect ({type(e).__name__})"
    except Exception as e:
        log.error("Webhook delivery %s failed (%s)", delivery.id, type(e).__name__)
        error = f"Could not send ({type(e).__name__})"
    else:
        code = response.status_code
        if not 200 <= code < 300:
            error = f"The receiver answered {code}"
    _record(job, delivery, code, error, retry)


@transaction.atomic
def _claim(job: Job) -> tuple[WebhookDelivery, bytes, dict[str, str]] | None:
    # The workspace first (decision 0040, rule 1). A job attempt the queue has replaced claims
    # nothing: its replacement sends instead. Locking the job row keeps the queue from replacing
    # it until this claim is committed. The job comes before the delivery, the order stale
    # recovery takes when it fails a delivery.
    if (
        not hold_workspace(job.workspace_id)
        or not _running(job.workspace, _owner(job)).select_for_update().exists()
    ):
        return None
    delivery = _delivery(job).select_for_update(of=("self",)).select_related("webhook", "workspace").first()
    if delivery is None:
        return None
    if delivery.claimed_by and _running(delivery.workspace, delivery.claimed_by).exists():
        return None  # Another worker is sending this attempt.
    if delivery.claimed_by:
        # Left by a job attempt that died: that attempt counts as made, and its history says so,
        # even if the delivery was settled meanwhile.
        _interrupted(delivery)
        if delivery.status != WebhookDelivery.Status.PENDING:
            delivery.save(update_fields=["history", "claimed_by"])
            return None
    if delivery.status != WebhookDelivery.Status.PENDING:
        return None
    hook = delivery.webhook
    now = timezone.now()
    if delivery.next_attempt is not None and delivery.next_attempt > now:
        return None
    # Access may have ended without the member-removed signal, so ask every time (decision 0033).
    if (
        hook.workspace_id != delivery.workspace_id
        or hook.revoked is not None
        or not _may_hear(hook, delivery)
    ):
        delivery.status = WebhookDelivery.Status.FAILED
        delivery.next_attempt = None
        delivery.claimed_by = ""
        if hook.workspace_id != delivery.workspace_id:
            delivery.error = "The webhook belongs to another workspace"
        elif hook.revoked is not None:
            delivery.error = "The webhook was turned off"
        else:
            delivery.error = NO_ACCESS
        delivery.save(update_fields=["status", "next_attempt", "claimed_by", "error", "history"])
        jobs.finish(job)  # with the delivery's outcome, in this transaction
        return None

    if delivery.attempts >= MAX_ATTEMPTS:
        # A worker died after claiming the last attempt; the job came back, but no attempt is left.
        delivery.status = WebhookDelivery.Status.FAILED
        delivery.next_attempt = None
        delivery.claimed_by = ""
        delivery.error = delivery.error or "The delivery job stopped before it finished"
        delivery.save(update_fields=["status", "next_attempt", "claimed_by", "error", "history"])
        jobs.finish(job)  # with the delivery's outcome, in this transaction
        return None

    secret = hook.secret  # The one place a secret is unsealed (decision 0044).
    if secret is None:
        # Sealed with a link key this server no longer has: nothing can sign, so retrying is pointless.
        delivery.status = WebhookDelivery.Status.FAILED
        delivery.next_attempt = None
        delivery.claimed_by = ""
        log.warning("Webhook %s secret can't be read", hook.id)
        delivery.error = "The webhook's secret can't be read. Turn it off and add it again"
        delivery.save(update_fields=["status", "next_attempt", "claimed_by", "error", "history"])
        jobs.finish(job)  # with the delivery's outcome, in this transaction
        return None

    delivery.attempts += 1
    delivery.last_attempt = now
    delivery.next_attempt = None
    delivery.claimed_by = _owner(job)
    delivery.response_code = None
    delivery.error = ""
    delivery.save(
        update_fields=[
            "attempts",
            "last_attempt",
            "next_attempt",
            "claimed_by",
            "response_code",
            "error",
            "history",
        ]
    )

    body = json.dumps(delivery.payload, separators=(",", ":")).encode()
    headers = {
        "Content-Type": "application/json",
        "User-Agent": USER_AGENT,
        "OpenOptimize-Event": delivery.event,
        "OpenOptimize-Delivery": str(delivery.id),
        "OpenOptimize-Signature": sign(secret, body, int(time.time())),
    }
    return delivery, body, headers


@transaction.atomic
def _record(job: Job, sent: WebhookDelivery, code: int | None, error: str, retry: bool) -> None:
    """Record the attempt and schedule the next one, unless the delivery was settled meanwhile.

    The job attempt finishes in the same transaction, so a crash never sends this attempt twice.
    """
    # The workspace first (decision 0040, rule 1); gone, it took the job and delivery with it.
    if not hold_workspace(sent.workspace_id):
        return
    # The job before the delivery, as in claiming and stale recovery.
    still_running = _running(sent.workspace, sent.claimed_by).select_for_update().exists()
    delivery = (
        WebhookDelivery.objects.in_workspace(sent.workspace).select_for_update().filter(id=sent.id).first()
    )
    if delivery is None:
        return
    # The answer replaces any line already listed for this attempt, so it is never there twice.
    delivery.history = [entry for entry in delivery.history if entry.get("number") != sent.attempts]
    delivery.history.append(
        {"number": sent.attempts, "at": sent.last_attempt.isoformat(), "response_code": code, "error": error}
    )
    if (
        not still_running
        or delivery.status != WebhookDelivery.Status.PENDING
        or delivery.claimed_by != sent.claimed_by
    ):
        # Turned off while it was sent (`deliver` holds the job, so the queue cannot replace the
        # attempt meanwhile): keep its outcome, and leave the delivery as it now stands. The claim
        # is released with it, so the attempt is not later taken for one that was interrupted.
        fields = ["history"]
        if delivery.claimed_by == sent.claimed_by:
            delivery.claimed_by = ""
            fields.append("claimed_by")
        delivery.save(update_fields=fields)
        if still_running:
            jobs.finish(job)
        return
    delivery.claimed_by = ""
    delivery.response_code = code
    delivery.error = error
    if code is not None and 200 <= code < 300:
        delivery.status = WebhookDelivery.Status.DELIVERED
    elif retry and delivery.attempts < MAX_ATTEMPTS:
        delivery.next_attempt = sent.last_attempt + timedelta(seconds=BACKOFF[delivery.attempts - 1])
        _queue(delivery, delivery.next_attempt)
    else:
        delivery.status = WebhookDelivery.Status.FAILED
    delivery.save()
    jobs.finish(job)
