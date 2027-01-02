"""What a site counts as worth working on, for whoever runs it to change. See
docs/decisions/0114. Only what was changed is stored, so a better starting limit reaches every
site that kept to the old one."""

from __future__ import annotations

from ninja import Field, Schema

from .models import Site


class Limits(Schema):
    # Losing clicks: down by at least this share of the page's own clicks...
    losing_percent: float = Field(default=20, gt=0, le=100)
    # ...and by at least this share of the whole site's, kept between a least and a most.
    losing_share: float = Field(default=5, ge=0, le=100)
    losing_least: int = Field(default=5, ge=1, le=1_000_000)
    losing_most: int = Field(default=10, ge=1, le=1_000_000)
    # Close to the top: positions, and how often it was shown.
    close_from: float = Field(default=4, ge=1, le=100)
    close_to: float = Field(default=20, ge=1, le=100)
    close_impressions: int = Field(default=100, ge=1, le=1_000_000_000)


class Refused(ValueError):
    """Limits that contradict each other. The message says how."""


def of(site: Site) -> Limits:
    return Limits(**site.limits)


def changed(limits: Limits) -> dict:
    """What to store for them."""
    if limits.losing_least > limits.losing_most:
        raise Refused("“Always require at least” can’t be higher than “Never require more than”")
    if limits.close_from > limits.close_to:
        raise Refused("The first position can't be below the last")
    usual = Limits().dict()
    return {name: value for name, value in limits.dict().items() if value != usual[name]}
