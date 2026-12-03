# Employment Hubs · issue 1 review evidence

**Review question.** What access, cash and public spending would the October 2026 Brent service deliver for these nine invented requests? The preferred hybrid service gives seven completed appointments to three people. Alex gains £60 and Bea gains £15 after travel. The council and DWP together need an additional £1,887. The trial gives no estimate of employment impact, adequate participation or representative take-up.

## Revision and reproduction

The local branch is `codex/t12-issue1`, based directly on `f94bcb7b4f1c0eb4907220b2cfc9eb9b84f65f48`. Use `git rev-parse HEAD HEAD^` in the candidate checkout for both full IDs. The supplied receipt attributes 274 passes to another candidate, `5146abb`. Its bundle, full ID and expected digest were unavailable here. Issue 1 permits reproducing the four controls on the first comparison. On the unmodified base the 24 existing service tests passed and all four new A2 tests failed. The candidate incorporates their fixes. It does not attest to the contents of that other commit or to the unissued December 1 criteria.

From the existing private checkout, set the two local paths below. The historical runtime and the three source archives must be available as described in the T07 README section. Keep these private inputs outside Git. The witness directory is the retained f94bcb7 suite, including its higher-pay and full-call outputs.

```sh
project=$(git rev-parse --show-toplevel)
review_dir=$(mktemp -d)
git clone --no-local --branch codex/t12-issue1 "$project" "$review_dir/candidate"
cd "$review_dir/candidate"
git rev-parse HEAD HEAD^
git status --short --branch
mkdir -p outputs
ln -s "$project/outputs/t07-inputs" outputs/t07-inputs
export UV_PROJECT_ENVIRONMENT=venv
sh scripts/review_t12_issue1.sh outputs/review "$project/outputs/t12-checkout/outputs"
```

The script checks Python 3.12.16 after `uv sync --locked`, runs the full suite, invokes the frozen T07 checkpoint and uses its historical runtime, and runs the installed CLI for all bundles. It compares both complete T12 directory trees, then checks the 26 inherited comparisons against their original file inventories, digests, content and input provenance. Its only exclusions from field-by-field comparison are code fingerprints and the resulting manifest entries. The same script without the optional witness path generates all bundles. Use `venv/bin/pytest -q tests/test_t12.py -k issue1` for the four A2 controls. The independent penny, capacity and dated expectations are in the tests. No expected household amount is read from the calculator.

Input paths are `data/fixtures/hub-service.json`, `config/scenarios/t12-service.json` and `data/rules/hub-service-evidence.json`. The generated `first/provenance.json` includes the effective inputs and sources. The base vintage is `October-2026-Brent/1`. A change of area, AP or vintage needs a supported rule set. The script writes the nine extra runnable variants to `inputs/variants.json`. Repeat an individual variation using `venv/bin/delta-engine hub-service --scenario outputs/review/inputs/variants.json --output outputs/var-repeat`.

## Access, affordability and funding

Five people have six spells across 152 active person-days. Universal access admits eight requests to the queue. One person declines before booking. The preferred service offers 12 equipped or ordinary slots, books eight, and records seven completions including two short modules. One booked person cannot attend. There are 1,560 requested minutes, 1,260 completed minutes, six paid activities and three distinct attendees. Claimant-only advice excludes Dee. Four eligible people have five spells and 121 active person-days. Eligibility for expenses and eligibility for a reward are separate inputs. The reduced-staff service costs £135 per completion against £168.57 in the preferred service, but four requests go unmet by spell end. An empty service has zero completions and an undefined cost per completion. Declining or being unable to travel leaves ordinary support intact. The service can offer accessible or remote rebooking and a review by another officer. These are specified safeguards. Consultation, response time, safety and participant burden in practice remain unevaluated.

