"""Things other apps can listen for without the brief code knowing who listens."""

from django.dispatch import Signal

# Sent with `brief=` once a build or search job has finished with it, however it ended. A
# listener runs inside the transaction that writes the job's outcome: if it raises, none of the
# outcome is written and the job is tried again (docs/decisions/0038).
brief_settled = Signal()

# Sent with `brief=` (its `draft` the one just marked) when a draft is marked done. A listener runs
# inside the transaction that marks it, which already holds the workspace: if it raises, the
# draft is not marked.
draft_done = Signal()
