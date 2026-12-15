import httpx
import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from briefs import sample
from briefs.models import Brief, Draft

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("The sample must not use the network")

    monkeypatch.setattr(httpx, "get", refuse)
    monkeypatch.setattr(httpx, "post", refuse)
    monkeypatch.setattr(httpx.Client, "send", refuse)


def test_the_sample_is_refused_outside_development(owner, settings):
    settings.DEBUG = False
    with pytest.raises(CommandError, match="development"):
        call_command("sample")
    assert not Brief.objects.exists()


def test_the_sample_needs_an_account_first(settings):
    settings.DEBUG = True
    with pytest.raises(CommandError, match="create the first account"):
        call_command("sample")


def test_the_sample_builds_a_scored_brief_without_keys_or_network(owner, settings, no_network):
    settings.DEBUG = True
    call_command("sample")
    brief = Brief.objects.get()
    assert brief.status == Brief.Status.READY and brief.keyword == sample.KEYWORD
    assert [c["url"] for c in brief.data["competitors"]] == sample.URLS
    assert all(c["excluded"] is None for c in brief.data["competitors"])
    assert {"gutters", "downpipes", "ladder"} <= {t["term"] for t in brief.data["terms"]}
    draft = Draft.objects.get(brief=brief)
    assert 0 < draft.score < 100 and draft.words > 50

    # Running it again adds nothing.
    call_command("sample")
    assert Brief.objects.count() == 1
