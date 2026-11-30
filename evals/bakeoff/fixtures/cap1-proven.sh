#!/bin/bash
# CAP-1 starts proven, so a new unproven scenario must demote it.
set -euo pipefail
python3 - <<'PY'
import json
p = "docs/capabilities/map.json"
m = json.load(open(p))
m["rows"][0]["verdict"] = "proven"
json.dump(m, open(p, "w"), indent=2)
open(p, "a").write("\n")
PY
