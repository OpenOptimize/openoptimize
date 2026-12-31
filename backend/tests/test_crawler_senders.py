"""What a site installs to send its crawlers here (decision 0188). Every request is made up, and
nothing leaves this computer."""

import http.server
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from datetime import timedelta

import pytest

from accounts.models import Organisation
from crawlers import known, sending
from crawlers.api import _is_public

from .helpers import send
from .test_crawler_logs import log, post, site  # noqa: F401 - fixtures
from .test_crawler_reading import NOW, asked

ADDRESS = "https://seo.example.com/api/crawler-logs/0"
SECRET = "oo_log_made-up_1"
AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Linux; Android 13; CUBOT KINGKONG) Chrome/131.0 Mobile Safari/537.36",
    "Mozilla/5.0 (Linux; Android 13; CUBOT X) (compatible; Roadbot/1.0)",
    "Bottega/2.0", "SomethingBot/1.0", "a-crawler", "spiderman", "roBot", "curl/8.0", "",
    "ChatGPT-User/1.0", "chatgpt-user", "Yeti/1.1", "Yetis", "xGPTBot", "Roadbotany",
]  # fmt: skip


def everyone() -> list[str]:
    named = [
        f"Mozilla/5.0 (compatible; {t}/1.0; +https://example.com)"
        for c in known.everyone().values()
        for t in c.match
    ]
    return AGENTS + named + [n.lower() for n in named]


@pytest.mark.django_db
def test_a_sender_is_given_out_with_its_details_in_it(owner, site, log):  # noqa: F811
    base = f"/api/sites/{site['id']}/crawler-log"
    said = owner.get(base).json()
    assert said["address"].endswith(said["path"]) and said["address"].startswith("http")
    assert not said["public"]
    for what in ("worker", "script"):
        answer = owner.get(f"{base}/senders/{what}")
        text = answer.content.decode()
        assert said["address"] in text and said["secret"] in text and "GPTBot" in text
        assert not re.search("__[A-Z]+__", text.replace("__file__", ""))
        assert answer["Cache-Control"] == "no-store" and "attachment" in answer["Content-Disposition"]
    packed = zipfile.ZipFile(io.BytesIO(owner.get(f"{base}/senders/wordpress").content))
    assert {n.split("/")[0] for n in packed.namelist()} == {sending.PLUGIN}
    assert said["secret"] in packed.read(f"{sending.PLUGIN}/details.php").decode()
    assert owner.get(f"{base}/senders/other").status_code == 422
    assert send(owner, "delete", base).status_code == 200
    assert owner.get(f"{base}/senders/worker").status_code == 409


@pytest.mark.django_db
def test_only_those_who_manage_sites_get_one(owner, site, log):  # noqa: F811
    Organisation.objects.first().memberships.update(role="member")
    assert owner.get(f"/api/sites/{site['id']}/crawler-log/senders/script").status_code in (403, 404)


@pytest.mark.parametrize(
    "address,public",
    [
        ("https://seo.example.com/x", True),
        ("http://seo.example.com/x", False),
        ("https://localhost/x", False),
        ("https://seo.local/x", False),
        ("https://192.168.1.5/x", False),
        ("https://intranet/x", False),
    ],
)
def test_an_address_nothing_outside_can_reach_is_known(address, public):
    assert _is_public(address) is public


@pytest.mark.parametrize("bad", ["https://a'b", "https://a b", "https://a\\b", "https://<a"])
def test_nothing_that_could_end_the_code_goes_into_it(bad):
    with pytest.raises(ValueError):
        sending.made("worker", bad, SECRET)


# --- the script -----------------------------------------------------------------------------


