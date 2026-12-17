"""The server reads AI search readiness from the same scorer the browser runs."""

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


def test_readiness_is_its_own_result_out_of_100():
    ready = scorer.readiness_doc(BRIEF, DOC, TITLE, DESCRIPTION)
    assert ready["score"] == 100
    assert ready["scorer"] == scorer.version()["scorer"]
    assert [c["id"] for c in ready["checks"]] == [
        "answer_first",
        "sections",
        "question_headings",
        "lists_or_tables",
        "title_and_description",
    ]
    assert sum(c["weight"] for c in ready["checks"]) == 100


def test_readiness_explains_what_is_missing():
    empty = scorer.readiness_doc(BRIEF, {"type": "doc", "content": []})
    assert empty["score"] == 0
    assert all(c["fix"] and c["gain"] == c["weight"] for c in empty["checks"])
