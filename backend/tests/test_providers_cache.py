"""Providers behind one interface, and the cache in shared (S3-compatible) storage.

The shared cache runs against moto's in-process stand-in for S3: no cloud
account, no network. No provider is ever really called.
"""

import asyncio
import hashlib
import json
import logging
import threading
import time
from pathlib import Path

import boto3
import httpx
import pytest
from django.core.exceptions import ImproperlyConfigured
from moto import mock_aws
from moto.core.botocore_stubber import BotocoreStubber
from moto.s3.models import S3Backend

from config import settings as app_settings
from engine import answers, cache, fetch, providers, s3cache, serp

FIXTURES = Path(__file__).parent / "fixtures" / "dataforseo"
KEYWORD = "how to make sourdough starter"
BUCKET = "openoptimize-test-cache"
SECRET = "made-up-secret-for-the-stand-in"
PUBLIC = "93.184.216.34"
PAGE = (Path(__file__).parent / "fixtures" / "import-page.html").read_text("utf-8")


def _fixture(name: str) -> dict:
    return json.loads((FIXTURES / name).read_text("utf-8"))


@pytest.fixture
def keys(monkeypatch):
    # Made-up values: every request is answered by a fake.
    monkeypatch.setenv("DATAFORSEO_LOGIN", "login@example.com")
    monkeypatch.setenv("DATAFORSEO_PASSWORD", "not-a-real-password")
    monkeypatch.setenv("FIRECRAWL_API_KEY", "not-a-real-key")


class FakeDataForSEO:
    def __init__(self, delay: float = 0):
        self.calls: list[str] = []
        self.delay = delay

    def __call__(self, url, json=None, auth=None, timeout=None):
        self.calls.append(url)
        time.sleep(self.delay)
        if "ai_mode" in url:
            data = _fixture("ai_mode.json")
        elif "llm_scraper" in url:
            data = _fixture("gemini_website.json" if "gemini" in url else "chat_gpt_website.json")
        else:
            data = {"status_code": 20000, "cost": 0.006, "tasks": [_fixture("organic_with_ai_overview.json")]}
        return httpx.Response(200, json=data, request=httpx.Request("POST", url))


@pytest.fixture
def shared(monkeypatch, tmp_path):
    """The cache in a stand-in bucket, as a hosted install would set it."""
    monkeypatch.setenv("OPENOPTIMIZE_CACHE_BACKEND", "s3")
    monkeypatch.setenv("OPENOPTIMIZE_CACHE_S3_BUCKET", BUCKET)
    monkeypatch.setenv("OPENOPTIMIZE_CACHE_S3_PREFIX", "team-cache")
    monkeypatch.setenv("OPENOPTIMIZE_CACHE_S3_REGION", "us-east-1")
    monkeypatch.setenv("OPENOPTIMIZE_CACHE_S3_ACCESS_KEY_ID", "made-up-key-id")
    monkeypatch.setenv("OPENOPTIMIZE_CACHE_S3_SECRET_ACCESS_KEY", SECRET)
    monkeypatch.setattr(s3cache, "LOCK_RETRY_SECONDS", 0.01)
    # S3 checks a write's condition and carries it out in one step. The stand-in takes
    # several for each request, so without this two threads can both create the same lock,
    # and one can read an object another is part way through deleting (issue 354).
    one_at_a_time = threading.RLock()
    answer = BotocoreStubber.process_request

    def answer_alone(self, request):
        with one_at_a_time:
            return answer(self, request)

    monkeypatch.setattr(BotocoreStubber, "process_request", answer_alone)
    s3cache._stores.clear()
    with mock_aws():
        client = boto3.client("s3", region_name="us-east-1")
        client.create_bucket(Bucket=BUCKET)
        yield client
    # A client made inside the stand-in must never be reused outside it.
    s3cache._stores.clear()


def _objects(client) -> list[str]:
    listed = client.list_objects_v2(Bucket=BUCKET)
    return sorted(item["Key"] for item in listed.get("Contents", []))


def _local_files() -> list[Path]:
    root = Path(cache.cache_dir())
    return [p for p in root.rglob("*") if p.is_file()]


# The provider interface.


