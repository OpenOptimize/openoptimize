"""The two rules of decision 0040, checked on the SQL itself, and the cases that broke
them: rows tied across workspaces, archives cleaned up out of turn, a download for
someone no longer an owner, an account kept with nowhere to go, and a password reset
at the moment of a delete.

Rule 1 (lock order) is also checked on every statement of every test, in conftest.
"""

import threading
from datetime import timedelta

import pytest
from django.db import transaction
from django.test import Client
from django.utils import timezone

from accounts import api as accounts_api
from accounts.models import Invite, Membership, ResetLink, User, Workspace, hold_workspace, new_link_token
from briefs import jobs
from briefs.models import Brief, Draft, Job
from workspaces import exports
from workspaces.delete import Mixed, delete_workspace, lock
from workspaces.models import ExportPart, WorkspaceExport

from .helpers import send, without_workspace_keys
from .sqlguard import LockOrder, Scope, Wrapped, watching, wrapped
from .test_workspace_export_delete import PASSWORD, _person, _sign_in
from .test_workspace_export_delete import two_workspaces as _two_workspaces
from .test_workspace_export_delete_edges import (
    _accept,
    _delete,
    _finished,
    _in_thread,
    _invite,
    _waiting_on_a_lock,
    live_sessions,
)

two_workspaces = _two_workspaces

pytestmark = pytest.mark.django_db(transaction=True)


def _expired(workspace: Workspace, user: User, **extra) -> WorkspaceExport:
    export = WorkspaceExport.objects.create(
        workspace=workspace,
        requested_by=user,
        status=WorkspaceExport.Status.READY,
        expires=timezone.now() - timedelta(hours=1),
        **extra,
    )
    ExportPart.objects.create(workspace=workspace, export=export, number=0, data=b"old")
    return export


# --- rule 2: every statement names the workspace ----------------------------------


def test_delete_export_download_and_clean_up_name_the_workspace_in_every_statement(owner, two_workspaces):
    a, b, sam = two_workspaces["a"], two_workspaces["b"], two_workspaces["sam"]
    _expired(a, sam)
    _expired(b, two_workspaces["b_owner"])
    a = Workspace.objects.select_related("organisation").get(id=a.id)

    scope = Scope(a)
    with scope.watch():
        export = exports.start(a, sam)
    job = jobs.claim((exports.JOB_KIND,))
    with scope.watch():
        jobs.run(job)
        found = exports.download(a, sam, export.id)
        assert found is not None
        assert b"".join(found[1])
        exports.purge_expired(a)
        with transaction.atomic():
            delete_workspace(lock(a.id))
    assert scope.statements
    assert scope.problems() == [], "\n".join(scope.problems())

    # The worker's own housekeeping covers every workspace, one at a time.
    _expired(b, two_workspaces["b_owner"])
    every = Scope(None)
    with every.watch():
        assert exports.purge_expired() >= 1
    assert every.problems() == []


def test_the_scope_check_catches_a_statement_that_forgets_the_workspace(owner, two_workspaces):
    a = two_workspaces["a"]
    scope = Scope(a)
    with scope.watch():
        list(Brief.objects.all())  # every workspace's briefs
        list(Draft.objects.filter(workspace=a).order_by("brief__created"))  # a join that forgets it
        Brief.objects.filter(workspace=a).count()  # fine
    assert len(scope.problems()) == 2


@pytest.mark.no_lock_order_check
def test_the_lock_order_check_catches_a_lock_taken_too_late(owner, two_workspaces):
    a, sam = two_workspaces["a"], two_workspaces["sam"]
    checker = LockOrder()
    with watching(checker), transaction.atomic():
        # A row of the workspace locked first, then a row inserted that needs the workspace.
        Invite.objects.filter(workspace=a).update(revoked=timezone.now())
        _invite(a, "late@example.com", sam)
    assert len(checker.problems) == 1


@pytest.mark.no_lock_order_check
def test_the_lock_order_check_catches_a_row_inserted_without_its_workspace_held(owner, two_workspaces):
    a, sam = two_workspaces["a"], two_workspaces["sam"]
    checker = LockOrder()
    with watching(checker), transaction.atomic():
        # Nothing else held: the commit still locks the workspace after the account.
        _invite(a, "unheld@example.com", sam)
    assert len(checker.problems) == 1
    checker = LockOrder()
    with watching(checker), transaction.atomic():
        hold_workspace(a.id)
        _invite(a, "held@example.com", sam)
    assert checker.problems == []
    checker = LockOrder()
    with watching(checker), transaction.atomic():
        # A hold on another workspace does not cover this one.
        hold_workspace(two_workspaces["b"].id)
        _invite(a, "elsewhere@example.com", sam)
    assert len(checker.problems) == 1


