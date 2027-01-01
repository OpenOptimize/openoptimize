#!/usr/bin/env python3
"""OpenOptimize crawlers: follow an Nginx or Apache log and send the lines crawlers made.

    python3 send-crawlers.py /var/log/nginx/access.log

It needs Python 3.8 or later and nothing else. Lines made by people never leave this server. It
keeps its place in a small file, so it can be stopped and started, and goes on where it was after the
log is rotated. Lines are sent as they are in the log: adding the same log by hand counts nothing twice.

The secret below is this site's, so let nobody else on the server read this file. MIT license.
"""

import argparse
import contextlib
import glob
import hashlib
import http.client
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None

ADDRESS = "__ADDRESS__"
SECRET = "__SECRET__"

NAMED = re.compile(r"__NAMED__", re.I)
SAYS_SO = re.compile(r"(?:bot|crawler|spider)(?![a-z])", re.I)
PHONES = re.compile(r"(?<![a-z0-9])cubot(?![a-z0-9])", re.I)
# The time in a line, to the second, as either server writes it.
SECOND = re.compile(rb"\[([^\]]{20,40})\]|\"(?:time|time_iso8601|msec|time_local)\"\s*:\s*\"?([^\",}]+)")
QUOTED = re.compile(r'"((?:[^"\\]|\\.)*)"')
MOST_LINES = 5_000
# Under what a server in front of OpenOptimize usually takes at once.
MOST_BYTES = 900_000
LINE_MAX = 32 * 1024
# A log with nothing added for this long has all of its last second in it.
SETTLED = 3
# A server can go on writing to a log for a while after it was moved away.
QUIET = 60
# What a log is called once it is moved away, after its own name.
MOVED = re.compile(r"[.\-_]?\d[\d.\-_T]*|[.\-_]old")
AGAIN = (5, 15, 60, 300)


class TurnedAway(Exception):
    """The secret is wrong, and will be next time as well."""


class TooBig(Exception):
    """Something on the way takes no batch of this size."""


class Missing(Exception):
    """There is no log there."""


class Stay(urllib.request.HTTPRedirectHandler):
    """The secret goes to its address and nowhere that might lead, such as a sign-in page."""

    def redirect_request(self, *_given):
        return None


OPENER = urllib.request.build_opener(Stay)


def is_crawler(agent):
    return bool(NAMED.search(agent) or SAYS_SO.search(PHONES.sub("", agent)))


def agent_of(line):
    """The user agent: the third thing in quotes, or its own field in a line of JSON."""
    text = line.decode("utf-8", "replace")
    if text.startswith("{"):
        try:
            said = json.loads(text)
        except ValueError:
            return ""
        for name in ("user_agent", "http_user_agent"):
            if isinstance(said.get(name), str):
                return said[name]
        return ""
    found = QUOTED.findall(text)
    return found[2] if len(found) > 2 else ""


def second_of(line):
    found = SECOND.search(line)
    return (found[1] or found[2])[:26].split(b".")[0] if found else b""


def mark(file):
    """What tells this log from any other, wherever it is moved or copied to: its first line. Empty
    until there is a whole one."""
    file.seek(0)
    line = file.readline(LINE_MAX)
    return hashlib.sha256(line).hexdigest() if line.endswith(b"\n") or len(line) == LINE_MAX else ""


def load(state):
    """The log it was in, by its mark, and how far. None before the first time."""
    try:
        with open(state, encoding="utf-8") as file:
            said = json.load(file)
        return str(said["mark"]), int(said["at"])
    except FileNotFoundError:
        return None
    except (ValueError, KeyError, TypeError):
        print("Its place was lost, so it starts again.", file=sys.stderr, flush=True)
        return "lost", 0


def save(state, name, at):
    # Written beside it and moved over it, so a crash never leaves half a file.
    with open(f"{state}.new", "w", encoding="utf-8") as out:
        json.dump({"mark": name, "at": at}, out)
    os.replace(f"{state}.new", state)


