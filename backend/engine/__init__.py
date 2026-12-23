"""The brief builder.

Plain Python with no Django imports. Given a keyword it fetches the ranking
pages, picks and weighs terms, and returns a brief as a dict that matches the
`Brief` type in packages/scorer. It never counts or scores text itself: that
is the scorer's job, reached through `engine.scorer`.
"""

BUILDER_VERSION = "0.12.0"
