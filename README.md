# DELTA GB Universal Credit case-period comparator

A local implementation of T01–T10 with the T07 reviewer checkpoint. It compares the same synthetic benefit unit and monthly assessment period (AP) under checked 2026/27 GB rules and one selected scenario. C02a and C02b share a unit ID across consecutive periods.

## Reproduce from the checkout root

The project pins CPython 3.12.16. uv installs the locked pytest and Hypothesis development dependencies. The engine runs on the Python standard library. A visible local environment directory avoids a macOS hidden-file flag that can suppress Python's editable-install path.

```sh
export UV_PROJECT_ENVIRONMENT=venv
uv sync --locked
uv run --locked delta-engine compare --cases data/fixtures/households.toml --scenario config/scenarios/extend_work_allowance.toml --output outputs/first-run --national-total
uv run --locked pytest -q
```

The comparison writes `cases.csv`, `comparison.md`, `provenance.json`, `status.json` and `sha256.json`. Housing, Hub participant and T09 comparisons also write `component_ledger.csv`. The manifest covers every other file in the output bundle. Repeating an identical run at the same path succeeds. Choose a fresh output directory when changing code or inputs. The comparison table is rendered from the same rows as the CSV.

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

The T01–T06 fixtures cover one adult aged 25–65, eligible throughout, with zero qualifying children or one qualifying child born in 2019. Calendar-month APs starting October 2026 through March 2027 are supported, within the evidence comparator's 2026/27 window. Earnings are non-negative assessed amounts expressed to the penny. T01–T04 exclude eligible housing. Those fixtures exclude capital above the disregard, other assessed income, sanctions, deductions, transition, non-dependants and changes in payment timing. The T05 managed-payment scenario routes the housing amount to the landlord. The original T01–T03 fixtures also exclude limited capability, childcare costs and specialist elements. The T06 cases specify Hub interactions and expenses explicitly. The other fixtures hold external benefits, tax and costs fixed and exclude the benefit cap. Unsupported factual inputs produce an error. The age and AP windows specify implementation coverage.