@pytest.fixture
def script(tmp_path):
    file = tmp_path / "send_crawlers.py"
    file.write_bytes(sending.made("script", ADDRESS, SECRET))
    spec = importlib.util.spec_from_file_location("send_crawlers", file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_script_tells_crawlers_as_this_app_does(script):
    for agent in everyone():
        assert script.is_crawler(agent) == (known.recognize(agent) is not None), agent


@pytest.fixture
def followed(script, tmp_path, monkeypatch):
    """A log, what was sent of it, and a turn of following it."""
    sent: list[list[str]] = []
    fails = []

    def take(lines, tries):
        if fails:
            return fails.pop()
        sent.append([line.decode().rstrip("\n") for line in lines])
        return {"kept": len(lines)}

    monkeypatch.setattr(script, "send", take)
    path = tmp_path / "access.log"
    path.write_text("")

    def turn(settled=True, quiet=True, **more):
        # The higher a log's number, the longer ago it was written to.
        now = time.time()
        for file in tmp_path.glob("access.log*"):
            old = file.suffix[1:] if file.suffix[1:].isdigit() else "0"
            os.utime(file, (0, now - (100 if quiet else 10) - int(old)) if settled else None)
        return script.once(str(path), str(tmp_path / "place"), False, **more)

    return path, sent, fails, turn


def add(path, *lines):
    with open(path, "a") as file:
        file.write("".join(f"{line}\n" for line in lines))


def test_only_crawlers_lines_leave_and_each_once(followed):
    path, sent, _fails, turn = followed
    turn()
    add(path, asked("/a"), asked("/b", agent="Mozilla/5.0 Chrome/131"), asked("/c"))
    assert turn() and turn()
    assert sent == [[asked("/a"), asked("/c")]]
    with open(path, "a") as file:
        file.write(asked("/d")[:20])
    turn()
    with open(path, "a") as file:
        file.write(asked("/d")[20:] + "\n")
    turn()
    assert sent[1:] == [[asked("/d")]]


def test_what_wasnt_taken_is_sent_again(followed):
    path, sent, fails, turn = followed
    turn()
    add(path, asked("/a"))
    fails.append(None)
    assert not turn() and sent == []
    assert turn() and sent == [[asked("/a")]]


def rotate(path, name="access.log.1"):
    path.rename(path.with_name(name))
    path.write_text("")


def test_a_log_that_was_rotated_is_finished_first(followed):
    path, sent, _fails, turn = followed
    turn()
    add(path, asked("/a"))
    turn()
    add(path, asked("/b"))
    rotate(path)
    turn()
    add(path, asked("/c"))
    turn()
    assert sent == [[asked("/a")], [asked("/b")], [asked("/c")]]


def test_logs_rotated_twice_while_it_was_stopped_are_all_sent(followed):
    path, sent, _fails, turn = followed
    turn()
    add(path, asked("/a"))
    turn()
    add(path, asked("/b"))
    rotate(path, "access.log.2")
    add(path, asked("/c"))
    rotate(path)
    add(path, asked("/d"))
    # Another site's log, and one of its own from before all of this.
    path.with_name("access.log_other").write_text(asked("/other") + "\n")
    path.with_name("access.log.3").write_text(asked("/before") + "\n")
    turn()
    assert sent == [[asked("/a")], [asked("/b")], [asked("/c")], [asked("/d")]]


def test_an_empty_log_among_those_moved_hides_nothing(followed):
    path, sent, _fails, turn = followed
    turn()
    add(path, asked("/a"))
    turn()
    rotate(path, "access.log.3")
    rotate(path, "access.log.2")
    add(path, asked("/b"))
    rotate(path)
    add(path, asked("/c"))
    # Each was written to less than a minute ago, so none is left at once.
    for _look in range(3):
        turn(quiet=False)
    for _look in range(3):
        turn()
    assert sent == [[asked("/a")], [asked("/b")], [asked("/c")]]


def test_a_log_rotated_while_it_catches_up_is_not_passed_by(followed, script, monkeypatch):
    path, sent, _fails, turn = followed
    turn()
    add(path, asked("/a"))
    turn()
    for name, page in (("access.log.3", "/b"), ("access.log.2", "/c"), ("access.log.1", "/d")):
        add(path, asked(page))
        rotate(path, name)
    add(path, asked("/e"))
    take = script.send

    def slow(lines, tries):
        monkeypatch.setattr(script, "send", take)
        for n in (3, 2, 1):
            path.with_name(f"access.log.{n}").rename(path.with_name(f"access.log.{n + 1}"))
        rotate(path)
        add(path, asked("/f"))
        return take(lines, tries)

    monkeypatch.setattr(script, "send", slow)
    turn()
    turn()
    assert sent == [[asked(p)] for p in ("/a", "/b", "/c", "/d", "/e", "/f")]


def test_a_log_emptied_while_an_older_one_is_sent_is_found_in_its_copy(followed, script, monkeypatch):
    path, sent, _fails, turn = followed
    turn()
    add(path, asked("/a"))
    turn()
    add(path, asked("/b"))
    rotate(path)
    add(path, asked("/c"))
    take = script.send

    def slow(lines, tries):
        monkeypatch.setattr(script, "send", take)
        path.with_name("access.log.1").rename(path.with_name("access.log.2"))
        path.with_name("access.log.1").write_bytes(path.read_bytes())
        path.write_bytes(b"")
        add(path, asked("/d"))
        return take(lines, tries)

    monkeypatch.setattr(script, "send", slow)
    for _look in range(3):
        turn()
    assert sent == [[asked(p)] for p in ("/a", "/b", "/c", "/d")]


def test_a_log_still_written_to_after_it_was_moved_isnt_left(followed):
    path, sent, _fails, turn = followed
    turn()
    add(path, asked("/a"))
    turn()
    rotate(path)
    add(path, asked("/c"))
    turn(quiet=False)
    add(path.with_name("access.log.1"), asked("/b"))
    turn(quiet=False)
    assert sent == [[asked("/a")], [asked("/b")]]
    turn()
    assert sent[2:] == [[asked("/c")]]


def test_a_log_copied_and_emptied_in_place_loses_nothing(followed):
    path, sent, _fails, turn = followed
    turn()
    add(path, asked("/a"))
    turn()
    add(path, asked("/b"))
    shutil.copy(path, path.with_name("access.log.1"))
    # It is soon past where it was before.
    path.write_text("".join(asked(f"/c{n}") + "\n" for n in range(5)))
    turn()
    assert sent == [[asked("/a")], [asked("/b")], [asked(f"/c{n}") for n in range(5)]]


def test_a_copy_someone_made_of_a_log_doesnt_send_it_again(followed):
    path, sent, _fails, turn = followed
    turn()
    add(path, asked("/a"))
    turn()
    shutil.copy(path, path.with_name("access.log.old"))
    add(path, asked("/b"))
    rotate(path)
    add(path, asked("/c"))
    turn()
    assert sent == [[asked("/a")], [asked("/b")], [asked("/c")]]


def test_a_log_packed_at_once_is_said_to_be_gone(followed, capsys):
    path, sent, _fails, turn = followed
    turn()
    add(path, asked("/a"))
    turn()
    rotate(path)
    path.with_name("access.log.1").rename(path.with_name("access.log.1.gz"))
    add(path, asked("/b"))
    turn()
    assert sent == [[asked("/a")], [asked("/b")]] and "packed" in capsys.readouterr().err


def test_a_place_that_cant_be_read_starts_it_again(followed, tmp_path):
    path, sent, _fails, turn = followed
    add(path, asked("/a"))
    (tmp_path / "place").write_text("")
    turn()
    assert sent == [[asked("/a")]]


def test_a_batch_too_big_for_something_on_the_way_is_halved(followed, script, monkeypatch):
    path, _sent, _fails, turn = followed
    taken = []

    def take(lines, _tries):
        if len(lines) > 2 or b"/huge" in lines[0]:
            raise script.TooBig
        taken.extend(line.decode().rstrip("\n") for line in lines)
        return {"kept": len(lines)}

    monkeypatch.setattr(script, "send", take)
    turn()
    lines = [asked(p, at=NOW + timedelta(seconds=n)) for n, p in enumerate(["/a", "/b", "/huge", "/c", "/d"])]
    add(path, *lines)
    assert turn()
    assert taken == [line for line in lines if "/huge" not in line]


def ran(script, *given) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, script.__file__, *map(str, given)], capture_output=True, text=True, timeout=60
    )


