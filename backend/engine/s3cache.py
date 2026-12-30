"""The cache in S3-compatible storage, so several servers share one (decision 0047).

Objects are named as the files are on disk (`serp/<digest>.json`, under an
optional prefix), so a cache can be copied between the two. What disk does with
file locks is done here with conditional writes, which AWS S3, MinIO, Cloudflare
R2 and most others support: a lock is an object that only one writer can create.

The bucket's credentials are read from the environment and never logged or
put in an error message: errors name only the kind of failure.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from email.utils import parsedate_to_datetime
from typing import Any
from uuid import uuid4

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from .cache import CacheUnavailable

log = logging.getLogger(__name__)

# A lock held this long was left by a server that stopped: the longest paid
# request takes a little over five minutes.
LOCK_ABANDONED_AFTER = 15 * 60
# A waiting server asks for a held lock at most this often.
LOCK_RETRY_SECONDS = 0.25

# A lock held by another server, renewed by its holder this often while held, so
# only a server that has stopped or frozen ever loses one.
LOCK_RENEW_EVERY = 60
# A holder only pays while its lock is this far from being taken over, so a
# paid request started just before a stalled renewal still ends in time.
LOCK_LONGEST_CALL = 6 * 60

_HELD = {"PreconditionFailed", "ConditionalRequestConflict", "412", "409"}
# Only a read that names the object as missing means "no entry". A bare 404 can
# also mean the bucket is gone, which must not read as an entry that expired.
_MISSING = {"NoSuchKey"}


@dataclass(frozen=True)
class Settings:
    bucket: str
    prefix: str = ""
    # Kept out of the repr too: an endpoint can carry a token.
    endpoint: str | None = field(default=None, repr=False)
    region: str | None = None
    # Left out of the repr, so a settings object printed by mistake shows no secret.
    access_key: str | None = field(default=None, repr=False)
    secret_key: str | None = field(default=None, repr=False)

    @classmethod
    def from_env(cls) -> Settings:
        def env(name: str) -> str | None:
            return os.environ.get(name, "").strip() or None

        bucket = env("OPENOPTIMIZE_CACHE_S3_BUCKET")
        if not bucket:
            raise CacheUnavailable("OPENOPTIMIZE_CACHE_S3_BUCKET is not set")
        prefix = (env("OPENOPTIMIZE_CACHE_S3_PREFIX") or "").strip("/")
        return cls(
            bucket=bucket,
            prefix=f"{prefix}/" if prefix else "",
            endpoint=env("OPENOPTIMIZE_CACHE_S3_ENDPOINT"),
            region=env("OPENOPTIMIZE_CACHE_S3_REGION"),
            access_key=env("OPENOPTIMIZE_CACHE_S3_ACCESS_KEY_ID"),
            secret_key=env("OPENOPTIMIZE_CACHE_S3_SECRET_ACCESS_KEY"),
        )


def _code(error: ClientError) -> str:
    return str(error.response.get("Error", {}).get("Code", ""))


def _failed(error: Exception) -> CacheUnavailable:
    # Only the kind of failure: a message can carry the endpoint or a signed address.
    code = _code(error) if isinstance(error, ClientError) else type(error).__name__
    return CacheUnavailable(f"The shared cache refused a request ({code or 'unknown'})")


def _digest(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:32]


class Store:
    def __init__(self, settings: Settings):
        self.settings = settings
        try:
            self.client = boto3.client(
                "s3",
                endpoint_url=settings.endpoint,
                region_name=settings.region,
                aws_access_key_id=settings.access_key,
                aws_secret_access_key=settings.secret_key,
                # Short: a cache read sits inside a page import's few seconds, and a
                # stalled request should fail like a full disk, not hold a build.
                # Pool room for every thread that can ask at once: a full pool logs
                # the endpoint's host as it drops a connection.
                config=Config(
                    connect_timeout=3,
                    read_timeout=5,
                    retries={"max_attempts": 2, "mode": "standard"},
                    max_pool_connections=64,
                ),
            )
        except (BotoCoreError, ValueError) as e:
            # The library's message repeats the endpoint, which can hold a token.
            raise CacheUnavailable(
                f"The shared cache settings could not be used ({type(e).__name__})"
            ) from None

    def _name(self, name: str) -> str:
        return f"{self.settings.prefix}{name}"

    def _entry_name(self, kind: str, key: str) -> str:
        return f"{kind}/{_digest(key)}.json"

    # Plain object operations, each turning a storage failure into CacheUnavailable.

    def _get(self, name: str) -> dict | None:
        """The object with its body read into `Body`, or None when it does not exist."""
        try:
            reply = self.client.get_object(Bucket=self.settings.bucket, Key=self._name(name))
            reply["Body"] = reply["Body"].read()
            return reply
        except ClientError as e:
            if _code(e) in _MISSING:
                return None
            raise _failed(e) from None
        except BotoCoreError as e:
            raise _failed(e) from None

    def _read(self, name: str) -> bytes | None:
        found = self._get(name)
        return None if found is None else found["Body"]

    def _write(self, name: str, body: bytes, **conditions: Any) -> dict:
        try:
            return self.client.put_object(
                Bucket=self.settings.bucket, Key=self._name(name), Body=body, **conditions
            )
        except ClientError as e:
            if conditions and _code(e) in _HELD:
                raise _Held from None
            raise _failed(e) from None
        except BotoCoreError as e:
            raise _failed(e) from None

    def _delete(self, name: str, **conditions: Any) -> None:
        try:
            self.client.delete_object(Bucket=self.settings.bucket, Key=self._name(name), **conditions)
        except ClientError as e:
            if _code(e) in _MISSING or (conditions and _code(e) in _HELD):
                return  # gone already, or no longer the object it was asked to remove
            raise _failed(e) from None
        except BotoCoreError as e:
            raise _failed(e) from None

    def _names(self, folder: str) -> Iterator[str]:
        start = len(self.settings.prefix)
        try:
            pages = self.client.get_paginator("list_objects_v2").paginate(
                Bucket=self.settings.bucket, Prefix=self._name(f"{folder}/")
            )
            for page in pages:
                for item in page.get("Contents", []):
                    yield item["Key"][start:]
        except (ClientError, BotoCoreError) as e:
            raise _failed(e) from None

    # What engine.cache asks of a backend.

    def read_text(self, kind: str, key: str) -> str | None:
        body = self._read(self._entry_name(kind, key))
        return None if body is None else body.decode("utf-8")

    def entry(self, kind: str, key: str) -> dict | None:
        text = self.read_text(kind, key)
        return None if text is None else json.loads(text)

    def put(self, kind: str, key: str, value: Any, saved: float) -> None:
        body = json.dumps({"key": key, "saved": saved, "value": value}).encode("utf-8")
        self._write(self._entry_name(kind, key), body, Metadata={"saved": repr(saved)})

    def remove(self, kind: str, key: str) -> None:
        self._delete(self._entry_name(kind, key))

    def age(self, kind: str, key: str) -> float:
        head = self._get(self._entry_name(kind, key))
        if head is None:
            return float("inf")
        try:
            saved = float(head.get("Metadata", {}).get("saved"))
        except (TypeError, ValueError):
            saved = head["LastModified"].timestamp()
        return time.time() - saved

    def entries(self, kind: str) -> Iterator[tuple[Ref, dict]]:
        for name in sorted(self._names(kind)):
            if not name.endswith(".json"):
                continue
            body = self._read(name)
            try:
                found = json.loads(body) if body is not None else None
            except ValueError:
                continue
            if isinstance(found, dict) and isinstance(found.get("key"), str):
                yield Ref(self, name), found

    def has_flag(self, name: str) -> bool:
        return self._get(name) is not None

    def set_flag(self, name: str) -> None:
        self._write(name, b"")

    def record_spend(self, line: dict) -> None:
        # Storage cannot append, so each paid call is its own small object.
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        self._write(f"spend/{stamp}-{uuid4().hex}.json", json.dumps(line).encode("utf-8"))

    def spend_rows(self) -> Iterator[dict]:
        for name in sorted(self._names("spend")):
            body = self._read(name)
            if body is not None:
                yield json.loads(body)

    def lock(self, name: str) -> RemoteLock:
        return RemoteLock(self, name)


@dataclass
class Ref:
    """A stored entry, which can be removed like a file."""

    store: Store
    name: str

    def unlink(self, missing_ok: bool = False) -> None:
        self.store._delete(self.name)


class _Held(Exception):
    """A conditional write lost to another writer."""


class RemoteLock:
    """A lock every server sharing the cache sees: an object only one of them can
    create. Its holder rewrites it every minute, so only a lock whose server has
    stopped or frozen grows old. One older than LOCK_ABANDONED_AFTER is taken
    over by replacing exactly that object, so two waiters cannot both take it."""

    def __init__(self, store: Store, name: str):
        self.store = store
        self.name = name
        self.etag: str | None = None
        self._token = b""
        self._last_try = 0.0
        self._guard = threading.Lock()
        self._stop = threading.Event()
        self._renewer: threading.Thread | None = None

    def __enter__(self) -> RemoteLock:
        return self

    def __exit__(self, *_exc: object) -> None:
        if self.etag is not None:
            self.release()

    def try_acquire(self) -> bool:
        if self.etag is not None:
            return False
        # Waiters poll: each asks the storage at most a few times a second.
        now = time.monotonic()
        if now - self._last_try < LOCK_RETRY_SECONDS:
            return False
        self._last_try = now
        token = uuid4().hex.encode("ascii")
        try:
            etag = self.store._write(self.name, _body(token, 0), IfNoneMatch="*")["ETag"]
        except _Held:
            etag = self._take_over(token)
        except CacheUnavailable:
            # The write may have landed with its reply lost: then the lock is this
            # holder's and must be renewed and given back, not left to lapse.
            etag = self._if_mine(token)
            if etag is None:
                raise
        if etag is None:
            return False
        self._held(token, etag)
        return True

    def _if_mine(self, token: bytes) -> str | None:
        """The lock's tag when its object holds this token: a write whose reply was
        lost, or whose retry the storage refused because the first try had landed."""
        # Asked a few times: a lock this holder wrote but never learned of would
        # block every key in its slot until it was taken over.
        for attempt in range(3):
            try:
                found = self.store._get(self.name)
                break
            except CacheUnavailable:
                if attempt == 2:
                    raise
                time.sleep(LOCK_RETRY_SECONDS)
        return found["ETag"] if found is not None and _token(found["Body"]) == token else None

    def _take_over(self, token: bytes) -> str | None:
        found = self.store._get(self.name)
        if found is None:
            return None
        if _token(found["Body"]) == token:
            return found["ETag"]
        if _held_for(found) < LOCK_ABANDONED_AFTER:
            return None
        try:
            return self.store._write(self.name, _body(token, 0), IfMatch=found["ETag"])["ETag"]
        except (_Held, CacheUnavailable):
            return self._if_mine(token)

    def _held(self, token: bytes, etag: str) -> None:
        self._token, self.etag = token, etag
        self._stop = threading.Event()
        self._renewer = threading.Thread(target=self._renew, name="cache-lock-renew", daemon=True)
        self._renewer.start()

    def _renew(self) -> None:
        count = 0
        while not self._stop.wait(LOCK_RENEW_EVERY):
            with self._guard:
                etag = self.etag
            if etag is None:
                return
            count += 1
            # New content each time, so the tag changes: a waiter that read the
            # lock before this renewal cannot then replace it with the old tag.
            try:
                renewed = self.store._write(self.name, _body(self._token, count), IfMatch=etag)["ETag"]
            except (_Held, CacheUnavailable) as e:
                # The write may have landed with its reply lost: then the lock is
                # still this holder's, under a new tag it has to learn.
                try:
                    renewed = self._if_mine(self._token)
                except CacheUnavailable:
                    # Not known to be lost: keep trying while it may still be ours.
                    log.warning("Could not renew a shared cache lock: %s", e)
                    continue
                if renewed is None:
                    return  # taken over: `still_held` now says so
            with self._guard:
                if self.etag == etag:
                    self.etag = renewed
                    continue
            # Given back while this renewal was being written: give back what it wrote.
            self._delete(renewed)
            return

    def still_held(self) -> bool:
        """Whether the lock object is still the one this holder wrote, renewed
        recently enough that no one can take it over before a paid call ends."""
        if self.etag is None:
            return False
        try:
            found = self.store._get(self.name)
        except CacheUnavailable:
            return False
        # The token, not the tag: a renewal changes the tag but not the holder.
        if found is None or _token(found["Body"]) != self._token:
            return False
        return _held_for(found) < LOCK_ABANDONED_AFTER - LOCK_LONGEST_CALL

    def release(self) -> None:
        self._stop.set()
        # Not waited for under a lock: a renewal stalled on the storage must not
        # keep the holder from carrying on. One still running gives back its own write.
        if self._renewer is not None:
            self._renewer.join(timeout=30)
            self._renewer = None
        with self._guard:
            etag, self.etag = self.etag, None
        if etag is not None:
            self._delete(etag)

    def _delete(self, etag: str) -> None:
        try:
            # Only this holder's object: one taken over in the meantime is left alone.
            self.store._delete(self.name, IfMatch=etag)
        except CacheUnavailable as e:
            # Not raised over whatever the holder was doing: the lock lapses on its own.
            log.warning("Could not give back a shared cache lock: %s", e)


def _body(token: bytes, count: int) -> bytes:
    return token + b"." + str(count).encode("ascii")


def _token(body: bytes) -> bytes:
    return body.split(b".", 1)[0]


def _held_for(head: dict) -> float:
    """How long since the lock object was last written, by the storage's own clock, so a
    server whose clock is wrong neither takes a live lock nor waits for good."""
    modified: datetime = head["LastModified"]
    date = head.get("ResponseMetadata", {}).get("HTTPHeaders", {}).get("date")
    try:
        now = parsedate_to_datetime(date).timestamp() if date else time.time()
    except (TypeError, ValueError):
        now = time.time()
    return now - modified.timestamp()


_stores: dict[Settings, Store] = {}
_stores_lock = threading.Lock()


def store() -> Store:
    """The store for the settings in the environment, made once per process."""
    settings = Settings.from_env()
    with _stores_lock:
        found = _stores.get(settings)
        if found is None:
            found = _stores[settings] = Store(settings)
        return found
