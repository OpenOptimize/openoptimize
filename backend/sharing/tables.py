"""A table as a file for a spreadsheet: CSV or Excel. See docs/decisions/0231.

Anything the app lists can be given as a `Sheet`, and comes out the same way: every row, then what
someone has to know to use the figures away from the app.
"""

from __future__ import annotations

import io
import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Literal

import xlsxwriter
from django.http import HttpResponse

Kind = Literal["text", "count", "percent", "decimal", "day"]
Format = Literal["csv", "xlsx"]

# A spreadsheet runs a cell that starts with one of these, as typed or in full width.
_RUN = ("=", "+", "-", "@", "＝", "＋", "－", "＠")
# What a spreadsheet may drop before it looks at how a cell starts.
_SKIPPED = ("Cc", "Cf", "Zs", "Zl", "Zp")
# Where some spreadsheets part cells, whatever the quotes around the text say.
_PARTS = re.compile(r"([;\t\r\n]+)")
# Excel's own limits. A sheet's first row is its heading.
ROWS_MAX = 1_048_575
CELL_MAX = 32_767
_TYPES = {
    "csv": "text/csv; charset=utf-8",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
_LOOKS = {"count": "#,##0", "percent": "0.0%", "decimal": "0.0", "day": "d mmm yyyy"}
_WIDTHS = {"text": 44, "count": 13, "percent": 13, "decimal": 13, "day": 13}


@dataclass(frozen=True)
class Column:
    name: str
    kind: Kind = "text"


@dataclass
class Sheet:
    """`rows` has a cell for each column. None is unknown, and is left empty: it is never 0."""

    name: str
    columns: list[Column]
    rows: Iterable[Sequence[Any]]
    # What was asked for: the site, the dates, the filters.
    facts: list[tuple[str, str]] = field(default_factory=list)
    # What the figures leave out.
    notes: list[str] = field(default_factory=list)


def safe(text: str) -> str:
    """Text that a spreadsheet will show and never run. In much of the world a spreadsheet parts a CSV
    at `;`, and then heeds quotes only where a line or a `;` comes just before them. So each piece of the
    text is made safe as if it had a cell of its own."""
    first, *rest = _PARTS.split(text)
    # A quote right after a `;` opens a text, and the one it is doubled with closes it again.
    rest = [part if n % 2 == 0 else _still(part, '"') for n, part in enumerate(rest)]
    return _still(first + "".join(rest))


def _still(text: str, passed: str = "") -> str:
    for n, letter in enumerate(text):
        if letter in passed:
            continue
        if letter in _RUN:
            return f"'{text}"
        if unicodedata.category(letter) not in _SKIPPED:
            return f"'{text}" if n and text[0] in "\t\r\n" else text
    return text


def day(when: date) -> str:
    return f"{when.day} {when:%b} {when.year}"


def span(start: date, end: date) -> str:
    return day(start) if start == end else f"{day(start)} to {day(end)}"


def csv_of(sheet: Sheet) -> str:
    """The rows come first, so the first line is the heading for whatever reads it. What is said of
    them is below, after an empty line."""
    lines = [_line([column.name for column in sheet.columns])]
    lines += [_line(row) for row in sheet.rows]
    about = [*sheet.facts, *(("Note", note) for note in sheet.notes)]
    if about:
        lines += ["", *(_line(pair) for pair in about)]
    return "\r\n".join(lines) + "\r\n"


def _line(cells: Sequence[Any]) -> str:
    return ",".join(_cell(cell) for cell in cells)


def _cell(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        text = safe(value)
        return '"' + text.replace('"', '""') + '"' if re.search(r'[",;\t\r\n]', text) else text
    if isinstance(value, datetime):
        value = value.date()
    return str(value)


def xlsx_of(sheet: Sheet) -> bytes:
    """The rows on one sheet and what is said of them on the next. Text is written as text, which
    Excel never runs."""
    out = io.BytesIO()
    # A row at a time, so a long list takes no more memory than a short one.
    book = xlsxwriter.Workbook(out, {"constant_memory": True})
    bold = book.add_format({"bold": True, "bottom": 1})
    looks = {kind: book.add_format({"num_format": said}) for kind, said in _LOOKS.items()}
    page = None
    rows = 0
    for row in sheet.rows:
        if page is None or rows % ROWS_MAX == 0:
            page = _begin(book, sheet, rows // ROWS_MAX, bold)
        for n, (column, value) in enumerate(zip(sheet.columns, row, strict=True)):
            _put(page, rows % ROWS_MAX + 1, n, value, column.kind, looks)
        rows += 1
        if rows % ROWS_MAX == 0:
            page.autofilter(0, 0, ROWS_MAX, len(sheet.columns) - 1)
    if page is None:
        page = _begin(book, sheet, 0, bold)
    if rows % ROWS_MAX:
        page.autofilter(0, 0, rows % ROWS_MAX, len(sheet.columns) - 1)
    if sheet.facts or sheet.notes:
        about = book.add_worksheet("About")
        label, wrapped = (
            book.add_format({"bold": True, "valign": "top"}),
            book.add_format({"text_wrap": True}),
        )
        about.set_column(0, 0, 18)
        about.set_column(1, 1, 90)
        for n, (name, said) in enumerate([*sheet.facts, *(("Note", note) for note in sheet.notes)]):
            about.write_string(n, 0, name, label)
            about.write_string(n, 1, said[:CELL_MAX], wrapped)
    book.close()
    return out.getvalue()


def _begin(book: xlsxwriter.Workbook, sheet: Sheet, n: int, bold: Any) -> Any:
    page = book.add_worksheet(_tab(sheet.name, n))
    page.freeze_panes(1, 0)
    for at, column in enumerate(sheet.columns):
        page.set_column(at, at, max(_WIDTHS[column.kind], len(column.name) + 3))
        page.write_string(0, at, column.name, bold)
    return page


def _tab(name: str, n: int) -> str:
    """A name Excel allows: 31 letters, and none of these."""
    end = f" {n + 1}" if n else ""
    return re.sub(r"[\[\]:*?/\\]", " ", name)[: 31 - len(end)].strip("' ") + end


def _put(page: Any, row: int, at: int, value: Any, kind: Kind, looks: dict) -> None:
    if value is None:
        return
    if isinstance(value, str):
        page.write_string(row, at, value[:CELL_MAX])
    elif isinstance(value, date):
        page.write_datetime(row, at, datetime(value.year, value.month, value.day), looks["day"])
    else:
        page.write_number(row, at, value, looks.get(kind))


def answer(sheet: Sheet, as_: Format, *name: str) -> HttpResponse:
    """The file to download, named after `name`."""
    # The mark tells a spreadsheet a CSV is UTF-8.
    body = ("\ufeff" + csv_of(sheet)).encode() if as_ == "csv" else xlsx_of(sheet)
    response = HttpResponse(body, content_type=_TYPES[as_])
    response["Content-Disposition"] = f'attachment; filename="{file_name(*name)}.{as_}"'
    response["X-Content-Type-Options"] = "nosniff"
    return response


def file_name(*parts: str) -> str:
    """Plain letters only, as a name goes in a header and on any computer."""
    plain = unicodedata.normalize("NFKD", " ".join(parts)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:120].strip("-") or "export"
