# 0100: A brief is set up on the screen that builds it

**Status:** accepted (2026-12-29). Refs #452. Builds on
[0030](0030-writers-brief-beside-the-draft.md), whose instructions it shows earlier.

## Context

A build takes about two minutes. The person who started it could only watch, and then had to
write the instructions, choose a folder and set the target after it finished.

## Decision

- **The building screen takes the instructions, folder and target score.** All are optional and
  saved as they change. Starting a brief still needs one field, and choosing pages still comes
  before any page is read.
- **They are saved with the requests the finished brief uses**, and by the same autosave. The worker
  writes only the fields that are its own (status, progress, error and what it built), and these
  requests write only theirs, each with the brief's row locked, so neither undoes the other. There is
  no new lock, and the order in [0038](0038-workspace-score-split.md) stands.
- **A folder or target changed somewhere else shows here** once this screen has nothing of its own
  waiting to be saved, as instructions do.
- **The screen changes only once everything typed is saved.** Until then it says the brief is ready
  and what it is waiting for. It then loads the brief again, so it opens with the last words. If a
  save keeps failing, or the instructions were changed somewhere else, it says so and offers **Open
  without saving**, which asks first and then takes no more changes while the brief opens. Instructions
  changed somewhere else stop taking changes at once, as in the finished brief. The same happens when the search is done and the pages are
  ready to choose.
- **A failed build keeps the controls**, with what was typed, beside **Try again** and **Delete**.
- **People see what they may change.** A guest who can write gets the instructions. A viewer, and
  anyone with a share link, sees the progress alone, in the same words. While someone else chooses
  the pages, their screens keep checking, every ten seconds rather than two.
- **Progress names the page and how far along it is**: "Reading example.com, page 3 of 10".
  - Where the person chose the pages, it counts through exactly those.
  - Otherwise it counts the pages the brief will have. One that cannot be read is made up for by the
    next result, so the number stays where it is until a page is read, and the total drops when
    too few results are left to reach it.
  - With more than one keyword, each keyword's pages are counted apart and the keyword is named.

## Not done

A step by step wizard, and questions about audience or tone.
