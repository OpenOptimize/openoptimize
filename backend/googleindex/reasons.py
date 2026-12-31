"""What each of Google's reasons means, in plain words. See docs/decisions/0196.

Google gives a reason as a sentence, not a name from a list, and its help page words some of them
differently: https://support.google.com/webmasters/answer/7440203 (read in December 2026). So
only letters and figures are compared. One not known here is shown as Google says it.
"""

from __future__ import annotations

import re

# Google's wordings of a reason, and what it means with what to do about it.
_MEANINGS: tuple[tuple[tuple[str, ...], str], ...] = (
    (
        ("Submitted and indexed",),
        "In Google's index, and in a sitemap Google has read. Nothing to do.",
    ),
    (
        ("Indexed, not submitted in sitemap",),
        "In Google's index. Google found it by itself, as it is in no sitemap it has read. "
        "Add it to your sitemap if it matters.",
    ),
    (
        ("Indexed, though blocked by robots.txt",),
        "In Google's index, but robots.txt stops Google reading it, so it may be shown without a "
        "description. Allow it in robots.txt. To keep it out of Google, use noindex instead.",
    ),
    (
        ("Page indexed without content",),
        "In Google's index, but Google couldn't read what is on it. Check the page loads for "
        "Google and isn't in a format it can't read.",
    ),
    (
        ("Crawled - currently not indexed",),
        "Google read the page and chose not to index it. It may later. Make it more useful than "
        "what already ranks, and link to it from your other pages.",
    ),
    (
        ("Discovered - currently not indexed",),
        "Google knows the address but hasn't read the page yet. Link to it from pages Google "
        "visits often. On a big or slow site, check the server keeps up.",
    ),
    (
        ("URL is unknown to Google",),
        "Google has never come across this address. Link to it from your other pages and add it "
        "to your sitemap.",
    ),
    (
        ("Alternate page with proper canonical tag",),
        "This page names another as the main one, and Google agrees. Nothing to do if you meant that.",
    ),
    (
        ("Duplicate without user-selected canonical",),
        "Google sees this as a copy of another page and shows that one. Add a canonical tag to say "
        "which is the main one, or make this page different.",
    ),
    (
        ("Duplicate, Google chose different canonical than user",),
        "You name this page as the main one, but Google thinks another suits better and shows that. "
        "Make the two different, or join them.",
    ),
    (
        ("Duplicate, submitted URL not selected as canonical",),
        "It is in your sitemap, but Google sees it as a copy of another page and shows that one. Make "
        "it different, or take it out of the sitemap.",
    ),
    (
        ("Page with redirect",),
        "The address leads to another one, so Google indexes that one. Point your links and sitemap "
        "at the new address.",
    ),
    (
        ("Excluded by 'noindex' tag", "URL marked 'noindex'"),
        "The page asks search engines not to index it. Take the noindex off if you want it found.",
    ),
    (
        ("Blocked by robots.txt", "URL blocked by robots.txt"),
        "robots.txt stops Google reading it. Allow it there if you want it found.",
    ),
    (
        ("Not found (404)",),
        "The page wasn't there when Google asked. If it moved, redirect it to the new address. If it "
        "is gone for good, nothing to do.",
    ),
    (
        ("Soft 404",),
        "The page loads, but looks to Google like a page saying nothing was found. Put real content "
        "on it, or have it answer with 404.",
    ),
    (
        ("Server error (5xx)",),
        "The server failed when Google asked for the page. Check it loads, and ask your host if it "
        "keeps happening.",
    ),
    (
        ("Redirect error",),
        "The redirect didn't lead anywhere: it goes round in a loop, is too long or ends at a bad "
        "address. Send it straight to the right page.",
    ),
    (
        ("Blocked due to unauthorized request (401)",),
        "The page asks for a sign-in, so Google can't read it. Take that off if you want it found.",
    ),
    (
        ("Blocked due to access forbidden (403)",),
        "The server turned Google away. Check that a firewall or security plugin isn't blocking it.",
    ),
    (
        ("Blocked due to other 4xx issue", "URL blocked due to other 4xx issue"),
        "The server refused Google's request. Open the page in Search Console to see what it answered.",
    ),
    (
        ("Blocked by page removal tool",),
        "Someone with access to Search Console asked for it to be hidden, which lasts about six "
        "months. Look under Removals there.",
    ),
)


def redirects(coverage: str) -> bool:
    return _bare(coverage) == _bare("Page with redirect")


def _bare(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.casefold())


_KNOWN = {_bare(name): meaning for names, meaning in _MEANINGS for name in names}


def meaning(coverage: str) -> str:
    """Empty for a reason not known here."""
    return _KNOWN.get(_bare(coverage), "")
