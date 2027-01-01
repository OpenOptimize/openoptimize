"""SEO tests: which pages are compared with which, over which days, and what each side did. The
statistics are all in `effect.py`. See docs/decisions/0173."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID

from django.db.models import Exists, OuterRef, QuerySet, Sum

from accounts.models import User, Workspace
from briefs.models import DraftVersion
from googledata import figures, query, sitepages
from googledata.models import Kind, Source
from publishing.models import PublishAttempt
from sites.models import Page, PageUrl, Site, SitePage

from . import effect, moves, updates
from . import marks as every
from .marks import Asked, Mark
from .models import PageVersion, SeoTest, SeoTestPage
from .notes import addresses_of
from .sends import UPDATED, google_day, seen

# A site's pages are read again each week, so one not seen in the last of a test's days can still have
# been seen after its last change.
READ_EVERY = timedelta(days=8)


def _tests(asked: Asked) -> QuerySet[SeoTest]:
    rows = SeoTest.objects.in_workspace(asked.workspace).filter(site=asked.site)
    if asked.first is not None:
        rows = rows.filter(changed__gte=asked.first)
    if asked.last is not None:
        rows = rows.filter(changed__lte=asked.last)
    if asked.page is None:
        return rows
    named = SeoTestPage.objects.in_workspace(asked.workspace).filter(
        test=OuterRef("id"), key__in=every.page_keys(asked)
    )
    return rows.filter(Exists(named))


def count(asked: Asked) -> int:
    return _tests(asked).count()


def marks(asked: Asked) -> list[Mark]:
    rows = _tests(asked).select_related("author").order_by("-changed", "-id")
    return marked(asked.workspace, list(rows[: asked.newest]))


def marked(workspace: Workspace, rows: list[SeoTest]) -> list[Mark]:
    about: dict[UUID, dict[str, str]] = defaultdict(dict)
    pages = SeoTestPage.objects.in_workspace(workspace).filter(test__in=[row.id for row in rows])
    for test_id, key, address in pages.values_list("test_id", "key", "address"):
        about[test_id][key] = address
    return [
        Mark(
            kind="test",
            id=str(row.id),
            start=row.changed,
            end=row.changed,
            title=row.name,
            pages=about[row.id],
            by=(row.author.name or row.author.email) if row.author else "",
        )
        for row in rows
    ]


# --- starting one ---------------------------------------------------------------------------


def updated(workspace: Workspace, site: Site, send: UUID | None = None, brief: UUID | None = None):
    """The sends from here that changed a page of the site that was live already, the newest first."""
    return [
        mark
        for mark in every.find(Asked(workspace, site), ["send"])
        if mark.title == UPDATED and send in (None, UUID(mark.id)) and brief in (None, mark.brief)
    ]


def score_before(workspace: Workspace, send: Mark) -> float | None:
    """The content score of what was there in the weeks before the send: of the last send readers saw before
    that day, or else of the page as it was imported to be worked on."""
    own = PublishAttempt.objects.in_workspace(workspace)
    this = own.get(id=send.id)
    # When readers saw each, which for one scheduled is when its time came and not when it was sent.
    those = seen(workspace, this.publication_id, this.post_id)
    before = [row for row, at, _ in those if google_day(at) < send.start]
    if before:
        # None when it wasn't known then. What was imported before it was replaced by it.
        return own.values_list("sent__score", flat=True).get(id=before[-1]["id"])
    # One sent that same day replaced what was imported before it, not after.
    first, _, new = those[0]
    if new:
        # Nothing was there before that day.
        return None
    kept = DraftVersion.objects.in_workspace(workspace).filter(
        brief_id=send.brief, unsaved=False, created__lt=first["finished"]
    )
    imported = kept.filter(labels__contains=[{"what": DraftVersion.Label.IMPORTED}])
    return imported.order_by("-created").values_list("score", flat=True).first()


class Again(Exception):
    """One of the pages has a test of that day. Trying each length until one finds something finds effects
    that aren't there."""


