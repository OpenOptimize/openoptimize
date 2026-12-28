"""Sets of invented ranking pages, each built with different options, to hold term selection still.

`built` gives the brief for one of them. `fixtures/chosen-terms.json` holds what each gave before
the builder kept the words it dropped (decision 0095)."""

from __future__ import annotations

import re

import httpx

from briefs import sample, sample_answers
from engine import build as build_mod
from engine import cache, fetch, nlp

from . import test_nlp
from .pages import URLS, pages, pages_from

SOLAR = "solar panel cleaning"
# Written for these tests. They repeat what makes a word drop: a site's own name, a town, everyday
# words, pieces of longer names, joined phrases, and phrases only one or two pages use.
SOLAR_BODIES = [
    "Solar panel cleaning keeps the output of a rooftop system high. Dust, pollen and bird droppings "
    "settle on the glass and block sunlight. Use a soft brush, a bucket of water and a garden hose. "
    "Never use a pressure washer, because the water pressure can crack the tempered glass. A squeegee "
    "removes streaks. Many homes in Brisbane need solar panel cleaning twice a year. Check the inverter "
    "display before and after. The feed-in tariff rewards a clean array. Sunbright quotes a fixed price "
    "for each job. A dirty panel can lose a fifth of its output. Switch the inverter off first.",
    "How often do you need solar panel cleaning? Bird droppings and lichen are the worst. Rain removes "
    "loose dust but not bird droppings. A soft brush on an extension pole lets you work from the ground. "
    "Deionised water leaves no streaks on the glass. Sunbright and other cleaners in Brisbane use "
    "deionised water. Check the panel frame and the mounting rails for corrosion. A damaged cable is a "
    "job for a licensed electrician. Turn the inverter off, then hose the panels early in the morning. "
    "Good cleaners carry insurance and a safety harness.",
    "The cost of solar panel cleaning depends on the roof pitch, the number of panels and access. Most "
    "cleaners charge for each panel. A safety harness is needed on a steep roof. Lichen takes longer to "
    "remove than dust. A soft brush and deionised water protect the anti-reflective coating. A pressure "
    "washer voids the panel warranty. Ask for a written quote. In Brisbane the price is a little higher "
    "after storm season. Sunbright offers a yearly plan. Check your inverter app for a drop in output.",
    "Can you do solar panel cleaning yourself? Yes, if the roof is low and dry. Start with a bucket of "
    "water, a soft brush and a squeegee. Rinse the glass with a garden hose. Hard water leaves mineral "
    "deposits, so deionised water is best. Do not walk on the panels: microcracks cut the output and are "
    "hard to see. Pigeon mesh stops birds nesting under the array. Brisbane homes near main roads collect "
    "more dust. The best time is a cool morning. Check the panel warranty first.",
    "Solar panel cleaning services remove lichen, dust and bird droppings. A cleaner should have a safety "
    "harness, insurance and a water fed pole. The water fed pole sends deionised water through a soft "
    "brush. Thermal imaging finds a faulty panel or a hot spot. Pigeon mesh keeps nesting birds out. The "
    "inverter records the output each day, so compare a sunny day before and after. Ask Sunbright about "
    "gutter cleaning at the same time. A clean rooftop system lasts longer.",
    "Does solar panel cleaning pay for itself? In a dusty area the output can fall by a tenth in months. "
    "Near the coast, salt spray builds up on the glass. A cup of vinegar in a bucket of water shifts salt "
    "spray. Rinse well. A soft brush will not scratch the glass, but a scourer will. The panel warranty "
    "may ask for a cleaning record. Compare the quote with the value of the lost output. A pressure "
    "washer is never worth the risk. Thermal imaging costs extra.",
    "Safety comes first with solar panel cleaning. Wear a safety harness and non-slip shoes, and work with "
    "another person. Turn off the inverter and the isolator switch. Wait until the glass is cool: cold "
    "water on hot glass can crack it. Use a soft brush with an extension pole. Bird droppings soften after "
    "a soak. Lichen needs a soft scraper. Hard water stains the glass, so finish with a squeegee. The "
    "isolator switch sits near the roof edge or the inverter.",
    "A yearly solar panel cleaning plan suits most homes. Dust, pollen and bird droppings build up slowly, "
    "so a small drop in output is easy to miss. The inverter app shows the output by the hour. Cleaners "
    "bring a water fed pole and deionised water, and check the mounting rails and the panel frame. Trees "
    "drop leaves and sap. Trim them back. Ask what the price includes, whether the cleaner holds insurance, "
    "and whether the plan covers pigeon mesh.",
]
SOLAR_URLS = [
    "https://sunbright.example/cleaning",
    *(f"https://solar{i}.example/p" for i in range(1, len(SOLAR_BODIES))),
]
# What the made-up Google recognises in them.
SOLAR_KNOWN = {
    "inverter": ("CONSUMER_GOOD", False),
    "lichen": ("OTHER", False),
    "glass": ("OTHER", False),
    "output": ("OTHER", False),
    "brisbane": ("LOCATION", True),
    "sunbright": ("ORGANIZATION", True),
    "mesh": ("OTHER", False),
    "squeegee": ("CONSUMER_GOOD", False),
}