| Person and option | October ordinary UC payable | Reward earned | Reward settled across recorded dates | Expense support and change in resources |
|---|---:|---:|---:|---|
| Alex, preferred | £424.90 | £60 | £60 | £60 gain |
| Alex, earnings | £391.90 | £60 | £60 | £27 gain |
| Alex, pound offset | £364.90 | £60 | £60 | £0 gain |
| Alex, earnings and unknown Brent CTR | £391.90 | £60 | £60 | £27 before the local interaction. Final gain unknown |
| Bea, preferred | £424.90 | £15 | £15 | £12 paid to the provider. £15 gain |
| Bea, fare self-funded | £424.90 | £15 | £15 | £12 paid by Bea. £3 gain |
| Cal declines / Eli unable, preferred | £424.90 each | £0 | £0 | £0 change under the assumptions. Actual participation in social life is unmeasured |
| Dee, advice only | £0 claimed | £0 | £0 | £0 change. Absolute earnings, UC maximum and resources unknown |

Bea completes 120 minutes on both 6 and 13 October. Each module earns £7.50, due 8 and 15 October. In the delayed comparison she pays £12 on 6 October. By 31 October she is £12 down with £15 reward and £12 reimbursement outstanding. The 5 November reimbursement brings the cash difference to £0. The reward settlements bring it to £7.50 on 7 November and £15 on 14 November. Her ordinary UC on 7 November is common to both sides. Under C0 she earns no reward and receives eligible travel support. Under the unsettled variant Alex has £60 earned and £60 outstanding. A future income assessment can leave the final gain unknown while an earlier cash position remains known. These are movements from the comparator. A separately paid provider fare never becomes claimant cash.

Operations cost £960 for 12 adviser-days, £160 for four premises days and £60 shared administration. Setup costs £500 and transition £120. Delivery therefore costs £1,800 and DWP transfers £75 in rewards and £12 in fare support. The £1,000 continuing comparator produces £2,887 with the service. New spending is £1,887 with zero displaced spending, ordinary UC change or dynamic feedback. Full central reimbursement moves £1,800 to the council and leaves central delivery funding at £1,800, DWP at £87 and the council at £0. A separate penny test uses £1,800.01 delivery and a 50% grant. It assigns £900.01 to central delivery and £900 to the council, for £1,887.01 consolidated. Wallet, licence and incubation separately add assumed budgets of £100, £50 and £200 per pilot respectively. Common administration is allocated once across active modules. Neither tuition entitlement nor enterprise output follows from budgeting these sums.

With only the session rate changed to £20, Alex earns £80 and Bea £20. DWP pays £112 including the fare, and the service costs £1,912. With only the reference session length doubled their rewards become £30 and £7.50. With only a three-session limit they become £45 and £15. With only a £35 monthly cap they become £35 and £15. Alex's repeat spell does not restart the limit. At a £15.01 rate, Bea's split modules pay £7.51 and £7.50.

## Issue 1 decision and evidence matrix

Status describes the evidence available to the implementing engineer. Independent analytical and legal acceptance remains pending for every row. Paths to CSVs below refer to the generated first bundle unless otherwise qualified.

