"""Things other apps can listen for without the brief code knowing who listens."""

from django.dispatch import Signal

# Sent with `brief=` once a build or search job has finished with it, however it ended.
brief_settled = Signal()
