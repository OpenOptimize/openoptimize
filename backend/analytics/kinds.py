"""What is asked for in each kind of figures, and how a row of the answer is kept.

Adding a kind here is all an import needs to fill it in for every day there is: days are held by
kind (`AnalyticsPart`), so nothing already imported is read again.
"""

from __future__ import annotations

from dataclasses import dataclass

from .models import (
    DayFigures,
    HostDay,
    KeyEventDay,
    Kind,
    LandingChannelDay,
    LandingCountryDay,
    LandingDay,
    LandingDeviceDay,
    LandingSourceDay,
    NotFoundDay,
    PageViewDay,
    TotalDay,
)

REVENUE = "totalRevenue"
# Google's name for each figure, and the column it is kept in.
SESSIONS = {
    "sessions": "sessions",
    "engagedSessions": "engaged",
    "userEngagementDuration": "seconds",
    "newUsers": "new_people",
    "keyEvents": "key_events",
    REVENUE: "revenue",
}
# Ten figures, the most Google takes in one request.
WHOLE = {
    **SESSIONS,
    "totalUsers": "people",
    "activeUsers": "active",
    "screenPageViews": "views",
    "scrolledUsers": "scrolled",
}
PAGE = {
    "screenPageViews": "views",
    "activeUsers": "people",
    "userEngagementDuration": "seconds",
    "scrolledUsers": "scrolled",
    "keyEvents": "key_events",
}
WHERE = ("hostName", "landingPage")


@dataclass(frozen=True)
class Spec:
    model: type[DayFigures]
    dimensions: tuple[str, ...]
    figures: dict[str, str]
    # The columns that name the row, besides its place.
    names: tuple[str, ...] = ()
    # Only rows with some of this figure.
    some: str = ""
    # The column that says how full an answer is (`AnalyticsPart.adds_up`).
    counts: str = "sessions"
    # Only pages with one of `AnalyticsProperty.not_found_titles` in their title.
    titled: bool = False

    @property
    def placed(self) -> bool:
        """Whether its first two splits are a host and a path."""
        return self.model not in (TotalDay, HostDay)


SPECS: dict[Kind, Spec] = {
    Kind.TOTAL: Spec(TotalDay, (), WHOLE),
    Kind.HOST: Spec(HostDay, ("hostName",), WHOLE, ("host",)),
    Kind.LANDING: Spec(LandingDay, WHERE, SESSIONS),
    Kind.CHANNEL: Spec(LandingChannelDay, (*WHERE, "sessionDefaultChannelGroup"), SESSIONS, ("channel",)),
    Kind.SOURCE: Spec(LandingSourceDay, (*WHERE, "sessionSource", "sessionMedium"), SESSIONS, ("source_id",)),
    Kind.COUNTRY: Spec(LandingCountryDay, (*WHERE, "countryId"), SESSIONS, ("country",)),
    Kind.DEVICE: Spec(LandingDeviceDay, (*WHERE, "deviceCategory"), SESSIONS, ("device",)),
    Kind.PAGE: Spec(PageViewDay, ("hostName", "pagePath"), PAGE, counts="views"),
    Kind.EVENT: Spec(
        KeyEventDay,
        (*WHERE, "eventName"),
        {"keyEvents": "key_events"},
        ("event",),
        "keyEvents",
        "key_events",
    ),
    Kind.NOT_FOUND: Spec(
        NotFoundDay,
        ("hostName", "pagePath", "pageTitle", "pageReferrer"),
        {"screenPageViews": "views", "activeUsers": "people"},
        ("title", "came"),
        counts="views",
        titled=True,
    ),
}
# The rest can be parts of one: Google shares a key event between visits.
WHOLE_NUMBERS = {"sessions", "engaged", "seconds", "new_people", "people", "active", "views", "scrolled"}