| ID | Evidence locator and observed result | Status | Claim still blocked and owner or next evidence |
|---|---|---|---|
| A1 | 4A-03 crosswalk below. Parameter manifest and effective configurations carry units, source, denominator, price basis, confidence, verification and approval. Dated T06 inputs are reused for supported claimants. | Exercised | Founder owns parameter adoption. Analyst must refresh sources before expanding the vintage. |
| A2 | Four `test_issue1_*` controls. Base counted all five people/six spells under claimant access, dropped expense-only uncertainty, withheld known dated cash and reported actual social change as zero. All four failed first and pass after correction. | Corrected and rerun | Independent reviewer to rerun on this SHA. The separate 5146abb receipt supplies no comparison of trees. |
| B1 | `service.csv`, `appointments.csv`, evidence manifest. C0–C4d, universal/claimant, simple/hybrid/remote, separate payment and cost eligibility. Nonclaimant receipt test pays £75 with the absolute resource figure blank. | Corrected and rerun | Service owner to establish suitable premises, access and redress in practice. No absolute nonclaimant income estimate. |
| B2 | `capacity.csv`, `service.csv`, `appointments.csv`. Eligible/common stocks, calendar days, request dispositions, attendance and paid units have distinct denominators. Zero-staff unit cost is blank with a zero denominator. | Exercised | Delivery owner needs actual utilisation and spell histories for annual demand. |
| B3 | `test_stock_flow_and_staff_constraint`. At fixed nine requests, 12/4 slots yield 8/4 bookings, 7/4 completions, 0/4 unmet. Operations are £1,180/£540. | Exercised | Evaluator needs a counterfactual and follow-up for sustained employment. |
| C1 | `inputs/variants.json`, one-setting and approved-learning tests. C0 advice, C1 attendance, C2 training, C3 onboarding and C4a–d variants. Eli supplies a self-reported barrier. | Exercised | Founder to select eligibility and rate. Community activity is appraisable. Sustained inability supplies no payment tariff. |
| C2 | `lifecycle.csv`, `settlements.csv`, `cash_cutoffs.csv`. Reward and fare obligations reconcile at every dated change. Direct, immediate, late and unpaid are distinct. Invalid and duplicate events fail before bundle creation. | Exercised | Payments owner needs real evidence of agreement, verification, identity and settlement. All dates here are illustrative. |
| D1 | `households.csv`, T06 controls and binding-cap test. £60/£27/£0 gains on fixed P2-C07. Unknown CTR keeps £60 gross and −£33 UC. Synthetic cap already binds before the alternative counts the payment. | Conditional | Local authority/legal reviewer must establish Hub treatment at the operative date. A T11 reimbursement of £0 resolves only funding on that council bill. |
| D2 | Bea's dated account above and obligation tests. Travel-only support is explicit. A childcare expense fails validation pending overlap checks. Expense-only uncertainty withholds final resources. | Corrected and rerun | Later income-sensitive AP, childcare invoices and UC matching need supported inputs. |
| D3 | R03 crosswalk below. Full retention across UC/tax/NI/CTR/cap and assumed non-worker status are proposal settings. Nineteen archetypes reviewed for applicability. | Decision required | Legal, tax, devolved and family-policy leads must establish the selected treatment. Six owner decisions below. |
| E1 | `fiscal.csv`, `public_cash.csv`, variant and residual-penny tests. £1,887 reconciles locally, centrally and on consolidation. Individually selectable modules use the same common-cost allocation. | Exercised | Local service operator to supply priced staff, estate and invoices. HMT/ONS to confirm classifications. |
| E2 | `offset_sensitivity.json` and offset table below. £323.7m annual candidate, £0 applied. Social, cash and budget measures remain separate. | Conditional | Each budget owner must evidence actual release and timing before any saving. |
| E3 | Eight dispositions below, primary-source receipts in the manifest. One Sheffield trial participant rate checked. No publishable pilot unit price. | Conditional | External cost reviewer to match contemporary outturn, boundaries and denominator. |
| F1 | `scripts/review_t12_issue1.sh`, `scripts/check_t12_witnesses.py`, `tests/test_t12.py`. Locked tests, 14 deterministic files for 24 arms, three historical witnesses, 26 inherited comparisons. | Exercised | Reviewer repeats in clean local ancestry-bearing clone. Empirical and statutory validity still require separate review. |
| F2 | `status.json` contains national amount null and reason `representative GB population inputs unavailable`. Service accepts its named Brent vintage. | Unavailable | A035 supplies feasibility only. D031–036 retain free routes, founder-operated offline licensed handling, geographic checks and phased validation. No GB weights, NI expansion or national Release 1B. |
| F3 | This file, runnable script, inputs and all generated ledgers. Local branch and parent identify the review boundary. | Exercised | P007/D030 require someone independent of the implementer to accept. Founder retains adoption, integration and publication decisions. |

### R02 residual assurance register

The original locators refer to R02's numbered documents and findings in its 09 assurance response. Independent reviewer is pending throughout.

