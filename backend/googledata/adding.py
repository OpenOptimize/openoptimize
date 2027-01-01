"""Adding sites, from a Search Console property or from any address. See docs/decisions/0096."""

from __future__ import annotations

import contextlib
import re
from collections import Counter
from collections.abc import Iterable
from datetime import timedelta
from urllib.parse import urlsplit

from accounts.models import Workspace
from engine.serp import LOCATIONS
from sites.models import Site

from . import connections, console, google, properties

# How far back to look for where the clicks come from and which folders get them.
LOOK_BACK = timedelta(days=90)
# How Google writes the countries a site can be written for.
COUNTRIES = {
    "aus": "AU",
    "usa": "US",
    "gbr": "GB",
    "can": "CA",
    "nzl": "NZ",
    "irl": "IE",
    "sgp": "SG",
    "zaf": "ZA",
    "ind": "IN",
}
# /au/, /en-au/ and /au-en/ are all Australia.
FOLDER = re.compile(r"/(?:en[-_])?([a-z]{2})(?:[-_]en)?/", re.IGNORECASE)
# Endings that take two labels, so example.com.au is called Example and not Com.
SECOND_LEVEL = {"com", "co", "net", "org", "gov", "edu", "ac", "govt", "asn", "id"}


def country_of(path: str) -> str | None:
    """The country a path's first folder is for, if it is for one."""
    found = FOLDER.match(path)
    code = found[1].upper() if found else ""
    code = "GB" if code == "UK" else code
    return code if code in LOCATIONS else None


def named(host: str) -> str:
    """What to call a website until someone says otherwise: the word before its ending."""
    labels = host.split(".")[:-1] or [host]
    if len(labels) > 1 and labels[-1] in SECOND_LEVEL:
        labels.pop()
    return labels[-1].replace("-", " ").title()


def twin(host: str) -> str:
    """The same website with or without www."""
    return host.removeprefix("www.") if host.startswith("www.") else f"www.{host}"


def scopes_for(home: str) -> list[dict]:
    """What a new site covers: its address and everything under it, with www and without, as one
    usually sends people to the other. A subdomain has no such twin."""
    parts = urlsplit(home)
    host, path = parts.hostname or "", parts.path or "/"
    bare = host.removeprefix("www.")
    ending = 2 if len(bare.split(".")) > 2 and bare.split(".")[-2] in SECOND_LEVEL else 1
    hosts = [host] if len(bare.split(".")) > ending + 1 else [host, twin(host)]
    return [{"host": h, "path": path, "kind": "include"} for h in hosts]


def _home(site_url: str) -> str:
    domain = properties.domain_of(site_url)
    return f"https://{domain}/" if domain else site_url


def describe(workspace: Workspace, user_id, site_url: str) -> dict:
    """What a property says about a site made from it: its address, main country and any
    country folders. Asks Google, and says less when Google doesn't answer."""
    home = _home(site_url)
    try:
        by_country, by_page = _ask(workspace, site_url)
    except google.GoogleError:
        by_country, by_page = [], []
    properties.still_allowed(workspace, user_id)

    hosts: Counter = Counter()
    for row in by_page:
        hosts[urlsplit(row.keys[0]).netloc] += row.clicks
    if hosts and properties.domain_of(site_url):
        # A domain holds every subdomain, and a site is one of them: the one with the most clicks.
        home = f"https://{max(sorted(hosts), key=lambda h: hosts[h])}/"
    host = urlsplit(home).netloc
    folders: dict[str, dict] = {}
    if urlsplit(home).path == "/":
        for row in sorted(by_page, key=lambda r: (-r.clicks, r.keys[0])):
            parts = urlsplit(row.keys[0])
            country = country_of(parts.path)
            if parts.netloc == host and country:
                folder = f"/{parts.path.split('/')[1]}/"
                folders.setdefault(country, {"path": folder, "country": country, "clicks": 0})
                folders[country]["clicks"] += row.clicks
    country = next((COUNTRIES[r.keys[0]] for r in _most_first(by_country) if r.keys[0] in COUNTRIES), None)
    name = named(urlsplit(home).hostname or "")
    return {
        "home": home,
        "name": name,
        "country": country_of(urlsplit(home).path) or country,
        # One on its own is a site like any other.
        "folders": [
            {"home": f"https://{host}{f['path']}", "name": f"{name} {f['country']}", "country": f["country"]}
            for f in sorted(folders.values(), key=lambda f: (-f["clicks"], f["path"]))
        ]
        if len(folders) > 1
        else [],
    }


def _most_first(rows: Iterable[console.Row]) -> list[console.Row]:
    return sorted(rows, key=lambda r: (-r.clicks, -r.impressions, r.keys))


def _ask(workspace: Workspace, site_url: str) -> tuple[list[console.Row], list[console.Row]]:
    """By country and by page, from the first account that can read the property."""
    until = properties.google_today()
    for row in connections.accounts(google.SEARCH_CONSOLE, workspace):
        with contextlib.suppress(google.Withdrawn, console.TokenRefused, console.NoAccess):
            token = connections.access_token(row, workspace)
            return tuple(
                console.top_rows(token, site_url, until - LOOK_BACK, until, dimension)
                for dimension in ("country", "page")
            )
    raise google.Withdrawn


def adopt(
    workspace: Workspace,
    user_id,
    sites: list[Site],
    site_url: str,
    asked: dict | None,
    figures: bool = True,
) -> None:
    """Give new sites this property and import everything Google has for it, unless `figures` is
    off: then nothing comes in until someone presses Import. Inside the transaction that made
    them, so there is never a site without the figures asked for."""
    for site in sites:
        properties.give(workspace, user_id, site.id, site_url, asked)
    if figures:
        properties.start(workspace, user_id, sites[0].id, properties.MONTHS_MAX)
