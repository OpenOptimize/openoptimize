"""Sign everyone out, for when a copy of the database may have got out.

    docker compose exec web python manage.py end_sessions

A database backup holds the session of everyone signed in when it was made, and
a session is enough to use the app as that person until it ends. Ending them all
makes those copies useless; everyone signs in again with their password.
"""

from __future__ import annotations

from django.contrib.sessions.models import Session
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "End every session, so everyone has to sign in again."

    def handle(self, *args, **options) -> None:
        ended, _ = Session.objects.all().delete()
        self.stdout.write(f"Ended {ended} session{'' if ended == 1 else 's'}. Everyone signs in again.")