| Residual item | Original locator | Observed and status | Remaining evidence and accountable reviewer |
|---|---|---|---|
| Flexible sessions | 04 design options, 09 findings 5–8 | Split units, C0 and C4 alternatives exercised in the installed CLI. | Founder and accessibility reviewer to validate threshold, adaptive pathways and burden. |
| Repeat spells and stock/flow | 03 capacity, 09 finding 9 | Six spells/five people with one monthly limit. Claimant-only stock corrected and rerun. | Service analyst needs spell-level utilisation to price annual enrolment. |
| Operating-cost bridge | 03 capacity and transition §§5–6, 09 findings 10–11 | £1,180 operations and £168.57/completion exercised. Four unmet with fewer staff. | Operator to establish loaded salaries, estates, procurement and transition terms. |
| Offset bridge | 03 §§5–6, 09 findings 10,12 | £323.7m arithmetic exercised. Release conditional, £0 accepted. | Budget holders and finance reviewer to evidence removal of duties/posts or contracts and exclude overlap. |
| Source/benchmark quality | 03 §2, 06 CLM-011/013/029/067, 09 findings 14–16 | Sheffield denominator verified. Comparable contemporary cost per completed Hub appointment unavailable. | Cost analyst needs matched primary spend and volume for each proposed benchmark. |
| Fiscal classification | 03 §6, 02 §2.3, 09 findings 11–13 | Public cash, obligations and provisional budgets exercised. National Accounts classification unresolved. | HMT/ONS determination and evaluator's outcome measures before budget or Green Book claims. |
| Portable controls | 09 finding 17, R02 verification script | Independent household/capacity/penny examples and inherited witnesses exercised here. | Separate reviewer to rerun, inspect changes and record acceptance under P007/D030. |
| Baseline refresh | 07 handoff, 08 limitations, 09 finding 18 | October 2026 named service with explicit vintage. Later and other-area baselines unavailable. | Policy analyst to supply effective rules, outturn and geographic scope at each refresh. |

### Stage 4A mechanism crosswalk

Locators are the row IDs in `4A-03_suboption_map.csv` and the MPR01 integration interfaces. Implementation lives in `hub_service.py` (eligibility, queue, reward and limits) and `hub_service_report.py` (household, dates and funding). Policy options retain their existing evidence and approval classifications.

| ID | Comparison, specification or remaining dependency |
|---|---|
| UC-01, UC-01.01, UC-01.04 | Dated T06 single-adult ordinary award reused. Household composition is fixed for the selected facts. Wider families need separate award controls. |
| UC-01.02, UC-01.03 | Exceptional support and uprating remain specification only. No exceptional award or new uprating series is priced. |
| UC-01.05, UC-01.06, UC-01.07 | Specialist elements and assumed ordinary participation floor are protected. Actual unmet need is unmeasured. Student-finance basket interactions need a separate matched case. |
| WRK-03.01, WRK-03.02 | Voluntary design with no reward for a missed activity. Cal and Eli keep ordinary UC. Statutory repeal and national sanction effects require legal review. |
| WRK-03.03 | A different officer can review disputed service payment under the specified design. Actual redress, delay and outcomes need service records. |
| HUB-01.01, HUB-01.02 | Paid work search, accredited and approved self-paced learning. The installed CLI exercises approved learning independently of accreditation. |
| HUB-01.03 | Bea's fare can be directly paid, reimbursed or self-funded. Childcare requires a separate rule and an invoice linked to any UC childcare award. |
| HUB-01.04, HUB-01.05, HUB-01.07 | Configurable minutes, session rate, frequency and monthly participant cap. Modular rounding and repeat-spell tests. |
| HUB-01.06 | Points remain specification only. No conversion to money, goods or restricted purchases is selected. |
| HUB-01.08, HUB-01.09 | Stable ready-date queue with equipped-slot constraint. Per-request booking, waiting and unmet demand recorded. |
| HUB-01.10 | Personal devices remain unpriced. Owner needs eligible items, procurement, ownership, replacement and access assumptions. |
| HUB-01.11, HUB-01.14 | Hybrid, simple desk and accessible remote options have separate premises costs and capacity. Actual reach and connectivity require evidence. |
| HUB-01.12 | Staff capacity and synthetic adviser-days are exercised. Cashable redeployment needs the separate payroll bridge. |
| HUB-01.13 | Universal advice includes Dee. Incremental cash eligibility is independent. Pay, absolute resources and in-work tax effects require household facts. |
| HUB-02.01, HUB-02.02, HUB-02.03 | Separate training wallet and licence budgets exercised. Course length is specification only pending course hours, fees, providers and completion data. |
| HUB-03.01, HUB-03.02, HUB-03.03 | Incubation budget selectable. Mentoring/premises split needs costed inputs. Induced jobs have no measured impact or fiscal score. |
| NEW-03, NEW-04, NEW-05 | Unmet requests, negative cash dates and review route are visible. Sustained inability can be recorded without a medical test. Nation, authority, effective dates, payees and funding remain explicit. Another area's treatment requires its own rules. |

