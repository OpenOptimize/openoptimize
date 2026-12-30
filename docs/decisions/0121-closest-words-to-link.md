# 0121: A term the page's title shares is offered as a weaker link

**Status:** accepted (2026-12-31, issue #73). Adds to [0083](0083-internal-link-suggestions.md).

## Context

Under 0083 a page is linked only by its own words: its title, headings, address, searches and distinctive terms. Writers rarely repeat
those. With six published articles as drafts and hand-written terms, 36 pages were listed and words were found for 4.

## Decision

- **A page with none of its own words in the draft is offered a term of the brief that its title, H1 or target keyword has too.** It is a separate state,
  `close`, so whoever shows it can ask for a second look. On the same articles, words are found for 16 of the 36.
- **The term needs two words or more**, and stock phrases are left out as before. One word fits too many pages.
- **The name of the business doesn't count.** In "Contact us | Sydney Gutter Guards" it would offer the contact page wherever gutter guards come up.
  A part of the title or H1 that pages with different titles share is left out, and so is the name in the site's address, unless that name is a term of the brief.
- **The brief's own keyword is never offered this way.** The draft should be found for it, not send it to another page.
- **Another page's name stays that page's**, and words that already lead to a page lead to no other. Two pages can be offered the same words until
  one is linked, because a person chooses.
- **Every place is listed**, so a writer can pick a better sentence. The best is still named. A term's places are given once and not with each page,
  as thousands of pages can share a term.
- **A target keyword counts as a title** when a person chose it or it is the page's brief's keyword ([0111](0111-target-keywords.md)). It says
  what the page is about more plainly than anything on it. A suggested one is a guess from Search Console, so it is read as a search.
- **A page with the brief's own keyword is marked**, as the two may compete. It is still listed.
- **No AI or embeddings.** Someone's own AI agent can weigh the whole list by meaning, through the API.

## Consequences

- A business name with nothing to set it apart, as in "Contact Sydney Gutter Guards", is only known when the site's address has it. Otherwise such a page is still offered.
- Two pages about the same thing whose titles differ only at the end, as in "… gutter guards | Acme AU" and "… gutter guards | Acme NZ", look as if
  they share a label, so neither is offered that way. So do two with one H1 and different titles. Titles and H1s alone can't tell it from a business's name.
- A site where every page has the same long title, more than six words, isn't seen to have a label, so a term in it can be offered.
- A common term, such as "product pages", offers the same few pages again and again. That is why these are kept apart from good matches.
- Standing in each page's most clicked search for a target keyword found no more pages on those articles. It changed the order and the words.
- Scorer `0.11.0`. No score changes: a test holds the example draft to its scores under 0.7.0.
