"""Signed webhooks, sent from the Postgres job queue with retries. See docs/decisions/0033."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
import json
import logging
import socket
import time
from datetime import timedelta
from urllib.parse import urlsplit

import httpx
from django.conf import settings
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from accounts.models import Membership, Workspace
from briefs import jobs
from briefs.models import Brief, Job, WorkspaceQuerySet
from engine.fetch import pinned_request

from .models import Webhook, WebhookDelivery
from .shapes import summary

log = logging.getLogger(__name__)

JOB_KIND = "deliver_webhook"
# Wait before each retry, in seconds. The first try plus these is every attempt a delivery gets.
BACKOFF = (60, 5 * 60, 30 * 60, 2 * 3600, 6 * 3600, 12 * 3600)
MAX_ATTEMPTS = len(BACKOFF) + 1
TIMEOUT_SECONDS = 10
USER_AGENT = "OpenOptimize-Webhooks/1"


class Refused(ValueError):
    """An address a webhook may not send to. The message is written for the person who set it."""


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
            raise Refused("The address could not be found") from e
        raise
    if not _private_allowed():
        for address in addresses:
            ip = ipaddress.ip_address(address.split("%")[0])
            if not ip.is_global or ip.is_multicast:
                raise Refused("That address is inside a private network")
    return addresses


def event_for(brief: Brief) -> str | None:
    """What a finished job means for the brief, as an event name."""
    if brief.status == Brief.Status.READY:
        # A rebuild that failed keeps the brief it had, with the reason in `error`.
        return "brief.failed" if brief.error else "brief.ready"
    if brief.status == Brief.Status.FAILED:
        return "brief.failed"
    if brief.status == Brief.Status.CHOOSING:
        return "brief.choosing"
    return None


def _payload(delivery: WebhookDelivery, event: str, workspace: Workspace, brief: Brief | None) -> dict:
    return {
        "id": str(delivery.id),
        "event": event,
        "created": delivery.created.isoformat(),
        "workspace": str(workspace.id),
        "brief": None if brief is None else json.loads(json.dumps(summary(brief), default=str)),
    }


def _queue(delivery: WebhookDelivery, run_after=None) -> None:
    job = jobs.enqueue(delivery.workspace, JOB_KIND, {"delivery_id": str(delivery.id)})
    if run_after is not None:
        # `run_after` is stamped on create, so a later time is set after.
        Job.objects.in_workspace(delivery.workspace).filter(id=job.id).update(run_after=run_after)


def queue_event(
    workspace: Workspace, event: str, brief: Brief | None, only: Webhook | None = None
) -> list[WebhookDelivery]:
    """Make a delivery for each live webhook of this workspace that wants the event."""
    hooks = Webhook.objects.in_workspace(workspace).filter(revoked__isnull=True)
    if only is not None:
        hooks = hooks.filter(id=only.id)
    made = []
    with transaction.atomic():
        for hook in hooks.select_for_update(no_key=True):
            if only is None and event not in hook.events:
                continue
            delivery = WebhookDelivery.objects.create(
                workspace=workspace,
                webhook=hook,
                event=event,
                brief_id=None if brief is None else brief.id,
                payload={},
            )
            delivery.payload = _payload(delivery, event, workspace, brief)
            delivery.save(update_fields=["payload"])
            _queue(delivery)
            made.append(delivery)
    return made


def on_brief_settled(sender, brief: Brief, **kwargs) -> None:
    event = event_for(brief)
    if event is not None:
        queue_event(brief.workspace, event, brief)


@transaction.atomic
def disable(workspace: Workspace, hooks: WorkspaceQuerySet) -> None:
    # Lock the hooks before touching their deliveries, the same order as queue_event.
    ids = list(hooks.filter(revoked__isnull=True).select_for_update(no_key=True).values_list("id", flat=True))
    hooks.filter(id__in=ids).update(revoked=timezone.now())
    WebhookDelivery.objects.in_workspace(workspace).filter(
        webhook_id__in=ids, status=WebhookDelivery.Status.PENDING
    ).update(status=WebhookDelivery.Status.FAILED, next_attempt=None, error="The webhook was turned off")


def on_member_removed(sender, instance: Membership, **kwargs) -> None:
    for workspace in Workspace.objects.filter(organisation_id=instance.organisation_id):
        disable(workspace, Webhook.objects.in_workspace(workspace).filter(created_by_id=instance.user_id))


def _post(url: str, body: bytes, headers: dict[str, str]) -> httpx.Response:
    addresses = check_destination(url)
    return asyncio.run(_send(url, addresses, body, headers))


async def _send(url: str, addresses: list[str], body: bytes, headers: dict[str, str]) -> httpx.Response:
    # HTTPX's read timeout resets as bytes arrive. Bound the whole exchange
    # and close the response as soon as there is a status, without reading its body.
    async with (
        asyncio.timeout(TIMEOUT_SECONDS),
        httpx.AsyncClient(follow_redirects=False, trust_env=False, timeout=TIMEOUT_SECONDS) as client,
    ):
        for index, address in enumerate(addresses):
            target, host, extensions = pinned_request(url, address)
            request = client.build_request(
                "POST", target, content=body, headers=headers | host, extensions=extensions
            )
            try:
                response = await client.send(request, stream=True)
            except (httpx.ConnectError, httpx.ConnectTimeout):
                if index == len(addresses) - 1:
                    raise
                continue
            await response.aclose()
            return response
    raise httpx.ConnectError("No address to connect to")


def _pending(job: Job) -> WorkspaceQuerySet:
    return WebhookDelivery.objects.in_workspace(job.workspace).filter(
        id=job.payload.get("delivery_id"), status=WebhookDelivery.Status.PENDING
    )


def fail_delivery(job: Job) -> None:
    # A worker can die after it has committed the next retry but before it
    # marks its own job done. In that case the newer job owns the delivery.
    _pending(job).filter(Q(next_attempt__isnull=True) | Q(next_attempt__lte=job.run_after)).update(
        status=WebhookDelivery.Status.FAILED,
        next_attempt=None,
        error="The delivery job stopped before it finished",
    )


@transaction.atomic
def deliver(job: Job) -> None:
    """Claim and record one due attempt, including its retry, in a single transaction."""
    delivery = _pending(job).select_for_update(of=("self",)).select_related("webhook", "workspace").first()
    if delivery is None:
        return
    hook = delivery.webhook
    now = timezone.now()
    if delivery.next_attempt is not None and delivery.next_attempt > now:
        return
    if hook.workspace_id != delivery.workspace_id or hook.revoked is not None:
        delivery.status = WebhookDelivery.Status.FAILED
        delivery.next_attempt = None
        delivery.error = (
            "The webhook belongs to another workspace"
            if hook.workspace_id != delivery.workspace_id
            else "The webhook was turned off"
        )
        delivery.save(update_fields=["status", "next_attempt", "error"])
        return

    delivery.attempts += 1
    delivery.last_attempt = now
    delivery.next_attempt = None
    delivery.response_code = None
    delivery.error = ""

    body = json.dumps(delivery.payload, separators=(",", ":")).encode()
    headers = {
        "Content-Type": "application/json",
        "User-Agent": USER_AGENT,
        "OpenOptimize-Event": delivery.event,
        "OpenOptimize-Delivery": str(delivery.id),
        "OpenOptimize-Signature": sign(hook.secret, body, int(time.time())),
    }
    retry = True
    try:
        response = _post(hook.url, body, headers)
    except Refused as e:
        delivery.error, retry = str(e), False
    except TimeoutError:
        delivery.error = "The receiver took too long to answer"
    except (httpx.HTTPError, OSError) as e:
        delivery.error = f"Could not connect ({type(e).__name__})"
    except Exception as e:
        log.error("Webhook delivery %s failed (%s)", delivery.id, type(e).__name__)
        delivery.error = f"Could not send ({type(e).__name__})"
    else:
        delivery.response_code = response.status_code
        if 200 <= response.status_code < 300:
            delivery.status = WebhookDelivery.Status.DELIVERED
        else:
            delivery.error = f"The receiver answered {response.status_code}"

    delivery.history.append(
        {
            "number": delivery.attempts,
            "at": now.isoformat(),
            "response_code": delivery.response_code,
            "error": delivery.error,
        }
    )
    if delivery.status == WebhookDelivery.Status.PENDING:
        if retry and delivery.attempts < MAX_ATTEMPTS:
            delivery.next_attempt = now + timedelta(seconds=BACKOFF[delivery.attempts - 1])
            _queue(delivery, delivery.next_attempt)
        else:
            delivery.status = WebhookDelivery.Status.FAILED
    delivery.save()