def test_every_provider_refuses_to_run_unless_the_cache_was_read_first(keys):
    with pytest.raises(providers.NotCached):
        providers.get("search").search({"keyword": KEYWORD})
    with pytest.raises(providers.NotCached):
        providers.get("search").resolve_links(["https://www.google.com/goto?url=x"])
    with pytest.raises(providers.NotCached):
        providers.get("answers").ask("chat_gpt", {"keyword": KEYWORD}, timeout=1)
    with pytest.raises(providers.NotCached):
        asyncio.run(providers.get("page").read("https://article.example/"))
    with pytest.raises(providers.NotCached):
        asyncio.run(providers.get("page_fallback").read("https://article.example/", deadline=None))
    with pytest.raises(providers.NotCached):
        providers.get("language").entities("A page about rye.")


def test_every_registered_provider_checks_the_cache():
    """A provider added later inherits the check; this fails if one skips it."""
    for role in providers.ROLES:
        for name in providers.offered(role):
            provider = providers._makers[role][name]()
            assert isinstance(provider, providers.Provider), (role, name)
            with pytest.raises(providers.NotCached):
                provider.check_cache(("page",))


def test_the_engine_asks_providers_only_after_a_cache_miss(keys, monkeypatch):
    seen: list[tuple[str, tuple[str, str] | None]] = []
    real = providers.Provider.check_cache

    def check(self, kinds, key=None):
        seen.append((self.name, cache.miss()))
        real(self, kinds, key)

    monkeypatch.setattr(providers.Provider, "check_cache", check)
    fake = FakeDataForSEO()
    monkeypatch.setattr(httpx, "post", fake)
    serp.search(KEYWORD, "AU")
    asked = answers.ask(KEYWORD, "AU")
    assert not asked.failed
    kinds = {miss[0] for name, miss in seen if miss is not None}
    assert {"serp", "ai-answer", "ai-mode"} <= kinds
    assert all(miss is not None for _name, miss in seen)
    # The second time, everything comes from the cache and no provider is asked.
    before = len(seen)
    serp.search(KEYWORD, "AU")
    answers.ask(KEYWORD, "AU")
    assert len(seen) == before


def test_page_reads_go_through_the_cache(keys, monkeypatch):
    seen = []
    real = providers.Provider.check_cache

    def check(self, kinds, key=None):
        seen.append((self.name, cache.miss()))
        real(self, kinds, key)

    monkeypatch.setattr(providers.Provider, "check_cache", check)
    monkeypatch.setattr(
        fetch.socket, "getaddrinfo", lambda host, port, **_: [(None, None, None, "", (PUBLIC, port))]
    )
    real_client = httpx.AsyncClient

    async def respond(request):
        if request.url.path == "/v2/scrape":
            return httpx.Response(
                200, json={"success": True, "data": {"rawHtml": PAGE, "metadata": {"creditsUsed": 1}}}
            )
        return httpx.Response(503)

    monkeypatch.setattr(
        fetch.httpx, "AsyncClient", lambda **kw: real_client(transport=httpx.MockTransport(respond), **kw)
    )
    got = fetch.fetch("https://article.example/guide")
    assert got.via == "firecrawl" and got.html
    key = fetch.cache_key("https://article.example/guide")
    assert seen == [("direct", ("page", key)), ("firecrawl", (fetch.PAID, key))]
    assert fetch.fetch("https://article.example/guide").cached
    assert len(seen) == 2


def test_each_call_returns_the_cost_the_service_reported(keys, monkeypatch):
    monkeypatch.setattr(httpx, "post", FakeDataForSEO())
    with cache.missed("serp", "x"):
        reply = providers.get("search").search({"keyword": KEYWORD})
    assert reply.cost == 0.006

    def silent(url, json=None, auth=None, timeout=None):
        return httpx.Response(200, json={"status_code": 20000}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "post", silent)
    with cache.missed("serp", "x"):
        assert providers.get("search").search({"keyword": KEYWORD}).cost is None


def test_the_page_fetch_service_reports_its_credits_as_cost(keys, monkeypatch):
    real_client = httpx.AsyncClient
    metadata: dict = {"creditsUsed": 5}

    async def respond(request):
        return httpx.Response(200, json={"success": True, "data": {"rawHtml": PAGE, "metadata": metadata}})

    monkeypatch.setattr(
        fetch.httpx, "AsyncClient", lambda **kw: real_client(transport=httpx.MockTransport(respond), **kw)
    )
    url = "https://article.example/"

    def cost() -> float | None:
        with cache.missed(fetch.PAID, fetch.cache_key(url)):
            return asyncio.run(providers.get("page_fallback").read(url, deadline=None)).cost

    assert cost() == pytest.approx(5 * fetch.FIRECRAWL_USD_PER_CREDIT)
    metadata["creditsUsed"] = 0
    assert cost() == 0
    metadata.clear()
    assert cost() is None


