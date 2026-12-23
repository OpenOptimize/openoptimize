"""What publishing tells the rest of the app."""

from django.dispatch import Signal

# A send is over, however it ended. Sent with `attempt` inside the transaction that ends it, holding
# the job and the publication, so a listener's work is part of the outcome.
send_settled = Signal()
