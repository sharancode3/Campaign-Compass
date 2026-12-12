# Stage 04 — Cutoffs, authority resolution, statuses, and metrics

## Objective

Implement a deterministic evidence resolver and metric engine. It must determine what was knowable and applicable at the decision/booking time, preserve official statuses, recompute metrics from compatible counts, and expose enough provenance for allocation and evaluation.

## Required reading

Read CONTEXT.md, Stages 00–03 reports, output_json.md, actual report schemas/definitions, the current review-decision, and this prompt. Inspect the original question and linked records for every chosen conflict example; do not rely only on the reviewer’s summary.

## Procedure

1. Define explicit date concepts: request as_of, report published/reported time, metric coverage window, proposed booking window, effective_from/effective_to, decision_deadline, settlement time, and test-result deadline. Parse all formats strictly; do not silently substitute one date for another.
2. Build the knowledge cutoff first. A record published after as_of is not evidence for the recommendation, regardless of its later authority or accuracy. Preserve excluded records and reason codes for evaluator trace.
3. Resolve report authority using the validated semantic object and source-stage fields. Create a deterministic precedence policy only from verified source rules. Handle signed, final, provisional, dashboard, placeholder, and explicit “controls” language. Do not assume latest wins. If two sources remain unresolved, return authority=ambiguous and prevent unsupported calculations.
4. Evaluate effective terms separately from publication time. Determine when a cap/contribution applies using the request’s proposed booking period and explicit note. Do not blanket-filter effective_on after decision_deadline. Include boundary tests before/at/after the effective period.
5. Implement exact output statuses confirmed, pending, unavailable, partial_window, and projected as specified by the official contract. Preserve reported zero versus missing versus null; require valid settlement and denominator. Never convert pending or missing to zero.
6. Implement pure metric functions for counts, rates, cost per qualifying outcome, outcome-per-dollar, secondary metric operators, and supported projections. Sum counts before dividing only for compatible population, metric definition, assignment, period, and disjoint data. A zero denominator yields the contract’s unavailable representation, not a numeric rate.
7. Use Decimal or integer cents for all dollars. Define deterministic decimal quantization and whole-outcome floor behavior from official/request formulas. State rounding at a single documented boundary. No float-based comparisons for budget or thresholds.
8. Implement evidence-result objects that include chosen source IDs, excluded record IDs/reasons, metric inputs, denominator/window, status, and computation version. This feeds allocation and output validation; no prose-only derivation.
9. Add tests for every metric operator, cutoff boundary, future report, later dashboard after signed record, explicit supersession, unknown authority, published-after-as_of row, effective-after-deadline but in-window/out-of-window terms, pending, partial, unavailable, zero, null denominator, mixed units, incompatible windows, rounding ties, and overflow/negative values.
10. Verify calculations independently with hand-calculated fixtures and source rows. Do not tune to case IDs. If actual wording/data contradicts the planned example, stop and correct the evidence record before applying a formula.

## Research application

- Gordon et al. (2019) limits causal interpretation; it does not prevent descriptive metric calculation.
- Waisman and geo-experiment work applies only when the observed assignment/design supports it.
- CUPED/off-policy methods stay unused unless the exact required unit-level, assignment, propensity, or pre-period inputs are shown to exist.
- Required metric statuses are part of the task contract, not an uncertainty-based allocation gate.

## Acceptance criteria

- Publication cutoff and effective-date applicability are separate and testable.
- Authority conflicts never collapse to a blind latest-row selection.
- Each metric is independently reproducible from source rows, compatible denominators, defined unit/window, and explicit status.
- Currency, comparison operators, floor, and serialization rounding are deterministic.
- All edge-case tests pass and evidence exclusions/selection are inspectable.
- No allocation ordering or spend choice is added in this stage.

## Stop condition

Stop after resolver and metrics behavior are accepted. Do not make allocation choices or generate final CSV rows; wait for Stage 05.
