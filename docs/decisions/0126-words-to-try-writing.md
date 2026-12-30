# 0126: Words to try writing come from the title, or there are none

**Status:** accepted (2026-12-31, issue #73). Follows [0083](0083-internal-link-suggestions.md) and [0123](0123-links-are-chosen-in-the-brief-panel.md).

## Context

A page the draft has no words for was given wording to try. It was a whole title with its capitals, or a search as people type it. Few of those can
go in a sentence.

## Decision

- **Two to four words, in order, from the page's title, or else its H1.** Never a search, a target keyword or an address: people type those without the
  small words a sentence needs.
- **A long title is cut only at a joining word.** Cut anywhere else, half of it can mean something different. At "and" it is cut only after a word that can end a name ("kiln drying and timber grading", not "stainless steel and glass balustrades").
- **No line is better than a poor one.** Questions, sentences and words that only describe the page give nothing.
- **Names keep their capitals by fixed rules:** how the site writes the word mid-sentence, then a short list of places and brands. A title with a
  capital on every word doesn't say which are names, so a name that is on neither comes out in lower case. The list leaves out names that are also common words.
- **Only what the page is about.** Who or what it is for ("small homes" in "Dog beds for small homes") is another subject, and would match drafts that have nothing to do with the page.
- **Written, they put the page under *Check the fit*,** with a place for the link, and never under *Good matches*. Part of a title can mean something wider than the page. Words with another page's name in them, or a phrase it can be linked by, are left out, as that page would take the place. A page already linked or skipped takes no more, so its phrases are free again.

## Consequences

- Fewer pages have a line.
- A headline can give a poor line ("Council closes library" is caught, "House prices fall" is not), as no list has every verb. After "and", part of a title can name something near the subject and not it.
- The rules read English. A title in another language is mostly used whole when it is short, and gives nothing when it is long.
- It is the same every time and uses no AI. An agent on the API or MCP can still write its own.