def test_a_page_reader_refuses_a_miss_for_another_page(keys):
    with cache.missed("page", fetch.cache_key("https://other.example/")), pytest.raises(providers.NotCached):
        asyncio.run(providers.get("page").read("https://article.example/"))


def test_a_miss_for_one_kind_of_entry_lets_no_other_call_through(keys, monkeypatch):
    fake = FakeDataForSEO()
    monkeypatch.setattr(httpx, "post", fake)
    url = "https://article.example/"
    with cache.missed("page", fetch.cache_key(url)):
        with pytest.raises(providers.NotCached):
            providers.get("search").search({"keyword": KEYWORD})
        with pytest.raises(providers.NotCached):
            asyncio.run(providers.get("page_fallback").read(url, deadline=None))
    with cache.missed("serp", "k"), pytest.raises(providers.NotCached):
        providers.get("answers").ask("chat_gpt", {"keyword": KEYWORD}, timeout=1)
    assert fake.calls == []


def test_a_provider_switch_naming_nothing_stops_the_server(monkeypatch):
    monkeypatch.setenv("OPENOPTIMIZE_SEARCH_PROVIDER", "nobody")
    with pytest.raises(ValueError):
        providers.get("search")
    with pytest.raises(ImproperlyConfigured, match="OPENOPTIMIZE_SEARCH_PROVIDER"):
        app_settings._check_engine_choices()


def test_a_cache_backend_that_is_not_offered_stops_the_server(monkeypatch):
    monkeypatch.setenv("OPENOPTIMIZE_CACHE_BACKEND", "floppy")
    with pytest.raises(ImproperlyConfigured, match="disk or s3"):
        app_settings._check_engine_choices()
    monkeypatch.setenv("OPENOPTIMIZE_CACHE_BACKEND", "s3")
    monkeypatch.delenv("OPENOPTIMIZE_CACHE_S3_BUCKET", raising=False)
    with pytest.raises(ImproperlyConfigured, match="OPENOPTIMIZE_CACHE_S3_BUCKET"):
        app_settings._check_engine_choices()


def test_the_default_cache_is_the_disk_with_the_same_layout():
    cache.put("serp", "a key", {"x": 1})
    digest = hashlib.sha256(b"a key").hexdigest()[:32]
    saved = json.loads((Path(cache.cache_dir()) / "serp" / f"{digest}.json").read_text("utf-8"))
    assert saved["key"] == "a key" and saved["value"] == {"x": 1}


# The shared cache.


def test_shared_cache_keeps_entries_where_the_disk_would(shared):
    cache.put("serp", "a key", {"x": 1})
    digest = hashlib.sha256(b"a key").hexdigest()[:32]
    assert _objects(shared) == [f"team-cache/serp/{digest}.json"]
    assert cache.get("serp", "a key") == {"x": 1}
    assert cache.entry("serp", "a key")["key"] == "a key"
    assert json.loads(cache.read_text("serp", "a key"))["value"] == {"x": 1}
    assert cache.get("serp", "another key") is None
    assert cache.read_text("serp", "another key") is None
    cache.remove("serp", "a key")
    assert cache.get("serp", "a key") is None
    assert _objects(shared) == []
    assert _local_files() == []


def test_shared_cache_entries_expire_like_disk_ones(shared):
    cache.put("serp-cut-off", "k", {"error": "pending"}, max_age=600)
    assert cache.get("serp-cut-off", "k", max_age=600) is not None
    assert cache.age("serp-cut-off", "k") < 5
    cache.put_saved("serp-cut-off", "k", {"error": "pending"}, time.time() - 900)
    assert cache.get("serp-cut-off", "k", max_age=600) is None
    assert 890 < cache.age("serp-cut-off", "k") < 910
    assert cache.age("serp-cut-off", "never saved") == float("inf")


