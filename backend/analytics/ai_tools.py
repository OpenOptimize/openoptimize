"""Which visits came from an AI tool's answer, by a list kept as data. See docs/decisions/0145.

To add a tool, add a line. Nothing is stored with the figures, so a new line counts for every day
already imported.
"""

from __future__ import annotations

import re

from django.db.models import Q

# Each tool, the websites its links are followed from, and names it is only ever called by. A subdomain
# counts too. A name that is also a common word or another company's, such as "gemini", isn't here.
TOOLS: dict[str, tuple[str, ...]] = {
    "ChatGPT": ("chatgpt.com", "chat.openai.com", "chatgpt"),
    "Perplexity": ("perplexity.ai", "perplexity"),
    "Gemini": ("gemini.google.com", "bard.google.com"),
    "Claude": ("claude.ai",),
    "Copilot": ("copilot.microsoft.com", "copilot.com", "copilot.cloud.microsoft", "edgeservices.bing.com"),
    "Grok": ("grok.com", "x.ai"),
    "Meta AI": ("meta.ai",),
    "DeepSeek": ("deepseek.com",),
    "Mistral": ("chat.mistral.ai",),
    "Duck.ai": ("duck.ai",),
    "You.com": ("you.com",),
    "Poe": ("poe.com",),
    "Phind": ("phind.com",),
    "NotebookLM": ("notebooklm.google.com", "notebooklm.google"),
    "Qwen": ("chat.qwen.ai", "chat.qwenlm.ai"),
    "Kimi": ("kimi.com", "kimi.moonshot.cn"),
}
# What Google Analytics calls visits from AI assistants it knows and this list may not.
# https://support.google.com/analytics/answer/9756891
MEDIUM = "ai-assistant"
OTHER = "Other AI tools"
# An ad isn't an answer. This is how Google Analytics tells one by its medium.
_PAID = re.compile(r"(.*cp.*|ppc|retargeting|paid.*)", re.IGNORECASE)

_TOOL_OF = {name: tool for tool, names in TOOLS.items() for name in names}


def tool_of(source: str, medium: str) -> str | None:
    """The AI tool a visit's source is, or None."""
    if _PAID.fullmatch(medium.strip()):
        return None
    labels = source.strip().lower().rstrip("/").split(".")
    for n in range(len(labels)):
        found = _TOOL_OF.get(".".join(labels[n:]))
        # "chatgpt" is a name on its own, not the end of an address.
        if found and (n == 0 or len(labels) - n > 1):
            return found
    return OTHER if medium.strip().lower() == MEDIUM else None


def maybe() -> Q:
    """The sources worth asking `tool_of` about, for a query."""
    names = "|".join(re.escape(name) for name in _TOOL_OF)
    return Q(source__iregex=rf"(^|\.)({names})/?\s*$") | Q(medium__iexact=MEDIUM)
