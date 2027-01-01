"""Checking a crawler is who it says: docs/decisions/0186. No list or name server is really asked.
Addresses are from the documentation ranges, which are let through as public here."""

import json
import socket
from datetime import timedelta
from types import SimpleNamespace

import httpx
import pytest
from django.utils import timezone

from crawlers import checking, known, ranges
from crawlers.models import CrawlerDay, CrawlerRequest, LogBatch, RangeList
from crawlers.taking import Request

from .test_crawler_logs import count, log, post, site  # noqa: F401 - fixtures
from .test_crawler_reading import GPTBOT, NOW, asked, text

pytestmark = pytest.mark.django_db(transaction=True)

IN, OUT = "192.0.2.10", "198.51.100.7"


@pytest.fixture
def web(monkeypatch):
    """What the lists and the DNS answer. A test changes it."""

    class Web:
        lists: dict = {}
        names: dict = {}
        back: dict = {}
        asked: list = []
        down = False

    web = Web()
    web.lists, web.names, web.back, web.asked = {}, {}, {}, []

    def read(url, **_kw):
        web.asked.append(url)
        if web.down:
            raise httpx.ConnectError("down")
        entries = web.lists.get(url, ["203.0.113.200/32"])
        body = entries if isinstance(entries, bytes) else json.dumps(
            {"prefixes": [{"ipv4Prefix": e} for e in entries]}
        ).encode()  # fmt: skip
        return body, url, ""

    def reverse(ip):
        web.asked.append(ip)
        name = web.names.get(ip)
        if isinstance(name, Exception):
            raise name
        if name is None:
            raise socket.herror(1, "Unknown host")
        return name, [], [ip]

    def forward(host, _port, _kind):
        ip = web.back.get(host)
        if isinstance(ip, Exception):
            raise ip
        if ip is None:
            raise socket.gaierror(socket.EAI_NONAME, "no")
        return [(0, 0, 0, "", (ip, 0))]

    monkeypatch.setattr(checking, "read_site_file", read)
    monkeypatch.setattr(checking, "is_public", lambda ip: not ip.startswith("10."))
    # Its own copy, as the database's address is looked up through the real one.
    names = SimpleNamespace(**{**vars(socket), "gethostbyaddr": reverse, "getaddrinfo": forward})
    monkeypatch.setattr(checking, "socket", names)
    checking._answers.clear()
    yield web
    checking._answers.clear()


def one(crawler: str, ip: str, days: int = 0) -> str:
    at = int((NOW - timedelta(days=days)).timestamp())
    return checking.check([Request(at, "example.com", "/", "", 200, crawler, None, "x", ip)])[0]


GPT = ranges.address_of("gptbot")


def test_a_published_range_proves_it_and_not_being_in_it_disproves_it(web):
    web.lists[GPT] = ["192.0.2.0/24"]
    assert one("gptbot", IN) == "verified"
    assert one("gptbot", f"::ffff:{IN}") == "verified"
    assert one("gptbot", OUT) == "failed"
    # Read once for all of them.
    assert web.asked == [GPT]


@pytest.mark.parametrize(
    ("crawler", "ip"),
    [
        ("meta-externalagent", OUT),  # its maker gives no way
        ("claudebot", OUT),  # its maker says the list isn't all of them
        ("gptbot", ""),  # the log had no address
        ("gptbot", "10.0.0.1"),  # a proxy of the site's own
        ("gptbot", "not an address"),
        (known.OTHER, OUT),
    ],
)
def test_what_cant_be_checked_isnt_called_a_fake(web, crawler, ip):
    assert one(crawler, ip) == "none"


def test_a_name_has_to_lead_back_to_the_address(web):
    web.names[OUT] = "crawl-9.googlebot.com"
    assert one("googlebot", OUT) == "failed"  # anyone can name their own address
    checking._answers.clear()
    web.back["crawl-9.googlebot.com"] = OUT
    assert one("googlebot", OUT) == "verified"
    web.names[IN] = "crawl-9.googlebot.com.evil.example"
    web.back["crawl-9.googlebot.com.evil.example"] = IN
    assert one("googlebot", IN) == "failed"


@pytest.mark.parametrize("trouble", [socket.herror(2, "Try again"), TimeoutError(), OSError()])
def test_a_name_server_that_doesnt_answer_proves_nothing(web, trouble):
    web.names[OUT] = trouble
    assert one("yandexbot", OUT) == "none"
    # Left alone for a while, so one that is slow doesn't slow every batch.
    assert one("yandexbot", OUT) == "none"
    assert web.asked == [OUT]
    checking._answers.clear()
    web.names[OUT] = "a.yandex.ru"
    web.back["a.yandex.ru"] = socket.gaierror(socket.EAI_AGAIN, "later")
    assert one("yandexbot", OUT) == "none"
    checking._answers.clear()
    web.back["a.yandex.ru"] = OUT
    assert one("yandexbot", OUT) == "verified"


