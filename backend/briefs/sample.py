"""A sample brief and draft that need no keys and no network.

The pages below were written for this project. They stand in for search
results, so the real brief builder can run on them: nothing here is recorded
from a search provider or copied from a real site.
"""

from __future__ import annotations

from html import escape

from django.db import transaction

from accounts.models import User, Workspace, hold_workspace
from engine import build as engine_build
from engine import cache, scorer

from . import sample_answers
from .models import Brief, Draft

KEYWORD = "how to clean gutters"
TITLE = "Sample: how to clean gutters"

# (address, title, opening paragraph, [(subheading, [paragraphs])])
_PAGES: list[tuple[str, str, str, list[tuple[str, list[str]]]]] = [
    (
        "https://homecare.example/how-to-clean-gutters",
        "How to clean gutters safely",
        "Cleaning gutters is a job most homes need twice a year. Leaves, twigs and dirt collect in the "
        "gutters and block the downpipes, and when that happens rainwater spills over the edge and runs "
        "down the walls. This guide covers how to clean gutters safely with tools you probably own.",
        [
            (
                "What you need",
                [
                    "You need a sturdy ladder, thick gloves, a gutter scoop or a small garden trowel, a "
                    "bucket and a garden hose. Safety glasses are worth wearing because debris tends to "
                    "flick up as you work. A ladder stabiliser stops the ladder resting on the gutter.",
                    "Check the ladder before you climb. Stand it on firm, level ground and keep three "
                    "points of contact at all times. If the roof is steep or the house has two storeys, "
                    "hire a professional gutter cleaning service instead.",
                ],
            ),
            (
                "Step by step",
                [
                    "Start near a downpipe and work away from it. Scoop out the leaves and debris and "
                    "drop them into the bucket. Do not push debris into the downpipe, because that is how "
                    "a blockage starts.",
                    "When the gutters are clear, flush them with the garden hose. Water should run "
                    "freely to the downpipe. If it pools, the gutter may be sagging and the brackets "
                    "need adjusting. If water backs up, the downpipe is blocked and needs clearing from "
                    "the bottom with the hose or a plumber's snake.",
                ],
            ),
            (
                "How often to clean gutters",
                [
                    "Clean gutters in late autumn after the leaves have dropped and again in spring. "
                    "Homes under large trees may need gutter cleaning three or four times a year. Gutter "
                    "guards reduce the work but do not remove it.",
                ],
            ),
        ],
    ),
    (
        "https://roofandgutter.example/guides/cleaning-gutters",
        "Cleaning gutters: a complete guide",
        "Blocked gutters cause more water damage than most people expect. When gutters overflow, water "
        "soaks the fascia boards, stains the walls and can reach the foundations. Regular gutter cleaning "
        "prevents all of it, and it takes an hour or two for an average single storey house.",
        [
            (
                "Signs your gutters need cleaning",
                [
                    "Look for water spilling over the edge when it rains, plants growing in the gutters, "
                    "sagging sections, or stains on the fascia. Birds and pests around the roof line are "
                    "another sign that debris has built up.",
                ],
            ),
            (
                "Tools for cleaning gutters",
                [
                    "A ladder, gloves and a gutter scoop are the basics. A garden hose with a spray "
                    "nozzle flushes the fine dirt. Some people use a leaf blower or a wet and dry vacuum "
                    "with a gutter attachment, which lets you clean gutters from the ground.",
                    "A pressure washer clears stubborn dirt quickly, but it can loosen brackets and "
                    "force water under the roof tiles. Use a low setting and aim along the gutter.",
                ],
            ),
            (
                "Clearing blocked downpipes",
                [
                    "Downpipes block where they bend. Feed the garden hose up from the bottom and turn "
                    "the water on full. If the blockage does not move, use a plumber's snake. Fit a leaf "
                    "guard over the top of each downpipe once it is clear.",
                ],
            ),
            (
                "Ladder safety",
                [
                    "Most gutter cleaning injuries are falls from a ladder. Never lean out to reach "
                    "further. Climb down and move the ladder instead, and have someone hold it steady.",
                ],
            ),
        ],
    ),
    (
        "https://weekendjobs.example/clean-gutters-without-a-ladder",
        "How to clean gutters without a ladder",
        "You do not always need a ladder to clean gutters. If you are not comfortable working at height, "
        "there are tools that let you clear leaves and debris from the ground. They work best on single "
        "storey homes with gutters that are cleaned regularly.",
        [
            (
                "Gutter cleaning tools that work from the ground",
                [
                    "A telescopic gutter cleaning wand connects to a garden hose and has a curved end "
                    "that sprays into the gutter. It moves loose leaves but struggles with wet, packed "
                    "debris.",
                    "A wet and dry vacuum with extension tubes sucks debris out of the gutters. A leaf "
                    "blower with a gutter kit does the same job by blowing, and makes more mess. Both "
                    "are faster than a scoop on dry leaves.",
                ],
            ),
            (
                "When you still need a ladder",
                [
                    "If the gutters have not been cleaned for years, the debris turns to sludge and "
                    "needs scooping out by hand. Blocked downpipes and sagging gutters also need a "
                    "close look. Wear gloves, use a ladder stabiliser and work with a helper.",
                ],
            ),
            (
                "Do gutter guards help?",
                [
                    "Gutter guards keep large leaves out, so gutters need cleaning less often. Fine "
                    "debris still gets through, and the guards themselves need brushing off. Expect to "
                    "check the gutters once a year instead of twice a year.",
                ],
            ),
            (
                "What it costs to hire someone",
                [
                    "A professional gutter cleaning service for a single storey house usually costs "
                    "less than a new ladder. Two storey homes and steep roofs cost more because of the "
                    "safety equipment involved. Ask whether the price includes clearing the downpipes.",
                ],
            ),
        ],
    ),
    (
        "https://seasonalhome.example/autumn/gutter-cleaning-checklist",
        "Gutter cleaning checklist for autumn",
        "Autumn is when gutters fill fastest. A short checklist makes gutter cleaning quicker and stops "
        "you climbing the ladder more often than you need to. Set aside a dry afternoon, because wet "
        "leaves are heavier and the roof is slippery.",
        [
            (
                "Before you start",
                [
                    "Check the weather, tell someone what you are doing and inspect the ladder. Put on "
                    "gloves and safety glasses. Lay a tarp on the ground to catch debris, or hang a "
                    "bucket from the ladder with a hook.",
                ],
            ),
            (
                "The checklist",
                [
                    "Remove leaves and twigs by hand or with a gutter scoop, working away from the "
                    "downpipe. Flush the gutters with a garden hose and watch how the water drains. "
                    "Clear any blocked downpipes from the bottom.",
                    "Check the brackets and tighten loose screws. Look for rust, holes and leaking "
                    "joints, and seal small leaks with gutter sealant once the gutter is dry. Make sure "
                    "the gutters still slope towards the downpipes.",
                ],
            ),
            (
                "After cleaning",
                [
                    "Put the debris in the compost or green waste bin. Rinse the tools and note the "
                    "date, so you know when the gutters were last cleaned. If you found a lot of "
                    "debris, trim overhanging branches or think about fitting gutter guards.",
                ],
            ),
            (
                "Bushfire season",
                [
                    "In bushfire areas, dry leaves in gutters are a fire risk. Clean gutters before "
                    "summer as well as in autumn, and keep the roof clear of debris.",
                ],
            ),
        ],
    ),
    (
        "https://renovatorsnotes.example/gutters/maintenance",
        "Gutter maintenance: cleaning, repairs and guards",
        "Gutters last for decades when they are looked after. Cleaning is the main job, but small "
        "repairs done at the same time save a costly replacement later. Here is what to check each time "
        "you clean the gutters.",
        [
            (
                "Clean the gutters first",
                [
                    "Clear leaves and debris with a gutter scoop, then flush with a garden hose. You "
                    "cannot see rust or leaks under a layer of dirt. Wear gloves, because gutter edges "
                    "and screws are sharp.",
                ],
            ),
            (
                "Fix sagging gutters",
                [
                    "Sagging gutters hold water and collect more debris. Replace bent brackets and add "
                    "extra ones where the gap is wide. The gutter should fall gently towards the "
                    "downpipe so water does not pool.",
                ],
            ),
            (
                "Seal leaks and treat rust",
                [
                    "Leaking joints are fixed with gutter sealant. Small rust spots can be sanded, "
                    "primed and painted. A gutter with holes along its length is cheaper to replace "
                    "than to patch.",
                ],
            ),
            (
                "Choose gutter guards",
                [
                    "Mesh gutter guards suit most roofs and keep out leaves and pests. Foam inserts are "
                    "cheap but clog with fine debris. Whatever you fit, the gutters and downpipes still "
                    "need checking twice a year, and cleaning when water stops flowing freely.",
                    "Check the spaces around roof valleys and corners after heavy rain. Leaves often "
                    "collect there even when the straight runs are clear. If water spills over a guard, "
                    "lift it and check whether debris is blocking the outlet beneath it.",
                ],
            ),
        ],
    ),
]

