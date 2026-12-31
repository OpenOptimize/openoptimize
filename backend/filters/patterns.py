"""Regular expressions people write, as Postgres runs them. See docs/decisions/0160.

People bring patterns from Search Console, which reads RE2. Postgres is close, and what means
something else there is rewritten here. What RE2 doesn't have is refused: looking ahead or behind, and
going back to an earlier group, which is what can make a pattern take for ever. Only Postgres ever
runs one, inside the time an answer has (`query.answering`). Never Python or the browser: their
engines can hang on a short pattern."""

from __future__ import annotations

from dataclasses import dataclass

# As long as Google takes.
LONGEST = 4096
# The same thing in Postgres. There `\b` is a backspace.
_SAME = {"b": r"\y", "B": r"\Y", "z": r"\Z"}
_KNOWN = set("dDsSwWAnrtfv")


class Unreadable(ValueError):
    """Why a pattern can't be used, for whoever wrote it."""


@dataclass(frozen=True)
class Pattern:
    text: str
    # Capitals only count when it starts with `(?-i)`, as in Search Console.
    capitals: bool = False


def read(written: str) -> Pattern:
    if len(written) > LONGEST:
        raise Unreadable(f"Keep the pattern under {LONGEST:,} characters.")
    capitals = written.startswith("(?-i)")
    rest = written.removeprefix("(?-i)") if capitals else written.removeprefix("(?i)")
    if not rest:
        raise Unreadable("The pattern is empty.")
    out: list[str] = []
    at, in_class = 0, False
    while at < len(rest):
        char = rest[at]
        if char == "\\":
            after = rest[at + 1 : at + 2]
            if not after:
                raise Unreadable("The pattern can't end with a backslash.")
            if after.isdigit():
                raise Unreadable("A pattern can't go back to an earlier group, such as \\1.")
            if after in _SAME and not in_class:
                out.append(_SAME[after])
            elif after in _KNOWN or not (after.isascii() and after.isalnum()):
                out.append(char + after)
            else:
                raise Unreadable(f"\\{after} can't be used in a pattern here.")
            at += 2
            continue
        if in_class:
            if rest.startswith("[:", at) and (end := rest.find(":]", at)) > 0:
                out.append(rest[at : end + 2])
                at = end + 2
                continue
            in_class = char != "]"
        elif char == "[":
            in_class = True
            out.append(char)
            at += 1
            # A bracket that comes first is one of the characters.
            for first in ("^", "]"):
                if rest.startswith(first, at):
                    out.append(first)
                    at += 1
            continue
        elif rest.startswith("(?", at) and not rest.startswith("(?:", at):
            raise Unreadable("Only (?: can follow a bracket: a pattern can't look ahead or behind.")
        elif char == "*" and at == 0:
            raise Unreadable("A pattern can't start with *.")
        out.append(char)
        at += 1
    return Pattern("".join(out), capitals)
