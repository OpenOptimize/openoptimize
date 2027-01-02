"""Which properties a site takes its figures from, and starting and stopping their import.
See docs/decisions/0071.

Locks: the workspace, the person's membership, the site, its `SiteProperty` rows, then the
properties in id order. A job is only ever added here, never locked.
"""

from __future__ import annotations

import calendar
import uuid
from collections import Counter
from collections.abc import Callable, Iterable
from datetime import date, datetime, timedelta
from urllib.parse import urlsplit
from uuid import UUID
from zoneinfo import ZoneInfo

from django.db import connection, transaction
from django.db.models import Count, Max, Min, Q
from django.utils import timezone

from accounts import access
from accounts.access import Action
from accounts.models import Workspace
from alerts import runs as alerts
from briefs import jobs, schedules
from briefs.models import Job
from sites.models import Site, SiteScope

from . import connections, console, google, kinds
from .connections import NotAllowed
from .models import Connection, Kind, Property, SearchAddress, SearchDay, SearchGap, SearchPart, SiteProperty

IMPORT_JOB = "import_search_console"
REMOVE_JOB = "remove_search_console"
JOIN_JOB = "join_search_console"
CHECK_JOB = "check_search_console"
# What the checks for alerts know Search Console by (docs/decisions/0210).
SOURCE = "search"
# How long a copy of days Google may still change is good for. They are looked for every six
# hours, so a few times can fail.
STALE = timedelta(days=2)
PROVISIONAL_JOB = "refresh_provisional_search_days"
# Google keeps about this many months.
MONTHS_MAX = 16
# Google's days are Pacific time.
GOOGLE_ZONE = ZoneInfo("America/Los_Angeles")
Status = Property.Status
Stage = Property.Stage
BUSY = (Status.QUEUED, Status.IMPORTING, Status.WAITING)


class Gone(Exception):
    """The site no longer exists."""


class NotReadable(Exception):
    """No connected account can read a property that was asked for."""


class Changed(Exception):
    """What there is now is not what the person was looking at."""


class NotConfirmed(Exception):
    """The property's name wasn't typed as shown."""


class BeingDeleted(Exception):
    """All that is held for a property is on its way out, so no site can take it up yet."""


def google_today() -> date:
    return datetime.now(GOOGLE_ZONE).date()


def first_day(today: date, months: int) -> date:
    month = today.year * 12 + today.month - 1 - months
    year, month = divmod(month, 12)
    return date(year, month + 1, min(today.day, calendar.monthrange(year, month + 1)[1]))


# --- what a property covers --------------------------------------------------------------


def domain_of(site_url: str) -> str | None:
    """The domain of a domain property; None for one that is an address."""
    return site_url.removeprefix("sc-domain:").lower() if site_url.startswith("sc-domain:") else None


def name_of(site_url: str) -> str:
    """What people know a property by, and type to delete it."""
    return domain_of(site_url) or site_url


def narrowness(site_url: str) -> tuple[int, int, str]:
    """Sorts properties from the broadest to the most specific: any address is narrower than
    any domain, and the longer of two is the narrower."""
    domain = domain_of(site_url)
    return (0, len(domain), domain) if domain is not None else (1, len(site_url), site_url)


def covers(site_url: str, scopes: Iterable[SiteScope]) -> bool:
    """Whether the property could hold a page of these scopes: for putting the likely ones
    first, never for deciding what counts."""
    domain = domain_of(site_url)
    parts = urlsplit(site_url)
    for scope in scopes:
        if scope.kind != SiteScope.Kind.INCLUDE:
            continue
        if domain is not None:
            if scope.host == domain or scope.host.endswith("." + domain):
                return True
        elif parts.hostname == scope.host:
            path = parts.path or "/"
            if path.startswith(scope.path) or scope.path.startswith(path):
                return True
    return False


# --- reading -----------------------------------------------------------------------------


def _site(workspace: Workspace, site_id) -> Site:
    site = Site.objects.in_workspace(workspace).filter(id=site_id).first()
    if site is None:
        raise Gone
    return site


def of_site(workspace, site_id) -> list[Property]:
    """The site's properties, the most specific first."""
    links = SiteProperty.objects.in_workspace(workspace).filter(site_id=site_id)
    rows = Property.objects.in_workspace(workspace).filter(id__in=links.values("property_id"))
    return sorted(rows, key=lambda p: narrowness(p.site_url), reverse=True)


