# DELTA GB Universal Credit case-period comparator

A local implementation of T01–T08 with the T07 reviewer checkpoint. It compares the same synthetic benefit unit and monthly assessment period (AP) under checked 2026/27 GB rules and one selected scenario. C02a and C02b share a unit ID across consecutive periods.

## Reproduce from the checkout root

The project pins CPython 3.12.16. uv installs the locked pytest and Hypothesis development dependencies. The engine runs on the Python standard library. A visible local environment directory avoids a macOS hidden-file flag that can suppress Python's editable-install path.

```sh
export UV_PROJECT_ENVIRONMENT=venv
uv sync --locked
uv run --locked delta-engine compare --cases data/fixtures/households.toml --scenario config/scenarios/extend_work_allowance.toml --output outputs/first-run --national-total
uv run --locked pytest -q
```

The comparison writes `cases.csv`, `comparison.md`, `provenance.json`, `status.json` and `sha256.json`. Housing and Hub participant comparisons also write `component_ledger.csv`. The manifest covers every other file in the output bundle. Repeating an identical run at the same path succeeds. Choose a fresh output directory when changing code or inputs. The comparison table is rendered from the same rows as the CSV.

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

- `data/rules/gb-2026-27.json` carries the versioned 3A records. The numeric 3A records with 3B figure entries retain their matched figure IDs, units and values. A-035 gives the social percentage in its rule text. LHAE identifies the separate published monthly private ceiling. `data/evidence.json` identifies the Stage 3 Pass 3 release, ZIP and consulted member digests, including the P3-H technical handoff. Source IDs resolve to the dated publisher records and locators from `00_sources.csv`. All 39 members listed in the supplied ZIP manifest were checked on intake.
- `data/fixtures/households.toml` contains the case facts and common assumptions. The case evidence comes from `3D_household_cases.csv`, `3D_additional_cases.csv` and the common assumptions in `3D_comparator.md`. The assignment supplies the exact calendar dates and the synthetic age of 30 for P2-C10. Each case requires explicit earnings and qualifying child birth years. An optional integer `nominal_weight` on a case has no role in award calculation or national estimation.
- `config/scenarios/` specifies the ID, source, illustrative status, mode and applicable amount. P2-C10 extends an allowance to the eligible age group within the supported childless population. P2-C02 replaces the statutory allowance for the otherwise qualifying parent. Identity uses current law. The £500 sensitivity changes only the extension amount. Its scenario input digest distinguishes it from the £450 run.
- `tests/fixtures/awards.csv` contains the narrow current-law and scenario checks from the named 3D case rows and the assignment's £500 sensitivity. Runtime inputs contain only the facts and rules used to calculate an award.

All fixtures cover one adult aged 25–65, eligible throughout, with zero qualifying children or one qualifying child born in 2019. Calendar-month APs starting October 2026 through March 2027 are supported, within the evidence comparator's 2026/27 window. Earnings are non-negative assessed amounts expressed to the penny. T01–T04 exclude eligible housing. All fixtures exclude capital above the disregard, other assessed income, sanctions, deductions, transition, non-dependants and changes in payment timing. The T05 managed-payment scenario routes the housing amount to the landlord. The original T01–T03 fixtures also exclude limited capability, childcare costs and specialist elements. The T06 cases specify Hub interactions and expenses explicitly. The other fixtures hold external benefits, tax and costs fixed and exclude the benefit cap. Unsupported factual inputs produce an error. The age and AP windows specify implementation coverage.

