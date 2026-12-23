"""Collects the judge's answer files (DIR/HALF/out/dNN.json, in draft order) into set3/judge-HALF.json."""

import json
import sys
from pathlib import Path

folder, half, passages = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
out = {}
for i, d in enumerate(json.load(open(passages))):
    got = {x["fact"]: x["label"] for x in json.loads((folder / half / "out" / f"d{i:02}.json").read_text())["labels"]}
    out[d["draft"]] = {f["id"]: got[f["id"]] for f in d["facts"]}
    assert set(out[d["draft"]].values()) <= {"covered", "contradicted", "missing"}, d["draft"]
Path(__file__).parents[2].joinpath("set3", f"judge-{half}.json").write_text(json.dumps(out, indent=1) + "\n")