URLS = [page[0] for page in _PAGES]


def _html(title: str, opening: str, sections: list[tuple[str, list[str]]]) -> str:
    body = [f"<h1>{escape(title)}</h1>", f"<p>{escape(opening)}</p>"]
    for heading, paragraphs in sections:
        body.append(f"<h2>{escape(heading)}</h2>")
        body += [f"<p>{escape(p)}</p>" for p in paragraphs]
    head = f"<head><title>{escape(title)}</title></head>"
    return f"<html>{head}<body><article>{''.join(body)}</article></body></html>"


def _text(text: str) -> dict:
    return {"type": "text", "text": text}


def _heading(level: int, text: str) -> dict:
    return {"type": "heading", "attrs": {"level": level}, "content": [_text(text)]}


def _paragraph(text: str) -> dict:
    return {"type": "paragraph", "content": [_text(text)]}


# A draft that is deliberately half done, so the score and next actions have something to say.
# Short of both length guides, so the sample shows the checks working.
SEO_TITLE = "How to clean gutters"
DESCRIPTION = "Clear leaves and debris from your gutters safely."

DOC = {
    "type": "doc",
    "content": [
        _heading(1, "How to clean gutters"),
        _paragraph(
            "Gutters fill with leaves and debris over the year. Clean gutters carry rainwater to the "
            "downpipes, and blocked ones send it down your walls instead."
        ),
        _heading(2, "What you need"),
        _paragraph(
            "Set up a ladder on level ground, put on gloves and take a bucket up with you. A gutter "
            "scoop makes the job quicker."
        ),
        _heading(2, "Clearing the gutters"),
        _paragraph("Work away from the downpipe and scoop the debris into the bucket."),
    ],
}


