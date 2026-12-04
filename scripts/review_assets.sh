#!/bin/sh
# From a fresh candidate checkout with the private T07 inputs already available.
set -eu
out=${1:?choose a fresh directory}
witness=${2:?supply the retained f94bcb7 comparison directory}
test ! -e "$out"
mkdir -p "$out"
export UV_PROJECT_ENVIRONMENT=${UV_PROJECT_ENVIRONMENT:-venv}
sh scripts/review_t12_issue1.sh "$out/inherited" "$witness"
engine="$UV_PROJECT_ENVIRONMENT/bin/delta-engine"
for module in hub-travel assets; do
    "$engine" "$module" --output "$out/$module"
    "$engine" "$module" --output "$out/$module-repeat"
    diff -r "$out/$module" "$out/$module-repeat"
done
"$UV_PROJECT_ENVIRONMENT/bin/python" - "$out/inputs-changed.json" <<'PY'
import json
import sys
from pathlib import Path

cfg = json.loads(Path("data/fixtures/asset-events.json").read_bytes())
cfg["quotes"]["installed-washer"]["item"] = 28000
cfg["repair_sensitivity"]["probability_percent"] = [50]
Path(sys.argv[1]).write_text(json.dumps(cfg))
PY
"$engine" assets --cases "$out/inputs-changed.json" --output "$out/changed"
