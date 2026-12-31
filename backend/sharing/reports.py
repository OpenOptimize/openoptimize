"""Reports put together from sections, live or with their figures kept as they were. See
docs/decisions/0233."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from django.utils import timezone
from ninja import Field, Schema
from ninja.errors import HttpError
from pydantic import ValidationError

from accounts.models import Workspace
from googledata import exports
from googledata.countries import two_letters

from .brand import BrandOut
from .models import SiteReport
from .sections import LISTS, NO_CHANGE, SECTIONS, SECTIONS_MOST, Section
from .shows import About, Measure, OnlyOut, Shows, View, told, view

NONE_YET = "There are no figures for these dates."
DATES_GONE = (
    "Some of the figures for this report’s dates are no longer here, so nothing can be added to it. "
    "Build another report."
)


class ReportIn(Schema):
    title: str = Field(min_length=1, max_length=120, pattern=r"^[^\x00]*[^\s\x00][^\x00]*$")
    about: About
    sections: list[Section] = Field(min_length=1, max_length=SECTIONS_MOST)
    # Whether the figures stay as they are now, or follow the dates.
    fixed: bool = False


class SpanOut(Schema):
    start: date
    end: date


class PartOut(Schema):
    kind: str
    # Which component draws it, and what its rows are when it is a list.
    draws: str
    list: str = ""
    heading: str
    text: str = ""
    # In the shape its kind has. None for a note.
    answer: dict | None = None


class SeenOut(Schema):
    """What a report says, to the people here and to whoever has a link to it."""

    title: str
    site: str
    home: str
    measures: list[str]
    type: str
    country: str
    device: str
    # Without the text of what is left out, for whoever has a link.
    only: list[OnlyOut]
    period: SpanOut | None
    before: SpanOut | None
    # When its figures were worked out, for one that keeps them.
    kept: datetime | None
    mark: bool
    # The workspace's, as it is now: it isn't a figure, so it isn't kept with them.
    brand: BrandOut | None = None
    sections: list[PartOut]


def checked(given: ReportIn) -> None:
    """Refuse what could never be shown."""
    about = given.about
    for section in given.sections:
        kind = SECTIONS.get(section.kind)
        if kind is None:
            raise HttpError(400, "Choose what the report has in it.")
        if not kind.has(about.type):
            raise HttpError(400, f"Google gives no figures for “{kind.name}” for this kind of search.")
        if kind.change and ("clicks" not in about.measures or about.compare == "none"):
            raise HttpError(400, f"“{kind.name}”: {NO_CHANGE[0].lower()}{NO_CHANGE[1:]}")
        if section.kind == "notes" and not section.text.strip():
            raise HttpError(400, "Write the note, or take it out.")


def key(section: Section) -> str:
    """What makes the answer to one section differ from that to another."""
    return f"{section.kind}:{section.rows}" if SECTIONS[section.kind].listed else section.kind


def shows(about: About) -> Shows:
    return Shows(**about.dict(), screens=["chart"])


def seen_by(workspace: Workspace, site_id, about: About) -> View:
    return view(workspace, site_id, shows(about))


def answers(seen: View, sections: list[Section]) -> dict[str, dict]:
    """The answer to each, in its own shape."""
    found: dict[str, dict] = {}
    for section in sections:
        kind = SECTIONS.get(section.kind)
        if kind is None or kind.answer is None or kind.out is None:
            continue
        name = key(section)
        if name not in found:
            found[name] = (kind.kept or kind.out)(**kind.answer(seen, section)).model_dump(mode="json")
    return found


class Kept(Schema):
    """What is stored of a report with fixed figures."""

    measures: list[Measure]
    device: str
    country: str
    periods: list[SpanOut] = Field(min_length=1, max_length=2)
    answers: dict[str, dict]


def kept(report: SiteReport) -> Kept | None:
    """None when another version kept it in a way this one can't read."""
    try:
        return Kept.model_validate(report.kept)
    except ValidationError:
        return None


def _from_kept(have: dict[str, dict], sections: list[Section]) -> dict[str, dict]:
    """Those of the kept answers that can be read, and a longer list cut to a shorter one."""
    found: dict[str, dict] = {}
    for section in sections:
        kind = SECTIONS.get(section.kind)
        if kind is None or kind.out is None:
            continue
        name = key(section)
        near = [name] + [other for other in have if kind.listed and other.split(":")[0] == section.kind]
        for other in near:
            try:
                answer = (kind.kept or kind.out).model_validate(have[other]).model_dump(mode="json")
            except (KeyError, ValidationError):
                continue
            if other != name:
                rows = answer["rows"]
                if len(rows) < min(section.rows, answer["total"]):
                    continue
                answer = {**answer, "rows": rows[: section.rows], "page_size": section.rows}
            found[name] = answer
            break
    return found


