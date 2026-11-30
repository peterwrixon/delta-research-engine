#!/bin/sh
# From the checkout root, generate and audit every dated-payment comparison.
set -eu
out=${1:?supply a review output directory}
mkdir -p "$out/inputs"
export UV_PROJECT_ENVIRONMENT=${UV_PROJECT_ENVIRONMENT:-venv}
fixtures=data/fixtures
options=config/scenarios/t08
compare() {
    uv run --locked delta-engine payments --cases "$2" --scenario "$3" --output "$out/$1"
    uv run --locked delta-engine payments --cases "$2" --scenario "$3" --output "$out/$1" --verify
}

for case in creditor childcare transition; do
    compare "$case-identity" "$fixtures/payments_$case.toml" config/scenarios/identity.toml
done
compare creditor-pause "$fixtures/payments_creditor.toml" "$options/pause.toml"
for policy in early grant provider; do
    compare "childcare-$policy" "$fixtures/payments_childcare.toml" "$options/$policy.toml"
done
for policy in continued erosion expiry; do
    compare "transition-$policy" "$fixtures/payments_transition.toml" "$options/$policy.toml"
done

sed 's/"30[.]00"/"20.00"/g' "$fixtures/payments_creditor.toml" > "$out/inputs/debt-20.toml"
compare creditor-20 "$out/inputs/debt-20.toml" "$options/pause.toml"
sed 's/early_date = 2026-10-31/early_date = 2026-11-01/' "$options/early.toml" > "$out/inputs/early-november.toml"
compare childcare-early-november "$fixtures/payments_childcare.toml" "$out/inputs/early-november.toml"
sed 's/on_change = "end"/on_change = "unknown"/' "$options/continued.toml" > "$out/inputs/unknown-change.toml"
compare transition-unknown "$fixtures/payments_transition.toml" "$out/inputs/unknown-change.toml"
