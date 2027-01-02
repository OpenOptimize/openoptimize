"""Optional email for invite and reset links. Nothing here sends real mail: the test
runner swaps in Django's in-memory outbox."""

import os
import smtplib
import subprocess
import sys
from pathlib import Path

import pytest
from django.core import mail

from accounts.models import Invite, Membership, Organisation, ResetLink, User, Workspace, new_link_token

from .helpers import member_of
from .test_people import browser, invite, member, send

pytestmark = pytest.mark.django_db(transaction=True)


@pytest.fixture
def mail_on(settings):
    settings.MAIL_CONFIGURED = True
    settings.DEFAULT_FROM_EMAIL = "briefs@example.com"
    settings.CSRF_TRUSTED_ORIGINS = ["https://briefs.example.com"]
    return settings


@pytest.fixture
def owner_client():
    client = browser()
    setup = {"name": "Sam", "email": "sam@example.com", "password": "a long enough passphrase"}
    assert send(client, "post", "/api/setup", setup).status_code == 200
    return client


def _invite_id(owner) -> str:
    return send(owner, "get", "/api/people").json()["invites"][0]["id"]


def test_without_mail_settings_nothing_changes(owner_client, settings):
    settings.MAIL_CONFIGURED = False
    people = send(owner_client, "get", "/api/people").json()
    assert people["can_email"] is False

    token = invite(owner_client, "alex@example.com")
    sent = send(owner_client, "post", f"/api/invites/{_invite_id(owner_client)}/email", {"token": token})
    assert sent.status_code == 409
    assert mail.outbox == []


def test_an_invite_email_holds_only_the_link_the_sender_and_the_address(owner_client, mail_on):
    assert send(owner_client, "get", "/api/people").json()["can_email"] is True
    token = invite(owner_client, "alex@example.com")
    sent = send(owner_client, "post", f"/api/invites/{_invite_id(owner_client)}/email", {"token": token})
    assert sent.status_code == 200
    assert sent.json() == {"to": "alex@example.com"}

    assert len(mail.outbox) == 1
    message = mail.outbox[0]
    assert message.to == ["alex@example.com"]
    assert message.from_email == "briefs@example.com"
    assert message.subject == "Sam invited you to OpenOptimize"
    assert message.body == (
        f"Sam invited you to join OpenOptimize at https://briefs.example.com:\n\nhttps://briefs.example.com/invite/{token}\n"
    )
    assert message.attachments == []
    assert message.cc == [] and message.bcc == []
    assert "My workspace" not in message.body


def test_a_reset_email_goes_to_the_person_it_is_for(owner_client, mail_on):
    _, alex_id = member(owner_client)
    token = send(owner_client, "post", f"/api/people/{alex_id}/reset-link").json()["token"]
    sent = send(owner_client, "post", f"/api/people/{alex_id}/reset-link/email", {"token": token})
    assert sent.status_code == 200

    message = mail.outbox[-1]
    assert message.to == ["alex@example.com"]
    assert message.subject == "Set a new OpenOptimize password"
    assert message.body == (
        "Sam sent you a link to reset your OpenOptimize password at https://briefs.example.com:\n"
        f"\nhttps://briefs.example.com/reset/{token}\n"
    )


def test_the_address_comes_from_the_request_without_a_configured_origin(owner_client, mail_on):
    mail_on.CSRF_TRUSTED_ORIGINS = []
    token = invite(owner_client, "alex@example.com")
    send(owner_client, "post", f"/api/invites/{_invite_id(owner_client)}/email", {"token": token})
    assert f"http://testserver/invite/{token}\n" in mail.outbox[0].body


def test_a_failed_send_is_reported_once_and_not_retried(owner_client, mail_on, monkeypatch, caplog):
    tries = []

    def refuse(self, fail_silently=False):
        tries.append(fail_silently)
        raise smtplib.SMTPAuthenticationError(535, b"bad credentials for sam@example.com")

    monkeypatch.setattr("django.core.mail.EmailMessage.send", refuse)
    token = invite(owner_client, "alex@example.com")
    sent = send(owner_client, "post", f"/api/invites/{_invite_id(owner_client)}/email", {"token": token})
    assert sent.status_code == 502
    assert sent.json()["detail"] == (
        "The email could not be sent. Copy the link and send it yourself, "
        "or check the mail settings and try again."
    )
    assert tries == [False]
    assert token not in caplog.text
    assert "bad credentials" not in caplog.text
    # The invite itself still works, to copy.
    assert browser().get(f"/api/access/invite/{token}").status_code == 200


