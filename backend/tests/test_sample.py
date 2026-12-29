from io import StringIO
from stat import S_IMODE

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from accounts.models import Membership, User, Workspace
from briefs import sample
from briefs.models import Brief, Draft
from engine import cache

from .helpers import OWNER

pytestmark = pytest.mark.django_db(transaction=True)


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
    # Each opens to what its answers said and the pages they cited.
    assert all(set(f["quotes"]) == set(f["samples"]) and all(f["quotes"].values()) for f in facts)
    assert any(s["citations"] for s in brief.data["ai"]["samples"])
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


def test_the_sample_never_asks_google_even_with_a_key(owner, settings, no_network, monkeypatch):
    settings.DEBUG = True
    monkeypatch.setenv("GOOGLE_LANGUAGE_API_KEY", "not-a-real-key")
    call_command("sample")
    assert "google" not in Brief.objects.get().data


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


# --- a published install: DEBUG off, a named workspace ------------------------------------------


def test_the_sample_loads_into_a_named_workspace_with_debug_off(owner, settings, no_network):
    settings.DEBUG = False
    workspace = Workspace.objects.get()
    stdout = StringIO()

    call_command("sample", "--workspace", workspace.name, stdout=stdout)

    brief = Brief.objects.get(workspace=workspace)
    assert brief.keyword == sample.KEYWORD and brief.status == Brief.Status.READY
    assert Draft.objects.get(brief=brief).score > 0
    assert f"/briefs/{brief.id}" in stdout.getvalue()
    # It spent nothing and made no account.
    assert brief.data["ai"]["cost"] == 0
    assert User.objects.count() == 1 and Workspace.objects.count() == 1


def test_a_workspace_can_be_named_by_id_or_by_name_in_any_case(owner, settings, no_network):
    settings.DEBUG = False
    workspace = Workspace.objects.get()

    call_command("sample", "--workspace", str(workspace.id).upper(), stdout=StringIO())
    call_command("sample", "--workspace", workspace.name.upper(), stdout=StringIO())

    assert Brief.objects.count() == 1


def test_a_workspace_that_does_not_exist_is_refused_and_nothing_is_made(settings, no_network):
    settings.DEBUG = False

    with pytest.raises(CommandError, match="No workspace has the id or name Nowhere"):
        call_command("sample", "--workspace", "Nowhere")
    assert not User.objects.exists() and not Workspace.objects.exists() and not Brief.objects.exists()


def test_two_workspaces_with_one_name_need_the_id(owner, settings, no_network):
    settings.DEBUG = False
    first = Workspace.objects.get()
    twin = Workspace.objects.create(organisation=first.organisation, name=first.name)

    with pytest.raises(CommandError, match="Pass its id"):
        call_command("sample", "--workspace", first.name)
    call_command("sample", "--workspace", str(twin.id), stdout=StringIO())
    assert Brief.objects.get().workspace_id == twin.id


def test_debug_off_needs_a_named_workspace_and_refuses_the_development_options(owner, settings):
    settings.DEBUG = False
    for args in ([], ["--email", OWNER["email"]], ["--with-account"]):
        with pytest.raises(CommandError, match="development"):
            call_command("sample", *args)
    assert not Brief.objects.exists()


def test_running_it_twice_adds_nothing_and_says_so(owner, settings, no_network):
    settings.DEBUG = False
    call_command("sample", "--workspace", Workspace.objects.get().name, stdout=StringIO())
    stdout = StringIO()

    call_command("sample", "--workspace", Workspace.objects.get().name, stdout=stdout)

    assert Brief.objects.count() == 1 and Draft.objects.count() == 1
    assert "already" in stdout.getvalue() and "--replace" in stdout.getvalue()


def test_replace_refreshes_the_sample_and_leaves_other_briefs_alone(owner, settings, no_network):
    settings.DEBUG = False
    workspace = Workspace.objects.get()
    other = Brief.objects.create(workspace=workspace, keyword="mine", title="Mine")
    call_command("sample", "--workspace", workspace.name, stdout=StringIO())
    old = Brief.objects.get(keyword=sample.KEYWORD)
    Draft.objects.filter(brief=old).update(seo_title="Edited by someone")

    stdout = StringIO()
    call_command("sample", "--workspace", workspace.name, "--replace", stdout=stdout)

    new = Brief.objects.get(keyword=sample.KEYWORD)
    assert new.id != old.id and not Brief.objects.filter(id=old.id).exists()
    assert Draft.objects.get(brief=new).seo_title == sample.SEO_TITLE
    assert Brief.objects.filter(id=other.id).exists() and Brief.objects.count() == 2
    assert "Replaced the sample brief" in stdout.getvalue()


def test_replace_with_no_sample_there_just_adds_it(owner, settings, no_network):
    settings.DEBUG = False
    call_command("sample", "--workspace", Workspace.objects.get().name, "--replace", stdout=StringIO())

    assert Brief.objects.filter(keyword=sample.KEYWORD).count() == 1


def test_replace_does_not_touch_another_workspaces_sample(owner, settings, no_network):
    settings.DEBUG = False
    first = Workspace.objects.get()
    second = Workspace.objects.create(organisation=first.organisation, name="Second")
    call_command("sample", "--workspace", str(first.id), stdout=StringIO())
    call_command("sample", "--workspace", str(second.id), stdout=StringIO())

    call_command("sample", "--workspace", str(first.id), "--replace", stdout=StringIO())

    assert Brief.objects.filter(workspace=second, keyword=sample.KEYWORD).count() == 1
    assert Brief.objects.filter(workspace=first, keyword=sample.KEYWORD).count() == 1


def test_replace_cannot_be_combined_with_a_new_account(settings, tmp_path):
    settings.DEBUG = True
    settings.REPO_DIR = tmp_path
    with pytest.raises(CommandError, match="--replace"):
        call_command("sample", "--with-account", "--replace")
    assert not User.objects.exists()


def test_a_workspace_named_like_an_id_can_still_be_found_by_name(owner, settings, no_network):
    settings.DEBUG = False
    workspace = Workspace.objects.get()
    Workspace.objects.filter(id=workspace.id).update(name="0123456789abcdef0123456789abcdef")

    call_command("sample", "--workspace", "0123456789abcdef0123456789abcdef", stdout=StringIO())

    assert Brief.objects.get().workspace_id == workspace.id


def test_a_failed_replace_leaves_the_old_sample_in_place(owner, settings, no_network, monkeypatch):
    settings.DEBUG = False
    workspace = Workspace.objects.get()
    call_command("sample", "--workspace", workspace.name, stdout=StringIO())
    old = Brief.objects.get()

    def broken(*args, **kwargs):
        raise RuntimeError("the builder failed")

    monkeypatch.setattr(sample.engine_build, "build", broken)
    with pytest.raises(RuntimeError):
        call_command("sample", "--workspace", workspace.name, "--replace", stdout=StringIO())

    assert Brief.objects.get().id == old.id and Draft.objects.filter(brief=old).exists()


def test_a_replace_that_cannot_delete_says_so_as_a_command_error(owner, settings, no_network, monkeypatch):
    settings.DEBUG = False
    workspace = Workspace.objects.get()
    call_command("sample", "--workspace", workspace.name, stdout=StringIO())
    monkeypatch.setattr("briefs.api.held_elsewhere", lambda *args: True)

    with pytest.raises(CommandError, match="Nothing was changed"):
        call_command("sample", "--workspace", workspace.name, "--replace", stdout=StringIO())
    assert Brief.objects.count() == 1
