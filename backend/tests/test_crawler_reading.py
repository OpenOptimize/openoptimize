"""Reading a server's log and telling who a line is from: docs/decisions/0185. None of it needs the
database. Every log here is made up, with addresses from the ranges kept for documentation."""

import gzip
import io
import json
import re
from datetime import UTC, datetime, timedelta

import pytest

from crawlers import known, reading, taking

GOOGLEBOT = "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)"
GPTBOT = (
    "Mozilla/5.0 AppleWebKit/537.36 (KHTML, like Gecko); compatible; GPTBot/1.2; +https://openai.com/gptbot"
)
PERSON = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Version/18.1 Safari/605.1.15"
NOW = datetime.now(UTC).replace(microsecond=0) - timedelta(hours=2)


def combined(path="/au/flights", agent=GOOGLEBOT, at=NOW, status=200, size="5120", ip="192.0.2.10", front=""):
    when = at.strftime("%d/%b/%Y:%H:%M:%S +0000")
    return f'{front}{ip} - - [{when}] "GET {path} HTTP/1.1" {status} {size} "-" "{agent}"'


def asked(path="/au/flights", agent=GOOGLEBOT, at=NOW, status=200, **more) -> str:
    said = {"time": at.isoformat(), "path": path, "status": status, "user_agent": agent}
    return json.dumps(said | {"ip": "192.0.2.10", "bytes": 5120} | more)


def text(*lines: str) -> bytes:
    return "\n".join(lines).encode()


# --- lines ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "said",
    [
        "10/Oct/2026:13:55:36 -0700",
        "2026-10-10T20:55:36Z",
        "2026-10-10T20:55:36.789Z",
        "2026-10-10T22:55:36+02:00",
        1791665736,
        "1791665736.123",
        1791665736123,
        1791665736123456,
        1791665736123456789,
        "1791665736123456789",
    ],
)
def test_a_time_in_any_form_is_the_same_moment(said):
    assert reading.moment(said) == datetime(2026, 10, 10, 20, 55, 36, tzinfo=UTC)


@pytest.mark.parametrize(
    "said", [None, True, "", "yesterday", "32/Oct/2026:13:55:36 -0700", float("nan"), 1e40]
)
def test_a_time_that_is_none_is_none(said):
    assert reading.moment(said) is None


def test_every_format_says_the_same():
    cloudflare = json.dumps(
        {
            "ClientIP": "192.0.2.10",
            "ClientRequestHost": "example.com",
            "ClientRequestPath": "/au/flights",
            "ClientRequestURI": "/au/flights?a=1",
            "ClientRequestUserAgent": GOOGLEBOT,
            "EdgeResponseStatus": 200,
            "EdgeResponseBytes": 5120,
            "EdgeStartTimestamp": int(NOW.timestamp() * 1e9),
            "RayID": "8f0c1d2e3f4a5b6c",
        }
    )
    nginx = json.dumps(
        {
            "remote_addr": "192.0.2.10",
            "time_iso8601": NOW.isoformat(),
            "request": "GET /au/flights?a=1 HTTP/2.0",
            "host": "example.com",
            "status": "200",
            "body_bytes_sent": "5120",
            "http_user_agent": GOOGLEBOT,
        }
    )
    for raw in (
        combined("/au/flights?a=1", front="example.com:443 "),
        asked(None, url="https://example.com/au/flights?a=1"),
        cloudflare,
        nginx,
    ):
        line = reading.line_of(raw.encode())
        assert line is not None, raw
        assert reading.split_target(line.target, line.host) == ("example.com", "/au/flights", "a=1")
        assert (line.agent, line.ip) == (GOOGLEBOT, "192.0.2.10")
        assert reading.moment(line.at) == NOW
        assert (reading.whole(line.status, 599), reading.whole(line.size, 9999)) == (200, 5120)


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"hello",
        b"{",
        b"{}",
        b'{"content":"test"}',  # what Cloudflare sends to try an address out
        b"[1]",
        b'{"a":' * 5000,
        b'192.0.2.1 - - [10/Oct/2026:13:55:36 +0000] "\\x16\\x03\\x01" 400 157 "-" "-"',
        b'192.0.2.1 - - [10/Oct/2026:13:55:36 +0000] "GET / HTTP/1.1" 200 5',  # no user agent
        b"\xff\xfe\x00",
    ],
)
def test_a_line_that_isnt_a_request_is_none(raw):
    assert reading.line_of(raw) is None


def test_a_value_of_the_wrong_kind_is_no_fault():
    for wrong in (["x"], {"a": 1}, 5, True):
        line = reading.line_of(
            json.dumps({"path": "/", "ClientRequestSource": wrong, "host": wrong}).encode()
        )
        assert line is not None and not line.inner


def test_escapes_a_server_writes_are_undone():
    line = reading.line_of(combined(r"/a\x22b\xC3\xA9", agent=r"Googlebot \"quoted\" \x22x").encode())
    assert (line.target, line.agent) == ('/a"b%C3%A9', 'Googlebot "quoted" "x')


# --- pieces --------------------------------------------------------------------------------


def split(body: bytes, sent=10**7, unpacked=10**7, most=10**6) -> list:
    limits = reading.Limits(sent, unpacked, most)
    return list(reading.lines(reading.pieces(io.BytesIO(body).read, limits), limits))