#: Each set: which pages, and what `build` is asked for.
SETS: dict[str, dict] = {
    "sourdough": {"pages": "sourdough"},
    "rye": {"pages": "rye"},
    "rye with Google": {"pages": "rye", "google": True},
    "gutters": {"pages": "gutters"},
    "gutters, few terms": {"pages": "gutters", "term_limit": 5},
    "solar": {"pages": "solar"},
    "solar with Google": {"pages": "solar", "google": True},
    "solar, few terms, some asked for and left out": {
        "pages": "solar",
        "term_limit": 6,
        "add": ["bucket of water", "heat pump", "price"],
        "off": ["soft brush", "never a term"],
    },
    "solar, a long keyword": {"pages": "solar", "keyword": "cost of cleaning solar panels on a roof"},
}


def _solar_reply(text: str) -> dict:
    found = []
    for name, (kind, proper) in SOLAR_KNOWN.items():
        if said := re.findall(rf"\b{name}s?\b", text, re.IGNORECASE):
            found.append(test_nlp._entity(said[0], kind, 0.2, said, proper))
    return {"entities": found, "language": "en"}


def built(name: str, monkeypatch, **more) -> dict:
    """The brief for one set. `more` adds to what `build` is asked for."""
    asked = {**SETS[name], **more}
    which, google = asked.pop("pages"), asked.pop("google", False)
    if which == "gutters":
        # Through the real extractor, as the sample brief is.
        for address, title, opening, sections in sample._PAGES:
            html = sample._html(title, opening, sections)
            cache.put("page", address, {"html": html, "via": "sample", "error": None})
        return build_mod.build(
            asked.pop("keyword", sample.KEYWORD),
            urls=sample.URLS,
            given_answers=sample_answers.asked(),
            use_google=False,
            **asked,
        )
    keyword, urls, made, reply = {
        "sourdough": ("how to make sourdough starter", URLS, pages(), None),
        "rye": (test_nlp.KEYWORD, URLS, pages_from(test_nlp.BODIES), test_nlp.reply_for),
        "solar": (SOLAR, SOLAR_URLS, pages_from(SOLAR_BODIES), _solar_reply),
    }[which]
    by_url = dict(zip(urls, made, strict=True))
    monkeypatch.setattr(build_mod, "MIN_WORDS", 20)
    monkeypatch.setattr(
        build_mod, "fetch", lambda url, usable=None, **_: fetch.Fetched(url, "<html>" + url, "direct", None)
    )
    monkeypatch.setattr(build_mod, "extract", lambda html, url=None: by_url[html.removeprefix("<html>")])
    monkeypatch.setattr(nlp, "RETRY_AFTER", 0)
    if google:
        monkeypatch.setenv("GOOGLE_LANGUAGE_API_KEY", test_nlp.KEY)
        fake = test_nlp.FakeGoogle(lambda text, n: httpx.Response(200, json=reply(text)))
        monkeypatch.setattr(httpx, "post", fake)
    return build_mod.build(asked.pop("keyword", keyword), urls=urls, **asked)
