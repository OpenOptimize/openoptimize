# 0083: How internal links are suggested

**Status:** accepted (2026-12-27, issue #73). Reads the page profiles of [0059](0059-site-index.md) and [0072](0072-search-console-and-pages.md).

## Context

A workspace's sites already hold a profile of each page: its title, headings, address words, searches and
distinctive terms. A writer wants to know which of those pages a draft should link to, and from which words.
This record covers the rules, which live in `packages/scorer`. Storing suggestions with a brief and showing
them in the editor come later.

## Decision

Two choices the maintainer settled:

- **Suggestions never change the content score, AI search advice or "Do next".** The score measures what the
  ranking pages have in common, and they say nothing about the writer's own site. Points for links would
  reward adding links for points. `linkTargets()` and `suggestLinks()` return their own results, and the score
  reads neither.
- **Pages are matched by the terms they share with the brief,** using the scorer's own matcher. No model,
  embeddings, network, clock or randomness. "Shares gutter guards and downpipes with your brief" can be
  checked by eye; a similarity of 0.71 can't. The cost is that a related page sharing no term is missed.

The rules are in the [methodology](../methodology/README.md#internal-link-suggestions). These are the ones
someone would otherwise have to guess at:

- **Search Console is optional.** Its searches arrive in the profile as anchor phrases. Without them the other
  phrases do the work.
- **Stored titles and headings are cut to size here.** The site index keeps them whole, and a sentence
  rarely holds a whole title. Cutting them here needs no change to stored profiles.
- **A subheading or distinctive term must name the page.** Profiles hold every H2 and the ten terms that set a
  page apart, so an FAQ page offers "working at heights" and a contact page "free quote". Without this rule,
  6 of 19 suggestions on the example site were poor: "working at heights" went to the FAQ rather than the page of that
  name, and "storey home" to that page instead. So one is used only when it shares a word with the page's title,
  H1 or address and no other page goes by it. This also drops a few fair ones, such as "free quote" to the contact page.
- **A start that several titles share is a label.** "Acme Roofing" in "Acme Roofing | Gutter guards" or "Case
  study" in "Case study: a bakery" names none of the pages it starts, so what follows is used, if it has a word of the brief's terms. "Pros and cons" alone says too little. When the start is
  itself a brief term, as in "Emergency plumber - Bondi", it is the topic and stays.
- **Words that are, or are part of, another page's title, H1 or address are left to it,** unless this page's own name has them too. The first item of a title that lists several things is not enough of a name to keep them. Google shows a home page for many
  searches that name the pages under it, and a home page often ranks high here too. So the home page also leaves alone a phrase that is
  another page's name with more added, such as the suburb. Other pages keep theirs: "dentures vs dental implants" is fair on a page about dentures.
- **A search for the business is not used.** Google shows inner pages for it as well, and its name would be linked to
  one of them. The name is read from the site's address (with or without a place after it) or from the start its titles share. A name found in neither,
  with a word of the brief's terms in it, still gets through.
- **A lone word must be all that is left of the page's title or H1, and a brief term.** Otherwise "Contact us" links the
  verb "contact".
- **The same words never lead to two pages,** counting the links the writer has already made. When two pages
  cover one topic, the more relevant gets the words and the other is shown with none.
- **The most relevant page chooses first,** then takes its longest phrase. A lower page can lose its best words
  to a higher one. That is simpler to explain than the best overall fit, and stays still while the writer types.
- **Addresses are compared loosely, and shown exactly.** `http` and `https`, `www.`, a closing slash, a `#` part and
  campaign tags don't make a different page. A link with no host is matched by its path alone, so on
  a site with several hosts it can mark a page on each as linked.
- **There is no limit on how many pages are listed.** They come in order, so whoever stores or shows them can stop
  where they like.

## Consequences

- Every suggestion carries its reason: the shared terms with their weights, and where its words came from.
- A site about one thing shares a term with most of its pages. A list for 10,000 pages came to 6.5 MB, so
  storing it with a brief needs thought. So does matching it on every edit: with 23 phrases a page and a draft of 3,000 words,
  10,000 pages took over half a second and 1,000 took 0.04 seconds.
- Nothing stops the draft's own keyword being linked to another page that covers it. That may be a sign the two
  pages compete, which these rules don't point out.
- The function words taken off the ends of a phrase are English.
- `packages/scorer/test/links-site.json` is a made-up site of 30 pages. A test lists every link suggested for
  it, so a change to a rule shows what it does.