def in_use(workspace) -> list[Property]:
    """Every property a site of the workspace uses."""
    links = SiteProperty.objects.in_workspace(workspace)
    return list(Property.objects.in_workspace(workspace).filter(id__in=links.values("property_id")))


def using(found: list[Property]) -> set:
    """Which properties these are, to tell later whether they have changed."""
    return {p.id for p in found}


def users_of(workspace, property_ids) -> list:
    """The sites that use any of these properties."""
    links = SiteProperty.objects.in_workspace(workspace).filter(property_id__in=property_ids)
    return sorted(set(links.values_list("site_id", flat=True)), key=str)


def user_counts(workspace, property_ids) -> dict:
    """How many sites use each property."""
    links = SiteProperty.objects.in_workspace(workspace).filter(property_id__in=property_ids)
    return dict(links.values_list("property_id").annotate(n=Count("id")).order_by())


def queue_join(workspace: Workspace, site_ids: Iterable) -> None:
    """Join the figures to pages again, now that they have changed (`joining.py`)."""
    jobs.enqueue(workspace, JOIN_JOB, {"site_ids": [str(s) for s in site_ids]})


def joining(workspace) -> bool:
    """Whether figures are still to be joined to pages."""
    waiting = Job.objects.in_workspace(workspace).filter(kind=JOIN_JOB)
    return waiting.filter(status__in=(Job.Status.QUEUED, Job.Status.RUNNING)).exists()


def refreshing(workspace, ids) -> bool:
    """Whether provisional figures of any of these are about to be read."""
    waiting = Job.objects.in_workspace(workspace).filter(
        kind=PROVISIONAL_JOB, payload__property_id__in=[str(i) for i in ids]
    )
    return waiting.filter(status__in=(Job.Status.QUEUED, Job.Status.RUNNING)).exists()


def stored(workspace, ids) -> dict:
    """Per property: how many days are held, the first and last, how many Google cut short, how many
    fall short of its own total, and how many are from before pages were asked for alone."""
    rows = (
        SearchDay.objects.in_workspace(workspace)
        .filter(property_id__in=ids)
        .values("property_id")
        .annotate(
            n=Count("id"),
            first=Min("day"),
            last=Max("day"),
            capped=Count("id", filter=Q(capped=True)),
            short=Count("id", filter=Q(short__gt=0, by_page=True)),
            partial=Count("id", filter=Q(by_page=False)),
        )
        .order_by()
    )
    return {row["property_id"]: row for row in rows}


def history(workspace, ids) -> dict:
    """Per property with anything held: how many days have figures of any kind, the first and the
    last. This is what would be lost, so it is more than `stored`, which is web search. `parts`
    counts each kind of each day. It only ever grows, so it tells whether anything came in since."""
    days: dict = {}
    parts: Counter = Counter()
    for model in (SearchDay, SearchPart):
        rows = model.objects.in_workspace(workspace).filter(property_id__in=ids).order_by()
        for property_id, day, n in rows.values_list("property_id", "day").annotate(n=Count("id")):
            days.setdefault(property_id, set()).add(day)
            parts[property_id] += n
    return {
        p: {"days": len(held), "first": min(held), "last": max(held), "parts": parts[p]}
        for p, held in days.items()
    }


def kept(workspace) -> list[dict]:
    """The properties no site uses any more, and what is still held for each."""
    used = SiteProperty.objects.in_workspace(workspace).values("property_id")
    rows = list(Property.objects.in_workspace(workspace).exclude(id__in=used).order_by("site_url", "id"))
    held = history(workspace, [p.id for p in rows])
    return [
        {
            "id": p.id,
            "site_url": p.site_url,
            "name": name_of(p.site_url),
            "deleting": p.deleting is not None,
            **held[p.id],
        }
        for p in rows
        if p.id in held
    ]


_NO_DAYS = {"days": 0, "first": None, "last": None, "capped": 0, "short": 0}