def start(
    workspace: Workspace,
    site: Site,
    *,
    name: str,
    changed: date,
    weeks: int,
    pages: list[UUID],
    send: Mark | None,
    author: User,
) -> SeoTest:
    """Call it in a transaction that holds the workspace and the site."""
    chosen = dict(send.pages or {}) if send else addresses_of(workspace, site.id, pages, {})
    day = send.start if send else changed
    # By page and not by address, as a tested page can have moved since.
    already = SeoTestPage.objects.in_workspace(workspace).filter(test__changed=day)
    taken = set(already.values_list("key", flat=True))
    urls = PageUrl.objects.in_workspace(workspace)
    same = urls.filter(key__in=list(chosen), page_id__in=urls.filter(key__in=taken).values("page_id"))
    if taken & chosen.keys() or same.exists():
        raise Again
    test = SeoTest.objects.create(
        workspace=workspace,
        site=site,
        name=name,
        changed=day,
        weeks=weeks,
        send=UUID(send.id) if send else None,
        brief=send.brief if send else None,
        revision=send.more.get("revision") if send else None,
        score=send.more.get("score") if send else None,
        score_before=score_before(workspace, send) if send else None,
        author=author,
    )
    SeoTestPage.objects.bulk_create(
        SeoTestPage(workspace=workspace, test=test, key=key, address=address)
        for key, address in chosen.items()
    )
    return test


# --- what it found --------------------------------------------------------------------------


@dataclass
class Found:
    effect: effect.Effect
    plan: effect.Plan
    # The last day the answer waits for.
    ready: date
    # Each page before and after, as `query.answers` has it.
    pages: list[tuple[Page, dict]] = field(default_factory=list)
    similar: list[tuple[Page, dict]] = field(default_factory=list)
    # Tested pages with too few weeks of figures before the change, so the others are judged without them.
    young: list[Page] = field(default_factory=list)
    # Days on which Google gave no more rows, so its smallest pages may be missing.
    cut_short: int = 0
    # How many of those weren't read on both sides, so a change to one could have been missed.
    unread: int = 0
    # The tested pages all together.
    whole: dict | None = None
    # What else happened in the weeks compared, that can't be told apart from the change.
    updates: list[str] = field(default_factory=list)
    changes: list[tuple[date, Page]] = field(default_factory=list)


def ready(test: SeoTest) -> date:
    return test.changed + effect.WEEK * test.weeks


