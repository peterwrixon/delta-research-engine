# Employment Hub travel · local engineering review

The parent is b70f8e217efcd96c1aff21a7c611bf7bb102454e. The parent of that commit is f94bcb7b4f1c0eb4907220b2cfc9eb9b84f65f48. The isolated branch is codex/travel-assets. The issue 1 matrix remains at [its original revision](T12-issue1.md). Use the first new commit on this branch for the travel-only candidate.

**Can Bea get there and back with £0?** Her synthetic accessible return fare is £12. A usable direct or prepaid ticket before the 09:00 departure allows the trip and leaves the £7.50 reward from this 120-minute module intact. A timely £12 cash advance also works. Delayed reimbursement and self-funding both require £12 at boarding. With £0 she misses the appointment and keeps £424.90 ordinary UC. With £12 opening cash, reimbursement restores the full reward after 30 days. Self-funding leaves her £4.50 worse off than under ordinary UC alone. A newly purchased £16.50 pass costs its payer £16.50 even when the fare it covers is £12. Her own existing valid pass costs the pilot £0. Her child's school pass contributes £0. The two-purpose return receives one ticket. A synthetic accessible rural return costs £32. These examples do not establish an available local route.

The full-service remote arm on the parent booked a £12 direct fare for Bea and cost £1,767 despite supplying only the adviser's location. A focused assertion failed there. The revised remote arm explicitly assumes home attendance. Its fare falls from £12 to £0, its DWP and consolidated increment each fall £12, and cost becomes £1,755. Bea's £15 monthly reward and her £424.90 ordinary UC stay fixed. In the separate travel comparison a remote adviser can still see Bea at the spoke. The £12 is then paid for that specific return. The travel comparison includes only the linked module and its £7.50, rather than her two October modules. It has no second service setup cost.

## Acceptance matrix

| Check | Result and evidence | Status and next owner |
|---|---|---|
| 1. Journey and attendance | The return ID joins a scheduled participant, booked date and activity. The fixture identifies location, access, mode, purpose, fare and instrument. Remote fallback requires explicit ability. A completed journey before cancellation may still be reimbursed. | Passed for the named journey. Operator must evidence actual routes, access and cancellation terms. |
| 2. Existing cover | Usable cover tests beneficiary, period, purpose, zone and accessibility. £5 prior cover leaves £7. Current and newly purchased passes have different payer costs. Multiple purposes share one return. | Passed for one return per comparison. Trip chains, multiple vouchers and multi-day season-pass allocation need transactions. |
| 3. Boarding | Issue must precede boarding. Late or unusable tickets can cost public money and fail access. An unused advance returns to the funder. Known attendance preserves the reward when fare, route or coverage is unresolved. | Passed. The opening balance includes only available spendable funds. Timing, observed attendance and synthetic prices require operator confirmation. |
| 4. Cash, obligations and retention | Cash lists time, payer, payee and balance. The participant table separates personal cost, provider cash and transfers. Unknown totals stay empty with a reason. Benefits use T06 preferred terms. Social participation is unmeasured. | Passed for the preferred illustrative treatment. Legal and finance reviewers must establish actual disregards and liability. |
| 5. Prior controls and review | Remote-fare regression failed on parent and passed after the correction. Issue 1 controls, historical witnesses and the annual offset bridge remain required. | Passed for software. Independent acceptance and founder adoption deferred. |

The 24 service comparisons retain Alex's £60/£27/£0 gains, claimant-only four people/five spells and seven versus four completions. The other 23 comparisons retain their substantive cash and service results. For remote, the removed fare event and linked expense obligation also remove the provider and public cash entry and change the fare balance. An earlier cutoff that existed only for the fare disappears if no reward or other event occurs then. The changed configuration, code and manifests are expected provenance differences.

**Carry-forward by issue 1 criterion.** A1 parameter adoption and refresh remain with Pete and the analyst. A2 still needs independent acceptance of this revision. B1–B3 need actual premises/access, spell histories and sustained-employment follow-up respectively. C1 rate and pathways remain open and C2 needs verified booking/settlement administration. D1 needs a local Hub rule, D2 a later AP and childcare matching, and D3 the 19 individual R03 mapping dispositions and six legal/owner decisions in the original matrix. E1 needs local prices and classification, E2 a dated cashable budget release and E3 matched primary cost/volume data. The eight individual R02 dispositions and original source locators continue to apply. F1 is reproducible software evidence, F2 still lacks representative GB inputs, and F3 requires separate P007/D030 review. ELSF ordinary social participation and protected adequacy need separate evidence. No part of the £323.7m bridge funds these trips.

**Commissioning and evidence.** Read the frozen 4A-03, 4A-04 T12–T15 and 4A-05, the 3 December issue 1 commission and MPR01 engineering handoff. The current private Master Register Decision Log D024–D036 and Action Tracker A032/A034 were read directly. Q1–Q2 allow bounded Release 1A examples, Q3 supports proportionate engineering and Q4–Q5 retain governance and independent challenge. A034 favours reuse of T12 booking and reward, T06 awards, T08 settlement and existing reproducible bundle writers. The added calculation answers a question their end-of-day accounts cannot resolve. A032 comparators include home, existing provision and self-purchase. D026/D031–D036 leave national claims withheld. Pete's travel direction introduces no numbered decision or statutory exemption. The Pass 3 digest and member locators are in the parameter manifest. P2-C-028/P2-TRAVEL describe travel differences and P2-EXP describes a study of transport subsidy in urban Ethiopia. They supply no local ticket tariff, legal right or operator guarantee. ELS-06.01–.04 keep town, rural, school and Hub mobility distinct.

## Reproduce on each candidate

From the candidate root, create the private T07 inputs link described in the issue 1 review. Use a fresh output directory. The inherited script runs the full suite, frozen T07, three historical witnesses, the 26 earlier comparisons and two complete Hub runs. Use the local retained f94bcb7 witness directory as its second argument.

```sh
export UV_PROJECT_ENVIRONMENT=venv
uv sync --locked
sh scripts/review_t12_issue1.sh outputs/inherited ../t12-checkout/outputs
venv/bin/delta-engine hub-travel --output outputs/travel
venv/bin/delta-engine hub-travel --output outputs/travel-repeat
diff -r outputs/travel outputs/travel-repeat
```

The travel input is data/fixtures/hub-travel.json. Each comparison is a separate counterfactual around one identified appointment and return. Supply a copy with --cases to change the quoted fare, journey or support. Dates, issue order, opening cash and cover are explicit. The consolidated figure is incremental to the ordinary UC comparator. Cash rows on unknown cases give known flows only.

An additional negative check used Dee and booking D1 in place of Bea and B1. The first travel implementation issued a £12 DWP ticket although Dee was eligible only for advice. The new check failed before the correction. The corrected input reader rejects positive new travel support for an expense-ineligible participant before writing the bundle. A known infeasible route now leaves its required fare blank.
