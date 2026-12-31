#!/usr/bin/env python3
"""OpenOptimize crawlers: follow an Nginx or Apache log and send the lines crawlers made.

    python3 send-crawlers.py /var/log/nginx/access.log

It needs Python 3.8 or later and nothing else. Lines made by people never leave this server. It
keeps its place in a small file, so it can be stopped and started, and goes on where it was after the log
is rotated. Lines are sent as they are in the log: adding the same log by hand counts nothing twice.
MIT license.
"""

import argparse
import contextlib
import glob
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request

ADDRESS = "__ADDRESS__"
SECRET = "__SECRET__"

NAMED = re.compile(r"__NAMED__", re.I)
SAYS_SO = re.compile(r"(?:bot|crawler|spider)(?![a-z])", re.I)
PHONES = re.compile(r"(?<![a-z0-9])cubot(?![a-z0-9])", re.I)
# The time in a line, to the second, as either server writes it.
SECOND = re.compile(rb"\[([^\]]{20,40})\]|\"(?:time|time_iso8601|msec|time_local)\"\s*:\s*\"?([^\",}]+)")
QUOTED = re.compile(r'"((?:[^"\\]|\\.)*)"')
MOST_LINES = 5_000
MOST_BYTES = 4_000_000
LINE_MAX = 32 * 1024
# A log with nothing added for this long has all of its last second in it.
SETTLED = 3
AGAIN = (5, 15, 60, 300)


class TurnedAway(Exception):
    """The address or the secret is wrong, and will be next time as well."""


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


def load(state):
    try:
        with open(state, encoding="utf-8") as file:
            said = json.load(file)
        return int(said["file"]), int(said["at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def save(state, file, at):
    # Written beside it and moved over it, so a crash never leaves half a file.
    with open(f"{state}.new", "w", encoding="utf-8") as out:
        json.dump({"file": file, "at": at}, out)
    os.replace(f"{state}.new", state)


def batch(file, settled):
    """The crawlers' lines from here on, and where the log was read to.

    Two alike in one second are told apart by being in one batch, so a batch never ends part way
    through a second."""
    kept, size = [], 0
    start = end = cut = file.tell()
    kept_at_cut, last = 0, None
    count, full = 0, True
    while size < MOST_BYTES and count < 200_000:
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
            with urllib.request.urlopen(request, timeout=60) as answer:
                return json.load(answer)
        except urllib.error.HTTPError as error:
            said = error.read().decode("utf-8", "replace")[:300]
            if error.code in (401, 403, 404):
                raise TurnedAway(f"{error.code}: {said}") from None
            print(f"Answered {error.code}: {said}", file=sys.stderr, flush=True)
        except (OSError, ValueError) as error:
            print(f"Couldn't send: {error}", file=sys.stderr, flush=True)
        if wait is None:
            return None
        time.sleep(wait)


def rotated(path, file):
    """Where the log with this number went when it was rotated, unless it was packed or deleted."""
    for other in glob.glob(f"{glob.escape(path)}*"):
        try:
            if (
                other != path
                and not other.endswith((".gz", ".bz2", ".xz", ".zst"))
                and os.stat(other).st_ino == file
            ):
                return other
        except OSError:
            continue
    return None


def read(path, state, at, is_over, tries):
    """Send what the file has from `at` on. False when it couldn't all be sent."""
    with open(path, "rb") as file:
        about = os.fstat(file.fileno())
        if at > about.st_size:
            # Emptied and started again in place. Said at once, as it soon grows past where it was.
            at = 0
            save(state, about.st_ino, at)
        file.seek(at)
        while True:
            settled = is_over or time.time() - os.fstat(file.fileno()).st_mtime > SETTLED
            start = file.tell()
            lines, end = batch(file, settled)
            if lines:
                answer = send(lines, tries)
                if answer is None:
                    return False
                print(f"Sent {len(lines)} lines: {answer.get('kept', 0)} kept", flush=True)
            if end != start:
                save(state, about.st_ino, end)
            file.seek(end)
            if end == start:
                return True


def once(path, state, from_start, tries=AGAIN):
    place = load(state)
    try:
        now = os.stat(path)
    except FileNotFoundError:
        # Between being rotated away and made again.
        return True
    if place is None:
        place = (now.st_ino, 0 if from_start else now.st_size)
        save(state, *place)
    file, at = place
    if file != now.st_ino:
        before = rotated(path, file)
        if before is None:
            print(
                "The log was rotated and the one before is gone, so its last lines weren't sent.",
                file=sys.stderr,
                flush=True,
            )
        elif not read(before, state, at, True, tries):
            return False
        at = 0
        save(state, now.st_ino, at)
    return read(path, state, at, False, tries)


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
    while True:
        try:
            fine = once(path, state, given.from_start, () if given.once else AGAIN)
        except TurnedAway as error:
            sys.exit(
                f"Turned away, {error}\nGet the script again from OpenOptimize if the secret was replaced."
            )
        except PermissionError as error:
            sys.exit(f"No permission: {error}")
        if given.once:
            sys.exit(0 if fine else 1)
        time.sleep(10)


if __name__ == "__main__":
    with contextlib.suppress(KeyboardInterrupt):
        main()