def parts(workspace, ids) -> dict:
    """Per property: how each kind of the other figures stands, as `stored` gives it, with why
    for one with days Google wouldn't give. A source it wouldn't list has no kind."""
    found: dict = {}
    rows = (
        SearchPart.objects.in_workspace(workspace)
        .filter(property_id__in=ids)
        .values("property_id", "source", "kind")
        .annotate(
            days=Count("id"),
            first=Min("day"),
            last=Max("day"),
            capped=Count("id", filter=Q(capped=True)),
            short=Count("id", filter=Q(short=True)),
        )
        .order_by()
    )
    for row in rows:
        found.setdefault(row.pop("property_id"), {})[row["source"], row["kind"]] = {**row, "why": ""}
    branded = {
        (row["property_id"], row["source"]): row["n"]
        for row in SearchPart.objects.in_workspace(workspace)
        .filter(property_id__in=ids, kind=Kind.TOTAL, day__gte=kinds.BRAND_SINCE)
        .values("property_id", "source")
        .annotate(n=Count("id"))
        .order_by()
    }

    # Google keeps hours for so few days that an older one isn't missing, only gone.
    recent: dict[tuple, set[date]] = {}
    lately = SearchPart.objects.in_workspace(workspace).filter(
        property_id__in=ids, kind__in=(Kind.TOTAL, *kinds.HOURS), day__gte=google_today() - kinds.HOURS_FOR
    )
    for property_id, source, kind, day in lately.values_list("property_id", "source", "kind", "day"):
        recent.setdefault((property_id, source, kind), set()).add(day)

    def full(property_id, row: dict) -> int:
        """How many days there would be of it with none missing."""
        if row["kind"] in kinds.HOURS:
            had = recent.get((property_id, row["source"], row["kind"]), set())
            return row["days"] + len(recent.get((property_id, row["source"], Kind.TOTAL), set()) - had)
        if row["kind"] in kinds.BRAND:
            return branded.get((property_id, row["source"]), 0)
        return found[property_id].get((row["source"], Kind.TOTAL), row)["days"]

    for gap in SearchGap.objects.in_workspace(workspace).filter(property_id__in=ids):
        none = {"source": gap.source, "kind": gap.kind, **_NO_DAYS}
        rows = found.setdefault(gap.property_id, {})
        row = rows.setdefault((gap.source, gap.kind), none)
        # The days missing then may have come in since.
        if gap.times or row["days"] < full(gap.property_id, row):
            row["why"] = gap.why
    # The other kinds of a source whose days are known, with none of them in yet.
    for rows in found.values():
        for source, kind in list(rows):
            for other in kinds.SOURCES[source].kinds if kind == Kind.TOTAL else ():
                none = {"source": source, "kind": other, **_NO_DAYS, "why": ""}
                rows.setdefault((source, other), none)
    for property_id, rows in found.items():
        for row in rows.values():
            row["of"] = full(property_id, row)
    # In the order they are imported in.
    order = [(s, k) for s, spec in kinds.SOURCES.items() for k in ("", Kind.TOTAL, *spec.kinds)]
    return {p: [rows[k] for k in order if k in rows] for p, rows in found.items()}


def available(workspace: Workspace, user_id, site_id) -> tuple[list[dict], list[dict]]:
    """The properties the connected accounts can read, those that cover the site first, and
    what is wrong with each account that couldn't be asked. Asks Google. What is kept for a
    property no site uses is there too, whether or not an account can still read it."""
    site = _site(workspace, site_id)
    scopes = list(SiteScope.objects.in_workspace(workspace).filter(site=site))
    asked, problems = _readable(workspace, user_id)

    def rank(site_url: str) -> tuple:
        kind, length, _name = narrowness(site_url)
        return not covers(site_url, scopes), -kind, -length, site_url

    rest = {p["site_url"]: p for p in kept(workspace) if not p["deleting"]}
    found = [
        {"site_url": url, "covers": covers(url, scopes), "history": rest.pop(url, None)}
        for url in sorted(asked, key=rank)
    ]
    extra = [{"site_url": url, "covers": covers(url, scopes), "history": p} for url, p in rest.items()]
    return extra + found, problems


def _named(token: str) -> list[str]:
    return [site_url for site_url, _permission in console.properties(token)]


