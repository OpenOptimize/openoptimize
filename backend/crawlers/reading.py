"""Reading a log a piece at a time: plain or gzipped, one request on each line. See
docs/decisions/0185.

A log comes from outside and can be huge, broken or made to do harm, so nothing here ever holds
more than a piece of it and one line. Three kinds of line are understood, told apart line by line:

- Apache's and Nginx's combined format, with or without the virtual host in front;
- a JSON object with this app's own names for things, or the usual Nginx ones;
- a JSON object with Cloudflare's names.
"""

from __future__ import annotations

import json
import re
import zlib
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from ipaddress import ip_address
from urllib.parse import urlsplit

PIECE = 64 * 1024
# Servers refuse a request line or a user agent near this long, so a longer line isn't a request.
LINE_MAX = 32 * 1024
GZIP = b"\x1f\x8b"


class Unreadable(Exception):
    """Why the rest of a log can't be read, in words for whoever sent it."""


class TooBig(Unreadable):
    pass


@dataclass(frozen=True, slots=True)
class Limits:
    # As sent, and once unpacked: a tiny file can unpack to fill a disk.
    sent: int
    unpacked: int
    lines: int


@dataclass(frozen=True, slots=True)
class Line:
    """What one line says, before anything is made of it."""

    agent: str
    at: object
    # The path and query, or a whole address.
    target: str
    host: str
    status: object
    size: object
    ip: str
    # What the sender calls this request, when it has a name for it.
    id: str
    # Asked by the network in front of the site, not by whoever the line names.
    inner: bool = False


# --- pieces, then lines --------------------------------------------------------------------


def _megabytes(size: int) -> str:
    return f"{size / 1_000_000:,.0f} MB"


def pieces(read, limits: Limits) -> Iterator[bytes]:
    """What `read(size)` gives until it gives nothing, unpacked if it was gzipped. How a file
    is packed is told from its first bytes, as names and headers are often wrong."""
    sent = unpacked = 0
    start = b""
    while len(start) < len(GZIP) and (got := read(PIECE)):
        start += got
    packed = start.startswith(GZIP)
    unzip = zlib.decompressobj(zlib.MAX_WBITS | 16) if packed else None
    piece = start
    while piece:
        sent += len(piece)
        if sent > limits.sent:
            raise TooBig(f"This is over {_megabytes(limits.sent)}. Split it and send each part.")
        if unzip is None:
            unpacked += len(piece)
            if unpacked > limits.unpacked:
                raise TooBig(f"This is over {_megabytes(limits.unpacked)}. Split it and send each part.")
            yield piece
        else:
            left = piece
            while left:
                if unzip.eof:
                    # Logs joined end to end are several gzip files in one. Zeros are padding.
                    left = left.lstrip(b"\0")
                    if not left:
                        break
                    unzip = zlib.decompressobj(zlib.MAX_WBITS | 16)
                try:
                    out = unzip.decompress(left, PIECE)
                except zlib.error:
                    raise Unreadable("The gzip file is damaged, so it was read only up to there.") from None
                unpacked += len(out)
                if unpacked > limits.unpacked:
                    raise TooBig(
                        f"This unpacks to over {_megabytes(limits.unpacked)}. Split it and send each part."
                    )
                if out:
                    yield out
                left = unzip.unused_data if unzip.eof else unzip.unconsumed_tail
        piece = read(PIECE)
    if unzip is not None:
        while not unzip.eof and (out := unzip.decompress(b"", PIECE)):
            unpacked += len(out)
            if unpacked > limits.unpacked:
                raise TooBig(
                    f"This unpacks to over {_megabytes(limits.unpacked)}. Split it and send each part."
                )
            yield out
        if not unzip.eof:
            raise Unreadable("The gzip file ends early, so it was read only up to there.")


