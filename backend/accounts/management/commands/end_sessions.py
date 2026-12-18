"""Sign everyone out, for when a copy of the database may have got out.

    docker compose exec web python manage.py end_sessions

A database backup holds the session of everyone signed in when it was made, and
a session is enough to use the app as that person until it ends. Ending them all
makes those copies useless; everyone signs in again with their password.

It also ends every password reset link not yet used. Someone holding a copied
owner session could have made one for any account and kept it for later; it
would still work after the sessions were gone.
"""

from __future__ import annotations

from django.contrib.sessions.models import Session
from django.core.management.base import BaseCommand
from django.utils import timezone

from accounts.models import ResetLink


class Command(BaseCommand):
    help = "End every session, so everyone has to sign in again."

    def handle(self, *args, **options) -> None:
        ended, _ = Session.objects.all().delete()
        resets = ResetLink.objects.filter(used__isnull=True).update(used=timezone.now())
        self.stdout.write(
            f"Ended {ended} session{'' if ended == 1 else 's'} and {resets} unused password reset "
            f"link{'' if resets == 1 else 's'}. Everyone signs in again."
        )