def lists_of[T](
    workspace: Workspace, rows: list[Connection], read: Callable[[str], list[T]]
) -> tuple[dict[UUID, list[T]], list[dict]]:
    """What each of these accounts can `read`, and what is wrong with each that couldn't be asked.
    Asks Google."""
    lists: dict[UUID, list[T]] = {}
    problems = []
    for row in rows:
        try:
            lists[row.id] = read(connections.access_token(row, workspace))
            continue
        except (google.Withdrawn, console.TokenRefused):
            problem = "reconnect"
        except google.KeysRefused:
            problem = "keys"
        except console.ApiOff:
            problem = "api-off"
        except google.GoogleError:
            problem = "unreachable"
        problems.append({"account": row.id, "email": row.email, "problem": problem})
    return lists, problems


def _readable(workspace: Workspace, user_id) -> tuple[dict[str, Connection], list[dict]]:
    """Every property the connected accounts can read, with the first account that said so, and
    what is wrong with each that couldn't be asked. Asks Google."""
    rows = connections.accounts(google.SEARCH_CONSOLE, workspace)
    lists, problems = lists_of(workspace, rows, _named)
    still_allowed(workspace, user_id)
    found: dict[str, Connection] = {}
    for row in rows:
        for site_url in lists.get(row.id, []):
            found.setdefault(site_url, row)
    return found, problems


def loses_nothing(workspace: Workspace, old: Connection, grant: google.Grant) -> bool:
    """Whether the account just picked can stand in for one connected before accounts had names: it
    reads all that one does, or that one no longer works. False when that can't be told. Asks Google."""
    if old.subject:
        return True
    if old.product != google.SEARCH_CONSOLE:
        # What it reads isn't known here.
        return False
    try:
        before = console.properties(connections.access_token(old, workspace))
    except (google.Withdrawn, console.TokenRefused):
        return True
    except google.GoogleError:
        return False
    try:
        now = console.properties(google.fresh_access(old.product, grant.token))
    except google.GoogleError:
        return False
    return {site_url for site_url, _ in before} <= {site_url for site_url, _ in now}


def after(workspace: Workspace, user_id, row: Connection) -> list[dict]:
    """What becomes of each property read with this account once it is gone. Asks Google."""
    if row.product in AFTER:
        return AFTER[row.product](workspace, user_id, row)
    used = [(p, p.site_url, name_of(p.site_url)) for p in in_use(workspace)]
    return taken_over(workspace, user_id, row, used, _named)


# The same for a product another app reads, by product.
AFTER: dict[str, Callable[[Workspace, UUID, Connection], list[dict]]] = {}


def taken_over(
    workspace: Workspace,
    user_id,
    row: Connection,
    used: list[tuple],
    read: Callable[[str], list[str]],
    last: Callable[..., bool] = lambda p, r: False,
) -> list[dict]:
    """For each property in use, as itself, what an account calls it and its name: the account that
    takes it over from this one, or none, and whether Google said just now that it can. `read` gives
    what an account can read, and `last` whether one is only turned to when no other can."""
    rows = connections.accounts(row.product, workspace)
    works = [r for r in rows if r.problem != connections.Problem.RECONNECT]
    lists, problems = lists_of(workspace, works, read) if used else ({}, [])
    # Google may say only now that one is withdrawn.
    lost = {said["account"] for said in problems if said["problem"] == "reconnect"}
    works = [r for r in works if r.id not in lost]

    def able(p, key: str) -> list[Connection]:
        """Those that can read it, or couldn't be asked, in the order the import tries them."""
        found = [r for r in works if r.id not in lists or key in lists[r.id]]
        return sorted(
            found,
            key=lambda r: (last(p, r), r.id != p.account, p.account is None and r.level != p.level),
        )

    def needs(p, key: str) -> bool:
        """Whether this account is, or could be, the one it is read with. The last one that did is told
        of too, as it may be the one to put right."""
        if row.id == p.account:
            return True
        order = able(p, key)
        if not order:
            first = connections.pick(rows, p.level, p.account)
            return first == row and p.account not in {r.id for r in rows}
        # Those before the first that is known to read it may turn out not to.
        until = next((n for n, r in enumerate(order) if r.id in lists), len(order))
        return row in order[: until + 1]

    mine = [found for found in used if needs(*found[:2])]
    still_allowed(workspace, user_id)
    said = []
    for p, key, name in sorted(mine, key=lambda found: found[2]):
        others = [r for r in able(p, key) if r.id != row.id]
        # The first the import would try. One that couldn't be asked only may be able to.
        next_one = next(iter(others), None)
        said.append(
            {
                "name": name,
                "taken_by": next_one.email if next_one else None,
                "sure": next_one is None or next_one.id in lists,
            }
        )
    return said


