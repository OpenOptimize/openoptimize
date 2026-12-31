# 0130: What a refused save held is kept

## Context

When two people have a draft open, the second to save is refused, and their screen turns read only. What they had typed since their last save was on that screen and nowhere else, so reloading lost it. So did a
dropped connection followed by a closed tab, and a share link that ended while someone was typing.

## Decision

- **A save refused as stale sends its text to be kept as "Sam's unsaved copy".** It is a row in History beside the draft's versions and can be read and restored like them. It never changes the draft.
- **It was never the draft, so it doesn't count as a version of it.** The ten minutes, the word count and the check for repeats in 0128 all leave it out.
- **It is checked as a save is,** with the same permission, size and rate limits. Sending the same text again gives the copy already there. A copy from a link counts towards what links can keep on the brief.
- **If the text is the same as the draft,** the save had worked and only its answer was lost. The screen says it is saved.
- **Nothing on screen claims more than the server confirmed.** Someone who can open History is told it is there. A guest or a link is told the team has it, as they can't open History.
- **While a save is failing, what isn't saved is also kept in the browser** for a week, for each brief and person, or link. It is offered back when the brief is opened again: to put back when the draft hasn't
  moved and nothing has been typed since, and to copy otherwise. Each opening of a brief keeps its own copy, and a good save clears only that one. If the browser has no room, the screen says so.
- **A save refused because it isn't allowed any more (403 or 404) isn't tried again** until something changes, and offers "Copy it". The page for an ended link does too, when the browser holds writing from it.
- **Leaving and signing out save first.** If that save is the one refused as stale, its text is sent to History before anyone is asked. If something still can't be kept, the person is asked. A sign out that fails
  leaves the editor saving as before. Signing out still clears what the browser kept, for everyone, as the next person may use the same browser.

## Consequences

- Two people's text is never merged. The copy is read beside the draft, or restored over it.
- The instructions for the writer get the copy in the browser only, as they have no history.
- The Google Docs add-on keeps its text in the document, so it sends nothing here.
- Anyone who can use the browser profile can read what it kept, as they can the page itself.