def lines(found: Iterable[bytes], limits: Limits) -> Iterator[bytes | None]:
    """Each line that isn't empty, or None for one too long to be a request."""
    count = 0
    held = b""
    skipping = False

    def counted(line: bytes | None) -> bytes | None:
        nonlocal count
        count += 1
        if count > limits.lines:
            raise TooBig(f"This has over {limits.lines:,} lines. Split it and send each part.")
        return line

    for piece in found:
        start = 0
        while (end := piece.find(b"\n", start)) != -1:
            if skipping:
                skipping = False
                yield counted(None)
            else:
                line = (held + piece[start:end]).strip()
                # An empty one takes time to read as well, so it counts towards the limit.
                line = counted(line if len(line) <= LINE_MAX else None)
                if line != b"":
                    yield line
            held = b""
            start = end + 1
        if not skipping:
            held += piece[start:]
            if len(held) > LINE_MAX:
                held, skipping = b"", True
    if skipping:
        yield counted(None)
    elif held.strip():
        yield counted(held.strip())


# --- one line ------------------------------------------------------------------------------

# Both servers write a quote inside a field as \" or \x22, so a field ends at a bare one.
_FIELD = r'"((?:[^"\\]|\\.)*)"'
_COMBINED = re.compile(rf"^([^\[\"]+) \[([^\]]{{20,40}})\] {_FIELD} (\d{{3}}) (\d+|-) {_FIELD} {_FIELD}")
_ESCAPED = re.compile(r"\\(?:x([0-9A-Fa-f]{2})|(.))")

# The names each thing goes by, in the order they are looked for.
_NAMES: dict[str, tuple[str, ...]] = {
    "agent": ("user_agent", "http_user_agent", "ClientRequestUserAgent"),
    "at": ("time", "time_iso8601", "msec", "time_local", "EdgeStartTimestamp", "EdgeEndTimestamp"),
    # The whole address before a path alone: Cloudflare can send both, the second without its query.
    "target": ("url", "path", "request_uri", "ClientRequestURI", "ClientRequestPath", "uri"),
    "host": ("host", "http_host", "ClientRequestHost", "server_name"),
    "status": ("status", "EdgeResponseStatus"),
    "size": ("bytes", "body_bytes_sent", "bytes_sent", "EdgeResponseBytes"),
    "ip": ("ip", "remote_addr", "ClientIP"),
    "id": ("id", "request_id", "RayID"),
}


# Cloudflare logs what its own parts ask for beside what came from outside, with the crawler's name on
# both: a site with a Worker in front has two lines for each request.
# https://developers.cloudflare.com/logs/reference/clientrequestsource/
_FROM_OUTSIDE = {"eyeball", "orangeToOrange", "unknown"}


def _inner(said: dict) -> bool:
    source = said.get("ClientRequestSource") or said.get("RequestSource")
    if isinstance(source, str) and source:
        return source not in _FROM_OUTSIDE
    return said.get("WorkerSubrequest") is True or bool(said.get("ParentRayID"))


def _plain(text: str) -> str:
    """Without the server's escapes. A byte that is only part of a letter is left as an address
    spells it (%C3)."""
    if "\\" not in text:
        return text

    def one(found: re.Match) -> str:
        if found[1] is None:
            return found[2]
        return chr(int(found[1], 16)) if int(found[1], 16) < 128 else f"%{found[1].upper()}"

    return _ESCAPED.sub(one, text)


def line_of(raw: bytes) -> Line | None:
    """What the line says, or None if it isn't a request in a format that is understood."""
    return _of_json(raw) if raw.startswith(b"{") else _of_combined(raw)


def _of_combined(raw: bytes) -> Line | None:
    found = _COMBINED.match(raw.decode("utf-8", "replace"))
    if found is None:
        return None
    front, at, request, status, size, _referrer, agent = found.groups()
    words = front.split(" ")
    # `host:port ip - user`, or `ip - user`, where the user can have spaces in it.
    host = ""
    if len(words) > 3 and _is_ip(words[1]) and not _is_ip(words[0]):
        host = words.pop(0)
    asked = _plain(request).split(" ")
    if len(asked) < 2:
        return None  # not HTTP at all, such as a TLS handshake sent to the plain port
    # An HTTP version ends it, unless it is HTTP/0.9.
    target = " ".join(asked[1:-1] if len(asked) > 2 and asked[-1].startswith("HTTP/") else asked[1:])
    return Line(_plain(agent), at, target, host, status, None if size == "-" else size, words[0], "")


