from io import StringIO

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from accounts.models import Membership, Organisation, User, Workspace

from .helpers import OWNER, send

pytestmark = pytest.mark.django_db(transaction=True)

PASSWORD = "a long enough passphrase"


def run(*args: str, stdout: StringIO | None = None) -> None:
    call_command("create_owner", *args, stdout=stdout or StringIO(), stderr=StringIO())


@pytest.fixture
def password_file(tmp_path):
    path = tmp_path / "password"
    path.write_text(f"{PASSWORD}\n")
    return str(path)


def test_it_creates_the_owner_organisation_and_workspace(password_file, client):
    run("--email", "Boss@Example.com", "--password-file", password_file)

    user = User.objects.get()
    assert user.email == "boss@example.com" and user.name == "boss"
    workspace = Workspace.objects.get()
    assert workspace.name == "My workspace"
    assert Organisation.objects.get().id == workspace.organisation_id
    assert Membership.objects.get(user=user).role == Membership.Role.OWNER
    # The trailing newline is not part of the password.
    assert client.login(email="boss@example.com", password=PASSWORD)


def test_it_takes_a_name_and_a_workspace_name(password_file):
    run(
        "--email",
        "a@example.com",
        "--name",
        "Ada",
        "--workspace-name",
        "Ada's team",
        "--password-file",
        password_file,
    )

    assert User.objects.get().name == "Ada"
    assert Workspace.objects.get().name == "Ada's team"


def test_it_asks_for_the_password_twice(monkeypatch):
    answers = iter([PASSWORD, PASSWORD])
    monkeypatch.setattr("accounts.management.commands.create_owner.getpass", lambda prompt: next(answers))

    run("--email", "a@example.com")

    assert User.objects.get().check_password(PASSWORD)


def test_it_refuses_passwords_that_do_not_match(monkeypatch):
    answers = iter([PASSWORD, "something else entirely"])
    monkeypatch.setattr("accounts.management.commands.create_owner.getpass", lambda prompt: next(answers))

    with pytest.raises(CommandError, match="do not match"):
        run("--email", "a@example.com")
    assert not User.objects.exists()


@pytest.mark.parametrize("flag", ["--password", "--pass", "--passw", "--PASSWORD", "-p", "--password-fil"])
def test_it_has_no_password_argument(flag):
    # argparse would otherwise take an abbreviation as --password-file and print it in the error.
    with pytest.raises(CommandError) as raised:
        run("--email", "a@example.com", flag, PASSWORD)
    assert "cannot be given as an argument" in str(raised.value)
    assert PASSWORD not in str(raised.value)
    assert not User.objects.exists()


def test_a_password_typed_with_no_flag_or_with_equals_is_not_echoed():
    for args in (["bare " + PASSWORD], [f"--password={PASSWORD}"]):
        with pytest.raises(CommandError) as raised:
            run("--email", "a@example.com", *args)
        assert PASSWORD not in str(raised.value)


def test_a_password_file_option_with_no_value_is_reported_as_that():
    with pytest.raises(CommandError, match="expected one argument"):
        run("--email", "a@example.com", "--password-file")


def test_it_stops_cleanly_when_no_password_can_be_read(monkeypatch):
    def eof(prompt):
        raise EOFError

    monkeypatch.setattr("accounts.management.commands.create_owner.getpass", eof)
    with pytest.raises(CommandError, match="--password-file"):
        run("--email", "a@example.com")
    assert not User.objects.exists()


def test_it_never_prints_the_password(password_file, monkeypatch):
    out, err = StringIO(), StringIO()
    call_command(
        "create_owner", "--email", "a@example.com", "--password-file", password_file, stdout=out, stderr=err
    )
    assert PASSWORD not in out.getvalue() + err.getvalue()

    # Nor does a refusal, wherever the password came from.
    for args in (
        ["--email", "b@example.com", "--password-file", password_file],
        ["--email", "not an email", "--password-file", password_file],
        ["--email", "b@example.com", "--password-file", password_file, "--name"],
    ):
        with pytest.raises(CommandError) as raised:
            run(*args)
        assert PASSWORD not in str(raised.value)


def test_it_refuses_a_weak_password_and_changes_nothing(tmp_path):
    path = tmp_path / "weak"
    path.write_text("short\n")

    with pytest.raises(CommandError) as raised:
        run("--email", "a@example.com", "--password-file", str(path))
    assert "short" not in str(raised.value).replace("too short", "")
    assert not User.objects.exists() and not Workspace.objects.exists()


def test_it_refuses_a_bad_email_and_a_missing_file(password_file, tmp_path):
    with pytest.raises(CommandError, match="not an email"):
        run("--email", "nobody", "--password-file", password_file)
    with pytest.raises(CommandError, match="Could not read"):
        run("--email", "a@example.com", "--password-file", str(tmp_path / "missing"))
    assert not User.objects.exists()


def test_it_refuses_a_second_time_and_changes_nothing(password_file):
    run("--email", "first@example.com", "--password-file", password_file)

    with pytest.raises(CommandError, match="already has an owner"):
        run("--email", "second@example.com", "--password-file", password_file)

    assert list(User.objects.values_list("email", flat=True)) == ["first@example.com"]
    assert Workspace.objects.count() == 1 and Organisation.objects.count() == 1


def test_it_refuses_when_the_browser_setup_made_the_owner(client, password_file):
    assert send(client, "post", "/api/setup", OWNER).status_code == 200

    with pytest.raises(CommandError, match="already has an owner"):
        run("--email", "second@example.com", "--password-file", password_file)
    assert User.objects.count() == 1


def test_the_browser_stops_offering_setup_once_there_is_an_owner(client, password_file):
    assert client.get("/api/session").json()["setup_needed"] is True

    run("--email", "a@example.com", "--password-file", password_file)

    assert client.get("/api/session").json()["setup_needed"] is False
    assert send(client, "post", "/api/setup", OWNER).status_code == 409


def test_the_browser_setup_can_be_turned_off(client, settings, password_file):
    settings.SETUP_IN_BROWSER = False

    assert client.get("/api/session").json()["setup_needed"] is False
    assert send(client, "post", "/api/setup", OWNER).status_code == 403
    assert not User.objects.exists()

    # The command still works, and then the owner can sign in as usual.
    run("--email", "a@example.com", "--password-file", password_file)
    assert User.objects.count() == 1