def still_allowed(workspace: Workspace, user_id) -> None:
    """Asked again after Google, which may have taken its time: its answer names what the
    account can see."""
    if not access.can(user_id, Action.MANAGE, workspace):
        raise NotAllowed


def everywhere(workspace: Workspace, user_id) -> tuple[list[dict], list[dict]]:
    """Every property the connected accounts can read and every one a site uses, each with those
    sites, and what is wrong with each account that couldn't be asked. Asks Google."""
    found, problems = _readable(workspace, user_id)
    rows: dict[str, dict] = {url: {"site_url": url, "readable": True, "sites": []} for url in found}
    links = SiteProperty.objects.in_workspace(workspace).select_related("property", "site")
    for link in links.order_by("site__name", "site_id"):
        url = link.property.site_url
        row = rows.setdefault(url, {"site_url": url, "readable": False, "sites": []})
        row["sites"].append({"id": link.site_id, "name": link.site.name})
    # Those in use first, then by name, so a domain and its sections sit together.
    return sorted(rows.values(), key=lambda p: (not p["sites"], name_of(p["site_url"]))), problems


# --- changing ----------------------------------------------------------------------------


def take_turns(workspace_id) -> None:
    """Until the transaction ends, nobody else changes which properties the workspace's sites
    use, or writes what depends on it."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", [f"search console {workspace_id}"])


def _begin(workspace: Workspace, user_id, site_id) -> Site:
    """Inside the write's transaction: the workspace and the person's role held, one change to
    the workspace's properties at a time, then the site held so it can't be deleted."""
    if not access.allows(access.held_role(user_id, workspace), Action.MANAGE):
        raise NotAllowed
    take_turns(workspace.id)
    site = Site.objects.in_workspace(workspace).select_for_update(no_key=True).filter(id=site_id).first()
    if site is None:
        raise Gone
    return site


def _linked(workspace: Workspace, site: Site) -> dict:
    """The site's links, locked, by property."""
    rows = SiteProperty.objects.in_workspace(workspace).filter(site=site)
    return dict(rows.select_for_update().order_by("id").values_list("property_id", "id"))


def choose(workspace: Workspace, user_id, site_id, wanted: list[str], seen: list[UUID]) -> None:
    """Make these the site's properties, each as Google names it, in place of the ones the person
    saw. One the site doesn't have yet has to be readable now by a connected account, unless its
    history was kept here: that is the workspace's already."""
    names = set(wanted)
    have = {p.site_url for p in of_site(workspace, _site(workspace, site_id).id)}
    here = {p["site_url"] for p in kept(workspace) if not p["deleting"]}
    again = (names - have) & here
    asked: dict[str, Connection] = {}
    if new := names - have - again:
        found, _problems = _readable(workspace, user_id)
        if not new <= set(found):
            raise NotReadable
        asked = {site_url: found[site_url] for site_url in new}
    _put(workspace, user_id, site_id, names, seen, have, again, asked)


def readable(workspace: Workspace, user_id, site_url: str) -> dict[str, Connection] | None:
    """Before sites are made with this property: the account that can read it, for `give`.
    None when its history was kept here, which nobody has to be asked about."""
    if any(p["site_url"] == site_url for p in kept(workspace) if not p["deleting"]):
        return None
    found, _problems = _readable(workspace, user_id)
    if site_url not in found:
        raise NotReadable
    return {site_url: found[site_url]}


def give(workspace: Workspace, user_id, site_id, site_url: str, asked: dict[str, Connection] | None) -> None:
    """Make this the one property of a site made in the same transaction, on the word of `readable`."""
    again = {site_url} if asked is None else set()
    _put(workspace, user_id, site_id, {site_url}, [], set(), again, asked or {})