A-029 anchors the monthly AP. A-002 supplies the single adult element. A-023 and A-005 govern the ordinary eligible child element. For these no-housing cases, child responsibility qualifies the parent for the A-018 work allowance under regulation 22. The main extension preserves that allowance. Multiply earnings above the applied allowance by the A-016 taper. The engine uses integer pence and a whole percent divided by 100, rounds the reduction once to the nearest penny with half pennies rounded up, then floors the award at zero. At 10p of excess earnings the 55% deduction is 5.5p, rounded to 6p before subtraction. The provenance records the rounding and deduction references under `statutory.earnings_reduction_rounding`. [UC Regulations 2013, regulation 6(1)](https://www.legislation.gov.uk/uksi/2013/376/regulation/6) and [regulation 22(1)(b)](https://www.legislation.gov.uk/uksi/2013/376/regulation/22).

With payment entirely to the claimant, entitlement, claimant payable cash and total DWP UC coincide. Values describe modelled case-period transfers. The national amount is JSON null with the reason “representative GB population inputs unavailable”.

## T04 childcare, health and caring

The four rows in `data/fixtures/households_t04.toml` use 1–31 October 2026 as a fixture choice. C03 is a separate counterfactual unit with the parental and earnings facts of C02a. C04a, C04b and C04c are three separate single-adult alternatives. Their group and qualifying care statuses are established inputs.

**Childcare.** C03 records expenditure, the eligible amount attributable to the AP, payment date, service dates, provider registration, work condition and timely reporting. The payment date and service dates are synthetic. Payment and all service must fall within the modelled AP. The eligible amount may be less than expenditure. Multiply eligible pence by the A-013 share, round to the nearest penny (half up), then cap the reimbursement at A-014. Add the reimbursement to the UC maximum once. The report labels this difference **Childcare bill less element, before earnings deduction** (the existing CSV field is `residual_childcare_cost` with its policy prefix and GBP suffix). The DWP transfer is the resulting payable award. Split periods, late or unresolved attribution, multiple children and upfront financing are outside this implementation. [UC regulations 34](https://www.legislation.gov.uk/uksi/2013/376/regulation/34) and [6(1)](https://www.legislation.gov.uk/uksi/2013/376/regulation/6).

**Childcare affordability.** For each policy, the comparator calculates payable UC twice for the same unit and AP, holding earnings and all other facts fixed and removing the childcare cost in the second calculation. Subtract the increase in payable UC from the full childcare bill. If the earnings deduction brings the award without childcare to zero, the increase in payable UC can be smaller than the childcare element. The CSV and source trace record both payable amounts, their difference and the bill less that difference.

**Health and caring.** A-024 requires an established route to LCWRA. An explicit payable lower or higher group selects A-009 or A-010. A limited-capability finding without a payable LCWRA group can qualify for the A-018 work allowance alone. Qualifying care of the named recipient selects A-011. For a single claimant with both qualifications, A-025 and regulation 29(4) select LCWRA alone. Caring alone gives no statutory work allowance. The illustrative extension can still benefit an otherwise eligible childless carer with earnings. The adverse configuration applies only to the qualifying parent. New assessments, waiting periods, joint health or caring awards and actual external Carer’s Allowance receipt (A-026) are unsupported. [UC regulation 29(4)](https://www.legislation.gov.uk/uksi/2013/376/regulation/29).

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

## T09 · Earnings and retained provision

From the checkout root, with the T07 private inputs and historical runtime described above, run the following commands. Use fresh output directories.

```sh
export UV_PROJECT_ENVIRONMENT=venv
uv sync --locked
uv run --locked pytest -q
uv run --locked python -m checkpoint --output outputs/t09-checkpoint
sh scripts/review_t08.sh outputs/t09-t08
uv run --locked delta-engine compare --cases data/fixtures/households_t09.toml --scenario config/scenarios/identity.toml --output outputs/t09-identity --national-total
uv run --locked delta-engine compare --cases data/fixtures/households_t09.toml --scenario config/scenarios/identity.toml --output outputs/t09-repeat
diff -r outputs/t09-identity outputs/t09-repeat
sed '/^case_id = "T09-parents"$/,/^\[\[case\]\]$/s/^partner_net_gbp = "400.00"$/partner_net_gbp = "500.00"/' data/fixtures/households_t09.toml > outputs/t09-higher-pay.toml
uv run --locked delta-engine compare --cases outputs/t09-higher-pay.toml --scenario config/scenarios/identity.toml --output outputs/t09-higher-pay
```

Each T09 case has a new synthetic ID, a benefit-unit ID and a matched-comparison ID. The original 20 controls cover October 2026. The payroll comparison also covers November for the same claimant. Amounts are GBP per AP. Both sides of the identity comparison receive the same inputs. New profiles support one provision at a time. The earlier illustrative £450 scenario retains its original fixtures and eligibility.

| Provision and inputs | Award and actual cash | Coverage limit |
|---|---|---|
| Joint parents aged 30, one qualifying child born in 2019. Both wages received and assessed in the AP. | Maximum 666.97 + 303.94 = 970.91. Combined wages 500 + 400 use one 710 allowance. UC = 970.91 − 104.50 = **866.41**, including when the wages swap. Without child responsibility or LCW, UC = 666.97 − 495 = **171.97**. Increasing only the first couple’s partner pay to 500 gives **811.41**. | Both adults aged 25–65. No housing, childcare, health or caring award. A-017 is the separate housing-inclusive rate and is outside this path. |
| Single adult, ordinary fully assessable capital. | At 6,000, UC **424.90**. At 6,000.01 and 6,250, one band gives **420.55**. At 6,250.01 two bands give **416.20**. At 16,000, forty bands give **250.90**. At 16,000.01 the ordinary capital condition fails and UC paid is zero. | Capital stock and deemed monthly income produce no AP cash entry. Disregards, notional capital, trusts and transitional protection require separate decisions. |
| Monthly spousal maintenance under an agreement, fully paid on 15 October. | Former spouse pays 120. UC = 424.90 − 120 = **304.90**. Cash totals **424.90**. With 424.89 received, **0.01** UC meets the income condition. At 424.90 and 424.91, UC is zero and the income condition fails. The 425 control likewise fails and has **425.00** cash. | Full regular monthly payments only. Child maintenance, benefits including Carer’s Allowance, irregular receipts and partial periods need their own classification and timing. |
| Single childless social renter outside Greater London, 1,200 rent and eligible liability, one spare room, no housing exemption or relief. No other counted benefits or earnings. | Housing = 1,200 − 168 = 1,032. Pre-cap UC **1,456.90**. Annual limit 14,753 ÷ 12 rounds to **1,229.42**. DWP pays this to the claimant, a reduction of 227.48. After 1,200 rent the household has **29.42**. With an established grace period DWP pays **1,456.90**, leaving **256.90**. | Supports both single childless area limits. A-068 and A-070 are preserved family limits. Grace-period history and other passport decisions are supplied facts. When the cap could bind, an unresolved exemption leaves UC, transfers and after-rent resources null with a reason. |
| Gainfully self-employed adult under all work requirements, 12 determined weekly hours, one trade, zero other deductions and zero appropriate threshold tax/NI. | Customers pay 300 and the claimant pays the supplier 100. Actual profit is **200**. The adult rate 12.71 × 12 × 52 ÷ 12 gives 660.92. Reg 6(1A)(a) gives a whole-pound reg 90 threshold of **660**. The 55% reduction is 363, UC is **61.90**, and resources are **261.90**. In an established start-up AP only the 200 profit is assessed, giving **314.90** UC and **514.90** resources. | Regs 62–64 determinations are inputs. Multiple trades, losses, couples, apprentice rates, nonzero tax/NI and surplus earnings require further implementation. |
| Ordinary employed pay, October and November, one shared wage schedule and no discretionary reallocation. | Timely DWP receipt gives **149.90** October UC on 500 assessed and **204.90** November UC on 400. Moving just the 300 RTI receipt from 31 October to 1 November gives **314.90** on 200 and **39.90** on 700. Each run pays **354.80** UC in total. The employer pays **500** in October and **400** in November in both runs. | Dates are synthetic. Net pay is already assessed under reg 55. Incorrect reports, substituted amounts, discretionary reallocation and surplus earnings require determinations. |

To reproduce the follow-up, use a new output directory. The two-period fixture shares one pay schedule across both APs. The delayed variant changes one DWP receipt date.

```sh
out=outputs/t09-followup
cases=data/fixtures/payroll_t09.toml
policy=config/scenarios/identity.toml
uv run --locked delta-engine compare --cases data/fixtures/households_t09.toml --scenario "$policy" --output "$out/october"
uv run --locked delta-engine compare --cases "$cases" --scenario "$policy" --output "$out/timely"
sed 's/dwp_received_rti_on = 2026-10-31/dwp_received_rti_on = 2026-11-01/' "$cases" > "$out/delayed.toml"
uv run --locked delta-engine compare --cases "$out/delayed.toml" --scenario "$policy" --output "$out/delayed"
```

**Eligibility and evidence.** The income condition requires a payable penny after income deductions. The CSV reports the income-test result alongside overall eligibility. Capital above the ordinary limit stops the calculation before the income decision. An unknown cap exemption can leave the final award unresolved even when the income condition is met. The source trace for November payroll uses the 30 November text. [Welfare Reform Act section 5](https://www.legislation.gov.uk/ukpga/2012/5/section/5) · [UC regulation 17](https://www.legislation.gov.uk/uksi/2013/376/regulation/17/2026-10-31) · [November payroll rule](https://www.legislation.gov.uk/uksi/2013/376/regulation/61/2026-11-30).

**Open T09 coverage.** Four household comparisons still need their own fixtures and controls.

- Joint claimants with a housing element and the housing-rate work allowance (A-017).
- Assessable capital split across partners and tested against the joint capital limit.
- An excluded income receipt traced through to household cash and its statutory UC treatment.
- Self-employment receipts and expenses assigned to APs by their individual payment dates.

**Evidence trail.** Follow a case ID from `data/fixtures/households_t09.toml` to `cases.csv`, `component_ledger.csv` and its trace in `provenance.json`. The trace contains the effective facts, statutory claim IDs, provision locators, source hashes and results for both policy sides. For example, T09-capital-6250.01 joins A-019–A-021 to regs 18 and 72 and the Welfare Reform Act capital condition. The 250.01 excess requires two bands of 4.35, an 8.70 deduction and one 416.20 claimant UC payment per side. For joint wages, the employers pay the respective adults and DWP pays UC into the claimant account. The ledger’s award deductions are separate from its payer transfers.

The Stage 4A mapping archive SHA-256 is `51183482156cb1d81eb112f973ba156924ddd8f4fdddf50e3385400c956c9896`. Its UC-01 and WRK-01 records link the 3A rules and 3B figures. The 4A-04 T09 row, 4A-05 assurance plan and P3-H GB comparator govern this slice. The dated rules file preserves upstream IDs, classifications, dispositions, annual cap cells and figure actions. Its additional October source entries identify the opening and closing regulations, the capital condition and the minimum wage rate by URL and SHA-256. The 30 October change to reg 55(2)(b) concerns the section 232 exception. These ordinary wage fixtures contain no such payment. [Opening UC Regulations](https://www.legislation.gov.uk/uksi/2013/376/2026-10-01/data.xml) · [Closing UC Regulations](https://www.legislation.gov.uk/uksi/2013/376/2026-10-31/data.xml) · [Welfare Reform Act section 5](https://www.legislation.gov.uk/ukpga/2012/5/section/5/2026-10-31) · [National Minimum Wage Regulations, regulation 4](https://www.legislation.gov.uk/uksi/2015/621/regulation/4/2026-10-01).

**Reviewer controls.** The joint and capital reference amounts come from the T09 assignment and the dated arithmetic above. The remaining figures are hand-worked synthetic controls. The installed CLI tests read expected values from `tests/fixtures/t09_awards.csv`, separate from the award code, and reconcile every DWP transfer per side. The T07 witnesses and T08 dated payments retain their original controls. The code fingerprint and expanded statutory provenance change for runs made with T09. External legal and analytical assurance remains pending. National DWP transfer remains null with the reason `representative GB population inputs unavailable`.

## T10 · Family baskets and child affordability

In P3-HH-06, integration alone leaves the parent with the same money. The explicit £10 weekly cut lowers family resources by £10. Pricing a supplement to the chosen benchmark, or paying the matched needs top-up, adds £139.46 a week under the stated assumptions.

The installed `baskets` command compares statements, payer transfers and adequacy for one working-age parent in England with children aged three and six. This is a matched benchmark exercise. The full two-child statutory award is outside the checked statutory engine. The fixture assumes both ordinary elements paid in full with no earnings withdrawal, cap reduction or deductions. The £310.25 adult income is hypothetical and already covers the adult basket. It never enters a DWP or HMRC transfer.

| Weekly provision for this family | Visible child line | Inside family award | Needs top-up | External Child Benefit | Money including hypothetical adult income | Costs still to cover |
|---|---:|---:|---:|---:|---:|---:|
| Separate | £140.28 | £0 | £0 | £44.95 | £495.48 | £139.46 |
| Integrated, same payment | £0 | £140.28 | £0 | £44.95 | £495.48 | £139.46 |
| Benchmark-priced family supplement | £0 | £279.74 | £0 | £44.95 | £634.94 | £0 |
| Visible child line and needs top-up | £140.28 | £0 | £139.46 | £44.95 | £634.94 | £0 |

**Source to result.** A-023 and A-005 / FIG-A-005 supply child eligibility context and the £303.94 monthly ordinary rate. Two eligible children × £303.94 × 12/52 gives £140.28 per week, rounded after conversion. DWP’s child rate follows the statutory rate table and UC regulations. HMRC pays £27.05 for the eldest child and £17.90 for the other child. Neither amount prices a basket. [DWP 2026/27 rates](https://www.gov.uk/government/publications/benefit-and-pension-rates-2026-to-2027/proposed-benefit-and-pension-rates-2026-to-2027) · [UC regulation 36, October 2026](https://www.legislation.gov.uk/uksi/2013/376/regulation/36/2026-10-31) · [HMRC Child Benefit rates](https://www.gov.uk/child-benefit/what-youll-get).

P2-MIS table 3 gives April 2026 weekly totals of £310.25 and £634.94. The £324.69 family increment includes shared household costs. Both columns exclude rent, childcare, Council Tax and water. The calculation keeps uncovered rent, actual childcare cost and reimbursement, net Council Tax and net water separate. Disability additions and actual maintenance have their own cash lines. The UC-01 parameter options CH-1, CH-2 and CH-3 identify the separate, integrated and protected-floor design families. P3-HH-06 and P3-ADD section 2 supply the worked comparison under MAC-04 / MAC-04.01. P3-N-032 / P3-F-032 retains its scenario-only status. The two zero gaps arise by construction. [JRF/Loughborough, 2026 MIS, table 3](https://www.jrf.org.uk/income-savings-and-debt/a-minimum-income-standard-for-the-united-kingdom-in-2026).

**What is priced.** One shared subscription at the £5.99 monthly price quoted in the September 2026 report gives £1.38 per week. One £60 pair of shoes per year for the primary-school child gives £1.15 per week. The purchase price comes from the addendum’s illustration and the replacement frequency is synthetic. Both amounts are explicit allocations within the benchmark. Reference unit prices allocate the published total. A scenario price override changes the tested cost while holding the rest of that total fixed. The other £632.41 remains at the published aggregate basis. Table 3 gives categories, and the linked household item lists are dated 2024. This exercise does not independently reprice meals, fuel, transport, remaining clothing and other goods or services at April 2026 prices. [CRSP household budget lists](https://www.lboro.ac.uk/research/crsp/minimum-income-standard/household-budgets/).

The recalculated ordinary top-up uses the repriced ordinary family basket less the adult benchmark, visible child elements and external Child Benefit, with a floor of zero. At reference prices the top-up is £139.46. A £20 disability addition raises weekly household resources from £634.94 to £654.94. With £25 uncovered rent instead, the top-up is still £139.46 and £25 remains to cover after rent. Maintenance, childcare reimbursements, separate bills and exceptional needs enter the household affordability calculation.

At the synthetic £112 shoe price the weekly need rises £1. Fixed separate payments leave a £140.46 gap. The fixed top-up leaves £1 outstanding. Recalculating it transfers another £1 from DWP to the parent. With £25 uncovered rent and separate support, the parent has £470.48 on the matched basis and £164.46 still to cover. Cash on the purchase date is a separate result. The Friday example starts Thursday with £20 and assumes no other cash flows through purchase. A £44.95 HMRC receipt on Monday leaves the parent £40 short on Friday, even under the benchmark-matched top-up. If the receipt arrives before Friday’s purchase, £64.95 is available. Missing opening cash or receipt timing leaves the day-specific answer unresolved. The purchase adds no second weekly cost.

**Reproduce from the checkout root.** Use the T07 private inputs and historical runtime documented above. Choose new output directories.

```sh
export UV_PROJECT_ENVIRONMENT=venv
uv sync --locked
uv run --locked pytest -q
uv run --locked python -m checkpoint --output outputs/t10-checkpoint
sh scripts/review_t08.sh outputs/t10-t08
policy=config/scenarios/identity.toml
uv run --locked delta-engine compare --cases data/fixtures/households_t09.toml --scenario "$policy" --output outputs/t10-t09/october
uv run --locked delta-engine compare --cases data/fixtures/payroll_t09.toml --scenario "$policy" --output outputs/t10-t09/timely
sed 's/dwp_received_rti_on = 2026-10-31/dwp_received_rti_on = 2026-11-01/' data/fixtures/payroll_t09.toml > outputs/t10-t09/delayed.toml
uv run --locked delta-engine compare --cases outputs/t10-t09/delayed.toml --scenario "$policy" --output outputs/t10-t09/delayed
sh scripts/review_t10.sh outputs/t10-review
sh scripts/review_t10.sh outputs/t10-repeat
diff -r outputs/t10-review outputs/t10-repeat
```

For the main comparison alone run:

```sh
uv run --locked delta-engine baskets --cases data/fixtures/family_baskets.toml --scenario config/scenarios/t10-baskets.toml --prices data/rules/family-basket-2026.toml --output outputs/t10-main
```

The review script also changes only the weekly cut (£10 to £12), then separately changes only the higher shoe price (£112 to £164). In the payment run the lower-payment household has £483.48. In the price run the fixed top-up leaves £2 outstanding and the recalculated top-up closes that gap. The uncovered-rent control stays fixed in each run. Inspect `comparison.md` for the parent-facing comparison, `cases.csv` for amounts per week, `component_ledger.csv` for reference and scenario amounts by payer, `basket_items.csv` for prices and quantities, and `cash_dates.csv` for dated receipts and bills. `provenance.json` links the input and code hashes, sources, assumptions, designs and case IDs. Independent expected figures live in `tests/fixtures/t10_weekly.csv`.

**Coverage and decisions.** Unpriced additional needs leave the priced subtotal visible and the full affordability gap unresolved. Unknown maintenance withholds total resources and the gap while preserving known receipts. Joint housing-rate work allowances, capital split across partners, excluded income treatment within a full UC award, and dated self-employment receipts and expenses remain open under T09. Parent consultation, national incidence and child-poverty outcomes require separate evidence. The national amount stays null because representative GB population inputs are unavailable. No founder decision was taken. The benchmark, child floor, top-up level and transition policy remain open.

## T11 · Council Tax bills and housing transactions

For P2-C09, £70 of the £100 October bill is already credited. The draft full-relief option covers the last £30. The council funds £30 under local funding. Under full central reimbursement the council credits the same £30 and receives £30 from central government. The household owes £0 under either option. Its resources after Council Tax rise by £30 and its UC cash changes by £0.

| October option | Credit on account | Household owes | Change in resources | Central funding change | Left for council |
|---|---:|---:|---:|---:|---:|
| Current supplied credit | £70 | £30 | £0 | £0 | £0 |
| Full supplement, local | £100 | £0 | +£30 | £0 | £30 |
| Full supplement, central | £100 | £0 | +£30 | £30 | £0 |
| Supplement with £10 minimum bill | £90 | £10 | +£20 | £0 | £20 |
| Replacement with £40 minimum bill | £60 | £40 | −£10 | £0 | −£10 |

The £80 reviewer sensitivity leaves £20 to cover. At £100 already credited, the supplement is zero. The input is a pre-discounted bill and a supplied credit. Its household category and absolute UC are unspecified. Separate matched examples attach the same bill to the T05 tenant and T10 family. All options are illustrative. The pound amounts in the table describe one household and month.

### Reproduce

From this checkout, use the pinned Python 3.12.16 and the T07 evidence and historical runtime documented above. Use fresh output directories.

```sh
export UV_PROJECT_ENVIRONMENT=venv
uv sync --locked
uv run --locked delta-engine council-tax --output outputs/t11-review
uv run --locked delta-engine council-tax --output outputs/t11-repeat
diff -r outputs/t11-review outputs/t11-repeat
uv run --locked pytest -q
uv run --locked python -m checkpoint --output outputs/t11-checkpoint
sh scripts/review_t08.sh outputs/t11-t08
sh scripts/review_t10.sh outputs/t11-t10
```

For the four T09 checks use the October, timely and delayed commands in T10 above and the T09 higher-partner-pay command. Pass different JSON files with `--cases`, `--scenario` and `--events` to the installed Council Tax command. The defaults are `data/fixtures/council-tax.json`, `config/scenarios/t11.json` and `data/fixtures/housing-events.json`. Each case overrides the defaults for its bill input mode. All unlabelled monetary fields in the T11 CSVs and JSON inputs are integer pence. Blank amounts are unknown or inapplicable. The Hub CSV explicitly labels pounds.

### Liability and jurisdiction

Each calculated example uses a synthetic band A bill for 2026/27, a £1,460 annual Council Tax charge and a £365 single-adult discount shown on the bill. The council tariff is a supplied bill fact. The sole liable adult, aged 40, occupies the dwelling throughout 5–11 October, with an established claim, no other residents, children, protection, exemption, transitional capping, other relief or capital. Ordinary UC is unclaimed. Divide the £1,095 net charge by 365 and count seven liable days to obtain £21. The claim is assumed taken up and the calculated award fully posted. Rates and amounts are separate inputs. The Glasgow bill also shows £3.50 of water and sewerage for the week, outside eligible Council Tax and outside resources after Council Tax.

| Route and independent control | Current CTR for the week | Household owes |
|---|---:|---:|
| Ealing Class D, assessed net pay £154.17 or £154.18, 80% of £21 | £16.80 | £4.20 |
| Ealing Class D, £154.19 or £155.18, 60% of £21 | £12.60 | £8.40 |
| Glasgow City, zero income, daily maximum £3 for seven days | £21 | £0 |
| Denbighshire, zero income, Class C, daily maximum £3 for seven days | £21 | £0 |

- **England.** Ealing's April 2026 working-age scheme §§5–7 and §10, Class D table on page 14, set the contribution. Section 11 withholds awards below £2 a week and §13 sets the claim start. The fixture supplies already assessed net weekly employment income and a distinct wage receipt. It assumes steady pay, a single claimant and no UC claim or discretion. See SI 2012/2886 Schedule paras 29, 47 and 51–52. The configured replacement starts at 80% of the bill and tapers by 20p per £1 of weekly income over £154.18. Each illustrative amount rounds to the nearest penny, half up. Moving from £154.18 to £154.19 drops statutory CTR by £4.20. Under the smoother option CTR holds at £16.80. At £155.18 it pays £16.60. [Ealing adopted scheme](https://www.ealing.gov.uk/download/downloads/id/19657/council_tax_reduction_scheme_2026_to_2027.pdf) · [Dated English default scheme](https://www.legislation.gov.uk/uksi/2012/2886/2026-10-05)
- **Scotland.** The Glasgow City example uses the national scheme, regs 13(6)(a)(i), 13(9)(a) and 79(1). An established eligible claimant with no income gets the appropriate daily maximum. Regs 33, 66 and 90 govern commencement, capital and non-dependants. The dated consolidation includes SSI 2026/56. [Scottish regulations on 5 October](https://www.legislation.gov.uk/ssi/2021/249/2026-10-05)
- **Wales.** Denbighshire adopted the schemes and the council's discretionary provisions on 27 January. For the ordinary in-period claim, WSI 2013/3029 reg 24, Schedule 6 paras 1 and 4–6 and Schedule 7 establish Class C and its daily maximum. The 5 October consolidation includes WSI 2026/13 and 2026/8. [Council adoption, resolutions i–ii](https://moderngov.denbighshire.gov.uk/mgAi.aspx?ID=30266&LLL=0) · [Welsh prescribed requirements on 5 October](https://www.legislation.gov.uk/wsi/2013/3029/2026-10-05)

The source URLs, file SHA-256 values and detailed locators are in `data/rules/council-tax-2026.json` and the output provenance. A-036–038 index the three routes. P2-C09, HOU-B, P2-D-014 and P2-FD-014 retain the supplied scenario classification. The evidence index includes the 4A-03 mechanism and sub-option mappings, 4A-04 T11 row, 4A-05 assurance plan, P3-H GB contract and hashes of the source members. P2-C-038–040 and P2-C-054 describe evidence on incentives, arrears and deposit support. They supply no cash saving or collection probability here.

### Reading the ledgers

`cases.csv` traces each period from eligible liability through current entitlement, credit applied, other relief, bill and change in household resources. A replacement can reduce relief. A supplement is limited to the residual after existing credits. `component_ledger.csv` records bill credits on each side. The central option has a single government-to-council transfer with an illustrative 31 October settlement. Consolidated incremental relief equals the central share plus the amount left locally. Billing instalments and dated household cash are independent optional records by policy and period, with a reference, date and amount for each. A missing list leaves the total blank. An explicitly complete empty list gives zero. Annual or weekly accruals supply no evidence of collections. Administration and arrears are excluded.

For the managed-payment tenant, ordinary UC is £1,174.90 on both sides, £424.90 to the claimant and £750 to the landlord. The £100 outstanding rent leaves £324.90 before Council Tax. The £30 current bill leaves £294.90, and full relief restores £324.90. For the matched T10 parent, replace the weekly Council Tax line with the monthly bill × 12/52, rounded once. The weekly bill falls from £6.92 to zero. Comparable resources rise from £628.02 to £634.94 and the ordinary child top-up stays £139.46. In `hub.csv` the voluntary £60 payment leaves ordinary UC unchanged. A draft disregard gives £60 gain. Unknown local treatment withholds the final gain.

`housing_events.csv` gives the dated payer, recipient, gross cash and balances for each separate arrangement. `housing_balances.csv` gives totals by purpose and closing balances. Under HOU-04.01 the £500 guarantee has no cash at issue. A verified £100 call pays the landlord and leaves £400 exposure until expiry. The uncalled guarantee releases £500 on expiry. The £500 recoverable deposit advance goes to the deposit holder, and the tenant's £100 repayment to the council leaves £400 owed. The £45 moving grant is a separate HOU-04.02 transfer. Under ELS-07 the household receives £90 gross energy support in both examples. A hypothetical £60 assessment against a landlord yields £0 or £20 cash collected and £60 or £40 unpaid. Retrofit (ELS-07.02) needs its own works, payee and funding terms. No landlord receipt offsets UC, Council Tax relief or gross energy support.

**Limits for review.** The scheme examples cover the named authority, week, household and stated bill components. Calculated awards require exact-penny daily charges and exact-penny statutory band awards. Fractional-penny cases need billing and rounding controls. Other authorities, dates, categories, capital, non-dependants, devolved income tapers, partial occupation and UC income interactions need their applicable rules and facts. A known bill remains visible when its award is unresolved. The four T09 gaps remain joint housing-rate allowances, partner capital splits, excluded income and dated trade receipts and expenses. Legal guarantee terms, expected loss, enforceability, collection rates, energy savings, national take-up and national totals remain unresolved. External policy and analytical assurance and publication are separate gates.

## T12 · October Employment Hub service comparison

Run the named pilot from this checkout with Python 3.12.16. It compares the same nine requests under 24 delivery, payment, funding and settlement designs. All dates are synthetic. All pilot quantities and prices are editable illustrations. C4 is preferred for appraisal. C0 supplies voluntary advice and eligible expenses with zero participation reward. The current-spending counterfactual is a separate £1,000 of continuing local services, held fixed on both sides.

```sh
export UV_PROJECT_ENVIRONMENT=venv
uv sync --locked
uv run --locked delta-engine hub-service --output outputs/t12-review
uv run --locked delta-engine hub-service --output outputs/t12-repeat
diff -r outputs/t12-review outputs/t12-repeat
uv run --locked pytest -q
uv run --locked python -m checkpoint --output outputs/t12-checkpoint
```

Use `--cases data/fixtures/hub-service.json` and `--scenario config/scenarios/t12-service.json` to substitute local copies. Edit only a comparison's settings to isolate a change. From the checkout root, the T06–T11 sections above reproduce the inherited controls. Run `pytest -q tests/test_t12.py` for the independent service, household, funding and failure controls.

| Named October service | Staff on each of four days | Slots | Booked | Completed | Unmet at spell end | Operating cost per completion | Gross additional cost including setup |
|---|---:|---:|---:|---:|---:|---:|---:|
| Hub and spoke | 3 | 12 | 8 | 7 | 0 | £168.57 | £1,887 |
| Same service, fewer advisers | 1 | 4 | 4 | 4 | 4 | £135.00 | £1,202 |
| Accessible remote | 3 | 12 | 8 | 7 | 0 | £151.43 | £1,767 |
| Single advice desk | 1 | 4 | 4 | 4 | 4 | £115.00 | £1,125 |

**How to read the comparison.** Five people have six spells and 152 active person-days across 31 calendar days. Three people complete seven contacts in the hybrid service. One person declines. Another books but is unable to attend. Staffed slots are individual appointments with a specified maximum duration. Requests enter in order of ready date and stable request ID. An accessible request requires an equipped slot. A person can book once per service day, within their spell. A short appointment uses a whole slot. Waiting is measured in calendar days from request to booking or spell end. The four service days do not by themselves describe year-round demand, attendance or the causal effect of advice.

C1 pays a monthly attendance amount. C2 pays for accredited training and a verified milestone. C3 adds a one-time action-plan payment. C4a credits qualifying minutes at the configured session rate, subject to the per-person October limits. Split sessions are rounded cumulatively to the nearest penny, half up. The whole-session alternative requires an individually complete session. C4b is a flexible monthly allowance, C4c pays verified milestones, and C4d combines them. Community activity has an explicit appraisal switch. A repeat spell does not reset the monthly allowance or cap. Six payable activities in the preferred arm earn £75 across two participants. Advice, expense eligibility and payment eligibility each have their own field.

**Household and payer accounts.** Alex's four earned £15 payments leave ordinary UC at £424.90 under the preferred disregard. The £60 reward adds £60 to resources. Assessing it as earnings reduces UC by £33, leaving £27. The pound-for-pound sensitivity reduces UC by £60. With unknown Brent Hub income treatment the £60 payment and £33 UC reduction remain visible and final gain is blank. T11's zero central share for a council bill supplies no Hub income rule. Under the local pilot the council bears £1,800 and DWP bears £87. Under full central funding the public bodies settle £1,800 between themselves. The £1,887 consolidated increment is identical.

Bea's two half-length modules earn £15 together. A £12 direct fare is settled with the provider. Self-funding leaves Bea £3. With a delayed reimbursement and delayed rewards she is £12 down at 31 October and £15 up after settlement. The four claimant comparisons reuse their T06 household inputs, with zero rent, zero net council bill and no further deductions assumed. The non-claimant example traces incremental service cash only. Dates of earning, due and settlement are distinct. T08's AP and counterparty event representation supplies the cash ledger. The October income sensitivity counts cash settled in the AP with same-day reporting assumed. If an income-sensitive reward settles later, its later UC effect and overall gain need another supported AP.

**Costs and funding.** Preferred service expenditure is £500 setup, £120 transition and £1,180 operations, plus £75 rewards and £12 access support. Operations are 12 adviser-days × £80, four service days × £40 and £60 common administration. The unit cost is operations divided by completed contacts and rounded to the nearest penny. Wallets, licences and incubation have separate selectable budgets. Common administration is allocated in equal penny shares among core and enabled modules, distributing any residual pennies once in stable order. No replaced spending, VAT or dynamic feedback enters the lead comparison. Delivery invoice cash is assumed paid at opening for setup and at month end for other costs. Financial classifications remain provisional. Seven appraisal domains are recorded with no monetised effects.

`comparison.md` and `service.csv` summarise the alternatives. `appointments.csv` and `capacity.csv` trace the queue, accessibility, concurrent spells and staffed slots. `lifecycle.csv`, `settlements.csv` and `cash_cutoffs.csv` trace reward obligations and all dated household flows. `households.csv` gives ordinary UC and participant resources. `fiscal.csv` records accrued programme spending and funding. `public_cash.csv` shows dated incremental public cash, including a separately identified internal grant. `offset_sensitivity.json` reconciles R02 at its annual scale. `provenance.json` records source locators, effective inputs, input hashes and the code fingerprint. Money columns use integer pence except where explicitly labelled GBP or GBP millions.

### Handoff review and disposition

Reviewed MPR01 dated 3 December, the T11 sign-off at `8887ebf`, 4A-04 T12 and 4A-05, R02 §§1–3 and its operating-cost, options and assurance notes, R03 §§1–5, and the local A035 feasibility pack. The handoff supports a bounded software comparison. The issued 1 December commission is needed to certify its original criteria individually. R02 and R03 supply candidate inputs. The tests use independently worked amounts. [R02 analytical handoff](https://drive.google.com/open?id=1zKhxNq0xPBm2FDYsuCLZg_O_AqVpSy1s) · [R02 operating costs](https://drive.google.com/open?id=1yLD1ZFbffdMKDQ-UmahNnyISA_4kEOF0) · [R03 analytical handoff](https://drive.google.com/open?id=1NGmn_LFXygZ0c7NQMwXiFPDLb9287vZO)

| R02 assurance item | Local evidence and remaining dependency |
|---|---|
| Flexible sessions | Short, split, whole and modular alternatives. Rates, thresholds and eligible pathways need design approval. |
| Repeat spells and stock/flow | Person and spell keys, active days, dated caseload and individual bookings. National utilisation needs actual spell histories. |
| Operating-cost bridge | Staffing, estate, setup, transition, common costs and extensions reconcile. A real service needs staffing rosters, estate terms and procurement costs. |
| Candidate funding offsets | £146.0m proposed payroll release + £56.8m NCS + £120.9m FSF + £0 Restart = £323.7m annually at 2025/26 prices. Transferable staff and cashable posts differ. Confirm actual budget owner, release date, continuing duties and overlap before recognising replacement. |
| Source and benchmark quality | R02 benchmark register preserves geography/denominator, vintage and observed versus derived origin. NCS £189.48 per unique/year and HLET £1,547 per cohort start cannot independently validate the pilot price per completed appointment. Primary-source refresh outstanding. |
| Fiscal classification | Dated public cash, provisional programme budgets and social appraisal have separate outputs or status fields. HMT/ONS classification and valuation remain open. |
| Portable numerical controls | Independent integer-pence controls drive the installed CLI, including altered rates/staff, queue/stock checks, duplicates, late settlement, cash and accrual reconciliation. |
| Baseline refresh | T06/T08/T11 contracts retained. Stationary October facts and one AP only. Further periods require operative rules, refreshed baseline spending and monthly service inputs. |

**Review boundaries.** Preferred retention is an illustrative legal package. The earnings and pound-for-pound alternatives isolate UC; tax, employee and employer NI, childcare and further deductions are held fixed by fixture assumption. Authority-specific treatment can be unresolved. A household can name additional unresolved interactions, which withholds its final gain. Actual worker status, taxable income, accumulation as capital, maintenance, childcare and passported support need their own facts and legal basis. The six R03 choices over legal route, payment variant, childcare, administration, access/tax and devolved funding remain open. The 19 archetypes and 74 R03 scenario rows have no blanket regression status. There is no NI costing. No statutory local Hub disregard, representative uptake, employment gain or cash-releasing saving is established.

Declining, being unable to attend and lacking a slot preserve ordinary support and the ELSF domain D floor. Essential contact needs and outcomes are unmeasured. NEW-03/04 allow access review, remote rebooking and separate consideration of sustained inability. No medical eligibility rule or compensatory rate is specified. NEW-01/02/05/06 retain their capital, governance, interaction and programme-interface boundaries. For A035, benchmark matched UC/tax cases against a dated UKMOD or PolicyEngine UK build after checking licence, coverage and inputs. FRS/HBAI weights and administrative spending controls would support national validation. They do not supply the event histories, local access or service capacity used here. A017/A035, T17 and T16–T19 remain gates for national claims. External assurance and publication remain pending.

### T12 issue 1 review candidate

The [criterion matrix and review evidence](review/T12-issue1.md) cover the 3 December commission, the eight R02 review items and the 19 R03 household archetypes. The primary-source checks in that file update the earlier handoff. All pilot prices remain illustrative. The preferred service still costs £1,887 and the annual candidate offset contributes £0.

To reproduce from a clean clone, prepare the T07 inputs as above, then run `sh scripts/review_t12_issue1.sh outputs/review`. An optional second argument points to the retained T12-base witness directory. The script checks the pinned runtime, suite, historical replays, inherited comparisons, two complete service runs and nine additional variants. Use a fresh destination for each invocation.

The claimant-only arm now reports four eligible people and five spells. Common population remains five people and six spells. Household output preserves uncertainty on expense-only cases, keeps known cash by date, and distinguishes the assumed protected floor from unmeasured participation. An unclaimed award has no ordinary payment event. Open `outputs/review/first/comparison.md` for the participant view and `cash_cutoffs.csv` for reward and expense balances.

### T12 · getting to the appointment

Run `venv/bin/delta-engine hub-travel --output outputs/travel` for a participant-facing comparison of tickets, advances and travel expenses. Read [the travel review](review/T12-travel.md) for the boarding assumptions, the £12 remote-service correction, and the inherited checks. Each row is a separate counterfactual for a return trip. The service-wide remote arm assumes home attendance.

### T13 · essential household assets

Run `venv/bin/delta-engine assets --output outputs/assets`. The comparison follows each household from a dated need to restored use, supplier payment and any borrower debt at issue. To vary the local quote or success assumption, pass a copy of `data/fixtures/asset-events.json` with `--cases`. P3-HH-03 and P3-HH-04 have independent controls. [Worked examples, evidence and reproduction commands](review/T13-assets.md)

## T14 common income-contingent lending ledger

```sh
uv sync --locked
uv run --locked pytest -q tests/test_lending.py
uv run --locked delta-engine lending --output outputs/t14
uv run --locked delta-engine lending --output outputs/t14-repeat
diff -r outputs/t14 outputs/t14-repeat
```

`--terms` selects named contract and appraisal terms. `--cases` selects individual histories.
Defaults are in `config/scenarios/t14-lending.json` and `data/fixtures/loan-events.json`. The reusable
entry point is `lending.replay(Contract, events, Appraisal)`. Each history identifies its borrower,
contract, illustrative cohort and source. There are no fitted earnings paths, weights or incidence
assumptions. The fixture charges, thresholds, dates and rates are illustrative.

- Post events by date and explicit ascending `sequence` within that date. A sole event can omit
  sequence. The hybrid witness posts income, assessment, payroll cash and sale in that order.
  A capitalisation event applies a named posting rate to the balance immediately before that event.
  Interest accrues on principal plus prior capitalised interest. Indexation adjusts principal only.
  Advance cash increases principal. Receipts pay interest first, then principal. A linked refund
  reverses the unused part of the original allocation, principal first, and reopens that debt.
- Supply dated income records in each assessment period, including a zero record for known zero
  income. The ledger pools income records under one assessment ID. Use separate IDs when
  the contract assesses each source independently. Each selected rule fixes the period threshold
  and the rate applied to positive excess income. A configured hardship pause sets the collectible
  amount to zero. A configured protected floor limits cumulative collection for the assessment to
  resources above that floor. Supply resources after other commitments and before any repayments
  on this loan for that period. For a known resource deficit, pass zero and retain the signed
  deficit in the adapter's evidence. An explicit zero collection against a positive collectible
  amount is missed collection.
- Supply the annual income base separately for a true-up, and identify the provisional assessments
  it replaces. Their net receipts reduce both the annual amount due and the headroom above the
  annual protected floor. A linked refund restores headroom as the net credit falls. The true-up
  shows any refund due. Use a dated `collect` or `refund` to record actual cash. The adapter must
  reflect any permanent waiver in the annual assessment base or rules. A protected amount in one
  provisional period does not automatically become a permanent annual waiver.
- Collections and voluntary or settlement payments are capped at applicable liability and remaining
  balance. `cash_offered` is the amount presented to the ledger for application. Any excess is
  reported as unapplied. The model assumes excess never reaches the loan account. An early
  settlement clears the debt only if the full balance is paid. A sale applies cash up to the
  lesser of debt and proceeds after costs and senior balances, floored at zero. The contract
  can disable the charge, carry the residual or remit it at sale. A dated term-end event remits
  the balance. The explicit death rule either remits the balance or applies available estate cash
  up to the balance before remitting the rest. A terminal event ends the history. Remission
  is a contractual reduction.
- `null` input means unknown, except for the protected-floor term where it disables that rule.
  Unknown income or protection leaves the affected assessment or cap open. Explicit zero observed
  cash is still zero. If cash admitted to the loan account cannot be established, dependent cash
  and balances are withheld from that event onward. Rerun after resolving the missing fact.
  Blank CSV amounts indicate unknown or inapplicable fields. The event status and effective inputs
  distinguish those cases.

The event ledger and borrower calendar-year totals reconcile opening debt plus advances, interest
and indexation, less net receipts and remission, to closing debt. Refunds are positive in the
refund column and reduce net receipts. Lender net cash is receipts less refunds and advances.
Money is integer pence with half-up rounding at assessment and capitalisation. The appraisal
discounts each dated nominal flow separately, using an effective nominal annual rate and
actual days divided by 365 from the valuation date, with no separate deflator. Each event PV
is rounded to pence before summing. Reported recovery ratios are nominal net receipts including
interest over nominal advances, and PV net receipts including interest over PV advances. A
zero or unknown denominator leaves the ratio open. Cohort closing and unpaid stocks sum the last
observations in the supplied histories. Use a common observation horizon for a portfolio stock
comparison. The timing and threshold counterfactuals have separate cohort labels.

The P3-HH-02 witness uses the pinned Pass 3 archive, specifically the P3-A worked example,
the contractual section of P3-H and the matching 3D additional case. The £5,500 advance has
£137.50 income collected and £2,000 recovered at sale, leaving £3,362.50 as continuing debt.
Raising the illustrative threshold from £24,500 to £27,000 reduces income collection to £75
and raises closing debt to £3,425 with the same sale. The terms use D018's shared-mechanics
architecture and expose a configurable adequacy constraint under D020–D022.

### Student finance interface and benchmark

Run one ledger per loan contract, with the student adapter supplying disbursements, dated rules
and income periods, employer/collection-channel events and any annual reconciliation, refund and
cancellation dates. Keep borrower-cohort generation outside the ledger. First check an isolated
Plan 5 pay-period path against the versioned HMRC deduction tables. Pin earnings definition,
repayment start, thresholds by pay frequency, multiple-job treatment and rounding. Exact
statutory replay needs payroll rounding at the adapter boundary and daily interest with monthly
posting. The fixture posting rate is an effective event rate. Exact daily accrual across
mid-month balance or rate changes would need assessed posting amounts or additional accrual
support. [HMRC 2026–27 deduction tables](https://www.gov.uk/government/publications/sl3-student-loan-deduction-tables/2026-to-2027-student-and-postgraduate-loan-deduction-tables).

Version the rules for each historical period. Plan 2 and Plan 5 have 9% deductions with distinct
thresholds and 30- and 40-year cancellation terms respectively. Plan 2 interest can depend on
study status and income. Plan 5 generally uses RPI with applicable caps. Plan 3 postgraduate
has a separate threshold and concurrent 6% deduction, normally RPI plus 3% subject to caps,
and 30-year cancellation. The adapter must allocate a shared undergraduate deduction for mixed
undergraduate plans and handle a separate postgraduate deduction. It must also apply statutory
eligibility for refunds and treatment of arrears at cancellation. [SLC terms and conditions](https://www.gov.uk/government/publications/student-loans-a-guide-to-terms-and-conditions/student-loans-a-guide-to-terms-and-conditions-2026-to-2027).

For population forecast comparison, use the DfE England FY2025–26 release's lifetime repayment
tables for Plan 5 entrants starting in academic year 2025/26. Match study mode, borrower or loan
unit, cohort, coverage and the metric's price basis. For lifetime proportions of outlay repaid,
use the release's 2025–26 real-price definition. The financial-year RAB series uses a separate
HMT discount convention and outlay-year denominator. The T14 nominal PV ratio cannot be
compared directly to either measure. No matched population inputs or benchmark tolerance have
been established. A cohort-matched actuals backtest remains open, including a full-term Plan 5
outturn. Obligatory Plan 5 repayments started in FY2026–27. Earlier voluntary receipts are
a separate series. [DfE FY2025–26 release](https://explore-education-statistics.service.gov.uk/find-statistics/student-loan-forecasts-for-england/2025-26) · [DfE methodology](https://explore-education-statistics.service.gov.uk/methodology/student-loan-forecasts-for-england).

## T15 mortgage arrears and essential asset lending

Run from the isolated checkout using the existing locked environment. Supply a reviewed T13 asset
bundle to reuse its dated event, origination, supplier and quote rows. An equivalent local bundle can
be generated with the existing `assets` command before running T15.

```sh
uv sync --locked
uv run --locked delta-engine assets --output outputs/t15-t13
uv run --locked delta-engine lending-applications --assets outputs/t15-t13 --output outputs/t15
uv run --locked delta-engine lending-applications --assets outputs/t15-t13 --output outputs/t15-repeat
diff -r outputs/t15 outputs/t15-repeat
uv run --locked pytest -q tests/test_lending_applications.py tests/test_lending.py tests/test_assets.py
```

`outputs/t15/mortgage` supports PUB-005 and `outputs/t15/assets` supports PUB-004. Each has a
readable case table, `cases.csv` and linked dated cash, affordability and loan rows. The mortgage
bundle includes lender schedules and sale waterfalls. The asset bundle retains T13 event, origination,
component and repair sensitivity rows. The shared observation date is 31 December 2028 for closing
public loan stocks. A closing stock and aggregate recovery require explicit loan coverage through
that date. A stated cutoff must be at or after the last supplied loan event and at or before the
common date. Incomplete histories retain their cash evidence and the latest known ledger balance
with its own date. Affected closing balances and recovery remain open. Lender schedule rows use
distinct dates and are replayed in chronological order. Arrears reflect the listed instalments
and separately verified opening arrears. Monthly obligations between selected dates require
their own evidence.

Contracts and appraisal assumptions are in `config/scenarios/t15-lending.json`. Invented origination,
eligibility, income and resource histories are in `data/fixtures/t15-cases.json`. No population
weights or take-up assumptions enter either case table. At the application boundary:

- Cash out to lenders and suppliers is booked once. An advance also creates principal in T14.
  Dated collections and refunds come from the T14 ledger. The liability identity and cash across
  payer and payee are reconciled separately. Actual cash denotes cash posted in a fixture.
  Discounted public cash uses dated nominal flows, the illustrative 5% annual nominal rate and
  ACT/365 from 1 October 2026. PV is separate from contractual interest.
- Earnings records are pooled only for a rule configured to pool. Under per-source rules, assign
  different assessment IDs to different sources. Signed resources after other commitments are
  retained in the affordability file. A known deficit passes zero to T14 and an unknown amount
  stays open. In the combined case, resources of £1,880 against a £1,800 floor leave £80 for both
  loans. Give each household budget its own inclusive `period_start` and `period_end` for the
  resources it measures. These dates are independent of earnings assessment dates. Use the same
  `household_scenario` for loans modelled together. Repeated assessments using one budget,
  including separate employers on the same loan, need distinct allocations within that budget.
  Cross-application cases reusing a budget must declare their household scenarios. Distinct
  scenario IDs keep alternatives independent. Overlapping budgets in one scenario are allowed
  only where a same-loan true-up directly credits every provisional assessment using the
  contained budget. Any shared true-up allocation must cover the provisional collection
  headroom it inherits. The fixture reserves £80 for the mortgage and zero for the asset loan.
  The mortgage's £70 provisional credit permits £10 more against £150 assessed. A £20 linked
  refund frees £20 within the mortgage allocation.
- A receipt of unknown amount still blocks downstream cash and balances in T14. The application
  records separately evidenced payments, such as the second £400 bridge payment to the lender.
  Affected closing debt and aggregate recovery remain open.

### PUB-005 mortgage

The fixtures trace the seven MRT-01 sub-options. Early bridge (01) compares two contractual gaps
with a contribution towards interest, no new support and a defined lender concession. Verified
arrears (02) compare an advance, equal grant and an affordable lender arrears instalment. Lender
verification (03) gates payment, with a held case when evidence is unresolved. Payroll (04) uses
the supplied threshold and earnings and tests the protected annual true-up. The interest
sensitivity (05) posts 2% once under its illustrative terms. Optional charge (06) and voluntary
sale (07) test payoff, shortfalls and co-owner shares. A prolonged hardship case shows further
mortgage arrears despite the initial cure. The housing question is whether the household can
sustain occupancy or make a suitable voluntary move. The cases supply no housing outcome
estimate, legal opinion or government guarantee.

HH-01 uses the frozen Pass 3 rule vintage from 23 November 2026. £150,000 × 3.66% ÷ 12 gives
£457.50 towards current interest and leaves the separate £5,500 arrears in place. The frozen
comparison covers one monthly equivalent. The SMI loan's separate 4.5% interest rate and actual
future advances, postings and recoveries would be needed for a comparable stock. The May 2026
SMI statistics count households in payment and supply no eligibility or uptake rate for a new
arrears scheme. [Frozen regulatory source](https://www.legislation.gov.uk/uksi/2017/725/2026-11-23/data.xml)
· [SMI payment basis](https://www.gov.uk/support-for-mortgage-interest/what-youll-get)
· [SMI loan terms](https://www.gov.uk/support-for-mortgage-interest/repaying-your-loan)
· [SMI in-payment statistics](https://www.gov.uk/government/statistics/support-for-mortgage-interest-statistics-to-may-2026/support-for-mortgage-interest-statistics-may-2018-to-may-2026).

HH-02 advances £5,500 to the first lender and applies £137.50 of earnings receipts and £2,000
of the voluntary sale equity, leaving £3,362.50 as continuing debt. Both offers are deliberately
larger than the computed amount collectible. The sale table shows gross proceeds, costs, senior
claims and actual senior settlement, then the borrower's available share and each party's
retained equity where known. Charge priority and joint consent are fixture assumptions. Cases
with unresolved consent, share or priority leave public recovery open where there may be equity
after sale costs. If evidenced sale costs exhaust the proceeds, public recovery is zero and
unresolved priority remains visible.

**Evidence still needed for PUB-005.** Linked lender entry, cure and re-default spells, dated
SMI eligibility and actual payments, feasible concessions and enforcement holds, remaining principal
and contractual instalments, borrower earnings and protected resources, fees, title and consent,
prior charges, sale costs, sale timing, administration and observed outcomes. These inputs govern
claims about additional cures, avoidable housing loss, feasible net recovery and who bears costs.

### PUB-004 essential assets

The six AST-01 options remain in scope. The bundle covers repair triage (01), grant (02),
replacement (03), first furnishing (04), and recoverable finance (05). Supplier-provided,
warranted refurbishment remains an alternative, and procurement and the proposed rent-to-own
workforce transition (06) need separately sourced costs and capacity. Incident failure and
existing backlog have separate rows. T13 delivery, installation, warranty, prior provision,
contributions and restored dates are carried forward with their quote components. Equal
restored use is explicit for the matched HH-04 grant and mixed arms. Differences in days
without use and remaining equipment life matter for repair and refurbishment comparisons.

HH-03 retains the T13 expected immediate cash comparison at 40% repair success. One attempt
costs £109, parts of £50 are incurred only on success, and failure leads to a £250 replacement.
The expected repair-route amount is £279 versus £250 direct replacement. HH-04 pays the
installer £300 in either arm on 5 October 2026. The grant arm creates £0 opening debt.
The mixed arm comprises £200 grant and £100 advance and collects £30 on 31 December 2027,
leaving £70 on the observation date.

**Evidence still needed for PUB-004.** Incident and backlog eligibility, viable prior provision,
take-up, specifications and installed prices, fault-specific repair success, repeat failure and
service life, refurbishment supply and capacity, verified procurement prices, household
resources and repayment outcomes, and per-account collection costs. These inputs govern claims
about the cheapest equivalent restored use, achievable procurement savings and whether
recoverable support improves on grants.

## T16 bounded fiscal and accounting reconciliation

Run `delta-engine fiscal --applications PATH --pass3 PATH --output PATH` with the reviewed
T15 mortgage and asset bundles and the frozen Pass 3 archive. T16 verifies the T15 manifests
and all payloads. The two output bundles are `fixtures` and `historical`. Each has a readable
comparison, source metadata and machine-readable rows.

| View | Unit and reporting boundary | Recognition and prices | Evidence standard |
|---|---|---|---|
| Fixture public cash | One dated transaction per case and counterfactual arm. Entity rows show each public payer or payee. Consolidation covers the public funds and the two public bodies named in the controls. | Posted date, 1 April to 31 March, integer nominal GBP pence, public inflows positive. Cash internal to the boundary cancels once. | T15 cash rows are the transaction record. T15 balance and summary rows are independent reconciliation controls. |
| Contractual loan | One public loan per case, same arms and observation date as T15. | Contractual posting date, nominal pence. Advances and capitalisation increase debt. Net receipts and remission reduce it. Fiscal-year flows retain the latest ledger balance and its date. | Dated ledger, calendar-year control rows, explicit coverage through the stock observation date. |
| Budgets, National Accounts, financial reporting | Departmental holder or the stated statistical boundary, with separate views for each measure. Control treatments are explicitly hypothetical. | Amounts in nominal pence. A missing recognition date or amount stays open. Only toy sensitivities assign origination or adjustment dates. | CBG ch. 8, FReM ch. 8 and IFRS 9, ESA/MGDD §4.8 and ONS. Require an instrument, reporting entity, relevant cohort evidence, measurement and an authorised treatment. |
| Appraisal | Each case and arm, consolidated public cash illustration. Social impacts and circulation have separate measures. | T15 valuation at 1 October 2026, 5% effective nominal annual rate, ACT/365 and no deflator. Social appraisal would require real prices, a matched counterfactual and an applicable Green Book discount profile. | Date every posted flow. Credit zero unverified offsets. Leave their effects, resource costs, benefits and circulation open. |
| Historical reconciliation | Earlier and revised DELTA presentations in separate rows, as printed. No consolidation with household cases. | GBP billions, annual or Year 1 as printed. Table 4 labels constant 2026 prices. No independent Table 3 price rebasing. Reported minus reconstructed is the difference sign. | Frozen printed cells and locators, original tables, Master Register and PUB-003 assurance schedule pp. 34–35. |

The T15 cash contains known payments even when later loan stock or receipts cannot be established.
A blank amount with status `open` means unresolved, while `inapplicable` means outside that
measure or boundary. Numeric zero requires a supported observation, an elimination, or an
explicit credit rule. Calendar-year T15 ledger checks and T16 fiscal years are different
period bases and are never added together. A reported fiscal-period closing stock requires
coverage through that year end.

```sh
uv sync --locked
uv run --locked pytest -q tests/test_fiscal.py tests/test_lending.py tests/test_lending_applications.py
uv run --locked delta-engine fiscal --applications ../delta-research-engine-t15/outputs/t15-resource-periods \
  --pass3 "$HOME/Downloads/DELTA_UC_Stage_3_Pass_3_Evidence.zip" --output outputs/t16
uv run --locked delta-engine fiscal --applications ../delta-research-engine-t15/outputs/t15-resource-periods \
  --pass3 "$HOME/Downloads/DELTA_UC_Stage_3_Pass_3_Evidence.zip" --output outputs/t16-repeat
diff -r outputs/t16 outputs/t16-repeat
```

The cash transaction file includes excluded private payments for traceability. Use signed rows in
`public_cash.csv` for either the entity or consolidated view. `cash_contract_checks.csv` reconciles
the independently recorded cash to the loan events by date and movement. Conditional classification
and financial reporting tables reference the same synthetic £100 advance. Their values are
development controls and should stay separate from household outputs. The source basis is the
[Consolidated Budgeting Guidance 2026–27](https://assets.publishing.service.gov.uk/media/69b287a5c8010d37b34e0038/Consolidated_Budgeting_Guidance_2026-27.pdf),
[Government Financial Reporting Manual 2026–27](https://assets.publishing.service.gov.uk/media/69b42fcae2719934bb53a227/FReM_2026-27_March_2026_Release.pdf),
[ONS student lending methodology](https://www.ons.gov.uk/economy/governmentpublicsectorandtaxes/publicsectorfinance/methodologies/studentloansinthepublicsectorfinancesamethodologicalguide)
and the [2026 Green Book](https://www.gov.uk/government/publications/the-green-book--2/the-green-book-2026).

The fiscal-year loan table shows dated last-event stocks separately from covered year-end principal,
interest and collectible amounts. The financial reporting control first measures the synthetic
loan immediately before remission, then removes the remaining carrying amount on the same day.
The historical table reproduces both the revised printed components and the finer derivation
note. Both Table 3 gross totals retain the printed “Incl. Yr 1 DHSC” caveat. Their composition
remains open alongside the separate Year 1 passporting addition.

## T19 private publication candidates from T16

Use the corrected T16 bundles and the commit-specific independent review receipt
(`outputs/independent/results.txt` from the detached T16 review). The CLI pins the receipt,
both manifests and the reviewed T16 commit. It verifies each input payload before extracting
rows. The release and manuscript records remain separate.

```sh
uv sync --locked
uv run --locked pytest -q tests/test_publication.py tests/test_fiscal.py
uv run --locked delta-engine publication-tables --fiscal ../delta-research-engine-t16/outputs/t16-corrected \
  --review-receipt "$review_receipt" --output outputs/t19
uv run --locked delta-engine publication-tables --fiscal ../delta-research-engine-t16/outputs/t16-corrected \
  --review-receipt "$review_receipt" --output outputs/t19-repeat
diff -r outputs/t19 outputs/t19-repeat
```

The five local table IDs in `table_register.csv` are stable candidate identifiers. They are distinct
from existing manuscript figure numbers. `claim_mapping.csv` identifies supported portions of
PUB-005's numbered cases and the provenance for the other candidate tables. Its schematic
Figure 2 has no numerical-table assignment. The readable comparison renders the same
semantic values as `figures.csv` and `historical_reconciliation.csv`. The latter links to the
printed cells and numeric locators via `historical_lineage.csv`. Each value has a source line
and, for selected fields, a column, the source commit and manifest digest, scope and caveat.

`assurance.csv` records the producer's original pending field, locked rebuild verification
and the later independent T16 review as separate observations. It keeps T19 independent review,
official classification and founder release approval separate under D024, D029, D038 and P007.
`withheld_claims.csv` lists missing evidence and gates. A synthetic regression alters a test
receipt and its dependent asset cash and debt only. The real CLI accepts the reviewed manifests.
