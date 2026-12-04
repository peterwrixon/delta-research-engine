# T13 · restoring use of an essential household item

The candidate is the second commit on the local branch `codex/travel-assets`. Its parent is the travel commit `002ff7b8114367cb0bc1cabad4a8455251131286`. Use `git rev-parse HEAD HEAD^ HEAD^^` to identify both candidates and the reviewed issue 1 base. T13 depends on T01. It uses the ordinary award as a comparator. A Hub booking or UC claim is unnecessary for an eligible household to receive asset support.

## Household and supplier controls

| Dated need and option | Restored use under the supplied facts | Funding and debt |
|---|---|---|
| Washer fails on 3 October, successful repair | Engineer attends on 4 October. Use restored on 5 October, after two days. | Asset fund pays the repairer £109 plus £50 parts. Household pays £0. |
| Same failure, repair unsuccessful | Replacement ordered after the attempt. Use restored on 7 October, after four days. | £109 to the repairer and £250 to the installer. Household pays £0. |
| Direct installed replacement | Use restored on 6 October, after three days. | £250 paid to the installer. The simple purchase comparator charges the household the same £250. |
| Warranted refurbished unit | Use restored on 5 October. Synthetic quote includes installation and a 12-month warranty. | £160 paid to the installer. Assumed remaining life is 24 months. Safety, availability and remaining life require local verification. |
| Eligible non-UC household moves in on 5 October, £300 item | First furnishing restores use on 8 October. | All-grant pays £300 to the installer on 5 October. Mixed funding pays £200 grant and £100 advance to the installer that day. Opening debt is respectively £0 and £100. The household receives £0 ordinary UC under either option. |
| Bed and fridge in the same move | Both available on 6 October. | £100 bed, £190 fridge and one £20 delivery. £310 required. Shared delivery is assigned to the first stable event for reporting. |
| Same washer fails again on 22 October | A distinct event restores use on 24 October. | Each of the two successful attempts costs £159. This is a history of two specified events. It supplies no population failure rate. |

For P3-HH-03 let *p* be the chance of successful repair. Immediate scheme cash averages £109 + £50*p* + £250(1 − *p*). At 40% this is £279, £29 above direct replacement. At 60% it is £239, £11 below. The two invoices are £159 and £359. The immediate break-even is £109 / (£250 − £50) = **54.5%**. At 0% the attempt costs £359, whereas a known irreparable machine can go directly to the £250 replacement. These comparisons exclude any unpriced benefit of longer life or earlier restoration.

With £70 confirmed council help and £30 household contribution on a £250 invoice, the asset fund pays £150. Gross public cash is £220, of which the £70 already occurs in the comparator. An award of up to £300 on that invoice applies £250 and leaves a £0 residual. An unknown prior award preserves the £250 invoice and leaves the residual unknown. If installation is unpriced on a £225 quote, the priced subtotal remains £225. The conditional lead time is available while the fully funded restoration date and installed total remain unresolved. A synthetic £35 rural delivery raises the replacement invoice to £285.

## Evidence, scope and acceptance

P3-B supplies the source interpretation. P3-H specifies independent household × item × dated need, including repeat failure and move. The frozen Pass 3 archive SHA-256 is `2afb45aee6c218210db7f19a0837ff805901b31ff097d2058a379288d36c2fb3`. Exact member hashes and the effective inputs are in each bundle. The P3-PRICEX manufacturer terms §15, P3-F-021/P3-N-021, give £109 outside the M25 for call-out and labour inclusive of VAT, with parts additional. The £50, £250, success rates, availability, household contributions and timing are illustrative. The named Scottish benchmark uses P3-CCG table 46 E8, £4,363,344, and table 44 G8, 19,455 recorded washing machines in 2025/26. The count is published rounded. Division gives **£224.28 per recorded item**. The pinned workbook digest is `9da4a81279d6b473fe9559d66004c4603b9f1b227004635a6dc5b4dd674dfe3f`. Verification used the pinned member extract. The figure does not price local delivery or installation.

