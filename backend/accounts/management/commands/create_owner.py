"""Create the first owner from the server, so nobody has to race to the setup page.

    docker compose exec web python manage.py create_owner --email you@example.com

It asks for the password. For a script, put the password in a file and pass
--password-file. A password is never taken as an argument and never printed.
"""

from __future__ import annotations

from argparse import SUPPRESS
from getpass import getpass
from pathlib import Path

from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.core.validators import validate_email

from accounts.models import User
from accounts.setup import create_first_owner

PASSWORD_ARGUMENT = (
    "A password cannot be given as an argument. Leave it out to be asked, or use --password-file."
)
ALREADY_SET_UP = "This install already has an owner. Nothing was changed."


class Command(BaseCommand):
    help = "Create the first owner, with their organisation and workspace. Works once."

    def create_parser(self, prog_name, subcommand, **kwargs):
        # argparse echoes what it could not read. Whatever follows a mistyped option could be the
        # password, so the message is replaced before it reaches the terminal or a log.
        parser = super().create_parser(prog_name, subcommand, allow_abbrev=False, **kwargs)
        report = parser.error

        def error(message: str):
            if message.startswith("unrecognized arguments:"):
                # Anything typed that nothing recognises could be the password, flag or no flag.
                message = "unrecognized arguments. " + PASSWORD_ARGUMENT
            elif "--pass" in message and not message.startswith("argument --password-file:"):
                message = PASSWORD_ARGUMENT
            report(message)

        parser.error = error
        return parser

    def add_arguments(self, parser) -> None:
        parser.add_argument("--email", required=True, help="The owner's email address.")
        parser.add_argument("--name", help="The owner's name. Defaults to the start of the email.")
        parser.add_argument("--workspace-name", default="My workspace", help="Defaults to 'My workspace'.")
        # Hidden, only so that a password typed here is refused without being echoed back.
        parser.add_argument("--password", nargs="?", const="", help=SUPPRESS)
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
        password: str | None = None,
        **options,
    ) -> None:
        if password is not None:
            raise CommandError(
                "A password cannot be given as an argument. Leave it out to be asked, or use --password-file."
            )
        email = email.strip().lower()
        try:
            validate_email(email)
        except ValidationError as error:
            raise CommandError("That is not an email address.") from error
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
                raise CommandError("Could not read the password file.") from error
            password = text.removesuffix("\n").removesuffix("\r")
        else:
            try:
                password = getpass("Password: ")
                again = getpass("Password (again): ")
            except EOFError as error:
                raise CommandError(
                    "No password was given. Use --password-file to read it from a file."
                ) from error
            if again != password:
                raise CommandError("The two passwords do not match. Nothing was changed.")
        if not password:
            raise CommandError("The password is empty. Nothing was changed.")
        return password
