"""Small invented pages on one topic, for tests that need a corpus."""

from engine.extract import Page

_BODIES = [
    "A sourdough starter is flour and water. Feed the sourdough starter daily and discard half. "
    "Keep it at room temperature in a clean jar. Wild yeast makes bubbles. People need time.",
    "Your sourdough starter needs whole wheat flour. Discard some starter before feeding. "
    "Room temperature water works. Wild yeast and bacteria make it rise. People need things.",
    "Making a sourdough starter takes a week. Feed it flour, discard the rest, and watch for bubbles. "
    "A jar at room temperature is fine. Wild yeast does the work. Whole wheat flour helps.",
    "The sourdough starter doubles in size after feeding. Discard, then add whole wheat flour. "
    "Wild yeast likes room temperature. Use a jar. Bubbles mean it is alive. Acme Bakery sells jars.",
]


_FILLER = [
    "It is a good idea to take your time, because there is no need to hurry.",
    "Most people find that things work out well in the end.",
    "If something does not look right at first, you can always try again later.",
    "There are many ways to go about it, and none of them is wrong.",
    "Some of us like to plan ahead, while others would rather see what happens.",
    "You do not have to get everything right, and nobody will mind if you do not.",
    "What matters most is that you keep going and do not give up too soon.",
    "Over the years we have seen all kinds of results, both large and small.",
    "When in doubt, ask someone who has done it before and listen to what they say.",
    "It can be hard to know where to begin, but any place will do.",
    "After a while it becomes second nature and you will not think about it much.",
    "Nothing here is difficult, though it may seem so until you have tried it once.",
    "Every home is different, so what works for one may not work for another.",
    "In the end, the only way to learn is to do it yourself and see.",
    "Remember that even the experts were once new to all of this.",
    "Above all, enjoy it, since there is little point in doing it otherwise.",
    "Come back to these notes whenever you feel unsure about what to do next.",
]


def pages() -> list[Page]:
    out = []
    for i, body in enumerate(_BODIES):
        blocks = [
            {"type": "h1", "text": "How to make a sourdough starter"},
            {"type": "h2", "text": "Feeding and discard"},
        ]
        # Real pages come back to their topic words; say everything three times.
        blocks += [{"type": "p", "text": s.strip() + "."} for s in body.split(". ") if s.strip()] * 3
        # Everyday prose, so topic words are a realistic share of each page,
        # in different amounts so pages differ in length.
        blocks += [{"type": "p", "text": line} for line in _FILLER[: 15 + i]]
        out.append(Page(title="How to make a sourdough starter", blocks=blocks))
    return out


URLS = [f"https://site{i}.example/starter" for i in range(4)]


def pages_from(bodies: list[str], headings: list[str] | None = None) -> list[Page]:
    """One invented page per body, padded with the same everyday filler."""
    out = []
    for i, body in enumerate(bodies):
        blocks = [{"type": "h2", "text": headings[i]}] if headings else []
        blocks.append({"type": "p", "text": body})
        blocks += [{"type": "p", "text": t} for t in _FILLER]
        out.append(Page(title="A page", blocks=blocks))
    return out
