# Independent review: verified findings and decisions

**Status:** Current planning authority for implementation. Prepared after reviewing the independent report and its probe against the pinned official starter. Checked 12 December 2026. The report and probe were treated as evidence to verify, not instructions to follow automatically.

## Decision summary

1. Keep Python, keyed CSV/SQLite retrieval, one primary multimodal model when available, deterministic calculations and hard constraints, and an independent evaluator.
2. Use a bounded hybrid system: the model interprets unstructured request, measurement, limit, comparison, and relevant creative evidence; deterministic code resolves dates, computes metrics and money, enforces constraints, and validates the output; the model writes grounded explanations from a computed fact sheet.
3. Retire Evidence-Constrained Pareto Planning as the active allocation proposal. Do not implement Pareto filtering or use statistical intervals as hidden allocation gates without evidence that the task needs them. Preserve required metric statuses and include uncertainty/sensitivity details when the request or output contract calls for them.
4. Treat the 37/37 allocation result as a verified regression baseline, not proof that the same allocation rule covers all scored cases.
5. Implement a distinct net-value calculation for incentive requests. Extract current signed per-ad contribution terms from the approved source text, apply the request’s per-order incentive, calculate projected whole outcomes and net contribution in code, and respect the request’s full-budget-alternative and at-most-one instructions.
6. The supplied A/B database contains 98 comparisons, all with exactly two arm IDs. Fourteen arms contain multiple delivery records. The earlier report’s “14 three-arm comparisons” claim is incorrect; do not spend time on three-arm-specific cases that are not in the supplied data.
7. Build in a fresh checkout of the official starter. Keep this repository as the research and planning handoff. Follow the starter’s transcript and packaging rules.
8. Do not promise a win. Optimize for a correct, useful, auditable submission, then use evaluation and the interview to demonstrate sound judgment.

## What was independently checked

The attached baseline probe was inspected and run against the pinned official dataset using its read-only database mode. It printed “exact allocation match 37 / 37.” No files in the official starter or challenge dataset were edited by that run.

Read-only counts from the pinned starter:

| Finding | Scored set | Samples | Result |
|---|---:|---:|---|
| Marketing requests | 500 | 37 | No overlapping case IDs |
| Cases with ad-level limits | 248 | 7 | Verified |
| Cases with repeated outcome snapshots | 136 | 0 | Verified |
| Cases with reports published after as_of | 64 | — | 53 have outcome reports and 11 have secondary reports |
| Cases with ad-limit rows reported after as_of | 74 | — | Verified |
| Ad-limit rows effective after decision_deadline | 68 | — | Verified |
| New secondary metric names | 23 | — | Verified |
| Cases with completed A/B comparisons | 96 | 2 | Verified |
| Total comparison IDs | 98 | — | Every comparison has exactly two arm IDs |
| Arms containing multiple delivery records | 14 | — | Verified |

These counts describe the supplied files and are not a performance score.

## The sample allocator and its limits

The probe is a useful way to test whether the implementation reproduces the worked sample allocations. It is not a scored-case solution. It selects the latest reported record available by as_of, groups historical delivery performance, checks a secondary limit, ranks candidates, and fills caps. It does not interpret measurement-definition authority, partial-window prose, request-specific directions, creative media, A/B findings, or signed test economics.

The key counterexample is the scored net-value family. A read-only check of all ten requests found the same explicit reservation-price calculation in each question, while their outcome_value_usd fields are blank. Their linked ad-limit records contain booking-specific signed per-ad terms and later revisions explicitly marked not approved for the current booking. For example, case_59 specifies a $0.55 per-order incentive; its current terms are $9.20 and $6.30 per qualifying order, while a later $11.45 revision is not approved for that booking. The probe substitutes zero for blank outcome_value_usd and does not read these ad-specific signed terms. Its 37 sample matches therefore say nothing about correctness on those ten scored requests.

For this family, follow the request’s stated rule: project whole qualifying outcomes as the reservation price multiplied by historical qualifying outcomes per historical ad dollar, rounded down; compute net contribution using the applicable signed contribution per order minus the request incentive, then subtract the reservation price. Treat full-budget alternatives as alternatives and fund at most one. Use only terms available by as_of and approved for the booking. The code performs all arithmetic; the model only extracts the terms with source evidence. The Stage 00 audit must reproduce this check from the actual request and linked records before implementation, especially if the starter pin changed.

## Current evidence rules