def keep(workspace: Workspace, site_id, given: ReportIn, was: SiteReport | None = None) -> tuple[dict, bool]:
    """The figures of a report that keeps them, and whether they are all from now. Those it has stay,
    unless what it is about has changed: a new note, or another order, must not change a number."""
    about = given.about
    setup = stored(was) if was is not None and was.fixed else None
    before = kept(was) if was is not None and setup is not None else None
    if before is None or setup is None or setup[0].model_copy(update={"mark": about.mark}) != about:
        seen = seen_by(workspace, site_id, about)
        if seen.asked is None:
            raise HttpError(400, NONE_YET)
        return {**_about(seen), "answers": answers(seen, given.sections)}, True
    have = _from_kept(before.answers, given.sections)
    new = [s for s in given.sections if SECTIONS[s.kind].answer is not None and key(s) not in have]
    if new:
        # What is new to it is for the dates the rest is for.
        spans = [f"{span.start}_{span.end}" for span in before.periods]
        dates = {"range": spans[0], "compare": spans[1] if len(spans) > 1 else "none"}
        seen = seen_by(workspace, site_id, about.model_copy(update=dates))
        periods = seen.asked.periods if seen.asked else []
        if periods != [(span.start, span.end) for span in before.periods]:
            raise HttpError(400, DATES_GONE)
        later = f"Worked out on {exports.day(timezone.localdate())}, later than the rest of this report."
        for name, answer in answers(seen, new).items():
            have[name] = {**answer, "notes": [later, *answer["notes"]]}
    return {**before.model_dump(mode="json"), "answers": have}, False


def _about(seen: View) -> dict[str, Any]:
    periods = seen.asked.periods if seen.asked else []
    country = seen.shows.country
    return {
        "measures": seen.measures,
        "device": seen.asked.device if seen.asked else seen.shows.device,
        "country": two_letters(country) or country,
        "periods": [{"start": start.isoformat(), "end": end.isoformat()} for start, end in periods],
    }


def stored(report: SiteReport) -> tuple[About, list[Section]] | None:
    """How it was set up. None when another version kept it in a way this one can't read."""
    try:
        return About.model_validate(report.about), [Section.model_validate(s) for s in report.sections]
    except (ValidationError, TypeError):
        return None


def said(report: SiteReport) -> dict | None:
    """What it says now, as whoever has a link to it sees it."""
    setup = stored(report)
    if setup is None:
        return None
    about, sections = setup
    # One since taken out of the app is passed over.
    sections = [section for section in sections if section.kind in SECTIONS]
    if report.fixed:
        read = kept(report)
        if read is None:
            return None
        have = read.model_dump(mode="json")
    else:
        seen = seen_by(report.workspace, report.site_id, about)
        have = {**_about(seen), "answers": answers(seen, sections) if seen.asked else {}}
    periods = have["periods"]
    parts = []
    for section in sections:
        kind = SECTIONS[section.kind]
        answer = have["answers"].get(key(section))
        if kind.out is not None:
            if answer is None:
                continue
            # Again on the way out: what was kept by another version is held to this one's shape.
            try:
                answer = (kind.kept or kind.out).model_validate(answer).model_dump(mode="json")
            except ValidationError:
                return None
            if report.fixed and kind.still:
                answer = kind.still(report, about.only, answer)
            # Without what is only for here.
            answer = kind.out.model_validate(answer).model_dump(mode="json")
        parts.append(
            {
                "kind": section.kind,
                "draws": kind.draws,
                "list": LISTS.get(section.kind, ""),
                "heading": section.heading.strip() or kind.name,
                "text": section.text if section.kind == "notes" else "",
                "answer": answer,
            }
        )
    return {
        "title": report.title,
        "site": report.site.name,
        "home": report.site.home,
        "measures": have["measures"],
        "type": about.type,
        "country": have["country"],
        "device": have["device"],
        "only": told(about.only),
        "period": periods[0] if periods else None,
        "before": periods[1] if len(periods) > 1 else None,
        "kept": report.kept_at if report.fixed else None,
        "mark": about.mark,
        "sections": parts,
    }
