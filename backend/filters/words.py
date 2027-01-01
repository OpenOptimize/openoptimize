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

# Words too common to group searches by.
_COMMON = (
    "a|about|after|all|also|and|any|around|as|at|be|been|before|by|for|from|get|had|i|if|in|into|it|its|just|"
    "like|make|me|more|most|much|my|near|need|new|no|not|of|off|on|one|or|other|our|out|over|so|some|than|"
    "that|the|their|them|then|there|these|they|this|to|under|up|use|using|very|way|we|with|without|you|your"
)


def _all(*lists: str) -> frozenset[str]:
    return frozenset(word for words in lists for word in words.split("|"))


SMALL = _all(_COMMON, _ASKING, _ASKING_FIRST, _NEAR)
# These say what is wanted, and need another word to say what of: "hire" isn't a subject, "car hire" is.
WANTING = _all(_BUYING, _COMPARING)
