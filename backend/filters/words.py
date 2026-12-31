"""What a search is about, told by fixed lists of words. English only. See docs/decisions/0160.

Each is a pattern Postgres reads, where `\\y` is the edge of a word."""

from __future__ import annotations

_ASKING = "who|whos|who's|whose|what|whats|what's|when|where|wheres|where's|why|how|which"
# Only a question when there is more to it: "can opener" isn't one.
_ASKING_FIRST = "am|are|can|could|did|do|does|has|have|is|should|was|were|will|would"
_BUYING = (
    "affordable|buy|buying|cheap|cheaper|cheapest|cost|costs|coupon|coupons|deal|deals|discount|discounts|"
    "for sale|hire|on sale|price|prices|pricing|promo code|purchase|quote|quotes|rent|shop|where to get"
)
_COMPARING = (
    "alternative|alternatives|best|better|compare|compared|comparison|difference|differences|review|reviews|"
    "top rated|versus|vs"
)
_NEAR = "around me|close by|close to me|closest|in my area|near by|near here|near me|nearby|nearest"

KINDS: dict[str, str] = {
    "question": rf"\y({_ASKING})\y|^({_ASKING_FIRST})\s+\S+\s+\S|\?\s*$",
    "buying": rf"\y({_BUYING})\y",
    "comparison": rf"\y({_COMPARING})\y",
    "near_me": rf"\y({_NEAR})\y",
}
