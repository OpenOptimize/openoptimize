# ruff: noqa: F811 - fixtures of another file
"""Visits from AI tools' answers (docs/decisions/0145). Everything here is made up."""

from __future__ import annotations

import pytest

from analytics.ai_tools import OTHER, tool_of
from analytics.models import AnalyticsPart, Kind

from .test_analytics_screen import HOST, Held, get, sessions, site, table  # noqa: F401

pytestmark = [pytest.mark.django_db, pytest.mark.no_lock_order_check]


@pytest.mark.parametrize(
    ("source", "medium", "tool"),
    [
        ("chatgpt.com", "referral", "ChatGPT"),
        ("chatgpt.com", "(not set)", "ChatGPT"),
        ("ChatGPT.com ", "ai-assistant", "ChatGPT"),
        ("chatgpt", "", "ChatGPT"),
        ("www.perplexity.ai", "referral", "Perplexity"),
        ("gemini.google.com", "referral", "Gemini"),
        ("claude.ai", "referral", "Claude"),
        ("copilot.microsoft.com", "referral", "Copilot"),
        ("new.example", "ai-assistant", OTHER),
        # Not an answer, or not an AI tool.
        ("chatgpt.com", "cpc", None),
        ("google", "organic", None),
        ("bing", "organic", None),
        ("gemini", "email", None),
        ("notchatgpt.com", "referral", None),
        ("chatgpt.com.example.net", "referral", None),
        ("blog.perplexity", "referral", None),
        ("thankyou.com", "referral", None),
        ("", "", None),
    ],
)
def test_which_sources_are_ai_tools(source, medium, tool):
    assert tool_of(source, medium) == tool


@pytest.fixture
def answers(site) -> Held:
    held = Held(site)
    held.visit(5, "/guide", source=("google", "organic"), sessions=50)
    held.visit(5, "/guide", source=("chatgpt.com", "referral"), sessions=4, key_events=1)
    held.visit(6, "/other", source=("chat.openai.com", "referral"), sessions=3)
    held.visit(6, "/guide", source=("chatgpt.com", "cpc"), sessions=20)
    held.visit(6, "/guide", source=("www.perplexity.ai", "referral"), sessions=2)
    held.visit(40, "/guide", source=("chatgpt.com", "referral"), sessions=1)
    return held


def test_each_tool_has_the_visits_of_all_its_addresses(owner, site, answers):
    said = table(owner, site, "ai")
    assert sessions(said) == {"ChatGPT": 7, "Perplexity": 2} and said["whole"] == 9
    assert said["rows"][0]["before"]["sessions"] == 1 and said["rows"][1]["before"]["sessions"] == 0


def test_the_screen_narrows_to_one_tool_or_all_of_them(owner, site, answers):
    every = get(owner, site, cut="ai")
    assert every["lists"] == ["ai", "pages", "dates"] and every["chart"]["now"]["sessions"] == 9
    assert sessions(table(owner, site, "pages", cut="ai")) == {f"{HOST}/guide": 6, f"{HOST}/other": 3}
    one = get(owner, site, cut="ai", value="ChatGPT")
    assert one["lists"] == ["pages", "dates"] and one["chart"]["now"]["sessions"] == 7
    get(owner, site, "/table", 400, by="ai", cut="ai", value="ChatGPT")
    assert get(owner, site, cut="ai", value="No such")["chart"]["now"]["sessions"] == 0


def test_none_is_none_and_never_held_is_unknown(owner, site):
    Held(site).visit(5)
    said = table(owner, site, "ai")
    assert said["rows"] == [] and not said["absent"]
    AnalyticsPart.objects.filter(kind=Kind.SOURCE).delete()
    assert table(owner, site, "ai")["absent"]
    assert get(owner, site, cut="ai")["chart"]["now"]["sessions"] is None


def test_the_download_has_the_tools(owner, site, answers):
    text = owner.get(f"/api/sites/{site}/visits.csv", {"by": "ai"}).content.decode("utf-8-sig")
    assert text.splitlines()[0].startswith("AI tool,Sessions") and "\r\nChatGPT,7," in text