def _bullets(*items: str) -> dict:
    return {
        "type": "bulletList",
        "content": [{"type": "listItem", "content": [_paragraph(i)]} for i in items],
    }


# What an editor would tell the writer. It sits beside the draft and is never scored.
WRITER_BRIEF = {
    "type": "doc",
    "content": [
        _paragraph("Audience: home owners doing the job themselves for the first time."),
        _paragraph("Angle: safety first, then speed. Keep it practical and plain."),
        _bullets(
            "Cover ladder safety before any cleaning steps.",
            "Explain how often to clean, by season.",
            "Link to our gutter guard guide.",
        ),
        _paragraph("Due Friday. Around 1,500 words."),
    ],
}


def install(workspace: Workspace, user: User | None = None, *, replace: bool = False) -> tuple[Brief, bool]:
    """Add the sample brief to a workspace. Returns it and whether it was made just now.

    With `replace`, a sample already there is deleted and the new one added in one transaction,
    so a build that fails leaves the old sample in place."""
    existing = Brief.objects.in_workspace(workspace).filter(keyword=KEYWORD, title=TITLE).first()
    if existing is not None and not replace:
        return existing, False
    # The builder reads pages through the cache, so putting them there keeps it off the network.
    for address, title, opening, sections in _PAGES:
        cache.put("page", address, {"html": _html(title, opening, sections), "via": "sample", "error": None})
    fresh = Workspace.objects.get(id=workspace.id)
    # The sample's own answers: it never asks an engine or Google, even with keys set.
    data = engine_build.build(
        KEYWORD,
        urls=URLS,
        weights=fresh.score_weights(),
        given_answers=sample_answers.asked(),
        use_google=False,
    )
    result = scorer.score_doc(data, DOC, SEO_TITLE, DESCRIPTION)
    with transaction.atomic():
        # The workspace first (decision 0040, rule 1): a delete running now must not meet these
        # rows' commit-time locks after it holds the workspace.
        if not hold_workspace(workspace.id):
            raise Workspace.DoesNotExist
        if existing is not None:
            # The locked delete `load_seed --clear` uses, for the sample alone, so a save or
            # rebuild running now either finishes first or finds the brief gone (decision 0040).
            from . import seed

            old = Brief.objects.in_workspace(workspace).filter(keyword=KEYWORD, title=TITLE)
            seed._clear(workspace, only=list(old.values_list("id", flat=True)))
        brief = Brief.objects.create(
            workspace=workspace,
            keyword=KEYWORD,
            title=TITLE,
            country="AU",
            status=Brief.Status.READY,
            data=data,
            builder=data.get("builder", ""),
            writer_brief=WRITER_BRIEF,
            created_by=user,
        )
        Draft.objects.create(
            workspace=workspace,
            brief=brief,
            doc=DOC,
            seo_title=SEO_TITLE,
            description=DESCRIPTION,
            revision=1,
            score=result["score"],
            words=result["words"],
            scorer=result["scorer"],
        )
    return brief, True
