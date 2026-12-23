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
    "perplexity": [
        "Gutters should be cleaned twice a year, usually in spring and late autumn [1]. "
        "Homes under large trees may need cleaning three or four times a year [2]. "
        "Always use a sturdy ladder on level ground and keep three points of contact [1].",
        "Start by scooping leaves and debris out of the gutters with a gutter scoop [1]. "
        "Then flush them with a garden hose so water runs freely to the downpipe [2]. "
        "A sagging gutter that holds water needs its brackets adjusted [3].",
        "Wear gloves, because gutter edges and screws are sharp [1]. "
        "Clear blocked downpipes by running a garden hose up from the bottom [2]. "
        "Clean gutters at least twice a year to prevent water damage [1].",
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
    "claude": [
        "Cleaning gutters safely comes down to a stable ladder and a bit of patience. Set the ladder "
        "on level ground and keep three points of contact at all times. Wear gloves, scoop the "
        "debris into a bucket and flush the gutters with a garden hose when you are done.",
        "Most gutters need cleaning twice a year, in late autumn after the leaves fall and again in "
        "spring. Homes surrounded by trees may need it more often. Check the downpipes drain "
        "freely by running a garden hose into the gutter.",
        "A professional gutter cleaner is the safer choice for two-storey homes or steep roofs. "
        "If you do it yourself, never lean out from the ladder: climb down and move it instead. "
        "Gutter guards reduce how often you need to clean, but they do not remove the job.",
    ],
}

_AI_MODE = (
    "Clean your gutters at least twice a year, in spring and late autumn. "
    "Set a sturdy ladder on level ground, wear gloves and scoop out the debris with a gutter scoop. "
    "Flush the gutters with a garden hose to check that water drains to the downpipe. "
    "Clear a blocked downpipe from the bottom with the hose."
)


def _website_task(text: str) -> dict:
    result = {"items": [{"type": "chat_gpt_text", "markdown": text}]}
    return {"status_code": 20000, "cost": 0, "result": [result]}


def _llm_task(engine: answers.Engine, text: str) -> dict:
    if engine.website:
        return _website_task(text)
    return {
        "status_code": 20000,
        # Nothing was paid for these.
        "cost": 0,
        "result": [
            {
                "model_name": engine.model,
                "web_search": False,
                "money_spent": 0,
                "items": [{"type": "message", "sections": [{"type": "text", "text": text}]}],
            }
        ],
    }


def _ai_mode_task(text: str) -> dict:
    item = {"type": "ai_overview", "markdown": text, "items": [], "references": []}
    return {"status_code": 20000, "cost": 0, "result": [{"items": [item]}]}


def asked() -> answers.Asked:
    """The sample's answers, read the way the builder reads DataForSEO's.

    They go straight to the builder, never into the cache, so a real brief for
    the same keyword never finds them there.
    """
    tasks = [("ai_mode", _ai_mode_task(_AI_MODE))]
    for engine in answers.ENGINES:
        tasks += [
            (f"{engine.id}-{n}", _llm_task(engine, t)) for n, t in enumerate(_ANSWERS[engine.id], start=1)
        ]
    samples = [answers.sample_from_task(sample_id, task) for sample_id, task in tasks]
    return answers.Asked([s for s in samples if s is not None], [])