### R03 household crosswalk and owner choices

The source is `09_WORKED_HOUSEHOLD_SCENARIOS.csv`, with 19 archetypes across 74 rows. A mechanism check on different facts tests only the named mechanism. Monetary expectations here come from separately worked controls.

| Source row | What the pilot establishes | Additional input or decision for the selected R03 claim |
|---|---|---|
| H01 · single claimant, no earnings | P2-C07 exercises £424.90 ordinary UC with alternative treatments of £60. | Legal reviewer to establish retention of the selected payment. |
| H02 · £900 earnings | October earnings sensitivity checks a 55% marginal UC withdrawal. | Date earnings and ordinary UC on the £900 facts, including exhaustion and tax treatment. |
| H03 · LCWRA | Ordinary health support is protected by design. | Establish pre-April award protection, start date, applicable element, allowance and cap status. |
| H04a · working parent, £400 childcare | Existing T04 isolates the childcare-caused increase in UC. | Join childcare invoice, ordinary award, qualifying work and Hub payment under one policy. |
| H04b · out-of-work parent, £120 Hub care | Service rejects childcare expense pending overlap checks. | Founder to choose direct support or extended UC eligibility. Need invoice and payee. |
| H05 · capped parent, two children, £950 rent | T06 and T12 use a separate synthetic already-binding cap. Payment counting vs disregard is exercised. | Establish actual family award, rent, applicable cap and exemptions. |
| H06 · claimant with £150 council bill | Unknown Brent Hub treatment preserves £60 gross and known UC change. | Billing authority must establish the applicable local Hub income rule and bill. |
| H07 · nonclaimant with £1,500 wages | Dee can receive an independently configured cash payment. Absolute resources remain unknown. | Establish payroll facts, access and legal tax/NI treatment for that income. |
| H08a · £240 plus £60 segregated costs | Bea's separately recorded reward and fare reconcile by payee. | Establish each amount and legal treatment under the chosen payment route. |
| H08b · expenses bundled into earnings | P2-C07 exercises earnings taper on reward alone. | Bundled gross/expense treatment requires distinct assessable amount, payroll classification and basis. |
| H08c · reimbursement delayed to month two | Bea's £12 outlay, £12 repayment and delayed rewards demonstrate liquidity by date. | Reprice the R03 fare and establish later AP effects if income sensitive. |
| H08d · direct/prepaid cost | Bea's direct £12 to the travel provider counts once. | Voucher restrictions, issuer and receipt dates require distinct terms for prepaid design. |
| H09 · full-time NLW transition | Late income-dependent effects can stay unresolved. | Wage/AP timing, hours, UC exit and taxes for the £1,927.68 wage and final £240 are missing. |
| S01 · £100 monthly allowance | C4b exercises the configurable £100 monthly entitlement. | Founder to select allowance and legal route. |
| S02 · capital threshold | Earlier T09 capital controls exist. | £5,900 starting capital plus £150 milestone needs dated retention and any applicable disregard. |
| S03 · Scottish starter rate | Nonclaimant incremental service ledger available for Brent. | Scottish taxable status, income, period and service/funding rules unavailable for the named vintage. |
| S04 · Welsh CTR | Unknown local treatment can preserve gross and UC while withholding net. | Local adoption and Welsh means-test interaction on the R03 facts needed. |
| S05 · NI mitigation | NI is outside the initial costing. | Separate NI rate rebate, supplementary mitigation, administration and funding. |
| S06 · child maintenance threshold | Explicit missing maintenance interaction withholds final gain. | CMS decision, annual receipts, variation and effective date required. |

