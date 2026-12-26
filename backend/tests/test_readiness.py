"""The server reads the AI search tips from the same scorer the browser runs."""

from engine import scorer


def _para(text: str) -> dict:
    return {"type": "paragraph", "content": [{"type": "text", "text": text}]}


def _heading(level: int, text: str) -> dict:
    return {"type": "heading", "attrs": {"level": level}, "content": [{"type": "text", "text": text}]}


BRIEF = {"checks": [], "locale": {"country": "AU", "language": "en", "device": "desktop"}}
DOC = {
    "type": "doc",
    "content": [
        _heading(1, "How to make a sourdough starter"),
        _para("A sourdough starter is flour and water left to ferment until wild yeast makes it rise."),
        _heading(2, "What do you need?"),
        {"type": "bulletList", "content": [{"type": "listItem", "content": [_para("Flour")]}]},
        _heading(2, "Feeding"),
        _para("Feed it every day."),
    ],
}
TITLE = "How to make a sourdough starter in a week"
DESCRIPTION = "Make a sourdough starter from flour and water in about a week. " + "x" * 70


def test_readiness_is_advice_with_no_number():
    ready = scorer.readiness_doc(BRIEF, DOC, TITLE, DESCRIPTION)
    assert sorted(ready) == ["checks", "scorer"]
    assert all(c["pass"] for c in ready["checks"])
    assert ready["scorer"] == scorer.version()["scorer"]
    assert [c["id"] for c in ready["checks"]] == [
        "lists_or_tables",
        "long_paragraphs",
        "vague_claims",
        "question_headings",
        "heading_order",
        "title_and_description",
    ]


def test_readiness_explains_what_is_missing():
    empty = scorer.readiness_doc(BRIEF, {"type": "doc", "content": []})
    open_tips = {c["id"] for c in empty["checks"] if c["fix"] and not c["pass"]}
    assert open_tips == {"lists_or_tables", "question_headings", "title_and_description"}