def results(workspace: Workspace, test: SeoTest) -> Found:
    keys = SeoTestPage.objects.in_workspace(workspace).filter(test=test).values_list("key", flat=True)
    urls = PageUrl.objects.in_workspace(workspace)
    # Whichever pages have the addresses now, with all their addresses, so one that moved stays whole.
    tested = set(urls.filter(key__in=list(keys)).values_list("page_id", flat=True))
    stand = sitepages.standing(workspace, test.site_id)
    first, last = stand.first, stand.last
    plan = effect.plan(test.changed, test.weeks, first or test.changed)
    names = {page.id: page for page in _named(workspace, tested)}
    if first is None or last is None or last < plan.after[1] or first > plan.after[1] or not tested:
        state = "gone" if not tested else "missing" if first is None or first > plan.after[1] else "early"
        return Found(effect.Effect(state), plan, ready(test))
    span = (min(plan.before[0], plan.history[0][0]) if plan.history else plan.before[0], plan.after[1])
    known, cut_short = _known(workspace, test.site_id, max(span[0], first), span[1])
    both = [plan.after, plan.before]
    by_day = _by_day(workspace, test.site_id, span, tested)
    # A page with too little before the change to tell anything by would stop the rest being judged.
    since = test.changed - effect.WEEK * (test.weeks * effect.HISTORY_LEAST)
    young = {p for p in tested if min(by_day[p], default=plan.after[1]) > since}
    young = young if first <= since and young != tested else set()
    tested -= young
    # Back to when the newest tested page was first in results. Before that it wasn't there to be compared.
    began = max((min(by_day[p], default=plan.after[1]) for p in tested), default=span[0])
    past = [(min(max(span[0], began), plan.before[0]), plan.before[1])]
    sums = sitepages.figures_by_page(workspace, test.site_id, both)
    none = query.answers(defaultdict(lambda: None), both)
    out, seen = _changed_or_seen(workspace, test, plan, tested)
    listed = SitePage.objects.in_workspace(workspace).filter(site_id=test.site_id)
    listed = set(listed.filter(page__excluded=False).values_list("page_id", flat=True))
    lately = {p: said["previous"]["clicks"] for p, said in sums.items() if said["previous"]}
    sizes = {lately.get(p, 0) for p in tested}
    others = {
        p
        for p, n in lately.items()
        if p in listed - tested - out - young and any(effect.near_in_size(size, n) for size in sizes)
    }
    # Their whole past, which for every page of a large site would take many seconds.
    clicks = {
        page_id: said["clicks"]
        for page_id, said in sitepages.figures_by_page(
            workspace, test.site_id, past, only=tested | others
        ).items()
    }
    others = {p: clicks[p] for p in others if p in clicks}
    chosen = effect.similar({p: clicks.get(p, 0) for p in tested}, others, seen, lately)
    beside = _by_day(workspace, test.site_id, span, chosen)
    found = effect.judge(
        [by_day[p] for p in tested],
        [beside[p] for p in chosen],
        known,
        test.changed,
        test.weeks,
        last,
    )
    if found.state == "missing":
        return Found(found, plan, ready(test))
    names |= {page.id: page for page in _named(workspace, chosen)}
    return Found(
        found,
        plan,
        ready(test),
        pages=[(names[p], sums.get(p, none)) for p in sorted(tested, key=lambda p: names[p].address)],
        similar=[(names[p], sums.get(p, none)) for p in chosen],
        young=sorted((names[p] for p in young), key=lambda page: page.address),
        cut_short=cut_short,
        unread=sum(p not in seen for p in chosen),
        whole=_whole(workspace, test.site_id, both, tested),
        updates=[
            u.name
            for u in updates.known()
            if u.start and not u.discover and u.start <= plan.after[1] and (u.end or last) >= plan.before[0]
        ],
        changes=_other_changes(workspace, test, plan, tested, names),
    )


def _named(workspace: Workspace, ids: Collection[UUID]) -> list[Page]:
    rows = Page.objects.in_workspace(workspace).filter(id__in=ids).order_by("address")
    return list(rows.only("id", "title", "h1", "address"))


def _known(workspace: Workspace, site_id: UUID, first: date, last: date) -> tuple[set[date], int]:
    """The days there are figures by page for, and on how many Google gave no more rows. A page it doesn't
    list on another day had no clicks."""
    asked = query.Question(start=first, end=last, by=["page"], limit=0)
    days = query.ask(workspace, site_id, asked)["days"]
    known = sitepages.days_in([(first, last)]) - {*days["missing"], *days["never_imported"]}
    return known, len(days["cut_short"])


def _rows(workspace: Workspace, site_id: UUID, periods: list, pages: Collection[UUID]):
    urls = PageUrl.objects.in_workspace(workspace).filter(page_id__in=pages)
    page_of = dict(urls.values_list("key", "page_id"))
    found = figures.kind_figures(workspace, site_id, Source.WEB, None, Kind.PAGE_TOTAL, periods)
    assert found is not None
    return found.rows.filter(address__key__in=list(page_of)), page_of


def _by_day(
    workspace: Workspace, site_id: UUID, span: effect.Period, pages: Collection[UUID]
) -> dict[UUID, dict[date, int]]:
    rows, page_of = _rows(workspace, site_id, [span], pages)
    found: dict[UUID, dict[date, int]] = defaultdict(lambda: defaultdict(int))
    summed = rows.filter(day__range=span).order_by().values_list("address__key", "day")
    for key, day, clicks in summed.annotate(n=Sum("clicks")):
        found[page_of[key]][day] += clicks
    return found


def _whole(workspace: Workspace, site_id: UUID, periods: list, pages: Collection[UUID]) -> dict:
    """The tested pages as one, their position weighted as Google does it."""
    rows, _ = _rows(workspace, site_id, periods, pages)
    have: dict = defaultdict(lambda: None)
    for row in query.summed(rows, periods, "address__key"):
        for name, value in row.items():
            if name != "address__key" and value is not None:
                have[name] = (have[name] or 0) + value
    return query.answers(have, periods)