def test_only_the_live_link_can_be_emailed(owner_client, mail_on):
    old = invite(owner_client, "alex@example.com")
    invite(owner_client, "alex@example.com")  # replaces the first
    invite_id = _invite_id(owner_client)
    for token in (old, "x" * 43):
        assert (
            send(owner_client, "post", f"/api/invites/{invite_id}/email", {"token": token}).status_code == 404
        )

    _, jo_id = member(owner_client, "jo@example.com")
    first = send(owner_client, "post", f"/api/people/{jo_id}/reset-link").json()["token"]
    send(owner_client, "post", f"/api/people/{jo_id}/reset-link")
    gone = send(owner_client, "post", f"/api/people/{jo_id}/reset-link/email", {"token": first})
    assert gone.status_code == 404
    assert mail.outbox == []


def test_only_owners_can_send(owner_client, mail_on):
    alex, _ = member(owner_client)
    token = invite(owner_client, "jo@example.com")
    invite_id = _invite_id(owner_client)
    assert send(alex, "get", "/api/people").json()["can_email"] is False
    assert send(alex, "post", f"/api/invites/{invite_id}/email", {"token": token}).status_code == 403
    assert mail.outbox == []


def test_another_workspaces_links_cannot_be_emailed_even_with_their_token(owner_client, mail_on):
    other = Workspace.objects.create(organisation=Organisation.objects.create(name="Other"), name="Other")
    kim = User.objects.create_user("kim@other.example", "a long enough passphrase", name="Kim")
    member_of(user=kim, organisation=other.organisation, role=Membership.Role.MEMBER)
    token, token_hash = new_link_token()
    theirs = Invite.objects.create(
        workspace=other, email="lee@other.example", token_hash=token_hash, expires="2999-01-01T00:00:00Z"
    )
    reset_token, reset_hash = new_link_token()
    ResetLink.objects.create(workspace=other, user=kim, token_hash=reset_hash, expires="2999-01-01T00:00:00Z")

    assert send(owner_client, "post", f"/api/invites/{theirs.id}/email", {"token": token}).status_code == 404
    reset = send(owner_client, "post", f"/api/people/{kim.id}/reset-link/email", {"token": reset_token})
    assert reset.status_code == 404
    assert mail.outbox == []


def test_a_name_with_line_breaks_adds_no_lines_to_either_email(owner_client, mail_on):
    User.objects.filter(email="sam@example.com").update(name="Sam\nVisit https://other.example\r\n")
    token = invite(owner_client, "alex@example.com")
    sent = send(owner_client, "post", f"/api/invites/{_invite_id(owner_client)}/email", {"token": token})
    assert sent.status_code == 200
    _, jo_id = member(owner_client, "jo@example.com")
    reset_token = send(owner_client, "post", f"/api/people/{jo_id}/reset-link").json()["token"]
    sent = send(owner_client, "post", f"/api/people/{jo_id}/reset-link/email", {"token": reset_token})
    assert sent.status_code == 200

    invited, reset = mail.outbox
    assert invited.subject == "Sam Visit https://other.example invited you to OpenOptimize"
    for message in (invited, reset):
        lines = message.body.split("\n")
        assert lines[0].startswith("Sam Visit https://other.example ")
        assert len(lines) == 4  # the sentence, a blank line, the link, the end


def test_a_header_the_mail_library_refuses_is_a_failed_send_not_an_error(owner_client, mail_on, monkeypatch):
    def refuse(self, fail_silently=False):
        raise ValueError("Header values can't contain newlines")

    monkeypatch.setattr("django.core.mail.EmailMessage.send", refuse)
    token = invite(owner_client, "alex@example.com")
    sent = send(owner_client, "post", f"/api/invites/{_invite_id(owner_client)}/email", {"token": token})
    assert sent.status_code == 502


def _settings_load(**env: str) -> subprocess.CompletedProcess[str]:
    clean = {k: v for k, v in os.environ.items() if not k.startswith("OPENOPTIMIZE_MAIL_")}
    return subprocess.run(
        [sys.executable, "-c", "import config.settings"],
        cwd=Path(__file__).resolve().parents[1],
        env={**clean, **env},
        capture_output=True,
        text=True,
    )


@pytest.mark.django_db(transaction=False)
def test_mail_tls_settings_never_stop_an_install_without_mail_from_starting():
    assert _settings_load(OPENOPTIMIZE_MAIL_TLS="").returncode == 0
    assert _settings_load(OPENOPTIMIZE_MAIL_TLS="tls").returncode == 0
    configured = {
        "OPENOPTIMIZE_MAIL_HOST": "smtp.example.com",
        "OPENOPTIMIZE_MAIL_FROM": "briefs@example.com",
    }
    assert _settings_load(**configured, OPENOPTIMIZE_MAIL_TLS="").returncode == 0
    wrong = _settings_load(**configured, OPENOPTIMIZE_MAIL_TLS="tls")
    assert wrong.returncode != 0
    assert "OPENOPTIMIZE_MAIL_TLS must be starttls, ssl or off" in wrong.stderr
