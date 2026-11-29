# DELTA GB Universal Credit case-period comparator

A local implementation of T01–T04. It compares the same synthetic benefit unit and monthly assessment period (AP) under checked 2026/27 GB rules and one illustrative work-allowance scenario. C02a and C02b share a unit ID across consecutive periods.

## Reproduce from the checkout root

The project pins CPython 3.12.16. uv installs the locked pytest and Hypothesis development dependencies. The engine runs on the Python standard library. A visible local environment directory avoids a macOS hidden-file flag that can suppress Python's editable-install path.

```sh
export UV_PROJECT_ENVIRONMENT=venv
uv sync --locked
uv run --locked delta-engine compare --cases data/fixtures/households.toml --scenario config/scenarios/extend_work_allowance.toml --output outputs/first-run --national-total
uv run --locked pytest -q
```

The comparison writes `cases.csv`, `comparison.md`, `provenance.json`, `status.json` and `sha256.json`. The manifest covers the other four files. Repeating an identical run at the same path succeeds. Choose a fresh output directory when changing code or inputs. The comparison table is rendered from the same rows as the CSV.

To reproduce the scenario checks and byte comparison, continue in the same shell.

```sh
uv run --locked delta-engine compare --cases data/fixtures/households.toml --scenario config/scenarios/identity.toml --output outputs/identity
uv run --locked delta-engine compare --cases data/fixtures/households.toml --scenario config/scenarios/adverse_work_allowance.toml --output outputs/adverse
sed 's/amount_gbp = "450.00"/amount_gbp = "500.00"/' config/scenarios/extend_work_allowance.toml > outputs/extension-500.toml
uv run --locked delta-engine compare --cases data/fixtures/households.toml --scenario outputs/extension-500.toml --output outputs/extension-500
uv run --locked delta-engine compare --cases data/fixtures/households.toml --scenario config/scenarios/extend_work_allowance.toml --output outputs/repeat
diff -r outputs/first-run outputs/repeat
```

## Inputs and arithmetic

- `data/rules/gb-2026-27.json` carries the versioned 3A records. The monetary and percentage records match their 3B figure IDs, units and values. `data/evidence.json` identifies the Stage 3 Pass 3 release, ZIP and eight consulted member digests, including the P3-H technical handoff. Source IDs resolve to the dated publisher records and locators from `00_sources.csv`. All 39 members listed in the supplied ZIP manifest were checked on intake.
- `data/fixtures/households.toml` contains the case facts and common assumptions. The case evidence comes from `3D_household_cases.csv`, `3D_additional_cases.csv` and the common assumptions in `3D_comparator.md`. The assignment supplies the exact calendar dates and the synthetic age of 30 for P2-C10. Each case requires explicit earnings and qualifying child birth years. An optional integer `nominal_weight` on a case has no role in award calculation or national estimation.
- `config/scenarios/` specifies the ID, source, illustrative status, mode and applicable amount. P2-C10 extends an allowance to the eligible age group within the supported childless population. P2-C02 replaces the statutory allowance for the otherwise qualifying parent. Identity uses current law. The £500 sensitivity changes only the extension amount. Its scenario input digest distinguishes it from the £450 run.
- `tests/fixtures/awards.csv` contains the narrow current-law and scenario checks from the named 3D case rows and the assignment's £500 sensitivity. Runtime inputs contain only the facts and rules used to calculate an award.

All fixtures cover one adult aged 25–65, eligible throughout, with zero qualifying children or one qualifying child born in 2019. Calendar-month APs starting October 2026 through March 2027 are supported, within the evidence comparator's 2026/27 window. Earnings are non-negative assessed amounts expressed to the penny. All fixtures exclude eligible housing, capital above the disregard, other assessed income, sanctions, deductions, transition, cap reduction, non-dependants, alternative routing and changes in payment timing. The original T01–T03 fixtures also exclude limited capability, childcare costs and specialist elements. External benefits, tax and costs are held fixed. Unsupported factual inputs produce an error. The age and AP windows specify implementation coverage.

