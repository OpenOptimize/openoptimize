"""Signed webhooks, sent from the Postgres job queue with retries. See docs/decisions/0033."""

from __future__ import annotations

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
from django.utils import timezone

from accounts.models import Workspace
from briefs import jobs
from briefs.models import Brief, Job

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
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise Refused("Enter a full web address, starting with https://")
    if parts.username or parts.password:
        raise Refused("Leave the sign-in out of the address. Each delivery is signed instead.")
    if parts.scheme != "https" and not _private_allowed():
        raise Refused("Use an https:// address")


def _resolve(host: str) -> list[str]:
    return [info[4][0] for info in socket.getaddrinfo(host, None)]


def check_destination(url: str) -> None:
    """Refuse addresses inside the server's own network, so a webhook cannot be used to reach them.

    The install owner can allow them, for a receiver on the same network.
    """
    check_url(url)
    if _private_allowed():
        return
    host = urlsplit(url).hostname or ""
    try:
        addresses = _resolve(host)
    except OSError as e:
        raise Refused("The address could not be found") from e
    for address in addresses:
        ip = ipaddress.ip_address(address.split("%")[0])
        if not ip.is_global or ip.is_multicast:
            raise Refused("That address is inside a private network")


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


def queue_event(workspace: Workspace, event: str, brief: Brief | None, only: Webhook | None = None) -> list:
    """Make a delivery for each live webhook of this workspace that wants the event."""
    hooks = Webhook.objects.in_workspace(workspace).filter(revoked__isnull=True)
    if only is not None:
        hooks = hooks.filter(id=only.id)
    made = []
    with transaction.atomic():
        for hook in hooks:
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


def _post(url: str, body: bytes, headers: dict[str, str]) -> httpx.Response:
    # No redirects: a receiver that moves must be updated here, not followed somewhere else.
    return httpx.post(url, content=body, headers=headers, timeout=TIMEOUT_SECONDS, follow_redirects=False)


def deliver(job: Job) -> None:
    """Send one delivery once. A failure is logged on the delivery and tried again later."""
    delivery = (
        WebhookDelivery.objects.in_workspace(job.workspace)
        .select_related("webhook", "workspace")
        .filter(id=job.payload.get("delivery_id"), status=WebhookDelivery.Status.PENDING)
        .first()
    )
    if delivery is None:
        return
    hook = delivery.webhook
    now = timezone.now()
    delivery.attempts += 1
    delivery.last_attempt = now
    delivery.next_attempt = None
    delivery.response_code = None
    delivery.error = ""

    if hook.revoked is not None:
        delivery.status = WebhookDelivery.Status.FAILED
        delivery.error = "The webhook was turned off"
        delivery.save()
        return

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
        check_destination(hook.url)
        response = _post(hook.url, body, headers)
    except Refused as e:
        delivery.error, retry = str(e), False
    except httpx.HTTPError as e:
        delivery.error = f"Could not connect ({type(e).__name__})"
    except Exception as e:
        log.exception("Webhook delivery %s failed", delivery.id)
        delivery.error = f"Could not send ({type(e).__name__})"
    else:
        delivery.response_code = response.status_code
        if 200 <= response.status_code < 300:
            delivery.status = WebhookDelivery.Status.DELIVERED
            delivery.save()
            return
        delivery.error = f"The receiver answered {response.status_code}"

    if retry and delivery.attempts < MAX_ATTEMPTS:
        delivery.next_attempt = now + timedelta(seconds=BACKOFF[delivery.attempts - 1])
        with transaction.atomic():
            delivery.save()
            _queue(delivery, delivery.next_attempt)
        return
    delivery.status = WebhookDelivery.Status.FAILED
    delivery.save()