def _put(
    workspace: Workspace,
    user_id,
    site_id,
    names: set[str],
    seen: list[UUID],
    have: set[str],
    again: set[str],
    asked: dict[str, Connection],
) -> None:
    """Write what `choose` or `give` worked out. `have` is what the site was thought to have,
    `again` what was kept here, and `asked` the account that Google said can read each other one."""
    with transaction.atomic():
        site = _begin(workspace, user_id, site_id)
        linked = _linked(workspace, site)
        rows_now = of_site(workspace, site.id)
        now = {p.site_url for p in rows_now}
        # Leaving one out stops its imports, so never one someone else chose meanwhile. And
        # one taken as already the site's, so not checked with Google, has to be so still.
        if {p.id for p in rows_now} != set(seen) or (names & have) - now:
            raise Changed
        rows = {
            p.site_url: p
            for p in Property.objects.in_workspace(workspace)
            .select_for_update()
            .filter(Q(site_url__in=names) | Q(id__in=linked))
            .order_by("id")
        }
        # What Google said was about that grant, not one that has replaced it. Asked once the
        # properties are held, as an import can keep this waiting for them.
        for account in {row.id: row for row in asked.values()}.values():
            current = connections.get(workspace, account.id)
            if current is None or connections.revision(current) != connections.revision(account):
                raise Changed
        going = [p.id for p in rows.values() if p.deleting is not None]
        # Its addresses go last. Until then it is the property that was shown to whoever deleted
        # it, and what they confirmed must not reach figures imported since.
        named = SearchAddress.objects.in_workspace(workspace).filter(property_id__in=going)
        held = {*history(workspace, going), *named.values_list("property_id", flat=True).distinct()}
        for site_url in sorted(names):
            row = rows.get(site_url)
            if row is not None and row.id in held:
                raise BeingDeleted
            if row is not None and row.deleting is not None:
                # There was nothing in it, so there is nothing to wait for.
                Property.objects.in_workspace(workspace).filter(id=row.id).update(deleting=None)
            if row is None:
                account = asked.get(site_url)
                # Kept here when it was looked up, and deleted since.
                if account is None:
                    raise Changed
                row = Property.objects.create(
                    workspace=workspace, site_url=site_url, level=account.level, account=account.id
                )
            if row.id not in linked:
                SiteProperty.objects.create(workspace=workspace, site=site, property=row)
        dropped = [p.id for p in rows.values() if p.id in linked and p.site_url not in names]
        _unlink(workspace, [linked[p] for p in dropped], dropped)
        if names != now:
            queue_join(workspace, [site.id])
            # Google is asked about pages through these too.
            alerts.again(workspace, site.id, [SOURCE, "indexing"])


def _unlink(workspace: Workspace, link_ids: list, property_ids: list) -> None:
    gone = SiteProperty._base_manager.filter(workspace_id=workspace.id, id__in=link_ids)
    gone._raw_delete(gone.db)
    # No site uses these any more, so nothing more is read for them, even before the job runs.
    used = SiteProperty.objects.in_workspace(workspace).filter(property_id__in=property_ids)
    left = set(property_ids) - set(used.values_list("property_id", flat=True))
    held = Property.objects.in_workspace(workspace).select_for_update().filter(id__in=left).order_by("id")
    _halt(workspace, [row.id for row in held if row.status in BUSY])
    # What was imported stays, for a site that uses it again or until someone deletes it by name.
    _delete_all(workspace, left - set(history(workspace, left)))


def _delete_all(workspace: Workspace, property_ids: Iterable) -> None:
    """Have a job delete these properties and everything held for them."""
    for property_id in sorted(property_ids, key=str):
        rows = Property.objects.in_workspace(workspace).filter(id=property_id)
        rows.update(deleting=timezone.now())
        jobs.enqueue(workspace, REMOVE_JOB, {"property_id": str(property_id)})


def erase(workspace: Workspace, user_id, property_id: UUID, name: str, seen: dict) -> None:
    """Delete everything held for a property no site uses, for someone who typed its name and
    was shown what that is (`seen`, as `history` gives it). There is no way back."""
    with transaction.atomic():
        if not access.allows(access.held_role(user_id, workspace), Action.MANAGE):
            raise NotAllowed
        take_turns(workspace.id)
        row = Property.objects.in_workspace(workspace).select_for_update().filter(id=property_id).first()
        if row is None:
            raise Gone
        if SiteProperty.objects.in_workspace(workspace).filter(property=row).exists():
            raise Changed
        if row.deleting is not None:
            return
        if history(workspace, [row.id]).get(row.id) != seen:
            raise Changed
        if name.strip() != name_of(row.site_url):
            raise NotConfirmed
        _delete_all(workspace, [row.id])