def test_a_log_that_isnt_there_is_an_error(script, tmp_path):
    for once in ([], ["--once"]):
        said = ran(script, tmp_path / "nothing.log", *once)
        assert said.returncode == 1 and "There is no log at" in said.stderr


def test_two_at_once_dont_share_a_place(script, tmp_path):
    (tmp_path / "access.log").write_text("")
    state = tmp_path / "place"
    with script.alone(state):
        said = ran(script, tmp_path / "access.log", "--once", "--state", state)
    assert said.returncode == 1 and "Another copy" in said.stderr
    assert ran(script, tmp_path / "access.log", "--once", "--state", state).returncode == 0


def test_a_batch_never_ends_part_way_through_a_second(followed, script, monkeypatch):
    path, sent, _fails, turn = followed
    monkeypatch.setattr(script, "MOST_LINES", 3)
    turn()
    first, second = asked("/a"), asked("/a", at=NOW + timedelta(seconds=1))
    add(path, first, first, second, second)
    # The last second may have more to come.
    turn(settled=False)
    assert sent == [[first, first]]
    add(path, second, second)
    turn()
    assert sent[1:] == [[second] * 4]


@pytest.mark.django_db
def test_the_script_sends_what_this_app_takes(owner, site, log, script, monkeypatch):  # noqa: F811
    """Through a real server on this computer, into the address the script would send to."""
    got = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            got["body"] = self.rfile.read(int(self.headers["Content-Length"]))
            got["secret"] = self.headers["Authorization"]
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{"kept": 1}')

        def log_message(self, *_args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.handle_request, daemon=True).start()
    monkeypatch.setattr(script, "ADDRESS", f"http://127.0.0.1:{server.server_port}/x")
    assert script.send([asked("/au/a").encode() + b"\n"], ()) == {"kept": 1}
    server.server_close()
    assert got["secret"] == f"Bearer {SECRET}"
    assert post(log, got["body"]).json()["kept"] == 1


