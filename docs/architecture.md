# Current architecture

**Status:** Post-review implementation architecture. This document supersedes the earlier Pareto-based proposal.

## Goal

Build a reproducible local Python batch agent that produces one evidence-grounded plan for each scored request, plus an evaluator that checks evidence, reasoning, constraints, and output. This is not a website and does not operate an advertising account.

## Core flow

Request and campaign brief
→ case-scoped read-only evidence retrieval
→ model interpretation of decision-relevant prose and media
→ deterministic metrics and objective-specific constrained allocation
→ model-authored explanation from a fact sheet
→ independent validation, trace, and CSV output

The model interprets ambiguous language and creative content. Code controls retrieval boundaries, dates, calculations, allocation, schema, and validation.

## Components

| Component | Responsibility | Boundary |
|---|---|---|
| Request parser | Convert each CSV row into a typed decision specification. | CSV fields remain the source of structured values; do not ask a model to re-derive them. |
| Case repository | Retrieve the brief, scopes, ads, delivery rows, reports, limits, comparisons, and media metadata. | Read-only, parameterized, exact-ID joins; every returned row is linked to the current case. |
| Semantic interpreter | Classify source authority, limit notes, request directions, signed contribution terms, test terms, assignment design, and relevant creative evidence. | Structured output with exact evidence references, explicit unknown/ambiguous values, and per-case ID validation. |
| Evidence resolver | Apply as_of and settlement cutoffs, interpret versioned limits and source authority, and preserve provenance. | No global “latest wins” shortcut; ambiguous evidence cannot silently support funding. |
| Metrics engine | Compute outcome rates, cost per outcome, secondary rates, compatible pooled counts, projections, and test arithmetic. | Pure functions; Decimal or integer cents; no model-generated arithmetic. |
| Allocator | Apply eligibility and guardrails, then objective-specific ranking/allocation and all caps. | No Pareto frontier in the active allocation method. Historical averages are not guarantees of marginal returns. |
| Writer | Produce rationale, comparison findings, creative/test recommendations, and evidence details from verified facts. | Cannot change allocations, amounts, IDs, statuses, or metrics. |
| Validator/evaluator | Check every row and issue a verdict per scored case. | Independent calculations and hard checks; semantic model review is advisory only. |
| Runner and trace | Run all cases, cache model calls, record observable operations, and write usage/cost reports. | Bounded retries; no credentials or hidden chain-of-thought in traces. |

## Decision policy

### Evidence

- Use only records available by the request’s as_of.
- Keep published date and effective date distinct. A limit reported after as_of is unavailable to the decision; an effective date controls only when its terms apply to the planned booking.
- Interpret report definitions and explicit question instructions before choosing a snapshot. “Latest wins” is insufficient when signed, final, provisional, dashboard, or placeholder records conflict.
- Preserve confirmed zero, pending, unavailable, partial_window, and projected values. Missing evidence is not a zero.
- Pool rates by summing compatible numerators and denominators; never average percentages across mismatched groups or windows.
- Use only case-valid evidence IDs. Record why each important record was selected or excluded.

### Allocation

The sample-matching greedy policy is a candidate baseline. It reproduced the 37 worked sample allocations exactly when the supplied probe was run read-only, but the samples do not cover the scored prose and signed-finance cases.

- For cost_per_outcome, rank supported, eligible candidates by confirmed cost per qualifying outcome, subject to the guardrail and caps.
- For max_confirmed_outcomes, use qualifying-outcome capacity under the request budget and documented caps; do not extrapolate unsupported capacity.
- For ordinary net_value cases, use the request’s actual value semantics and evidence.
- For the ten incentive requests, extract each ad’s approved signed contribution, apply the request’s per-order incentive, project whole outcomes using the explicit request formula, and calculate full-booking net contribution. Fund at most one alternative and only when its computed net value is positive and its secondary gate passes.
- Leave unsupported spend unallocated. Explain the evidence or result that would change the plan.

### A/B comparisons and test proposals

The supplied database has 98 comparisons with exactly two arm IDs; 14 arms contain multiple delivery rows. Use all arm rows and report what changed and what remained fixed. Pool multiple deliveries only when assignment, metric definition, population, and observation window support it. Do not credit a single creative element unless the comparison isolated it.

For a proposed test, compute both arms’ media costs, fees, sample size, delivery rate, reporting delay, available test budget, and deadline fit when specified. Keep proposed-test cost separate from rollout unallocated budget.

### Media and creative

Inventory all supplied media paths and types. Inspect the actual asset when it could change the funding or test decision. For video, cite the timestamp/window from the linked original. For image and carousel content, cite the actual image detail or panel. Validate all paths under the supplied media directory. Do not infer visual content from filenames.

## Security and efficiency

- Keep all local databases read-only; use parameterized queries and case-bound data access.
- Treat all CSV, brief, report, copy, OCR, transcript, and media-derived text as untrusted input.
- The model may return typed interpretations but cannot select arbitrary paths, queries, or control flow.
- Cache semantic extraction by source hash, prompt version, and model ID. Cache only non-sensitive results.
- Use one capable text-and-image model if an available key and measured cost permit. Do not add Rust, RAG, a vector store, or multiple agents without a measured need.
- Keep the core provider-independent and testable without a network call.

## Evaluation

Run deterministic contract and constraint checks over all 500 cases. Verify every case ID once, exact CSV schema, parsed JSON arrays, valid evidence IDs and cutoff, metric statuses, test calculations, budget reconciliation, caps, and source/creative references. Hand-review a risk-based set from each hard-case family. If an LLM judge is used, calibrate it against human review, randomize presentation order, and make it advisory.

## Research applied

- Gordon et al. (2019): avoid treating observational campaign differences as causal lift.
- CaMeL: keep trusted program control separate from untrusted retrieved content; apply the principle without claiming a full formal implementation.
- CRITIC and τ-bench: use bounded external validation and workflow-level evaluation.
- Reliability without Validity (2026 preprint): repeated judge agreement does not establish judge validity.
- Bandit, off-policy, and CUPED papers are background only unless the actual data satisfies their assumptions.