def leave(workspace: Workspace, site: Site) -> None:
    """Take a site that is being deleted off its properties. The caller holds the site,
    and took its turn (`take_turns`) before that."""
    linked = _linked(workspace, site)
    _unlink(workspace, list(linked.values()), list(linked))
    if linked:
        # Its pages may be in other sites, and what those say came from here too.
        queue_join(workspace, [])


def start(workspace: Workspace, user_id, site_id, months: int | None) -> None:
    """Import the site's properties, going back this many months, and new days from then on. Without
    `months` each goes back as far as it was last asked to, and a new one as far as Google does. One
    already importing is left to continue, unless that is an automatic import: this one takes over."""
    with transaction.atomic():
        site = _begin(workspace, user_id, site_id)
        for row in _lock_properties(workspace, site):
            if row.status in BUSY and not row.by_itself:
                continue
            # Fixed now, so an import that runs past midnight still covers all of it.
            since = first_day(google_today(), months or MONTHS_MAX)
            if months is None and row.since:
                since = max(since, row.since)
            begin(workspace, row, since, user_id)
            # Someone is asking, so what Google wouldn't give before is asked for again.
            gaps = SearchGap.objects.in_workspace(workspace).filter(property_id=row.id)
            gaps._raw_delete(gaps.db)
            schedules.add(workspace, CHECK_JOB, row.id)


def begin(workspace: Workspace, row: Property, since: date, user_id) -> None:
    """Queue an import of a property the caller holds, for the person who asked or, for nobody,
    as the automatic one."""
    run = uuid.uuid4()
    asked = {} if user_id is None else {"since": min(row.since or since, since), "error": ""}
    # What stopped the last automatic one is still so, for all anyone knows, until Google answers.
    Property.objects.in_workspace(workspace).filter(id=row.id).update(
        status=Status.QUEUED,
        run=run,
        by_itself=user_id is None,
        first_asked_at=row.first_asked_at or timezone.now(),
        stage=Stage.WEB,
        days_total=0,
        days_done=0,
        pauses=0,
        misses=0,
        waiting_until=None,
        **asked,
    )
    payload = {"property_id": str(row.id), "run": str(run), "since": since.isoformat()}
    payload["began"] = timezone.now().isoformat()
    if user_id is not None:
        payload["requested_by"] = str(user_id)
    jobs.enqueue(workspace, IMPORT_JOB, payload)


def set_automatic(workspace: Workspace, user_id, site_id, property_id: UUID, on: bool) -> None:
    """Have new days of one of the site's properties come in by themselves, or no more. The switch is the
    property's, so it changes for every site that uses it."""
    with transaction.atomic():
        site = _begin(workspace, user_id, site_id)
        row = next((p for p in _lock_properties(workspace, site) if p.id == property_id), None)
        # How far back to go is asked with the first import, so nothing comes before that.
        if row is None or row.first_asked_at is None:
            raise Changed
        schedules.switch(workspace, CHECK_JOB, row.id, on)
        if not on and row.by_itself and row.status in BUSY:
            _end(workspace, [row.id])


def stop(workspace: Workspace, user_id, site_id) -> None:
    """Stop the site's imports. Every day already finished stays."""
    with transaction.atomic():
        site = _begin(workspace, user_id, site_id)
        ids = [row.id for row in _lock_properties(workspace, site) if row.status in BUSY]
        if ids:
            _end(workspace, ids)


def _halt(workspace: Workspace, ids: list) -> None:
    Property.objects.in_workspace(workspace).filter(id__in=ids).update(
        status=Status.STOPPED, run=None, waiting_until=None
    )


def _end(workspace: Workspace, ids: list) -> None:
    _halt(workspace, ids)
    queue_join(workspace, users_of(workspace, ids))


def _lock_properties(workspace: Workspace, site: Site) -> list[Property]:
    return list(
        Property.objects.in_workspace(workspace)
        .select_for_update()
        .filter(id__in=list(_linked(workspace, site)))
        .order_by("id")
    )