def test_lines_come_out_whole_however_the_pieces_fall(monkeypatch):
    monkeypatch.setattr(reading, "PIECE", 3)
    wanted = [b"first", b"the second", b"3"]
    assert split(b"first\r\n\n  \nthe second\n3") == wanted
    assert split(gzip.compress(b"first\nthe second\n3\n")) == wanted
    # Files joined end to end, as `cat` leaves them, and padded, as tape does.
    assert split(gzip.compress(b"first\nthe se") + gzip.compress(b"cond\n3") + b"\0" * 20) == wanted


def test_a_line_too_long_is_passed_over_and_never_held(monkeypatch):
    monkeypatch.setattr(reading, "LINE_MAX", 100)
    monkeypatch.setattr(reading, "PIECE", 64)
    assert split(b"a\n" + b"x" * 5000 + b"\nb\n" + b"y" * 5000) == [b"a", None, b"b", None]


def test_a_small_file_that_unpacks_to_a_huge_one_is_stopped():
    bomb = gzip.compress(b"\0" * 50_000_000)
    assert len(bomb) < 100_000
    given = 0
    limits = reading.Limits(10**7, 1_000_000, 10**6)
    with pytest.raises(reading.TooBig):
        for piece in reading.pieces(io.BytesIO(bomb).read, limits):
            assert len(piece) <= reading.PIECE
            given += len(piece)
    assert given <= 1_000_000


@pytest.mark.parametrize(
    ("body", "limits"),
    [
        (b"\n" * 60, {"most": 50}),
        (b"a\n" * 60, {"sent": 100}),
        (b"a\n" * 60, {"unpacked": 100}),
        (b"a\n" * 60, {"most": 50}),
    ],
)
def test_each_limit_stops_it(body, limits):
    with pytest.raises(reading.TooBig):
        split(body, **limits)


def test_a_broken_gzip_says_so():
    whole = gzip.compress(text(*[combined(f"/{n}") for n in range(5000)]))
    for broken in (whole[: len(whole) // 2], whole[:200] + b"\xff" * 200 + whole[400:]):
        with pytest.raises(reading.Unreadable):
            split(broken)


# --- who -----------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("agent", "who"),
    [
        (GOOGLEBOT, "googlebot"),
        ("Googlebot-Image/1.0", "googlebot-image"),
        (GPTBOT, "gptbot"),
        ("Slackbot-LinkExpanding 1.0 (+https://api.slack.com/robots)", "slackbot"),
        (
            "Mozilla/5.0 (compatible; Yahoo! Slurp; http://help.yahoo.com/help/us/ysearch/slurp)",
            "yahoo-slurp",
        ),
        ("facebookexternalhit/1.1", "facebookexternalhit"),
        ("SomethingNew-Crawler/0.1", known.OTHER),
        ("mybot", known.OTHER),
        (PERSON, None),
        ("", None),
        ("-", None),
        ("curl/8.5.0", None),
        # A phone, and words that only have "bot" in them.
        ("Mozilla/5.0 (Linux; Android 13; CUBOT NOTE 50) AppleWebKit/537.36 Chrome/120 Mobile", None),
        ("Mozilla/5.0 (Linux; Android 8.1; CUBOT_X18_Plus) AppleWebKit/537.36 Chrome/120 Mobile", None),
        ("Mozilla/5.0 (Linux; Android 13; Abbott) Chrome/120", None),
        ("Mozilla/5.0 Robotics/2", None),
    ],
)
def test_who_a_user_agent_says_it_is(agent, who):
    assert known.recognize(agent) == who


def test_the_list_of_crawlers_is_in_order():
    everyone = known.everyone()
    assert len(everyone) > 80
    for crawler in everyone.values():
        assert re.fullmatch(r"[a-z0-9-]{2,40}", crawler.id)
        assert crawler.about == "" or crawler.about.startswith("https://")
        # A general name listed first would hide the special one after it.
        for token in crawler.match:
            assert known.recognize(f"Mozilla/5.0 (compatible; {token})") == crawler.id


# --- what is kept --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "page"),
    [
        ("/", True),
        ("/au/flights", True),
        ("/a/index.html", True),
        ("/a.php?p", True),
        ("/v1.2-notes", True),
        ("/robots.txt", False),
        ("/sitemap.xml", False),
        ("/a/logo.svg", False),
        ("/main.js?v", False),
        ("/hello.world.jpeg", False),
    ],
)
def test_which_addresses_are_pages(path, page):
    assert taking.is_page(path) is page


def test_a_query_keeps_its_names_and_never_its_values():
    assert taking.bare_query("q=jo%40example.com&page=2&q=b") == "page&q"
    for value in ("jo@example.com", "jo%40example.com", "8f3a9c1b2d4e5f60718293a4b5c6d7e8", "a%40b=1"):
        assert taking.bare_query(value) == "…"
    for padded in ("am9AZXhhbXBsZS5jb20=", "am9AZXhhbXBsZS5jbw==", "q="):
        assert taking.bare_query(padded) == "…"
    assert taking.bare_query("f%5Bsize%5D=2&g[]=3") == "f%5Bsize%5D&g[]"
    assert taking.bare_query("") == ""