class Elsewhere(http.server.BaseHTTPRequestHandler):
    """An address with something in front of it: a sign-in page, or an answer that breaks off."""

    seen: list = []

    def do_GET(self):
        self.seen.append((self.path, self.headers["Authorization"]))
        self.answer(200, b"<h1>Sign in</h1>")

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        if self.path == "/moved":
            self.send_response(302)
            self.send_header("Location", "/sign-in")
            self.end_headers()
        elif self.path == "/cut":
            self.answer(200, b"{", length=100)
        else:
            self.do_GET()

    def answer(self, status, body, length=None):
        self.send_response(status)
        self.send_header("Content-Length", str(length or len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


@pytest.fixture
def elsewhere():
    Elsewhere.seen = []
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Elsewhere)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


@pytest.mark.parametrize("path", ["/moved", "/cut", "/page"])
def test_the_script_takes_nothing_else_for_an_answer(script, elsewhere, monkeypatch, path):
    monkeypatch.setattr(script, "ADDRESS", elsewhere + path)
    assert script.send([asked("/a").encode() + b"\n"], ()) is None
    assert not any(seen == "/sign-in" for seen, _secret in Elsewhere.seen)


# --- the Worker -----------------------------------------------------------------------------

WORKER_TEST = """
import worker, { isCrawler } from './worker.mjs'
import { readFileSync } from 'node:fs'
const agents = JSON.parse(readFileSync(process.argv[2], 'utf8'))
const sent = [], waits = []
let answers = [503, 200]
const taken = () => new Response('{"kept": 1}')
let last = Promise.resolve()
const real = globalThis.setTimeout
globalThis.setTimeout = (done, ms) => { waits.push(ms); return real(done, 0) }
AbortSignal.timeout = () => undefined
globalThis.fetch = async (to, how) => {
  if (typeof to === 'string') {
    sent.push({ to, body: how.body, secret: how.headers.Authorization, redirect: how.redirect })
    const next = answers.shift() ?? 200
    if (typeof next === 'string') return new Response(next)
    return next === 200 ? taken() : new Response('', { status: next })
  }
  if (to.url.endsWith('/down')) throw new Error('down')
  const headers = to.url.includes('sized') ? { 'content-length': '4' } : {}
  return new Response('page', { status: 404, headers })
}
const ctx = { passes: 0, passThroughOnException() { this.passes++ }, waitUntil(p) { last = p } }
const ask = (path, agent, ray) => {
  const headers = { 'user-agent': agent, 'cf-ray': ray, 'cf-connecting-ip': '192.0.2.10' }
  return worker.fetch(new Request('https://www.example.com' + path, { headers }), {}, ctx)
}
const page = await ask('/au/a?color=red', 'GPTBot/1.0', 'r1')
await ask('/sized', 'Googlebot/2.1', 'r2')
await ask('/person', 'Mozilla/5.0 Chrome/131', 'r3')
const early = sent.length
await last
const failed = await ask('/down', 'GPTBot/1.0', 'r4').catch(() => 'thrown')
const passes = ctx.passes
const sending = new Request('https://www.example.com/down', { method: 'POST', body: 'a=1' })
const form = (await worker.fetch(sending, {}, ctx)).status
const said = agents.map(isCrawler)
const text = await page.text()
const first = [...sent]
// Far more than can be sent at once, from someone who says they are a crawler.
for (let n = 0; n < 1500; n++) await ask('/x', 'GPTBot ' + '/'.repeat(14000), 'big' + n)
await ask('/' + 'a'.repeat(9000), 'GPTBot', 'long')
answers = ['<h1>Sign in</h1>']
await last
const big = sent.slice(first.length)
console.log(JSON.stringify({
  said, sent: first, early, waits: waits.slice(0, 2), page: text, failed, form, passes,
  big: big.map((b) => b.body.length), long: big[0].body.includes('long'),
}))
"""


@pytest.mark.django_db
@pytest.mark.skipif(not shutil.which("node"), reason="needs Node")
def test_the_worker_passes_requests_on_and_sends_crawlers_after(owner, site, log, tmp_path):  # noqa: F811
    (tmp_path / "worker.mjs").write_bytes(sending.made("worker", ADDRESS, SECRET))
    (tmp_path / "test.mjs").write_text(WORKER_TEST)
    (tmp_path / "agents.json").write_text(json.dumps(everyone()))
    ran = subprocess.run(
        ["node", "test.mjs", "agents.json"], cwd=tmp_path, capture_output=True, text=True, timeout=60
    )
    assert ran.returncode == 0, ran.stderr
    said = json.loads(ran.stdout)
    assert said["said"] == [known.recognize(a) is not None for a in everyone()]
    assert (said["page"], said["failed"], said["early"], said["passes"]) == ("page", "thrown", 0, 4)
    assert said["form"] == 502 and {s["redirect"] for s in said["sent"]} == {"manual"}
    # What waits has a limit, whoever sends it, and one very long address is left out.
    assert len(said["big"]) == 1 and said["big"][0] < 1_010_000 and not said["long"]
    # Tried twice, the same both times, and all of it inside Cloudflare's 30 seconds.
    assert [s["to"] for s in said["sent"]] == [ADDRESS] * 2 and said["sent"][0] == said["sent"][1]
    assert sum(said["waits"]) + 2 * 5_000 < 30_000
    lines = [json.loads(line) for line in said["sent"][0]["body"].splitlines()]
    assert [(r["id"], r["status"], r.get("bytes")) for r in lines] == [("r1", 404, None), ("r2", 404, 4)]
    taken = post(log, said["sent"][0]["body"].encode()).json()
    assert taken["lines"] == 2 and taken["kept"] == 1 and taken["outside"] == 1


# --- the plugin -----------------------------------------------------------------------------


def test_the_plugins_pattern_can_end_only_where_it_should():
    text = zipfile.ZipFile(io.BytesIO(sending.made("wordpress", ADDRESS, SECRET))).read(
        f"{sending.PLUGIN}/details.php"
    )
    pattern = re.search(rb"NAMED\s+= '(.*)';", text)[1].decode()
    assert pattern.startswith("/") and pattern.endswith("/i") and "'" not in pattern
    assert not re.search(r"(?<!\\)/", pattern[1:-2])