def test_a_slow_name_server_doesnt_hold_up_the_count(web, monkeypatch):
    import threading

    stop = threading.Event()
    monkeypatch.setattr(checking.socket, "gethostbyaddr", lambda _ip: stop.wait(10))
    monkeypatch.setattr(checking, "DNS_SECONDS", 0.05)
    assert one("yandexbot", OUT) == "none"
    stop.set()


def test_one_google_crawler_cant_pass_for_another(web):
    web.lists[ranges.address_of("google-fetchers")] = [f"{IN}/32"]
    web.names[IN] = "google-proxy-1.google.com"
    web.back["google-proxy-1.google.com"] = IN
    assert one("googlebot", IN) == "failed"
    assert one("feedfetcher-google", IN) == "verified"


def test_an_old_request_isnt_called_a_fake_by_todays_list(web):
    web.lists[GPT] = [f"{IN}/32"]
    assert one("gptbot", IN, days=300) == "verified"
    assert one("gptbot", OUT, days=300) == "none"


def test_a_list_is_read_again_each_day_and_keeps_what_it_had(web):
    web.lists[GPT] = [f"{IN}/32"]
    assert one("gptbot", IN) == "verified"
    long_ago = timezone.now() - timedelta(days=2)
    RangeList.objects.update(read_at=long_ago, tried_at=long_ago)
    # Moved: the old range still counts for a while.
    web.lists[GPT] = [f"{OUT}/32"]
    assert (one("gptbot", OUT), one("gptbot", IN)) == ("verified", "verified")
    assert len(web.asked) == 2
    row = RangeList.objects.get()
    row.entries[f"{IN}/32"] = "2020-01-01"
    row.first_read_at = long_ago
    row.read_at = row.tried_at = long_ago
    row.save()
    assert one("gptbot", IN) == "failed"


@pytest.mark.parametrize(
    "body",
    [
        b"<!doctype html>",
        b"{}",
        b'{"prefixes": []}',
        b'{"prefixes": [{"ipv4Prefix": "0.0.0.0/0"}]}',
        b"\xff",
    ],
)
def test_a_broken_list_is_not_believed(web, body):
    web.lists[GPT] = body
    assert one("gptbot", OUT) == "none"
    assert one("gptbot", OUT) == "none"
    assert web.asked == [GPT]  # and not asked for again at once


def test_a_list_not_read_for_long_no_longer_disproves(web):
    web.lists[GPT] = [f"{IN}/32"]
    one("gptbot", IN)
    RangeList.objects.update(read_at=timezone.now() - timedelta(days=8), tried_at=None)
    web.down = True
    assert (one("gptbot", IN), one("gptbot", OUT)) == ("verified", "none")


def test_a_list_is_read_again_before_anyone_new_is_called_a_fake(web):
    web.lists[GPT] = [f"{IN}/32"]
    one("gptbot", IN)
    before = NOW - timedelta(hours=3)
    RangeList.objects.update(first_read_at=before, read_at=before, tried_at=before)
    web.lists[GPT] = [f"{IN}/32", f"{OUT}/32"]
    assert one("gptbot", OUT) == "verified"
    assert one("gptbot", "198.51.100.8") == "failed"
    assert len(web.asked) == 2
    # And when it can't be read again, nobody is.
    RangeList.objects.update(read_at=before, tried_at=before)
    web.down = True
    assert one("gptbot", "198.51.100.8") == "none"


def test_what_a_list_was_before_this_install_read_it_isnt_known(web):
    web.lists[GPT] = [f"{IN}/32"]
    assert (one("gptbot", OUT, days=20), one("gptbot", OUT)) == ("none", "failed")


def test_a_gap_between_reads_isnt_known_either(web):
    web.lists[GPT] = [f"{IN}/32"]
    one("gptbot", IN)
    long_ago = timezone.now() - timedelta(days=28)
    RangeList.objects.update(first_read_at=long_ago, read_at=long_ago, tried_at=long_ago)
    assert (one("gptbot", OUT, days=10), one("gptbot", OUT)) == ("none", "failed")
    # Read each day, it is.
    RangeList.objects.update(first_read_at=long_ago)
    assert one("gptbot", OUT, days=10) == "failed"


def test_todays_dns_says_nothing_of_an_old_request(web):
    assert (one("yandexbot", OUT, days=20), one("yandexbot", OUT)) == ("none", "failed")


def test_a_list_there_is_no_time_for_isnt_said_to_have_been_tried(web):
    web.lists[GPT] = [f"{IN}/32"]
    checking.refresh({"gptbot"}, seconds=1)
    assert not web.asked and not RangeList.objects.exists()
    assert one("gptbot", IN) == "verified"


