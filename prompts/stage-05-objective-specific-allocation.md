# Stage 05 — Objective-specific allocation

## Objective

Turn verified evidence and deterministic metrics into a reproducible allocation that obeys the request’s objective, secondary metric, eligibility, booking window, budget, and every supported cap. Generalize from the 37 worked plans without hardcoding samples, and explicitly solve the signed-incentive net-value family.

## Required reading

Read CONTEXT.md, Stage 00–04 reports, official output guide, all 37 sample inputs/outputs, the reviewer baseline behavior, each objective definition in the live problem statement, and this prompt. Inspect actual hard-case request/source records before coding any branch.

## Recovery-output deadline

By the end of this stage, and no later than six hours after implementation begins, generate a code-produced, schema-valid output.csv for all 500 requests as a recovery point. For unresolved authority, unsupported formulas, or unavailable model interpretation, use the official contract’s safe status/fallback and leave unsupported money unallocated. Run the hard structural, ID, cutoff, eligibility, cap, and budget checks first. Label this as a provisional fallback in the run report; later stages must regenerate it after semantic interpretation, comparison/media evidence, and the full evaluator are integrated. Never hand-edit it. If the current schedule has already passed this target, produce the recovery file immediately before optional work.
## Procedure

1. Define an explicit typed decision object containing primary objective/direction, qualifying outcome, secondary metric/operator/limit/window, eligible scopes, booking period, request budget, source-supported caps, resolved evidence/statuses, and request-specific formula directives. Reject incomplete critical fields rather than filling defaults silently.
2. Implement a general candidate builder over eligible ad-variant/scope choices. Candidate facts must include source IDs, cutoff-valid settled outcomes, spend, compatible secondary metrics, status, booking applicability, and remaining cap. Do not identify special families by case ID, input row number, campaign brand, or exact sample label.
3. Enforce hard feasibility before ranking: request/campaign eligibility, allowed market/audience/language/channel/placement, positive usable evidence, secondary threshold/operator, as_of/source authority, approved booking terms, ad/scope spend limits, remaining fulfillment capacity, budget, and deadline. Keep rejected choices and reason codes for the evaluator.
4. Implement an objective-specific deterministic policy. For the common cost_per_outcome and max_confirmed_outcomes objectives, reproduce the verified sample-compatible rank-and-fill behavior where the same assumptions hold: rank by the requested outcome measure and fill only to documented limits. Confirm exact tie-breaks and sample rules from official examples/probe source. The policy must work on arbitrary input IDs and row order.
5. Add a separate net_value path whenever the request’s economics require it. For the observed incentive pattern: extract the current approved signed per-ad contribution and exact request terms; compute outcome rate from compatible historical outcomes per historical ad dollar; project whole outcomes as floor(reservation budget × that rate); compute per-order contribution after incentive; subtract the reservation price from total projected contribution; check the applicable secondary constraint; treat alternatives as mutually exclusive full-budget choices; fund at most one and only if the net value is positive. Verify units, booking scope, date, approval, and rounding from each exact request before using this formula. If extraction or source authority is unresolved, do not substitute outcome_value_usd=0 and do not guess; report an issue and preserve the unsupported budget.
6. Treat historical averages as evidence about observed spend, not a guarantee of marginal returns at higher spend. Respect hard caps. Do not create a Pareto frontier or blanket confidence/uncertainty penalty. Preserve required statuses and uncertainty language only where the output contract or client request requires it.
7. Reconcile every amount exactly with Decimal/cents: request budget = rollout allocation + rollout unallocated budget, subject only to the official contract’s rounding semantics. Proposed-test cost is separate where the output contract says so. Never allocate negative, NaN, or unsupported values.
8. Explain decision ordering with deterministic reason codes and an auditable candidate table: included evidence, failed constraints, rank key, cap and remaining capacity, allocation, and why funds stayed unallocated.
9. Add generalized adversarial fixtures: click winner versus outcome winner, secondary pass/fail, unknown/zero/pending evidence, cap-limited leader, tie rank, fractional rates and whole outcomes, multiple placements, competing scope caps, fully unallocated, one profitable versus two positive full-budget alternatives, none positive, unapproved revised signed term, incentive threshold boundary, and a changed input order.
10. Run sample comparison using exact allocations and explain every mismatch. Require all 37 matches only if the generalization and official definitions support it; never add case-specific exceptions to force a match. Add mutation tests to prove case IDs and row order do not select outcomes.

## Research application

- The allocation rule is the client’s explicit objective under hard constraints, not a new research claim.
- Contextual/combinatorial bandit and knapsack papers motivate separating reward and constraints, but their online learning guarantees do not transfer to this one-shot batch.
- Gordon et al. cautions against causal claims from observational metrics; it does not replace descriptive ranking.
- The sample probe’s 37/37 is a regression target, not a complete decision policy. The signed-incentive path is independently required.

## Acceptance criteria

- All three objective families have separate, documented, deterministic and testable logic.
- The 10-case incentive pattern is recognized by semantic structure, not ID, and uses approved per-ad terms and the verified request formula.
- Eligibility, secondary gates, caps, whole-outcome floor, currency, full-budget alternative, at-most-one, and positive net-value gate are independently checked.
- No unsupported historical extrapolation, hidden uncertainty gate, Pareto operation, or unsupported spend appears.
- Budget conservation and arbitrary row-order invariance hold on fixtures; sample diffs are documented honestly.

## Stop condition

Stop after allocator and its tests are complete. Do not add comparisons, creative reasoning, LLM explanations, or output packaging; wait for Stage 06.

