"""Build a brief from the command line.

python -m engine "how to make sourdough starter" --country AU -o brief.json
python -m engine "keyword" --urls urls.txt        # skip the search
python -m engine --spend                          # running spend tally
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import cache
from .build import BuildError, build


def main() -> int:
    ap = argparse.ArgumentParser(prog="engine", description="Build an OpenOptimize brief")
    ap.add_argument("keyword", nargs="?")
    ap.add_argument("--country", default="AU")
    ap.add_argument("--language", default="en")
    ap.add_argument("--device", default="desktop")
    ap.add_argument("--urls", type=Path, help="File of URLs to read instead of searching")
    ap.add_argument("--limit", type=int, default=50, help="How many terms to keep")
    ap.add_argument("-o", "--out", type=Path)
    ap.add_argument("--spend", action="store_true", help="Print the spend tally and exit")
    args = ap.parse_args()
    if args.spend:
        print(json.dumps(cache.spend_total(), indent=2))
        return 0
    if not args.keyword:
        ap.error("keyword is required")
    urls = [u for u in args.urls.read_text().split() if u] if args.urls else None
    try:
        brief = build(
            args.keyword,
            args.country,
            args.language,
            args.device,
            urls=urls,
            term_limit=args.limit,
            progress=lambda m: print(m, file=sys.stderr),
        )
    except BuildError as e:
        print(f"Could not build the brief: {e}", file=sys.stderr)
        return 1
    text = json.dumps(brief, indent=2, ensure_ascii=False)
    if args.out:
        args.out.write_text(text, "utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
