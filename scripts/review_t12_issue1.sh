#!/bin/sh
# Run from the root of a clean local clone. The optional witness root contains the f94bcb7 bundles.
set -eu
out=${1:?supply a fresh output directory}
test ! -e "$out"
mkdir -p "$out/inputs"
export UV_PROJECT_ENVIRONMENT=${UV_PROJECT_ENVIRONMENT:-venv}
uv sync --locked
python="$UV_PROJECT_ENVIRONMENT/bin/python"
engine="$UV_PROJECT_ENVIRONMENT/bin/delta-engine"
"$python" -c 'import platform; assert platform.python_version() == "3.12.16"'
"$python" -m pytest -q > "$out/tests.txt"
cat "$out/tests.txt"
"$python" -m checkpoint --output "$out/checkpoint"
for arm in first repeat; do "$engine" hub-service --output "$out/$arm"; done
diff -r "$out/first" "$out/repeat"
sh scripts/review_t08.sh "$out/t08"
sh scripts/review_t10.sh "$out/t10"
for arm in preferred earnings offset unknown; do
    scenario="config/scenarios/hub_$arm.toml"
    if [ "$arm" = unknown ]; then
        scenario="$out/inputs/unknown.toml"
        sed 's/^ctr = "disregard"$/ctr = "unknown"/' config/scenarios/hub_earnings.toml > "$scenario"
    fi
    "$engine" compare --cases data/fixtures/households_t06.toml --scenario "$scenario" --output "$out/t06/$arm"
done
sed '/^case_id = "T09-parents"$/,/^\[\[case\]\]$/s/^partner_net_gbp = "400.00"$/partner_net_gbp = "500.00"/' data/fixtures/households_t09.toml > "$out/inputs/higher.toml"
sed 's/dwp_received_rti_on = 2026-10-31/dwp_received_rti_on = 2026-11-01/' data/fixtures/payroll_t09.toml > "$out/inputs/delayed.toml"
for arm in october timely delayed higher; do
    case "$arm" in
        october) facts=data/fixtures/households_t09.toml ;;
        timely) facts=data/fixtures/payroll_t09.toml ;;
        *) facts="$out/inputs/$arm.toml" ;;
    esac
    "$engine" compare --cases "$facts" --scenario config/scenarios/identity.toml --output "$out/t09/$arm"
done
"$engine" council-tax --output "$out/t11"
"$python" - "$out/inputs" <<'PY'
import json
import sys
from pathlib import Path
inputs = Path(sys.argv[1])
events = json.loads(Path("data/fixtures/housing-events.json").read_bytes())
events["cases"]["guarantee-called"][1][2] = 50000
(inputs / "events.json").write_text(json.dumps(events))
design = json.loads(Path("config/scenarios/t12-service.json").read_bytes())
design["comparisons"] = {
    "preferred": {}, "rate-20": {"session_rate": 2000}, "longer": {"session_minutes": 480},
    "three": {"session_limit": 3}, "limit-35": {"ap_cap": 3500},
    "wallet": {"extensions": ["wallet"]}, "licence": {"extensions": ["licence"]},
    "incubation": {"extensions": ["incubation"]}, "half-grant": {"central_share_percent": 50},
}
(inputs / "variants.json").write_text(json.dumps(design))
PY
"$engine" council-tax --events "$out/inputs/events.json" --output "$out/full-call"
"$engine" hub-service --scenario "$out/inputs/variants.json" --output "$out/variants"
if [ "$#" -ge 2 ]; then
    "$python" scripts/check_t12_witnesses.py "$out" "$2"
fi