The six choices in R03 document 13 §3 remain with the programme owner. They cover (1) primary legislation or bounded pilot, (2) C4b/C4d lead design and modular C4a comparison against C0, (3) direct childcare provision or change to UC eligibility, (4) separate delivery body or firewalled DWP administration, (5) universal advice with specified eligibility boundaries for rewards/expenses and tax exemption, (6) devolved CTR/rate-rebate protection and who funds it. Worker status, minimum wage, employer NI, income tax, capital, maintenance, passported benefits, payment administration and local rules each need their own evidence. Preferred retention and zero modelled interactions are scenario assumptions.

### Costs, offsets and empirical evidence

| R02 annual bridge component, 2025/26 prices | Candidate | Evidence required before entering a released-budget comparison |
|---|---:|---|
| DWP EO payroll | £146.0m | 6,433 × £45,376.59 × 50%, rounded. DWP must identify funded posts actually removed, dates and retained duties. Redeployment can use capacity while payroll continues. |
| English NCS core | £56.8m | R02 uses £55m × 1.033517. Confirm owner after integration, comparable recurring appropriation, terminated contracts, retained advice and payroll overlap. |
| DWP Flexible Support Fund | £120.9m | Identify cancelled spending by year, remaining participant expense support and overlap with the pilot fare budget. |
| DWP Restart / Connect to Work | £0 / £0 | No positive recurring release established. Programme closure, lifecycle budgets or continuing specialist activity do not fund the pilot by themselves. |
| **Annual candidate** | **£323.7m** | **£0 credited.** Monthly pilot and annual bridge have different perimeters, price bases and timing. |

DWP's Sheffield City Region trial reported £4,731,300 of intervention-specific cost over May 2018–October 2020 for 3,059 treatment-group participants. This gives £1,546.68, or £1,547 rounded, per trial participant. It cannot price a completed appointment. [DWP RR1036, table 3.2](https://assets.publishing.service.gov.uk/media/64baa8fa06f78d000d742703/health-led-employment-trials-economic-evaluation-report.pdf#page=39)

R02's Working Wales calculation uses £9.28m and 32,500, producing £295.11 after price conversion. The 2024/25 annual report distinguishes over 32,500 adults, over 5,000 young people and contacts through several channels. The precise unique-person denominator matched to that budget is unavailable. R02's England NCS £189.48 uses secondary approximate figures. The primary DWP update supports service integration, while matched annual outturn, unique clients and recurring release remain unverified. An annual unique person can have several spells and several completed appointments. None of these figures sets the pilot price. [Careers Wales, 2024/25 report, p. 15](https://careerswales.gov.wales/sites/default/files/images/CW_annual_report_2024_25.pdf#page=15) · [DWP Jobs and Careers Service update](https://www.gov.uk/government/publications/get-britain-working-an-update-on-the-jobs-and-careers-service/get-britain-working-an-update-on-the-jobs-and-careers-service)

### Review boundary and migration

Across the 24 base comparisons the funding amounts, appointments booked and ordinary awards reconcile. In the new service file the existing eligible enrollment, spell and active-day fields change for claimant-only access. The common population is now explicit. The capacity file counts eligible active spells. Household rows separate the assumed floor from actual social participation. Missing nonclaimant earnings and maximum entitlement are blank. Known incremental cash remains available. The 24 artificial zero ordinary-UC events for the nonclaimant have been removed. The 101 reward lifecycle rows are joined by 21 expense obligations. Additional cutoff dates capture earning and due dates, increasing cutoff rows from 356 to 450. The fiscal ledger retains its 630 lines. Scenario order is deterministic. The manifest, provenance and human comparison describe the changed outputs.

A035 feasibility does not convey data access or weights. Its proposed discrepancy bands are planning inputs. No statutory or national acceptance threshold follows. The four T09 coverage gaps remain joint housing-rate work allowances, partners' capital split, excluded income and dated trade receipts/expenses. ELSF domain D needs participant evidence on essential contact and affordability. The no-attendance floor is an assumption, and neither coverage nor adequacy has been proven. HMT/ONS classification, any causal wellbeing or employment effect, VAT and service-pressure savings are open. The bounded example can inform Release 1A. T17 and Release 1B require representative GB inputs, geographic coverage and independent validation. No external analytical or legal sign-off or founder parameter adoption is recorded.