| Criterion | Status | Evidence and remaining owner/dependency |
|---|---|---|
| Independent eligibility, incident, backlog and move | Passed | Event IDs, dated repeat link, baseline and scheme side, local basis and C01/no-claim status. Actual incidence and additionality need household-item histories and a verified comparator. Deprivation stocks cannot provide annual flows. |
| AST-01.01 repair triage | Passed | P3-HH-03, both branches, zero repairability, successful fully warranted remedy, exact endpoints and independent break-even tests. Operator needs local fault, repairability, safety and downtime evidence. |
| AST-01.02 grants and AST-01.03 installed replacement | Passed | Grant origination to supplier, residual funding floor, warranty/landlord checks, refurbished and new quotes. Ineligible or zero-take-up cases use the simple comparator. Unknown help and missing installation have explicit reasons. |
| AST-01.04 first furnishing | Passed | Non-UC grant eligibility, two item invoices and one shared delivery. Duplicate need, funding reference and delivery attempts fail before publication. |
| AST-01.05 recoverable finance | Passed at origination | P3-HH-04 £300 issue in both arms. Borrower opens with £100 or £0 principal. T14 owns dated cohorts and T15 owns recovery calibration. Future receipts, hardship, servicing and fiscal classification deferred. |
| AST-01.06 workforce transition | Deferred | Research owner needs affected rent-to-own roles, transferability, take-up, retraining cost, timing and counterfactual jobs. Zero saving credited. |
| Benchmark and pricing | Passed for pinned cells, partial for local procurement | Cite P3-CCG and P3-PRICEX for their stated units. Local suppliers must confirm installation, removal, administration, transport, warranties and useful life. Provider internal costs on an existing warranty/landlord remedy are unavailable. |
| National costing, impact and release | Blocked | No representative GB population inputs, actual incidence, realised additionality, avoided borrowing or energy use. No scaled savings. External analyst/legal assurance and Pete's release/parameter decisions remain open. |
| Software verification | Passed for exercised cases | Independent arithmetic, one-quote CLI change, payer conservation, duplicate and failed inputs, repeated clean outputs, inherited comparisons and frozen historical runtime. Receipt gives exact tests and file digests for each local revision. |

The A034 check reuses T01 ordinary UC, exact penny arithmetic and deterministic bundle output. The additional calculation prices asset need and supplier alternatives at the event level. Under A032 the baseline household uses an existing warranty or landlord remedy where confirmed, otherwise the explicitly feasible local purchase. Unknown responsibility leaves the remedy open. Doing nothing or having no local supply can leave use unrestored. The dated quote attributes are synthetic, including the assumed ability to pay the baseline purchase. An existing provision's £0 incremental scheme bill does not measure its original procurement cost. Administration marked excluded is outside these prices.

The 4A-03, 4A-04 T12–T15, 4A-05 and MPR governance and data boundaries are recorded in [the travel review](T12-travel.md). D024–D036 and Q1–Q5 apply to both changes. No new register decision is inferred. The original [issue 1 evidence matrix](T12-issue1.md) retains the individual R02 and R03 limitations.

## Reproduction and output

From the private repository root, make a local clone with ancestry. These commands assume the existing pinned T07 inputs and f94bcb7 witness directory used by the previous reviews. Use a new temporary directory per revision.

```sh
project=$(git rev-parse --show-toplevel)
review_dir=$(mktemp -d)
git clone --no-local --branch codex/travel-assets "$project" "$review_dir/candidate"
cd "$review_dir/candidate"
mkdir -p outputs
ln -s "$project/outputs/t07-inputs" outputs/t07-inputs
export UV_PROJECT_ENVIRONMENT=venv
uv sync --locked
sh scripts/review_assets.sh outputs/review "$project/outputs/t12-checkout/outputs"
git status --short --branch
```

For travel alone, use another clone, switch to `002ff7b8114367cb0bc1cabad4a8455251131286`, and follow the travel review commands with the absolute path to the f94bcb7 witnesses. Python is pinned to 3.12.16. T07 uses its own frozen historical runtime. The script runs the full suite, inherited checks, two identical runs of each new command and a quote sensitivity. The altered £280 replacement gives £389 after failed repair, £274 expected at 50% success and £280 direct public cash. The independently worked controls are in tests/test_assets.py.

Read `events.csv` for household outcomes and availability, `quote_components.csv` for coverage and prices, `cash.csv` for dated counterparties on both sides, `origination.csv` for debt, and `service_cost.csv` for gross and incremental costs. The remaining CSVs give the repair sensitivity and Scottish benchmark. Repair expectations round to whole pennies, and break-even rounds to one decimal place. The input and code hashes, frozen evidence, scenario inputs and ordering are in `provenance.json`. Individual price coverage is marked quoted, included, excluded, shared or unpriced. Settlement and debt are separate. Summing scenarios would count the same need repeatedly.
