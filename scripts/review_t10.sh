#!/bin/sh
# Run the accepted family example, then change one payment or one unit price at a time.
set -eu
out=${1:?supply a fresh review output directory}
mkdir -p "$out/inputs"
export UV_PROJECT_ENVIRONMENT=${UV_PROJECT_ENVIRONMENT:-venv}
scenario=config/scenarios/t10-baskets.toml
compare() {
    uv run --locked delta-engine baskets --cases data/fixtures/family_baskets.toml \
        --prices data/rules/family-basket-2026.toml --scenario "$2" --output "$out/$1"
}
compare main "$scenario"
sed 's/^weekly_cut_gbp = "10"$/weekly_cut_gbp = "12"/' "$scenario" > "$out/inputs/payment.toml"
compare payment "$out/inputs/payment.toml"
sed 's/^shoes = "112"$/shoes = "164"/' "$scenario" > "$out/inputs/price.toml"
compare price "$out/inputs/price.toml"
