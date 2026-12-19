from io import StringIO
from stat import S_IMODE

import httpx
import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from accounts.models import Membership, User, Workspace
from briefs import sample
from briefs.models import Brief, Draft
from engine import cache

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
    # Facts from the sample's own answers, each with the answers that gave it.
    facts = brief.data["ai"]["facts"]
    assert len(facts) >= 5 and all(len(f["samples"]) >= 2 for f in facts)
    assert any("twice a year" in f["text"] for f in facts)
    # Nothing was paid for them, and none went into the cache a real brief reads.
    assert brief.data["ai"]["cost"] == 0
    assert not list(cache.entries("ai-answer")) and not list(cache.entries("ai-mode"))
    draft = Draft.objects.get(brief=brief)
    assert 0 < draft.score < 100 and draft.words > 50
    # It comes with instructions for the writer, so the writer's brief has something to show.
    assert brief.writer_brief == sample.WRITER_BRIEF

    # Running it again adds nothing.
    call_command("sample")
    assert Brief.objects.count() == 1


def test_sample_with_account_creates_a_sign_in_and_brief_once(settings, tmp_path, client, no_network):
    settings.DEBUG = True
    settings.REPO_DIR = tmp_path
    stdout = StringIO()

    call_command("sample", "--with-account", stdout=stdout)

    user = User.objects.get()
    workspace = Workspace.objects.get()
    assert user.memberships.get(organisation=workspace.organisation).role == Membership.Role.OWNER
    assert Brief.objects.get(workspace=workspace).created_by == user
    (password_file,) = (tmp_path / ".cache").iterdir()
    assert S_IMODE(password_file.stat().st_mode) == 0o600
    password = password_file.read_text().strip()
    assert len(password) >= 10
    assert client.login(email=user.email, password=password)
    assert user.email in stdout.getvalue()
    assert str(password_file) in stdout.getvalue()
    assert password not in stdout.getvalue()

    stdout = StringIO()
    call_command("sample", "--with-account", stdout=stdout)

    assert "already" in stdout.getvalue()
    assert User.objects.count() == Workspace.objects.count() == Brief.objects.count() == 1
    assert list(password_file.parent.iterdir()) == [password_file]
    assert password_file.read_text().strip() == password


def test_sample_with_account_does_nothing_when_an_account_exists(owner, settings, tmp_path):
    settings.DEBUG = True
    settings.REPO_DIR = tmp_path
    stdout = StringIO()
    call_command("sample", "--with-account", stdout=stdout)

    assert "already" in stdout.getvalue()
    assert User.objects.count() == Workspace.objects.count() == 1
    assert not Brief.objects.exists()
    assert not (tmp_path / ".cache").exists()


def test_sample_with_account_is_refused_outside_development(settings, tmp_path):
    settings.DEBUG = False
    settings.REPO_DIR = tmp_path
    with pytest.raises(CommandError, match="development"):
        call_command("sample", "--with-account")
    assert not User.objects.exists()
    assert not (tmp_path / ".cache").exists()
