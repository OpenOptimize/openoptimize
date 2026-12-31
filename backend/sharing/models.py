"""What is shared from a site. See docs/decisions/0232."""

from __future__ import annotations

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.db import models

from briefs.models import TokenLink
from sites.models import Site


class SiteLink(TokenLink):
    """A link that opens some of one site's figures without an account, until it is ended or runs
    out. What it shows is `shows.Shows`, and nothing else is ever sent through it."""

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="+")
    # Who it is for, for the people here. Never sent through the link.
    name = models.CharField(max_length=120, blank=True)
    shows = models.JSONField()
    # Hashed, as an account's is. Empty for a link that opens without one.
    password = models.CharField(max_length=128, blank=True, default="")
    ends = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    created = models.DateTimeField(auto_now_add=True)
    revoked = models.DateTimeField(null=True, blank=True)
    last_used = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created"]

    def lock_with(self, password: str) -> None:
        self.password = make_password(password) if password else ""

    def opens_with(self, password: str) -> bool:
        return check_password(password, self.password)