A-029 anchors the monthly AP. A-002 supplies the single adult element. A-023 and A-005 govern the ordinary eligible child element. For these no-housing cases, child responsibility qualifies the parent for the A-018 work allowance under regulation 22. The main extension preserves that allowance. Multiply earnings above the applied allowance by the A-016 taper. The engine uses integer pence and a whole percent divided by 100, rounds the reduction once to the nearest penny with half pennies rounded up, then floors the award at zero. At 10p of excess earnings the 55% deduction is 5.5p, rounded to 6p before subtraction. The provenance records the rounding and deduction references under `statutory.earnings_reduction_rounding`. [UC Regulations 2013, regulation 6(1)](https://www.legislation.gov.uk/uksi/2013/376/regulation/6) and [regulation 22(1)(b)](https://www.legislation.gov.uk/uksi/2013/376/regulation/22).

Entitlement, claimant payable cash and DWP direct transfer coincide under the fixture assumptions. Values describe modelled case-period transfers. The national amount is JSON null with the reason “representative GB population inputs unavailable”.

## T04 childcare, health and caring

The four rows in `data/fixtures/households_t04.toml` use 1–31 October 2026 as a fixture choice. C03 is a separate counterfactual unit with the parental and earnings facts of C02a. C04a, C04b and C04c are three separate single-adult alternatives. Their group and qualifying care statuses are established inputs.

**Childcare.** C03 records expenditure, the eligible amount attributable to the AP, payment date, service dates, provider registration, work condition and timely reporting. The payment date and service dates are synthetic. Payment and all service must fall within the modelled AP. The eligible amount may be less than expenditure. Multiply eligible pence by the A-013 share, round to the nearest penny (half up), then cap the reimbursement at A-014. Add the reimbursement to the UC maximum once. The report labels this difference **Childcare bill less element, before earnings deduction** (the existing CSV field is `residual_childcare_cost` with its policy prefix and GBP suffix). The DWP transfer is the resulting payable award. Split periods, late or unresolved attribution, multiple children and upfront financing are outside this implementation. [UC regulations 34](https://www.legislation.gov.uk/uksi/2013/376/regulation/34) and [6(1)](https://www.legislation.gov.uk/uksi/2013/376/regulation/6).

**Childcare affordability.** For each policy, the comparator calculates payable UC twice for the same unit and AP, holding earnings and all other facts fixed and removing the childcare cost in the second calculation. Subtract the increase in payable UC from the full childcare bill. If the earnings deduction brings the award without childcare to zero, the increase in payable UC can be smaller than the childcare element. The CSV and source trace record both payable amounts, their difference and the bill less that difference.

**Health and caring.** A-024 requires an established route to LCWRA. An explicit payable lower or higher group selects A-009 or A-010. A limited-capability finding without a payable LCWRA group can qualify for the A-018 work allowance alone. Qualifying care of the named recipient selects A-011. For a single claimant with both qualifications, A-025 and regulation 29(4) select LCWRA alone. Caring alone gives no statutory work allowance. The illustrative extension can still benefit an otherwise eligible childless carer with earnings. The adverse configuration applies only to the qualifying parent. New assessments, waiting periods, joint claims and actual external Carer’s Allowance receipt (A-026) are unsupported. [UC regulation 29(4)](https://www.legislation.gov.uk/uksi/2013/376/regulation/29).

**Reproduce T04.** From a fresh checkout root, run the following commands. The sensitivity changes only the two £400 childcare amounts. The overlap check adds established qualifying care of a named recipient to the lower-rate LCWRA case. Each generated trace contains the effective case facts, paid components, statutory record IDs and rounded amounts.

```sh
export UV_PROJECT_ENVIRONMENT=venv
uv sync --locked
uv run --locked pytest -q
uv run --locked delta-engine compare --cases data/fixtures/households_t04.toml --scenario config/scenarios/identity.toml --output outputs/t04-identity --national-total
uv run --locked delta-engine compare --cases data/fixtures/households_t04.toml --scenario config/scenarios/extend_work_allowance.toml --output outputs/t04-extension
uv run --locked delta-engine compare --cases data/fixtures/households_t04.toml --scenario config/scenarios/extend_work_allowance.toml --output outputs/t04-repeat
diff -r outputs/t04-extension outputs/t04-repeat
sed 's/= "400[.]00"$/= "500.00"/' data/fixtures/households_t04.toml > outputs/t04-childcare-500.toml
uv run --locked delta-engine compare --cases outputs/t04-childcare-500.toml --scenario config/scenarios/identity.toml --output outputs/t04-childcare-500
awk '/^lcwra_group = "established_lower"$/{lower=1} lower && /^qualifying_care = false$/{print "qualifying_care = true"; print "cared_for_id = \"care-recipient-02\""; lower=0; next} {print}' data/fixtures/households_t04.toml > outputs/t04-overlap.toml
uv run --locked delta-engine compare --cases outputs/t04-overlap.toml --scenario config/scenarios/identity.toml --output outputs/t04-overlap
```

The review established software reproducibility for the four T04 cases at `614b673`. External policy assurance remains pending.

## T01–T03 checkpoint

Implementation closed on 29 November 2026 at commit `08b13ba`. All 43 tests passed and the five files from two main comparison runs matched byte for byte.

In `provenance.json`, select a trace by its result's case ID. Follow `household_source` for the case facts, `policy_source` for the scenario, and `rule_claim_ids` into `statutory.records`. Those records carry the mechanism, source IDs, locator and figure ID where applicable. The trace records the allowance basis and threshold, actual earnings offset, excess, reduction, maximum, award and transfer change. The readers validate household and scenario source locators against the authorised Stage 3 extract index in `inputs.py`. The CLI checks that the installed package resolves to the selected checkout before fingerprinting its runtime Python files, project metadata and Python pin. Separate digests identify the lock and every input.

The tests check allowance boundaries, rounding, the award floor, input rejection, monotonicity, identity, scenario isolation in both orders, sensitivity to changes in earnings and configuration, bundle integrity and deterministic output. Independent assurance is pending. A reviewer can inspect the statutory mapping, rounding convention and adverse scenario using these local outputs.
