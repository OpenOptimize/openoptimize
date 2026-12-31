import random
from datetime import timedelta
import pytest
from django.contrib.auth import get_user_model
from accounts.models import Workspace
from briefs.models import Job
from googledata import query, sitepages, properties
from googledata.models import Property, SearchDay, SearchPart, PageDay
from portfolio import counting, reading
from portfolio.models import CountedDay, SiteChoice, SiteCount
from sites.models import SiteScope
from workspaces.delete import still_needed
from .helpers import send
from .test_all_sites import google, counted, count, get, of, row, DAY, OTHER, DOMAIN  # noqa
from .test_search_console import D1, D2, D3, WWW, AU, fake, fetch, site_for, use, work, erase  # noqa
pytestmark = pytest.mark.django_db(transaction=True)

def test_delete_counted_site(owner, google):
    google.add(WWW, {D1: [row(f"{WWW}a", 3, 30, 2.0)]})
    site_for(owner, OTHER, name="Other")
    site = site_for(owner); use(owner, site, WWW); fetch(owner, site)
    n = CountedDay.objects.count()
    counted(owner)
    r = send(owner, "delete", f"/api/sites/{site}"); print("\nDELETE counted", r.status_code, r.content)

def test_delete_pinned_site(owner):
    site_for(owner, OTHER, name="Other"); site = site_for(owner)
    print("\nstill needed before", still_needed(set()))
    send(owner, "put", f"/api/all-sites/{site}/choice", {"pinned": True, "hidden": False})
    r = send(owner, "delete", f"/api/sites/{site}"); print("\nDELETE pinned", r.status_code, r.content)
    send(owner, "put", f"/api/all-sites/{site}/choice", {"pinned": False, "hidden": False})
    r = send(owner, "delete", f"/api/sites/{site}"); print("\nDELETE unpinned", r.status_code, r.content)

def test_random(owner, google):
    rnd = random.Random(7)
    HTTP = WWW.replace("https", "http")
    span = 25
    days = [D3 - DAY * n for n in range(span)]
    pages = [f"{WWW}a", f"{WWW}au/b", f"{WWW}au/c", f"{HTTP}a", "https://shop.example.com/x"]
    truth = {d: [row(p, rnd.randint(0, 30), rnd.randint(30, 300), rnd.randint(1, 30) * 1.0) for p in pages if rnd.random() < (.7 if "http:" not in p else .1)] for d in days if rnd.random() < .85}
    def within(url):
        dom = url.startswith("sc-domain")
        return {d: rs for d, rows in truth.items() if rnd.random() < .85 and (rs := [r for r in rows if dom or r[0].startswith(url)])}
    urls = [WWW, HTTP, DOMAIN, AU]
    for u in urls: google.add(u, within(u))
    sites = [site_for(owner), site_for(owner, AU, name="AU"), site_for(owner, name="EX"), site_for(owner, name="B"), site_for(owner, name="C")]
    chosen = [(WWW, DOMAIN), (AU, DOMAIN), (WWW, AU), (WWW, HTTP), (DOMAIN, AU, WWW, HTTP)]
    for s, c in zip(sites, chosen):
        use(owner, s, *c); fetch(owner, s, 2)
    ws = Workspace.objects.get()
    SiteScope.objects.create(workspace=ws, site_id=sites[2], kind="exclude", host="www.example.com", path="/au/b")
    bad = 0; n = 0; seenprop = 0
    for turn in range(4):
        if turn:
            # changes an import makes without new days
            for sd in rnd.sample(list(SearchDay.objects.all()), 6):
                k = rnd.choice(["by_page", "short", "capped"])
                SearchDay.objects.filter(id=sd.id).update(**{k: {"by_page": False, "short": 1, "capped": True}[k]})
            SearchPart.objects.filter(id__in=[p.id for p in rnd.sample(list(SearchPart.objects.filter(source="web", kind="total")), 3)]).delete()
            SiteCount.objects.all().delete()
        counting.nudge(ws); count()
        for s in sites:
            c = SiteCount.objects.get(site=s)
            for _ in range(25):
                a, b = sorted(rnd.sample(range(span), 2)); x, y = sorted(rnd.sample(range(span), 2))
                P = [(days[b], days[a]), (days[y], days[x])]
                r = reading.Row(c.site_id, "ready", first=c.first, last=c.last, reach=max(c.last, P[0][1], P[1][1]))
                step = rnd.choice([1, 7])
                reading._fill(ws, {r.id: r}, P, step)
                q = query.Question(start=P[0][0], end=P[0][1], compare=P[1])
                same = query.ask(ws, s, q)
                n += 1
                def near(u, v): return u == v or all(u[m] == v[m] or (u[m] and v[m] and abs(u[m]-v[m]) < .011) for m in query.METRICS)
                probs = []
                if r.now and not near(r.now, same["matched"]): probs.append(("now", r.now, same["matched"]))
                if r.before and not near(r.before, same["matched"]["previous"]): probs.append(("before", r.before, same["matched"]["previous"]))
                if (r.counted is None) != (same["counted"] == "page"): probs.append(("counted", r.counted, same["counted"]))
                if r.before and (same["partial"] and not same["days"]["cut_short"]): probs.append(("fair but partial", same["days"], same["notes"]))
                seenprop += r.counted is not None
                if r.now and sum((p.now or {}).get("clicks_0") or 0 for p in r.points) != r.now["clicks"]: probs.append(("points", step))
                if probs:
                    bad += 1
                    if bad < 12: print("\nBAD", turn, sites.index(s), P, step, probs)
    print("\nRANDOM", n, "bad", bad, "own", seenprop)