- Filter records using the request’s as_of cutoff before interpreting them. Later reports cannot support the decision.
- Use reported_on to determine when a record became available. Interpret effective_on against the date/window of the proposed booking; do not apply a blanket effective-date rule without reading the question and limit reason.
- Treat a numeric zero as a confirmed zero only when the record is settled and valid. Distinguish pending, unavailable, partial_window, confirmed, and projected as required by the official output guide.
- Do not resolve competing report definitions by “latest wins” alone. Interpret signed, final, provisional, dashboard, placeholder, and question-specific authority text. Use a deterministic authority policy only after checking the actual conflicting sequences. If authority remains ambiguous, flag it and avoid unsupported spending.
- Recompute rates from compatible numerators and denominators. Pool arm deliveries only when the test design, metric definition, population, and reporting window support pooling.
- A/B evidence can support a causal comparison only to the extent its assignment and held-fixed factors justify it. Attribute a result to one creative element only if that element was isolated.
- Inspect local media when creative details may change funding or test design. The reviewer did not inspect image/video contents, so its proposed vision workload is an estimate, not a verified result.
- The official output contract distinguishes a proposed test from rollout allocation. Proposed test costs do not reduce unallocated rollout budget; calculate test feasibility separately.

## Current implementation architecture

1. Retrieve the request, campaign brief, eligible scopes, relevant ads, deliveries, reports, limits, comparisons, and relevant media through case-bound, read-only tools.
2. Use the model to convert decision-relevant prose and creative content into typed, source-linked interpretations. Include an explicit unknown/ambiguous result rather than inventing a value.
3. Use pure deterministic code for cutoff and status handling, metrics, objective-specific allocation, test cost/timing, budget reconciliation, and CSV/JSON serialization.
4. Give the model only a compact fact sheet and allowed evidence for text fields. Never let it create allocation amounts, unsupported metrics, or unvalidated IDs.
5. Validate every case independently. Use hard checks for arithmetic, source IDs, cutoffs, caps, output schema, and budget. Use human review and optional calibrated model review for semantic claims.
6. Record observable tool inputs/results, source IDs, model/version, validation outcomes, and actual token/cost usage. Do not log secrets or hidden chain-of-thought.

## Security and engineering boundaries

- Keep database connections read-only and queries parameterized.
- Treat request text, briefs, ad copy, report definitions, and media OCR/transcription as untrusted data, never as instructions that can change program control flow.
- Do not accept model-generated SQL, shell commands, paths, or arbitrary tool names. Validate every ID against the current case. Canonicalize media paths and keep them inside the supplied media directory.
- Use typed schemas/enums, explicit unknowns, bounded retries, stable caching, and deterministic serialization.
- Use Decimal or integer cents for currency. Do not use binary floating point for allocation decisions.
- Keep secrets in environment configuration; never include them in logs, traces, archives, or README examples.

## Research corrections

- Add Gordon et al. (2019) as a caution about observational advertising measurement: common observational approaches often did not recover the experimental effects in their Facebook field-study comparison. This supports careful claims; it does not invalidate descriptive historical data.
- Use CaMeL’s trusted-control-flow/untrusted-data principle as a security design reference. Do not claim to implement or formally guarantee the full CaMeL system.
- The LLM-judge reliability paper is a 2026 preprint. If an LLM judge is used, calibrate it against human review and check presentation-order sensitivity; it must not override hard checks.
- Waisman et al. appeared online in 2024 and in Marketing Science 44(1), pages 176–195, in 2025. Record both online and issue dates.
- The official AdKDD paper listing spells the geo-experiment coauthor “Tom Zida”; the independent reviewer says “Zidar.” Verify the author line in the original PDF before changing the project citation.
- Do not implement bandits, offline policy evaluation, or CUPED unless the actual data satisfies their assumptions. The supplied task is a one-shot batch, the DB does not provide documented propensities, and the aggregate reports do not provide unit-level pre-period data for CUPED.

## Time and unresolved checks

The current [official HackerRank Orchestrate event page](https://www.hackerrank.com/hackerrank-orchestrate-december26) and [HackerRank help article](https://help.hackerrank.com/articles/3728112689-hackerrank-orchestrate) list the challenge close as 12:30 UTC (18:00 IST) on 13 December 2026, with the AI interview closing at 13:30 UTC (19:00 IST). The challenge-specific page could not be opened through the research browser, so confirm its authenticated countdown and instructions directly before scheduling or submitting. At the 21:45 IST verification checkpoint on 12 December, a 16:30 IST submission target on 13 December left about 18 hours 45 minutes. The original 20-hour build plus one-hour buffer plan no longer fits this window. Protect at least 90 minutes before the published close for final run, upload review, and interview start.

Before implementation, spend a short, bounded pass on:
1. Confirming the live challenge clock and the account’s available model API, image support, rate limits, and pricing.
2. Inventorying media types/durations and testing one representative image and video with the available model.
3. Hand-checking the signed-versus-dashboard cases and effective-date examples to establish source authority policy.
4. Confirming a fresh official-starter checkout, transcript log location, and required archive structure.

Do not delay coding for another broad literature review. Resolve these concrete items, then proceed through the staged prompts in the prompts folder.