def test_shared_cache_lists_and_removes_entries(shared):
    cache.put("page", "https://a.example/", {"html": "a"})
    cache.put("page", "https://b.example/", {"html": "b"})
    found = {entry["key"]: ref for ref, entry in cache.entries("page")}
    assert set(found) == {"https://a.example/", "https://b.example/"}
    found["https://a.example/"].unlink(missing_ok=True)
    assert [entry["key"] for _ref, entry in cache.entries("page")] == ["https://b.example/"]


def test_shared_cache_keeps_the_spend_tally_and_flags(shared):
    cache.record_spend("dataforseo", 0.006, "serp: x", kind="search")
    cache.record_spend("firecrawl", 0.001, "scrape: y", kind="pages")
    totals = cache.spend_total()
    assert totals["dataforseo"] == pytest.approx(0.006)
    assert totals["total"] == pytest.approx(0.007)
    assert not cache.has_flag("page-keys-normalised")
    assert fetch.normalise_cache() == 0
    assert cache.has_flag("page-keys-normalised")
    assert _local_files() == []


def test_a_search_is_paid_for_once_across_servers_sharing_the_cache(shared, keys, monkeypatch):
    fake = FakeDataForSEO(delay=0.2)
    monkeypatch.setattr(httpx, "post", fake)
    found = []
    threads = [threading.Thread(target=lambda: found.append(serp.search(KEYWORD, "AU"))) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(20)
    assert len(found) == 3 and len(fake.calls) == 1
    assert sum(not f.cached for f in found) == 1
    # The paying lock was given back, and the search is kept where every server reads it.
    assert not [name for name in _objects(shared) if name.endswith(".lock")]
    assert any(name.startswith("team-cache/serp/") for name in _objects(shared))
    assert _local_files() == []


def test_answers_are_paid_for_once_with_a_shared_cache(shared, keys, monkeypatch):
    fake = FakeDataForSEO()
    monkeypatch.setattr(httpx, "post", fake)
    first = answers.ask(KEYWORD, "AU")
    asked = len(fake.calls)
    assert asked and not first.failed
    again = answers.ask(KEYWORD, "AU")
    assert len(fake.calls) == asked
    assert len(again.samples) == len(first.samples)


def test_a_shared_lock_is_held_by_one_server_at_a_time(shared):
    one, two = s3cache.Store(s3cache.Settings.from_env()), s3cache.Store(s3cache.Settings.from_env())
    first, second = one.lock("serp-paying/1.lock"), two.lock("serp-paying/1.lock")
    assert first.try_acquire()
    time.sleep(0.02)
    assert not second.try_acquire()
    first.release()
    time.sleep(0.02)
    assert second.try_acquire()
    second.release()


def test_two_servers_asking_for_a_free_lock_at_once_never_both_get_it(shared, monkeypatch):
    one, two = (s3cache.Store(s3cache.Settings.from_env()).lock("serp-paying/1.lock") for _ in range(2))
    got = {}
    second = threading.Thread(target=lambda: got.update(two=two.try_acquire()))
    asked = threading.Event()
    # Runs as the second server's request sets off, just before the storage gets it.
    two.store.client.meta.events.register_first("before-send.s3.PutObject", lambda **_: asked.set())
    write = S3Backend.put_object

    def write_late(self, *args, **kwargs):
        # The first server has been told the lock is free and has not written it yet: the
        # second asks now. It should wait for this write, so the join runs out. Answered
        # sooner, it was told the lock is free as well.
        if second.ident is None:
            second.start()
            asked.wait()
            second.join(0.5)
        return write(self, *args, **kwargs)

    monkeypatch.setattr(S3Backend, "put_object", write_late)
    try:
        got["one"] = one.try_acquire()
        second.join()
        assert got == {"one": True, "two": False}
        assert one.still_held()
    finally:
        # Never left running: it would carry on into the next test's storage.
        if second.ident is not None:
            second.join()
        one.release()
        two.release()


def test_an_abandoned_shared_lock_is_taken_over_once(shared, monkeypatch):
    store = s3cache.store()
    stopped, waiting, late = store.lock("x.lock"), store.lock("x.lock"), store.lock("x.lock")
    assert stopped.try_acquire()
    monkeypatch.setattr(s3cache, "LOCK_ABANDONED_AFTER", -1)
    assert waiting.try_acquire()
    monkeypatch.setattr(s3cache, "LOCK_ABANDONED_AFTER", 15 * 60)
    time.sleep(0.02)
    assert not late.try_acquire()
    # The server that stopped comes back: it must not free the lock it lost.
    stopped.release()
    time.sleep(0.02)
    assert not late.try_acquire()
    waiting.release()
    time.sleep(0.02)
    assert late.try_acquire()
    late.release()


def test_a_server_whose_lock_was_taken_over_pays_for_nothing(shared, keys, monkeypatch):
    fake = FakeDataForSEO()
    monkeypatch.setattr(httpx, "post", fake)
    with cache.locked("serp-paying/7.lock"), cache.missed("serp", "k"):
        # This server stalls for longer than a lock is kept; another takes it over.
        monkeypatch.setattr(s3cache, "LOCK_ABANDONED_AFTER", -1)
        other = s3cache.Store(s3cache.Settings.from_env()).lock("serp-paying/7.lock")
        assert other.try_acquire()
        with pytest.raises(cache.CacheUnavailable, match="taken over"):
            providers.get("search").search({"keyword": KEYWORD})
        other.release()
    assert fake.calls == []


def test_a_lock_whose_reply_was_lost_is_still_its_holders(shared, monkeypatch):
    lock = s3cache.store().lock("y.lock")
    real_write = lock.store._write

    def write(name, body, **conditions):
        # The first write lands, its reply is lost, and the retry is refused.
        real_write(name, body, **conditions)
        raise s3cache._Held

    monkeypatch.setattr(lock.store, "_write", write)
    assert lock.try_acquire()
    monkeypatch.setattr(lock.store, "_write", real_write)
    assert lock.still_held()
    lock.release()
    assert _objects(shared) == []


def test_a_lock_write_that_failed_after_landing_is_still_its_holders(shared, monkeypatch):
    lock = s3cache.store().lock("w.lock")
    real_write = lock.store._write

    def write(name, body, **conditions):
        real_write(name, body, **conditions)
        raise cache.CacheUnavailable("The shared cache refused a request (RequestTimeout)")

    monkeypatch.setattr(lock.store, "_write", write)
    assert lock.try_acquire()
    monkeypatch.setattr(lock.store, "_write", real_write)
    lock.release()
    assert _objects(shared) == []


def test_a_renewal_whose_reply_was_lost_keeps_the_lock(shared, monkeypatch):
    monkeypatch.setattr(s3cache, "LOCK_RENEW_EVERY", 0.05)
    lock = s3cache.store().lock("r.lock")
    assert lock.try_acquire()
    real_write = lock.store._write
    failures = []

    def write(name, body, **conditions):
        reply = real_write(name, body, **conditions)
        if not failures:
            failures.append(name)
            raise cache.CacheUnavailable("The shared cache refused a request (RequestTimeout)")
        return reply

    monkeypatch.setattr(lock.store, "_write", write)
    deadline = time.monotonic() + 5
    while not failures and time.monotonic() < deadline:
        time.sleep(0.02)
    time.sleep(0.2)
    assert lock.still_held()
    lock.release()
    assert _objects(shared) == []


def test_a_lock_whose_reply_and_first_check_failed_is_still_given_back(shared, monkeypatch):
    lock = s3cache.store().lock("q.lock")
    real_write, real_get = lock.store._write, lock.store._get
    misses = []

    def write(name, body, **conditions):
        real_write(name, body, **conditions)
        raise cache.CacheUnavailable("The shared cache refused a request (RequestTimeout)")

    def get(name):
        if not misses:
            misses.append(name)
            raise cache.CacheUnavailable("The shared cache refused a request (SlowDown)")
        return real_get(name)

    monkeypatch.setattr(lock.store, "_write", write)
    monkeypatch.setattr(lock.store, "_get", get)
    assert lock.try_acquire()
    monkeypatch.setattr(lock.store, "_write", real_write)
    lock.release()
    assert _objects(shared) == []


def test_a_renewal_that_cannot_reach_storage_keeps_trying(shared, monkeypatch):
    monkeypatch.setattr(s3cache, "LOCK_RENEW_EVERY", 0.05)
    lock = s3cache.store().lock("p.lock")
    assert lock.try_acquire()
    real_write, real_get = lock.store._write, lock.store._get
    down = {"on": True}

    def write(name, body, **conditions):
        if down["on"]:
            raise s3cache._Held
        return real_write(name, body, **conditions)

    def get(name):
        if down["on"]:
            raise cache.CacheUnavailable("The shared cache refused a request (SlowDown)")
        return real_get(name)

    monkeypatch.setattr(lock.store, "_write", write)
    monkeypatch.setattr(lock.store, "_get", get)
    time.sleep(0.5)
    assert lock._renewer.is_alive()
    down["on"] = False
    before = lock.etag
    deadline = time.monotonic() + 5
    while lock.etag == before and time.monotonic() < deadline:
        time.sleep(0.02)
    assert lock.etag != before
    lock.release()
    assert _objects(shared) == []


def test_a_lock_not_renewed_in_time_pays_for_nothing(shared, monkeypatch):
    lock = s3cache.store().lock("s.lock")
    assert lock.try_acquire()
    assert lock.still_held()
    # Its renewals stalled: it is now too close to being taken over to start paying.
    monkeypatch.setattr(s3cache, "LOCK_ABANDONED_AFTER", 60)
    monkeypatch.setattr(s3cache, "LOCK_LONGEST_CALL", 61)
    assert not lock.still_held()
    lock.release()


def test_a_renewed_lock_cannot_be_replaced_with_its_old_tag(shared, monkeypatch):
    monkeypatch.setattr(s3cache, "LOCK_RENEW_EVERY", 0.05)
    store = s3cache.store()
    holder = store.lock("v.lock")
    assert holder.try_acquire()
    before = holder.etag
    deadline = time.monotonic() + 5
    while holder.etag == before and time.monotonic() < deadline:
        time.sleep(0.02)
    assert holder.etag != before
    # A waiter that read the lock before the renewal cannot take it with that read.
    with pytest.raises(s3cache._Held):
        store._write("v.lock", b"someone-else.0", IfMatch=before)
    assert holder.still_held()
    holder.release()


def test_a_lock_in_use_is_renewed_and_never_taken_over(shared, monkeypatch):
    monkeypatch.setattr(s3cache, "LOCK_RENEW_EVERY", 0.05)
    # Storage times are to the second, so this is the shortest age that is reliable.
    monkeypatch.setattr(s3cache, "LOCK_ABANDONED_AFTER", 2.5)
    monkeypatch.setattr(s3cache, "LOCK_LONGEST_CALL", 0)
    store = s3cache.store()
    holder, waiter = store.lock("z.lock"), store.lock("z.lock")
    assert holder.try_acquire()
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        assert not waiter.try_acquire()
        time.sleep(0.05)
    assert holder.still_held()
    holder.release()
    time.sleep(0.02)
    assert waiter.try_acquire()
    waiter.release()


def test_a_storage_failure_is_never_read_as_an_entry_that_expired(shared, monkeypatch):
    cache.put(answers.FAILED, "k", {"error": answers.PENDING, "cost": 0})
    monkeypatch.setenv("OPENOPTIMIZE_CACHE_S3_BUCKET", "a-bucket-that-does-not-exist")
    with pytest.raises(cache.CacheUnavailable):
        cache.age(answers.FAILED, "k")


def test_storage_settings_that_cannot_be_used_do_not_repeat_the_endpoint(shared, monkeypatch):
    monkeypatch.setenv("OPENOPTIMIZE_CACHE_S3_ENDPOINT", "not a url with-token-abc123")
    with pytest.raises(cache.CacheUnavailable) as raised:
        cache.get("serp", "k")
    assert "token-abc123" not in str(raised.value)


def test_a_shared_cache_that_cannot_be_reached_buys_nothing(shared, keys, monkeypatch, caplog):
    fake = FakeDataForSEO()
    monkeypatch.setattr(httpx, "post", fake)
    monkeypatch.setenv("OPENOPTIMIZE_CACHE_S3_BUCKET", "a-bucket-that-does-not-exist")
    caplog.set_level(logging.DEBUG)
    with pytest.raises(cache.CacheUnavailable) as raised:
        serp.search(KEYWORD, "AU")
    assert fake.calls == []
    assert isinstance(raised.value, OSError)
    assert SECRET not in str(raised.value) and "made-up-key-id" not in str(raised.value)
    assert SECRET not in caplog.text


def test_the_storage_settings_never_show_the_secret(shared):
    settings = s3cache.Settings.from_env()
    assert SECRET not in repr(settings) and SECRET not in str(settings)
    with_endpoint = s3cache.Settings(BUCKET, endpoint="https://storage.example/?token=abc123")
    assert "abc123" not in repr(with_endpoint)
    assert SECRET not in repr(s3cache.store().settings)