def test_one_broken_list_loses_none_of_the_others(web):
    web.lists[ranges.address_of("claude-user").partition("#")[0]] = b'prefix_sets = "x"'
    web.lists[GPT] = [f"{IN}/32"]
    checking.refresh({"claude-user", "gptbot"})
    assert list(RangeList.objects.exclude(read_at=None).values_list("name", flat=True)) == ["gptbot"]


def test_only_the_address_of_its_own_kind_is_asked_for(web, monkeypatch):
    web.names["2001:db8::9"] = "a.yandex.ru"

    def forward(_host, _port, kind):
        assert kind == socket.AF_INET6
        raise socket.gaierror(socket.EAI_AGAIN, "later")

    monkeypatch.setattr(checking.socket, "getaddrinfo", forward)
    assert one("yandexbot", "2001:db8::9") == "none"


def test_an_address_isnt_remembered_past_its_time(web, monkeypatch):
    one("yandexbot", OUT)
    assert checking._answers
    later = checking.time.monotonic() + checking.DNS_KEPT_SECONDS + 1
    monkeypatch.setattr(checking, "time", SimpleNamespace(monotonic=lambda: later))
    checking.forget_answers()
    assert not checking._answers


def test_the_busiest_are_asked_first(web, monkeypatch):
    asked = []
    monkeypatch.setattr(checking, "_ask", lambda wanted: asked.extend(wanted) or {})
    at = int(NOW.timestamp())
    rows = [Request(at, "example.com", "/", "", 200, "yandexbot", None, "x", ip) for ip in (IN, OUT, OUT)]
    assert checking.check(rows) == ["none"] * 3
    assert [ip for ip, _names in asked] == [OUT, IN]


def test_every_shape_a_list_comes_in():
    mixed = {"prefixes": [{"ip_prefix": "192.0.2.1"}, {"ipv6_prefix": "2001:db8::/32"}, {"ipv4Prefix": IN}]}
    assert ranges.parse(json.dumps(mixed).encode()) == ["192.0.2.1/32", "192.0.2.10/32", "2001:db8::/32"]
    assert ranges.parse(b"# made up\n192.0.2.1\n\n2001:db8::1\n") == ["192.0.2.1/32", "2001:db8::1/128"]
    sail = b"".join(
        b'[[prefix_sets]]\nname = "%b"\nipv4_prefixes = ["%b"]\n' % each
        for each in ((b"a", b"192.0.2.1"), (b"b", b"192.0.2.2"))
    )
    assert ranges.parse(sail, "b") == ["192.0.2.2/32"]


def test_the_methods_are_in_order():
    for crawler, method in ranges.methods().items():
        assert crawler in known.everyone()
        assert method.source.startswith("https://")
        assert method.lists or method.names or method.prefixes
        ranges.Ranges(method.prefixes)
        for name in method.lists:
            assert ranges.address_of(name).startswith("https://")
        for mask in method.names:
            assert mask.count(".") >= 2 and not mask.endswith("*")


# --- through the log -------------------------------------------------------------------------


def test_the_address_is_used_and_then_gone(web, log):  # noqa: F811
    web.lists[GPT] = [f"{IN}/32"]
    second = [NOW + timedelta(seconds=n) for n in range(4)]
    post(
        log,
        text(
            asked(agent=GPTBOT, ip=IN, at=second[0]),
            asked(agent=GPTBOT, ip=OUT, at=second[1]),
            asked(agent=GPTBOT, ip=None, at=second[2]),
            asked(agent="meta-externalagent/1.1", ip=OUT, at=second[3]),
        ),
    )
    waiting = json.dumps(list(LogBatch.objects.values_list("rows", flat=True)))
    assert IN in waiting
    count()
    assert not LogBatch.objects.exists()
    states = CrawlerRequest.objects.order_by("at").values_list("check_state", flat=True)
    assert list(states) == ["verified", "failed", "none", "none"]
    totals = CrawlerDay.objects.filter(crawler="gptbot").values_list("check_state", "requests")
    assert dict(totals) == {"verified": 1, "failed": 1, "none": 1}
    for model in (CrawlerRequest, CrawlerDay, RangeList):
        assert OUT not in str(list(model.objects.values()))


def test_an_address_nothing_would_check_isnt_even_waiting(web, log):  # noqa: F811
    post(log, text(asked(agent="meta-externalagent/1.1", ip=OUT)))
    assert OUT not in json.dumps(list(LogBatch.objects.values_list("rows", flat=True)))


def test_an_address_waiting_too_long_is_dropped(web, log):  # noqa: F811
    from crawlers import counting

    post(log, text(asked(agent=GPTBOT, ip=OUT)))
    LogBatch.objects.update(received=timezone.now() - timedelta(days=2))
    counting.forget()
    assert OUT not in json.dumps(list(LogBatch.objects.values_list("rows", flat=True)))
    count()
    assert CrawlerRequest.objects.get().check_state == "none"
