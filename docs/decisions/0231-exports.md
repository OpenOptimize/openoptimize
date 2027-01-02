# 0231: Every Sites list exports to CSV and Excel

**Status:** accepted (2026-12-31). Refs #80. Builds on [0110](0110-a-sites-pages.md) and
[0113](0113-the-search-console-screen.md).

## Context

Two of the lists could be exported, to CSV only. The files didn't say which dates they covered or what was missing, so a file opened a month
later could mislead. Opportunities and Content ideas couldn't be exported at all.

## Decision

- **One writer.** A list describes itself as a `Sheet` (`backend/sharing/tables.py`): columns, rows, what was asked for, and what is missing. CSV
  and Excel both come from that, so they always say the same.
- **Every row that matches**, in the order on screen. There is no limit. Excel holds 1,048,576 rows on a sheet, so more go on another.
- **In a CSV, the details come after the rows**, below an empty line. Above them, the first line would no longer be the heading, which is what other programs
  read. A program that can't take the extra lines should use the API.
- **An unknown figure is an empty cell**, never 0. The screens go by the same: dates none of the site's properties has a day of are unknown, nothing is said to have risen or fallen from them, and no filter takes them for 0. One property lacking a day another has is a gap to note, not an unknown, except for the pages it alone could have. Dates count as known when a day of them came in, or when all were asked about and quiet: one quiet day says nothing of a missing one. A split Google hasn't given has no rows, and says so. The notes are of the list itself, which can
  lack days that the site's totals have.
- **Text can't run.** In a CSV, an apostrophe goes before text that starts with `=`, `+`, `-` or `@`, in full width too, and whatever spaces, tabs or
  unseen letters come first. The same goes after a semicolon, a tab or a line break inside a text: where a
  spreadsheet parts cells there, quotes don't always hold the text together. This follows
  [OWASP's advice](https://owasp.org/www-community/attacks/CSV_Injection). In Excel, text is stored as text, which is never run.
- **[XlsxWriter](https://github.com/jmcnamara/XlsxWriter) writes the Excel files.** It is BSD-2-Clause and needs nothing else. It writes a row at a time, so a
  long list needs little memory.
- **Not straight to Google Sheets.** That needs [a new Google permission](https://developers.google.com/workspace/sheets/api/scopes), and everyone connected would have to agree again. Sheets opens the
  Excel file.

## Consequences

- A new list needs its columns and rows described, and then has both files.
- The CSV files of Search Console and Pages had no lines after their rows before. A script that reads them should stop at the first empty line.
