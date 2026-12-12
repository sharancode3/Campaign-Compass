# Stage 06 — Completed comparisons and future test design

## Objective

Interpret completed two-arm comparisons faithfully and propose only tests whose outcomes could change the funding/creative decision. Correctly handle arms spanning multiple deliveries, report timing, secondary limits, test price/fees, and deadline feasibility.

## Required reading

Read CONTEXT.md, prior stage reports, the actual AB-test schema and rows, all relevant delivery/outcome/secondary records, official JSON field guide, worked examples, and this prompt. Inspect both arms and source definitions directly; no comparison result may come only from a summary row or model narrative.

## Procedure

1. Build a comparison repository by querying comparison ID, arm IDs, assigned deliveries, and any linking metadata. Enumerate memberships from source data. Confirm the verified profile: 98 comparison IDs, each with two arm IDs, with 14 arms containing multiple delivery records. Do not implement three-arm logic unless current official data actually changes and the audit proves it.
2. For each requested or decision-relevant test, retrieve both arms, linked deliveries, metric definitions, outcome and guardrail rows, spend, coverage windows, report dates, assignment/design notes, and creative metadata. Apply Stage 04 authority and as_of resolution before comparing.
3. Describe the changed and held-fixed factors from evidence. If multiple factors changed, compare the whole package and do not credit one headline/image/offer as causal. Do not infer randomization from “A/B” naming.
4. Pool multiple deliveries within an arm only when outcome definitions, units, denominator, audience/population, period, assignment, and disjointness are compatible. Sum underlying counts/spend first and recompute rates. If compatibility is unproven, report constituent deliveries separately and flag the pooled result unavailable/ambiguous.
5. Report each arm’s primary and secondary outcomes, metric names, values, units, statuses, limits, spend, qualifying outcomes or counts, selected evidence IDs, and any pending/partial status. A completed comparison does not mean every result is settled.
6. For a future test, extract and validate each price, per-arm spend, one-time fee, sample size, impressions/recipients per day, delivery duration, reporting delay, launch convention, test deadline, and required control. Calculate total test cost for both arms plus fees using deterministic currency arithmetic. Compute rollout budget available to test and whether the result settles by the deadline. Do not invent defaults when information is absent.
7. State arms, exactly what varies, what stays fixed, the primary success threshold, secondary guardrail, the result that switches funding, test budget and deadline fit, and what evidence will arrive. Keep rollout unallocated budget separate from test spending as the output contract requires.
8. For language tests, verify both ad-copy language and audience language settings. For market tests, check eligibility, geographic differences, and comparability. For video creative tests, only isolate the time/edit factor when the remainder is held fixed.
9. Create fixtures for two-arm comparisons, multi-delivery arms, overlapping/non-disjoint records, unlike windows, different denominators, one pending arm, one guardrail failure, language mismatch, an unrandomized observational comparison, no available price, fees exceeding budget, and a result arriving after deadline.
10. Add evaluator assertions so unsupported causal wording, missing second-arm metrics, invalid arm/delivery IDs, unsupported pooling, false test-feasibility, and rollout/test-budget double counting fail explicitly.

## Research application

- Use Gordon et al. (2019) to avoid treating observational changes as causal lift.
- Waisman and controlled geo-experiment papers are relevant only when actual design and source fields support their assumptions; do not implement their estimators from aggregated summaries.
- Do not use Li et al. off-policy estimators without required logging-policy/propensity data.
- Do not use CUPED without suitable unit-level pre-period data and controlled assignment.
- A test is an information purchase only if a result can change an action before the client’s time limit.

## Acceptance criteria

- Every comparison uses its two actual source arms and valid case/campaign links.
- Multi-delivery pooling is justified or declined with explicit reason.
- Primary and secondary results, status, source IDs, varied/held-fixed features, and causal scope are supported.
- Proposed test cost, sample, duration, result delay, deadline, and decision rule are computed or explicitly unavailable.
- No invented price, randomization, causal effect, or extra arm exists.

## Stop condition

Stop after completed comparison and test-design logic is complete. Do not add media inspection or final agent prompts; wait for Stage 07.