def batch(file, settled, most=MOST_BYTES):
    """The crawlers' lines from here on, and where the log was read to.

    Two alike in one second are told apart by being in one batch, so a batch never ends part way
    through a second."""
    kept, size = [], 0
    start = end = cut = file.tell()
    kept_at_cut, last = 0, None
    count, full = 0, True
    while size < most and count < 200_000:
        line = file.readline()
        if not line.endswith(b"\n"):
            # All there is so far. A line still being written has no end yet.
            full = False
            break
        second = second_of(line)
        if second != last:
            cut, kept_at_cut, last = end, len(kept), second
            if len(kept) >= MOST_LINES:
                break
        end = file.tell()
        count += 1
        if len(line) <= LINE_MAX and is_crawler(agent_of(line)):
            kept.append(line)
            size += len(line)
    # One second with too much in it for a batch is cut all the same, or it would never be passed.
    if (full and cut > start) or (not full and not settled):
        return kept[:kept_at_cut], cut
    return kept, end


def send(lines, tries=AGAIN):
    body = b"".join(lines)
    for wait in (*tries, None):
        request = urllib.request.Request(ADDRESS, data=body, method="POST")
        request.add_header("Authorization", f"Bearer {SECRET}")
        request.add_header("Content-Type", "text/plain")
        request.add_header("User-Agent", "openoptimize-crawlers")
        try:
            try:
                with OPENER.open(request, timeout=60) as answer:
                    said = json.load(answer)
                if isinstance(said, dict) and "kept" in said:
                    return said
                print("Something other than OpenOptimize answered.", file=sys.stderr, flush=True)
            except urllib.error.HTTPError as error:
                if error.code == 413:
                    raise TooBig from None
                said = error.read(2_000).decode("utf-8", "replace")[:300]
                if error.code == 401:
                    raise TurnedAway(said) from None
                print(f"Answered {error.code}: {said}", file=sys.stderr, flush=True)
        except (OSError, ValueError, http.client.HTTPException) as error:
            print(f"Couldn't send: {error!r}", file=sys.stderr, flush=True)
        if wait is None:
            return None
        time.sleep(wait)


def names(path):
    """This log and those before it that can still be read. Packed ones can't."""
    found = [p for p in glob.glob(f"{glob.escape(path)}*") if MOVED.fullmatch(p[len(path) :])]
    return [path, *(p for p in sorted(found) if os.path.isfile(p))]


@contextlib.contextmanager
def opened(path):
    """This log, and those before it with the oldest first. They are held open from here on, as they
    can be given each other's names at any moment."""
    for _again in range(10):
        with contextlib.ExitStack() as held:
            here = names(path)
            files = [held.enter_context(open(p, "rb")) for p in here]
            same = [os.path.samestat(os.stat(p), os.fstat(files[n].fileno())) for n, p in enumerate(here)]
            if all(same) and names(path) == here:
                yield files[0], sorted(files[1:], key=lambda file: os.fstat(file.fileno()).st_mtime_ns)
                return
    raise FileNotFoundError(path)


def age(file):
    return time.time() - os.fstat(file.fileno()).st_mtime


def apart(files):
    """Those that are not copies of one another. A log someone copied by hand is there twice, and going on
    from one would lead back to the other. The longest has all that the others do."""
    longest = {}
    for file in files:
        name, size = mark(file), os.fstat(file.fileno()).st_size
        if name and (name not in longest or size > longest[name][0]):
            longest[name] = size, file
    kept = [file for _size, file in longest.values()]
    return [file for file in files if file in kept]


