"""AI answers for the sample brief, written for this project.

They stand in for what AI engines answer, in the shape DataForSEO returns, so
the real builder can take facts from them. Nothing here was recorded from an
AI engine.
"""

from __future__ import annotations

from engine import answers

# Several answers per engine, as the builder asks for. Each repeats some
# claims in its own words and adds some of its own, like real answers do.
_ANSWERS: dict[str, list[str]] = {
    "chat_gpt": [
        "Cleaning gutters is simple with the right tools.\n\n"
        "1. **Set up a sturdy ladder** on firm, level ground and keep three points of contact.\n"
        "2. **Wear gloves** to protect your hands from sharp edges and debris.\n"
        "3. **Scoop out leaves and debris** with a gutter scoop, working away from the downpipe.\n"
        "4. **Flush the gutters with a garden hose** to check that water drains freely.\n\n"
        "Clean your gutters at least twice a year, in late autumn and spring.",
        "To clean gutters, start near the downpipe and scoop the debris into a bucket. "
        "Flush the gutters with a garden hose once they are clear. "
        "If water backs up, the downpipe is blocked and can be cleared from the bottom with the hose. "
        "Most homes need their gutters cleaned twice a year.",
        "Here are the steps:\n\n"
        "- Use a stable ladder and have someone hold it.\n"
        "- Wear thick gloves and safety glasses.\n"
        "- Remove leaves and twigs with a gutter scoop.\n"
        "- Rinse the gutters with a garden hose and check the downpipes drain.\n\n"
        "Gutter guards reduce how often gutters need cleaning, but they do not remove the job.",
    ],
    "gemini": [
        "**How to clean gutters**\n\n"
        "* Place your ladder on firm, level ground.\n"
        "* Put on gloves before you reach into the gutter.\n"
        "* Scoop out the debris, working away from the downpipe.\n"
        "* Flush the gutter with a garden hose to check the water drains.\n\n"
        "Gutter guards keep large leaves out, but gutters still need checking.",
        "Blocked gutters overflow and can damage fascia boards, walls and foundations. "
        "Clean them twice a year, in spring and autumn. "
        "Use a gutter scoop to remove leaves and flush the gutters with a garden hose afterwards.",
        "If you would rather stay on the ground, a telescopic gutter wand or a wet-and-dry vacuum "
        "can clear loose leaves. Packed, wet debris still needs scooping out by hand from a ladder. "
        "Two-storey homes and steep roofs are best left to a professional gutter cleaner.",
    ],
}

_AI_MODE = (
    "Clean your gutters at least twice a year, in spring and late autumn. "
    "Set a sturdy ladder on level ground, wear gloves and scoop out the debris with a gutter scoop. "
    "Flush the gutters with a garden hose to check that water drains to the downpipe. "
    "Clear a blocked downpipe from the bottom with the hose."
)


# Pages the answers cite: some of the sample's own ranking pages, written the way engines
# write addresses, and one page that does not rank.
_CITED: dict[str, list[dict]] = {
    "chat_gpt-1": [
        {
            "title": "How to clean gutters safely",
            "url": "https://www.homecare.example/how-to-clean-gutters/?utm_source=chatgpt.com",
        },
        {"title": "Ladder safety at home", "url": "https://laddersafety.example/at-home"},
    ],
    "chat_gpt-3": [
        {
            "title": "Cleaning gutters: a complete guide",
            "url": "https://roofandgutter.example/guides/cleaning-gutters#how-often",
        },
    ],
    "gemini-3": [
        {
            "title": "How to clean gutters without a ladder",
            "url": "https://weekendjobs.example/clean-gutters-without-a-ladder",
        },
    ],
    "ai_mode": [
        {
            "title": "How to clean gutters safely",
            "url": "https://www.homecare.example/how-to-clean-gutters/?utm_source=google",
        },
        {
            "title": "Cleaning gutters: a complete guide",
            "url": "https://roofandgutter.example/guides/cleaning-gutters#how-often",
        },
    ],
}


def _website_task(engine: answers.Engine, n: int, text: str) -> dict:
    result = {
        "items": [{"type": f"{engine.id}_text", "markdown": text}],
        "sources": _CITED.get(f"{engine.id}-{n}", []),
    }
    # Nothing was paid for these.
    return {"status_code": 20000, "cost": 0, "result": [result]}


def _ai_mode_task(text: str) -> dict:
    item = {"type": "ai_overview", "markdown": text, "items": [], "references": _CITED["ai_mode"]}
    return {"status_code": 20000, "cost": 0, "result": [{"items": [item]}]}


def asked() -> answers.Asked:
    """The sample's answers, read the way the builder reads DataForSEO's.

    They go straight to the builder, never into the cache, so a real brief for
    the same keyword never finds them there.
    """
    tasks = [("ai_mode", _ai_mode_task(_AI_MODE))]
    for engine in answers.ENGINES:
        tasks += [
            (f"{engine.id}-{n}", _website_task(engine, n, t))
            for n, t in enumerate(_ANSWERS[engine.id], start=1)
        ]
    samples = [answers.sample_from_task(sample_id, task) for sample_id, task in tasks]
    return answers.Asked([s for s in samples if s is not None], [])