def _google_span(plan: effect.Plan) -> tuple[datetime, datetime]:
    """Wide enough for any zone. Days are checked after."""
    first, last = plan.before[0], plan.after[1]
    return datetime.combine(first - effect.DAY, time.min, UTC), datetime.combine(
        last + effect.DAY * 2, time.min, UTC
    )


def _changed_or_seen(
    workspace: Workspace, test: SeoTest, plan: effect.Plan, tested: set[UUID]
) -> tuple[set[UUID], set[UUID]]:
    """Pages that can't be compared with, as they changed too, and those known not to have."""
    first, last = plan.before[0], plan.after[1]
    own = PageVersion.objects.in_workspace(workspace)
    leads = moves.leads(workspace)
    # A page whose address changed was changed.
    out: set[UUID] = {page_id for page_id, _ in moves.moved(workspace, first, last)}
    # It changed at some time between two reads, so it is out if any of that is in these weeks.
    changes = own.exclude(changed=[]).filter(found__gte=_google_span(plan)[0])
    for page_id, since, found in changes.values_list("page_id", "since", "found"):
        if google_day(found) >= first and google_day(since or found) <= last:
            out.add(leads.get(page_id, page_id))
    keys = {
        key
        for mark in every.find(Asked(workspace, test.site, first, last), ["send"])
        for key in mark.pages or ()
    }
    # Another test's page was changed on purpose.
    keys |= {key for key, _ in _other_tests(workspace, test, plan)}
    out |= set(PageUrl.objects.in_workspace(workspace).filter(key__in=keys).values_list("page_id", flat=True))
    start = datetime.combine(first + effect.DAY, time.min, UTC)
    end = datetime.combine(last, time.min, UTC) - READ_EVERY
    seen = set(own.filter(found__lte=start, seen__gte=end).values_list("page_id", flat=True))
    return out, seen - out


def _other_tests(workspace: Workspace, test: SeoTest, plan: effect.Plan) -> list[tuple[str, date]]:
    """Each address another test says was changed in the weeks compared, and when. Of any site, as sites
    can share a page."""
    near = SeoTest.objects.in_workspace(workspace).exclude(id=test.id)
    near = near.filter(changed__range=(plan.before[0], plan.after[1]))
    pages = SeoTestPage.objects.in_workspace(workspace).filter(test_id__in=near.values("id"))
    return list(pages.values_list("key", "test__changed"))


def _other_changes(
    workspace: Workspace, test: SeoTest, plan: effect.Plan, tested: set[UUID], names: dict[UUID, Page]
) -> list[tuple[date, Page]]:
    """When the tested pages changed besides, in the weeks compared."""
    first, last = plan.before[0], plan.after[1]
    found: set[tuple[date, UUID]] = set()
    leads = moves.leads(workspace, now=tested)
    own = (
        PageVersion.objects.in_workspace(workspace).filter(page_id__in={*tested, *leads}).exclude(changed=[])
    )
    for page_id, day in moves.moved(workspace, first, last):
        if page_id in tested and day != test.changed:
            found.add((day, page_id))
    for page_id, since, at in own.values_list("page_id", "since", "found"):
        day, before = google_day(at), google_day(since or at)
        # The read that first saw the change being tested is no other change.
        if first <= day <= last and not before <= test.changed <= day:
            found.add((day, leads.get(page_id, page_id)))
    page_of = dict(
        PageUrl.objects.in_workspace(workspace).filter(page_id__in=tested).values_list("key", "page_id")
    )
    for mark in every.find(Asked(workspace, test.site, first, last), ["send"]):
        for key in mark.pages or ():
            if key in page_of and mark.start != test.changed:
                found.add((mark.start, page_of[key]))
    for key, day in _other_tests(workspace, test, plan):
        if key in page_of and day != test.changed:
            found.add((day, page_of[key]))
    return [(day, names[page_id]) for day, page_id in sorted(found, key=lambda f: (f[0], str(f[1])))]
