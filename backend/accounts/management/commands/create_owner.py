"""Create the first owner from the server, so nobody has to race to the setup page.

    docker compose exec web python manage.py create_owner --email you@example.com

It asks for the password. For a script, put the password in a file and pass
--password-file. A password is never taken as an argument and never printed.
"""

from __future__ import annotations

from getpass import getpass
from pathlib import Path

from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email

from accounts.models import User
from accounts.setup import create_first_owner

ALREADY_SET_UP = "This install already has an owner. Nothing was changed."


class Command(BaseCommand):
    help = "Create the first owner, with their organisation and workspace. Works once."

    def add_arguments(self, parser) -> None:
        parser.add_argument("--email", required=True, help="The owner's email address.")
        parser.add_argument("--name", help="The owner's name. Defaults to the start of the email.")
        parser.add_argument("--workspace-name", default="My workspace", help="Defaults to 'My workspace'.")
        parser.add_argument(
            "--password-file",
            help="Read the password from this file instead of asking for it.",
        )

    def handle(
        self,
        *args,
        email: str,
        name: str | None,
        workspace_name: str,
        password_file: str | None,
        **options,
    ) -> None:
        email = email.strip().lower()
        try:
            validate_email(email)
        except ValidationError as error:
            raise CommandError(f"{email} is not an email address.") from error
        # Checked first so a finished install never asks for a password it will not use.
        if User.objects.exists():
            raise CommandError(ALREADY_SET_UP)
        password = self._password(password_file)
        try:
            password_validation.validate_password(password)
        except ValidationError as error:
            raise CommandError(" ".join(error.messages)) from error
        owner_name = (name or email.split("@")[0]).strip()[:120] or "Owner"
        account = create_first_owner(
            email, password, owner_name, workspace_name.strip()[:120] or "My workspace"
        )
        if account is None:
            # Someone set it up between the check above and now.
            raise CommandError(ALREADY_SET_UP)
        self.stdout.write(f"Created the owner {email} and the workspace {account[1].name}.")
        self.stdout.write("Sign in with that email and the password you gave.")

    def _password(self, password_file: str | None) -> str:
        if password_file:
            try:
                text = Path(password_file).read_text(encoding="utf-8")
            except OSError as error:
                raise CommandError(f"Could not read the password file {password_file}.") from error
            password = text.removesuffix("\n").removesuffix("\r")
        else:
            password = getpass("Password: ")
            if getpass("Password (again): ") != password:
                raise CommandError("The two passwords do not match. Nothing was changed.")
        if not password:
            raise CommandError("The password is empty. Nothing was changed.")
        return password