A-029 anchors the monthly AP. A-002 supplies the single adult element. A-023 and A-005 govern the ordinary eligible child element. For these no-housing cases, child responsibility qualifies the parent for the A-018 work allowance under regulation 22. The main extension preserves that allowance. Multiply earnings above the applied allowance by the A-016 taper. The engine uses integer pence and a whole percent divided by 100, rounds the reduction once to the nearest penny with half pennies rounded up, then floors the award at zero. At 10p of excess earnings the 55% deduction is 5.5p, rounded to 6p before subtraction. The provenance records the rounding and deduction references under `statutory.earnings_reduction_rounding`. [UC Regulations 2013, regulation 6(1)](https://www.legislation.gov.uk/uksi/2013/376/regulation/6) and [regulation 22(1)(b)](https://www.legislation.gov.uk/uksi/2013/376/regulation/22).

With payment entirely to the claimant, entitlement, claimant payable cash and total DWP UC coincide. Values describe modelled case-period transfers. The national amount is JSON null with the reason “representative GB population inputs unavailable”.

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

## T05 housing costs, rent shortfalls and payment routing

C05s and C05p are distinct single adults aged 40 in England for the synthetic AP of 1–31 October 2026. Both have zero earnings. The main fixtures record actual rent, eligible monthly liability, size facts, exemption status, actual relief and baseline destination. A-002 supplies the standard allowance. A-034 and A-035 retain their Stage 3 classification as rule/guidance. Neither has a separate numeric figure in the 3B register.

**Social rent.** A-035 supplies the percentage for one spare bedroom. Round the reduction on eligible liability half up to whole pence, then subtract it from liability. An established applicable exemption sets the reduction to zero. P2-C05 can also remove the reduction by illustrative policy. Relief is a separate payment. The relief fixture assumes a synthetic English local authority pays £70 to the claimant for this AP. One scenario holds that receipt fixed. A separate ending scenario explicitly withdraws the receipt when removing the reduction eliminates the whole shortfall. The payer and receipt are fixture assumptions.

**Private rent.** Apply the lesser of eligible liability and the monthly LHAE cell for England, Ashford BRMA, column `1 Bed 2026 to 2027`. The source register's monthly observation is £750. P2-C06 supplies an illustrative replacement ceiling through `amount_gbp`. The run rejects missing geography, a different BRMA or size category, or a mismatched cell vintage. The managed-payment option in the common assumptions of `3D_comparator.md` directs the full private housing element to the landlord. [DWP’s 2026/27 England monthly LHA table](https://www.gov.uk/csv-preview/69d654a2e1430e837a86f64a/england-rates-2026-to-2027.csv)

**Reading the ledger.** Each line identifies the benefit unit, AP, scenario and side. Award components build entitlement. DWP transfers to claimant and landlord sum to payable UC. Relief has its own payer. The rent liability remaining with the claimant is actual rent less the managed payment. Resources after rent are earnings plus claimant UC plus separately paid relief less that remaining liability. The pre-relief housing shortfall is actual rent less housing element. All amounts are assigned to assessment periods. The fixtures supply no bank payment dates.

**Coverage.** The housing slice supports one-spare-bedroom social tenancies and ordinary one-bedroom private rentals in Ashford for adults aged at least 35. A housing case qualifying for a work allowance is rejected pending support for A-017. The no-housing extension continues to apply only to households without housing. T05 also excludes earnings, childcare, qualifying care, other bedroom categories, unresolved exemptions and relief entitlement adjudication. External policy assurance is pending.

**Fresh-checkout reproduction.** Run from the checkout root. The commands compare current law to each illustrative option, change the private ceiling independently, and rerun C03 with the same £400 bill at both earnings levels. The high-earnings test in `4244eaa` uses £2,400. The £2,500 run changes only assessed earnings.

```sh
export UV_PROJECT_ENVIRONMENT=venv
uv sync --locked
uv run --locked pytest -q
t05_cases=data/fixtures/households_t05.toml
t05_relief=data/fixtures/households_t05_relief.toml
scenarios=config/scenarios
uv run --locked delta-engine compare --cases "$t05_cases" --scenario "$scenarios/identity.toml" --output outputs/t05-main --national-total
uv run --locked delta-engine compare --cases "$t05_cases" --scenario "$scenarios/identity.toml" --output outputs/t05-repeat
diff -r outputs/t05-main outputs/t05-repeat
uv run --locked delta-engine compare --cases "$t05_cases" --scenario "$scenarios/remove_size_reduction.toml" --output outputs/t05-social
uv run --locked delta-engine compare --cases "$t05_relief" --scenario "$scenarios/remove_size_reduction.toml" --output outputs/t05-relief-retained
uv run --locked delta-engine compare --cases "$t05_relief" --scenario "$scenarios/remove_size_reduction_end_relief.toml" --output outputs/t05-relief-ended
uv run --locked delta-engine compare --cases "$t05_cases" --scenario "$scenarios/private_ceiling.toml" --output outputs/t05-ceiling-800
sed 's/^amount_gbp = "800.00"$/amount_gbp = "775.00"/' "$scenarios/private_ceiling.toml" > outputs/t05-ceiling-775.toml
uv run --locked delta-engine compare --cases "$t05_cases" --scenario outputs/t05-ceiling-775.toml --output outputs/t05-ceiling-775
uv run --locked delta-engine compare --cases "$t05_cases" --scenario "$scenarios/managed_housing_payment.toml" --output outputs/t05-managed
for earnings in 2400 2500; do
  sed "s/^assessed_earnings_gbp = \"900.00\"/assessed_earnings_gbp = \"$earnings.00\"/" data/fixtures/households_t04.toml > "outputs/c03-$earnings.toml"
  uv run --locked delta-engine compare --cases "outputs/c03-$earnings.toml" --scenario "$scenarios/identity.toml" --output "outputs/c03-$earnings"
done
```

## T06 voluntary Employment Hub payments

C06 completes four voluntary job-search sessions. P2-C07 completes four work-coach-approved training sessions. Both fixtures represent single adults aged 30 with no work allowance, earnings or eligible housing in October 2026. Current law pays ordinary UC only. The proposal pays the participant unrestricted cash. A person can decline every session and keep ordinary support. The engine records completed sessions and additional costs. The recipient decides how to spend the incentive.

**Payment terms.** In `config/scenarios/hub_preferred.toml`, the rate is £15, the qualifying duration is 240 minutes, and the payment limit is £150 per person per AP. These are illustrations from B-007 under HUB-01. The frequency limit of ten sessions per AP is a synthetic configuration choice. The model counts qualifying completed sessions across activities for each participant in the period, applies the frequency limit, then applies the cash limit. Each fixture unit supports one adult. The tests cover separate people in the same AP and the same person in successive APs.

| Case and UC treatment | Ordinary UC | Separate Hub cash | Total DWP | Household gain |
|---|---:|---:|---:|---:|
| C06 current law | £424.90 | £0 | £424.90 | — |
| C06 preferred full disregard (HP-1) | £424.90 | £60 | £484.90 | £60 |
| P2-C07 assessed earnings (HP-2) | £391.90 | £60 | £451.90 | £27 |
| P2-C07 pound-for-pound offset, zero disregard (HP-3) | £364.90 | £60 | £424.90 | £0 |

In HP-2, all £60 lies above the work allowance and enough UC remains to absorb the £33 earnings deduction. In HP-3 the offset is limited to available UC. The £27 is a conditional calculation (P2-D-009 / P2-FD-009). All three scenarios explicitly assume income-tax and NI exemption. HP-1 assumes UC, CTR and household benefit-cap disregards. Each legal treatment needs specification. The source trace preserves the C06 and P2-C07 locators, the classifications in the Stage 3 registers, the P3-H handoff and section 3 of the child adequacy and Hub payments addendum.

**Reading the outputs.** The ledger identifies UC to each payee, unrestricted cash to the participant, DWP expense reimbursement and the participant’s actual extra cost. Add the DWP transfer lines once. To find the change in household resources, subtract the additional cost from the transfer change and include any change in separate rent relief. The £12 travel fare is a synthetic input. Paying it personally leaves £48 of the £60 gain. Reimbursement restores the gain to £60 and raises additional DWP transfers to £72.

**Two caps and local CTR.** At a £20 rate, eight sessions reach the £150 participation limit. Independently, the synthetic binding-cap case has £374.90 of room for UC after other counted benefits, giving a £50 current-law cap reduction. Disregarding the incentive preserves that reduction. Counting the £60 under the alternative increases the reduction to £110 and absorbs the whole gain. The fixture supplies residual room directly. Real household cap thresholds and exemption decisions require separate evidence. An unknown or omitted local CTR treatment leaves the known payment and UC change visible. For a positive Hub payment the CSV leaves final net gain blank, and the JSON records null with a reason.

**Reproduce T06.** Run these commands from the root of a fresh checkout. Each sensitivity changes one assumption. The repeat compares every output file including the ledger, source traces and digest manifest.

```sh
export UV_PROJECT_ENVIRONMENT=venv
uv sync --locked
uv run --locked pytest -q
hub_cases=data/fixtures/households_t06.toml
scenarios=config/scenarios
uv run --locked delta-engine compare --cases "$hub_cases" --scenario "$scenarios/hub_preferred.toml" --output outputs/t06-preferred --national-total
uv run --locked delta-engine compare --cases "$hub_cases" --scenario "$scenarios/hub_earnings.toml" --output outputs/t06-earnings
uv run --locked delta-engine compare --cases "$hub_cases" --scenario "$scenarios/hub_offset.toml" --output outputs/t06-offset
sed 's/^session_rate_gbp = "15[.]00"$/session_rate_gbp = "20.00"/' "$scenarios/hub_preferred.toml" > outputs/t06-rate-20.toml
uv run --locked delta-engine compare --cases "$hub_cases" --scenario outputs/t06-rate-20.toml --output outputs/t06-rate-20
sed 's/^expenses = "full_actual"$/expenses = "none"/' "$scenarios/hub_preferred.toml" > outputs/t06-self-funded.toml
uv run --locked delta-engine compare --cases "$hub_cases" --scenario outputs/t06-self-funded.toml --output outputs/t06-self-funded
sed 's/^benefit_cap = "disregard"$/benefit_cap = "count"/' "$scenarios/hub_preferred.toml" > outputs/t06-counted.toml
uv run --locked delta-engine compare --cases "$hub_cases" --scenario outputs/t06-counted.toml --output outputs/t06-counted
sed 's/^ctr = "disregard"$/ctr = "unknown"/' "$scenarios/hub_earnings.toml" > outputs/t06-unknown-ctr.toml
uv run --locked delta-engine compare --cases "$hub_cases" --scenario outputs/t06-unknown-ctr.toml --output outputs/t06-unknown-ctr
uv run --locked delta-engine compare --cases "$hub_cases" --scenario "$scenarios/hub_preferred.toml" --output outputs/t06-repeat
diff -r outputs/t06-preferred outputs/t06-repeat
```

Legal delivery, local CTR rules, accumulated capital, passported benefits and transitional protection remain unresolved. Hub operating costs belong to T12. These case-period outputs exclude employment effects, VAT and wider savings. National totals are withheld pending representative inputs.

## T01–T03 checkpoint

Implementation closed on 29 November 2026 at commit `08b13ba`. All 43 tests passed and the five files from two main comparison runs matched byte for byte.

In `provenance.json`, select a trace by its result's case ID. Follow `household_source` for the case facts, `policy_source` for the scenario, and `rule_claim_ids` into `statutory.records`. Those records carry the mechanism, source IDs, locator and figure ID where applicable. The trace records the allowance basis and threshold, actual earnings offset, excess, reduction, maximum, award and transfer change. The readers validate household and scenario source locators against the authorised Stage 3 extract index in `inputs.py`. The CLI checks that the installed package resolves to the selected checkout before fingerprinting its runtime Python files, project metadata and Python pin. Separate digests identify the lock and every input.

The tests check allowance boundaries, rounding, the award floor, input rejection, monotonicity, identity, scenario isolation in both orders, sensitivity to changes in earnings and configuration, bundle integrity and deterministic output. Independent assurance is pending. A reviewer can inspect the statutory mapping, rounding convention and adverse scenario using these local outputs.

## T07 household and evidence checkpoint

From the private checkout root, set up the locked modern engine and an isolated historical interpreter. The original entry points, four pinned paths and Stage 0 witnesses live under `legacy/L01`. They run in a temporary working directory using CPython 3.12.14, NumPy 2.3.5 and pandas 2.2.3. The modern engine uses CPython 3.12.16. Dependency installation and retrieval of the two dated public files are one-time setup steps.

```sh
export UV_PROJECT_ENVIRONMENT=venv
uv sync --locked
mkdir -p outputs/t07-inputs
uv venv --python 3.12.14 outputs/t07-inputs/legacy-venv
uv pip sync --python outputs/t07-inputs/legacy-venv/bin/python legacy/L01/requirements.lock
curl -fLsS https://assets.publishing.service.gov.uk/media/69dcdc8c6b695d635c34dcc4/outturn-and-forecast-tables-spring-forecast-2026.xlsx -o outputs/t07-inputs/spring-2026.xlsx
curl -fLsS https://www.legislation.gov.uk/uksi/2013/376/2026-11-23/data.xml -o outputs/t07-inputs/reg-2026-11-23.xml
```

**Reviewer command.** Supply a new output directory for each invocation. The default private inputs are the supplied Pass 3 evidence ZIP and T07 Stage 0/Stage 4A source ZIP in Downloads. Use `--evidence PATH` and `--sources PATH` to select copies elsewhere. Existing public source files or an existing isolated runtime can be selected with `--workbook`, `--regulation` and `--legacy-python`. The checkpoint runs locally after setup.

```sh
uv run --locked python -m checkpoint --output outputs/t07-review
```

The command checks ancestry against `fc8b07a5165f2c40db7ed25cc8e3fece4a096b11`, generates 13 installed CLI comparisons, then reads the expected-answer controls. Ten original case IDs join to their specified unit and AP, including both periods for the same parent. Six money fields are checked against both Pass 1 and the reviewer CSV. C06 uses the preferred Hub scenario. The other nine rows use identity. `payment-reconciliation.json` identifies UC by destination, Hub cash, rent relief, reimbursement and participant costs. For each case, AP and policy side with a component ledger, the checkpoint sums every DWP transfer and compares it with the case total. It flags unexpected payment rows even when their amounts cancel. `additional-cases.json` links each implemented observation and outstanding question to its source case and downstream task. The four independent calculations use decimal arithmetic outside the engine.

The figure check authenticates the original 98-row Pass 2 member against its manifest, then joins by ID to all 138 Pass 3 figures and the P3-H dispositions. Reports retain 40 newer figures and 12 historical claim dispositions separately. The inherited audit distinguishes locally recalculated formulas, dated legal amounts, workbook cells, and figures compared with a supplied source transcription or published estimate. The last group uses the supplied row audit as evidence. It does not constitute a new review of the underlying studies. The workbook result retains both the raw Excel cell text and its binary64 value. The historical replay saves untouched stdout and stderr separately for each variant. Elapsed times in historical unittest stderr can vary.

`status.json` records the commit, runtime, input fingerprints and review status. `numeric-failures.json`, `vintage-differences.json`, `validation-errors.json` and `unresolved-inputs.json` identify different reasons a check needs attention. Exit 0 is a completed local checkpoint, 1 is a failed check and 2 indicates outstanding evidence or vintage reconciliation. `unavailable-national-inputs.json` preserves the withheld national amount and reason. External analytical assurance, policy decisions and publication approval retain their existing statuses.

**Regression and repeatability checks.** The tests include a one-penny change to a reviewer control, a missing inherited figure, a changed historical byte and swapped parent periods. Comparing the manifests checks every deterministic file in both review directories. The three raw historical stderr streams are retained separately.

```sh
uv run --locked pytest -q tests/test_t07.py
uv run --locked pytest -q
uv run --locked python -m checkpoint --output outputs/t07-repeat
cmp outputs/t07-review/deterministic-files.json outputs/t07-repeat/deterministic-files.json
```

## T08 dated payments, deductions and transition

Run from the private checkout root. The review script invokes the installed `delta-engine payments` CLI for three identity comparisons, seven alternatives and three sensitivities. It also reads each saved event file back through `--verify`. Each output directory contains a household comparison, dated events, period awards, cumulative cutoffs, status, input provenance and an output digest manifest.

```sh
export UV_PROJECT_ENVIRONMENT=venv
uv sync --locked
uv run --locked pytest -q
uv run --locked python -m checkpoint --output outputs/t07-before-t08
sh scripts/review_t08.sh outputs/t08-review
sh scripts/review_t08.sh outputs/t08-repeat
diff -r outputs/t08-review outputs/t08-repeat
```

The T07 command uses the private archives and pinned historical inputs documented above. A single T08 run can also use alternate fixture and policy TOML paths. To reproduce the pause and audit the saved events:

```sh
uv run --locked delta-engine payments --cases data/fixtures/payments_creditor.toml --scenario config/scenarios/t08/pause.toml --output outputs/t08-review/creditor-pause
uv run --locked delta-engine payments --cases data/fixtures/payments_creditor.toml --scenario config/scenarios/t08/pause.toml --output outputs/t08-review/creditor-pause --verify
```

**P2-C01.** The comparator collects the scheduled payment in the first AP and the hardship option collects in the second. Collection is the least of the configured amount due, the debt outstanding and payable UC. Uncollected debt carries forward. The fixture assumes one external creditor, no new charges, interest or write-off and no later collection beyond the explicit schedule. Both £424.90 ordinary awards come from the C01 household under the dated UC rules. On the synthetic dates of 7 November and 7 December the claimant’s cash changes by +£30 and −£30. Each arm settles £849.80 of UC as £819.80 to the claimant and £30 to the creditor. The £20 sensitivity changes both debt and collection due. Priority, exceptions and recovery of DWP’s own advances require separate rules.

**P2-C03.** C03 supplies the £400 eligible bill, 30 October parent payment and household facts. The calculated childcare element is £340. Ordinary UC with and without the bill is £964.34 and £624.34. The cost less the increase in payable UC is £60. The early option pays a first instalment of the awarded UC on 31 October and the balance on 7 November. Moving the instalment to 1 November changes October cash. The grant option adds £60 on 7 November, with full retention assumed and a separate event. Under provider routing the alternative explicitly assumes the unpaid invoice qualifies, the provider accepts delayed payment, and DWP can credit it on 7 November. The parent owes £60 that evening and pays it on 8 November. Both arms then have £564.34 of cash from UC after settling the invoice. The fixture models no recoverable childcare advance. The optional `portion_gbp` field selects a smaller early instalment or provider credit. `--base-cases` accepts a C01 or C03 household file for changing the underlying facts.

**P2-C08.** One existing and one new claimant share the same synthetic ordinary award and payment date in every AP. The unprotected comparator also uses that ordinary reform award. Only the existing recipient can receive the difference between their old reference and first ordinary award. Continued protection retains that monthly amount until a terminating event. Erosion reduces it by each positive change in ordinary award, floored at zero, with no increase or reinstatement on a later fall. Expiry applies from the specified AP start. The `on_change` assumption can continue, terminate permanently, or withhold the affected supplement and total as unresolved. Cumulative totals that include an unknown payment also remain unresolved. The matched new claimant and known ordinary transfers remain observable.

The standard reference is £660. With ordinary awards of £600, £620, £670 and £610, the erosion supplement is £60, £40, £0 and £0. Under continued protection the existing recipient receives £60 until the February circumstances change. Under the expiry option the first unprotected AP is December. A separate regression uses the £700 reference and ordinary awards of £650, £680 and £710. This is an illustration of DELTA transition choices. Statutory managed migration, a three-child or disabled-child ordinary award and a priced child basket require different evidence and T09/T10 or founder decisions.

**Reading a bundle.** Monetary calculations use integer pence. `periods.csv` assigns each ordinary entitlement and all associated transfers to its earning AP. `cutoffs.csv` compares both arms at the same end-of-day cutoffs, including AP end, every event date and the day before ordinary settlement. Net claimant cash is cash received less the parent’s invoice payments in this comparison. Earnings and pre-existing household bank balances are outside that cash measure. An invoice issue is a dated liability entry and has no cash effect. `events.csv` identifies each payer, payee, purpose, earning AP, cash or liability date and any balance movement. The audit sums the actual transfer rows by payer and rejects missing, duplicate, unexpected, misdated, rerouted and offsetting entries.

**Evidence and review scope.** The Stage 3 Pass 3 locators are `3D_additional_cases.csv#P2-C01`, `#P2-C03` and `#P2-C08`, `3D_household_cases.csv#C01` and `#C03`, and `3C_parameter_options.csv#TR-1` through `#TR-3`. The P3-H GB UC household comparator and Stage 4A backlog T08 distinguish award, payee, date and balance. The ordinary award uses the existing 2026/27 GB inputs. The settlement dates, collection authority, invoice terms and protection schedules are explicitly synthetic. `status.json` records each inherited T07 disposition alongside the narrower T08 result. National totals remain null because representative GB population inputs are unavailable. External assurance, statutory delivery and publication approval remain pending.