def _of_json(raw: bytes) -> Line | None:
    try:
        said = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    if not isinstance(said, dict):
        return None

    def first(what: str) -> object:
        return next((said[name] for name in _NAMES[what] if said.get(name) not in (None, "")), None)

    def text(what: str) -> str:
        value = first(what)
        return value if isinstance(value, str) else ""

    target = text("target")
    if not target and isinstance(said.get("request"), str):
        # Nginx's own `$request`: the method, the path and the version.
        asked = said["request"].split(" ")
        target = asked[1] if len(asked) > 1 else ""
    if not target:
        return None
    named = first("id")
    return Line(
        text("agent"),
        first("at"),
        target,
        text("host"),
        first("status"),
        first("size"),
        text("ip"),
        str(named)[:200] if isinstance(named, str | int) else "",
        _inner(said),
    )


# --- what a line's parts mean --------------------------------------------------------------


def _is_ip(text: str) -> bool:
    try:
        ip_address(text)
    except ValueError:
        return False
    return True


# Always English in a log, whatever language the server is set to.
_MONTHS = {
    "Jan": 1, "Feb": 2, "Mar": 3, "Apr": 4, "May": 5, "Jun": 6,
    "Jul": 7, "Aug": 8, "Sep": 9, "Oct": 10, "Nov": 11, "Dec": 12,
}  # fmt: skip
_CLOCK = re.compile(
    r"^(\d{1,2})/([A-Z][a-z]{2})/(\d{4}):(\d\d):(\d\d):(\d\d)(?:\.\d+)?(?: ([+-])(\d\d)(\d\d))?$"
)
_NUMBER = re.compile(r"^\d{9,20}(?:\.\d+)?$")


def moment(said: object) -> datetime | None:
    """A time as a server writes it, to the second and in UTC. One with no zone is taken as UTC."""
    try:
        if isinstance(said, bool) or said is None:
            return None
        if isinstance(said, int | float) or (isinstance(said, str) and _NUMBER.match(said)):
            number = float(said)
            # Seconds, or thousandths, millionths or billionths of one: told apart by size.
            for unit in (1e9, 1e6, 1e3):
                if number >= 1e8 * unit:
                    number /= unit
                    break
            return datetime.fromtimestamp(int(number), UTC)
        if not isinstance(said, str):
            return None
        if found := _CLOCK.match(said):
            day, month, year, hour, minute, second, sign, hours, minutes = found.groups()
            zone = timedelta(hours=int(hours or 0), minutes=int(minutes or 0))
            at = datetime(
                int(year),
                _MONTHS[month],
                int(day),
                int(hour),
                int(minute),
                min(int(second), 59),
                tzinfo=timezone(-zone if sign == "-" else zone),
            )
        else:
            at = datetime.fromisoformat(said)
            if at.tzinfo is None:
                at = at.replace(tzinfo=UTC)
        return at.astimezone(UTC).replace(microsecond=0)
    except (ValueError, KeyError, OverflowError, OSError):
        return None


def whole(said: object, most: int) -> int | None:
    """A whole number no bigger than `most`, or None."""
    if isinstance(said, bool) or not isinstance(said, int | str):
        return None
    try:
        number = int(said)
    except ValueError:
        return None
    return number if 0 <= number <= most else None


def split_target(target: str, host: str) -> tuple[str, str, str] | None:
    """The host, path and query asked for, or None if it isn't an address on a website. The
    host in a whole address wins over the one beside it."""
    try:
        if not target.startswith("/"):
            parts = urlsplit(target)
            if parts.scheme not in ("http", "https") or not parts.hostname:
                return None
            host, path, query = parts.hostname, parts.path or "/", parts.query
        else:
            path, _, query = target.partition("#")[0].partition("?")
        if host:
            host = (urlsplit(f"//{host}").hostname or "").rstrip(".")
    except ValueError:
        return None
    return host, path, query