@pytest.mark.no_lock_order_check
def test_the_lock_order_check_catches_a_workspace_held_shared_then_taken_for_update(owner, two_workspaces):
    a = two_workspaces["a"]
    checker = LockOrder()
    with watching(checker), transaction.atomic():
        # Two of these at once each hold the workspace shared and wait to take it alone.
        hold_workspace(a.id)
        Workspace.objects.select_for_update().get(id=a.id)
    assert len(checker.problems) == 1


@pytest.mark.no_lock_order_check
def test_the_lock_order_check_lets_a_workspace_delete_take_its_workspace_first(owner, two_workspaces):
    a = two_workspaces["a"]
    checker = LockOrder()
    with watching(checker), transaction.atomic():
        delete_workspace(lock(a.id))
    assert checker.problems == []


def test_the_lock_order_check_is_in_place_once_however_many_tests_ran_before(owner):
    # Its own check, from conftest, and none left by the tests before it (issue #314).
    assert wrapped() == Wrapped(transactions=1, checks=1, connection=1)


@pytest.mark.no_lock_order_check
def test_the_lock_order_check_undoes_exactly_what_it_added(owner):
    nothing = Wrapped(transactions=1, checks=0, connection=0)
    assert wrapped() == nothing
    for _ in range(3):
        with watching(LockOrder()):
            assert wrapped() == Wrapped(transactions=1, checks=1, connection=1)
    with pytest.raises(ZeroDivisionError), watching(LockOrder()):
        1 / 0  # noqa: B018 - a test that fails part way
    assert wrapped() == nothing


@pytest.mark.no_lock_order_check
def test_a_patch_undone_after_the_lock_order_check_ends_does_not_bring_it_back(owner):
    # What left it wrapped across tests: `monkeypatch` puts back what it found, and is undone
    # after the check has gone.
    before = transaction.Atomic.__enter__

    def over(found):
        return lambda self: found(self)

    for _ in range(3):
        with pytest.MonkeyPatch.context() as outlasts:
            with watching(LockOrder()):
                patch = over(transaction.Atomic.__enter__)
                outlasts.setattr(transaction.Atomic, "__enter__", patch)
            # The check has gone and left the test's own patch alone.
            assert transaction.Atomic.__enter__ is patch
            assert wrapped() == Wrapped(transactions=1, checks=0, connection=0)
    assert transaction.Atomic.__enter__ is before
    assert wrapped() == Wrapped(transactions=1, checks=0, connection=0)


# --- rows tied across workspaces --------------------------------------------------


def test_a_row_here_tied_to_a_row_there_stops_the_delete(owner, two_workspaces):
    """The child side: a draft of A on a brief of B. Deleting A would leave B's brief
    without its draft."""
    a, b = two_workspaces["a"], two_workspaces["b"]
    bravo = _sign_in("bravo@example.com")
    lonely = Brief.objects.create(workspace=b, keyword="b's brief", country="AU", status=Brief.Status.READY)
    with without_workspace_keys("briefs_draft"):
        Draft.objects.create(workspace=a, brief=lonely)
        before = {m: m.objects.count() for m in (Brief, Draft, Job, WorkspaceExport)}

        response = _delete(owner, a)

        assert response.status_code == 409
        assert {m: m.objects.count() for m in before} == before
        assert Workspace.objects.filter(id=a.id).exists()
        assert bravo.get("/api/briefs").status_code == 200


def test_clean_up_never_deletes_another_workspaces_rows(owner, two_workspaces):
    a, b, sam = two_workspaces["a"], two_workspaces["b"], two_workspaces["sam"]
    old = _expired(a, sam)
    # A part of B's that points at A's archive.
    theirs = ExportPart.objects.create(workspace=b, export=old, number=1, data=b"b's part")

    exports.purge_expired(a)
    exports.purge_expired()
    exports.replace_older(a.id, sam.id, timezone.now() + timedelta(days=1))

    assert ExportPart.objects.filter(id=theirs.id).exists()
    assert WorkspaceExport.objects.filter(id=old.id).exists()  # left alone, not cascaded


# --- archives replaced in turn ----------------------------------------------------


def test_an_older_export_never_removes_a_newer_one(owner, two_workspaces):
    a, sam = two_workspaces["a"], two_workspaces["sam"]
    now = timezone.now()
    ready = {"status": WorkspaceExport.Status.READY, "expires": now + timedelta(hours=1)}
    first = WorkspaceExport.objects.create(workspace=a, requested_by=sam, **ready)
    second = WorkspaceExport.objects.create(workspace=a, requested_by=sam, **ready)
    WorkspaceExport.objects.filter(id=first.id).update(created=now - timedelta(minutes=5))
    WorkspaceExport.objects.filter(id=second.id).update(created=now)

    # The first one's worker paused before its clean-up and runs it after the second's.
    exports.replace_older(a.id, sam.id, now)
    exports.replace_older(a.id, sam.id, now - timedelta(minutes=5))

    assert not WorkspaceExport.objects.filter(id=first.id).exists()
    assert WorkspaceExport.objects.filter(id=second.id).exists()