def read(file, state, at, tries):
    """Send what the file has from `at` on. False when it couldn't all be sent."""
    name = mark(file)
    if at > os.fstat(file.fileno()).st_size:
        at = 0
    if load(state) != (name, at):
        save(state, name, at)
    file.seek(at)
    most = MOST_BYTES
    while True:
        settled = age(file) > SETTLED
        start = file.tell()
        lines, end = batch(file, settled, most)
        if lines:
            try:
                answer = send(lines, tries)
            except TooBig:
                if name and mark(file) != name:
                    return False
                if len(lines) > 1:
                    most = min(most, sum(map(len, lines))) // 2
                    file.seek(start)
                    continue
                print("A line was too big to send, and is left out.", file=sys.stderr, flush=True)
                answer = {}
            # Emptied while it was being sent, its lines are now in a copy. The next look finds them there.
            if answer is None or (name and mark(file) != name):
                return False
            print(f"Sent {len(lines)} lines: {answer.get('kept', 0)} kept", flush=True)
        if end != start:
            name = name or mark(file)
            save(state, name, end)
        file.seek(end)
        if end == start:
            return True


def once(path, state, from_start, tries=AGAIN):
    if not os.path.exists(path):
        # With a place, this can be the moment between being moved away and made again.
        raise Missing(f"There is no log at {path}")
    with opened(path) as (newest, before):
        before = apart(before)
        place = load(state)
        if place is None:
            name = mark(newest)
            place = (name, os.fstat(newest.fileno()).st_size if name and not from_start else 0)
            save(state, *place)
        name, at = place
        # The newest first: it may have been copied without being emptied.
        here = next((f for f in (newest, *before) if mark(f) == name), None) if name else None
        if here is newest:
            left = [newest]
        elif here:
            left = [*before[before.index(here) :], newest]
        else:
            # It had no lines yet, or can't be read now. All written since then is still to be sent.
            if name:
                print(
                    "The log it was in was packed, emptied or deleted, so its last lines may be missed.",
                    file=sys.stderr,
                    flush=True,
                )
            since, at = os.stat(state).st_mtime_ns, 0
            left = [f for f in before if os.fstat(f.fileno()).st_mtime_ns > since] + [newest]
        # One with no lines has no mark to keep a place by. The marks are taken before anything is sent, as
        # what the newest holds now can be in another file by then.
        left = [(file, mark(file)) for file in left if file is newest or mark(file)]
        file = left[0][0]
        if not read(file, state, at, tries):
            return False
        if file is newest or age(file) < QUIET or not left[1][1]:
            return True
        save(state, left[1][1], 0)
    # The next, from how the logs are now.
    return once(path, state, from_start, tries)


@contextlib.contextmanager
def alone(state):
    """Two at once would each lose the other's place."""
    with open(f"{state}.lock", "w") as lock:
        if fcntl:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                sys.exit("Another copy is following this log already.")
        yield


def main():
    parser = argparse.ArgumentParser(
        description="Send crawlers' requests from a web server's log to OpenOptimize."
    )
    parser.add_argument("log", help="the access log, such as /var/log/nginx/access.log")
    parser.add_argument("--state", help="where to keep its place (default: beside this script)")
    parser.add_argument(
        "--from-start", action="store_true", help="send what the log has already as well, the first time"
    )
    parser.add_argument("--once", action="store_true", help="send what is new and stop, to run from cron")
    given = parser.parse_args()
    path = os.path.abspath(given.log)
    beside = os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "." + re.sub(r"[^A-Za-z0-9]+", "-", path).strip("-") + ".place",
    )
    state = given.state or beside
    try:
        with alone(state):
            follow(path, state, given)
    except TurnedAway as error:
        sys.exit(f"Turned away: {error}\nGet the script again from OpenOptimize if the secret was replaced.")
    except PermissionError as error:
        sys.exit(f"No permission: {error}")


def follow(path, state, given):
    fine, gone = False, 0
    while True:
        try:
            fine, gone = once(path, state, given.from_start, () if given.once else AGAIN), 0
        except Missing as error:
            if given.once or not os.path.exists(state):
                sys.exit(str(error))
            gone += 1
            if gone == 6:
                print(error, file=sys.stderr, flush=True)
        except FileNotFoundError:
            # A log was moved while it was being looked at.
            fine = True
        if given.once:
            sys.exit(0 if fine else 1)
        time.sleep(10)


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        main()