# --- a download is for an owner ---------------------------------------------------


def test_an_owner_demoted_while_their_export_is_made_cannot_download_it(owner, two_workspaces):
    a, sam = two_workspaces["a"], two_workspaces["sam"]
    _person(a, "second-owner@example.com", "owner")
    export = exports.start(Workspace.objects.get(id=a.id), sam)
    # Another owner demotes them before the archive is ready: it is not made (decision 0051).
    Membership.objects.filter(user=sam).update(role=Membership.Role.MEMBER)
    jobs.run(jobs.claim((exports.JOB_KIND,)))
    made = WorkspaceExport.objects.get(id=export.id)
    assert (made.status, made.error) == (WorkspaceExport.Status.FAILED, exports.NO_LONGER)

    assert exports.download(Workspace.objects.get(id=a.id), sam, export.id) is None


# --- an account kept with no workspace left ---------------------------------------


def test_an_account_kept_for_another_workspaces_rows_can_join_it_again(owner, two_workspaces):
    a, b = two_workspaces["a"], two_workspaces["b"]
    # Joined B from an invite, was removed from B, then joined A. B's invite still names them.
    roamer = _person(a, "roamer@example.com")
    _invite(b, "roamer@example.com", two_workspaces["b_owner"], accepted=timezone.now(), accepted_by=roamer)

    assert _delete(owner, a).status_code == 204

    roamer.refresh_from_db()
    assert not roamer.is_active  # kept as the name on B's invite, but in no workspace
    token = _invite(b, "roamer@example.com", two_workspaces["b_owner"])
    assert _accept(token).status_code == 200
    assert Membership.objects.filter(user=roamer, organisation_id=b.organisation_id).exists()


# --- a password reset at the moment of a delete -----------------------------------


def test_a_password_reset_during_a_delete_does_not_deadlock_it(owner, two_workspaces, monkeypatch):
    a, sam = two_workspaces["a"], two_workspaces["sam"]
    member = User.objects.get(email="member@example.com")
    token, token_hash = new_link_token()
    ResetLink.objects.create(
        workspace=a,
        user=member,
        token_hash=token_hash,
        created_by=sam,
        expires=timezone.now() + timedelta(hours=1),
    )
    holding, release = threading.Event(), threading.Event()
    real = User.set_password

    def slow_set_password(self, raw):
        # The reset has taken its locks; the account's row is written next.
        if threading.current_thread() is not threading.main_thread() and raw == "N3w-passphrase-for-test":
            holding.set()
            assert release.wait(20)
        return real(self, raw)

    monkeypatch.setattr(User, "set_password", slow_set_password)
    reset_client = Client(enforce_csrf_checks=True)
    resetter, reset = _in_thread(
        lambda: send(
            reset_client, "post", f"/api/access/reset/{token}", {"password": "N3w-passphrase-for-test"}
        )
    )
    assert holding.wait(20)
    deleter, deleted = _in_thread(lambda: _delete(owner, a))
    assert _waiting_on_a_lock(deleted, reset), deleted
    release.set()
    _finished(resetter)
    _finished(deleter)

    assert "error" not in reset and "error" not in deleted, (reset, deleted)
    assert reset["value"].status_code == 200
    assert deleted["value"].status_code == 204
    # The reset's session was stored before the delete looked, so it ended too.
    assert not User.objects.filter(id=member.id).exists()
    assert str(member.id) not in live_sessions()
    assert reset_client.get("/api/session").json()["user"] is None


def test_reset_consumption_takes_its_locks_in_rule_order(owner, two_workspaces):
    a, sam = two_workspaces["a"], two_workspaces["sam"]
    member = User.objects.get(email="member@example.com")
    token, link = accounts_api.make_reset_link(member, a, sam)
    checker = LockOrder()
    with watching(checker):
        used = send(
            Client(enforce_csrf_checks=True), "post", f"/api/access/reset/{token}", {"password": PASSWORD}
        )
    assert used.status_code == 200
    assert checker.problems == []
    assert ResetLink.objects.get(id=link.id).used is not None


def test_a_mixed_delete_raises_before_anything_goes(owner, two_workspaces):
    a, b = two_workspaces["a"], two_workspaces["b"]
    lonely = Brief.objects.create(workspace=b, keyword="tied", country="AU")
    with without_workspace_keys("briefs_draft"):
        Draft.objects.create(workspace=a, brief=lonely)
        with pytest.raises(Mixed), transaction.atomic():
            delete_workspace(lock(a.id))
        assert Brief.objects.filter(workspace=a).exists()
