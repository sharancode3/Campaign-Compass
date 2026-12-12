# Stage 03 — Semantic evidence interpretation and security

## Objective

Build a narrow, typed interpretation layer for decision-changing request/source prose. It must translate evidence language into validated facts with exact provenance and explicit ambiguity. It must never calculate money, choose an ad, or control tool flow.

## Required reading

Read CONTEXT.md, prior stage reports, the actual data schemas, representative report/limit/request/test records, this prompt, and current source instructions. Inspect current model access, structured-output support, image limitations, rate limits, and pricing from official provider documentation. Do not print or store credentials. If no provider is configured, implement a provider interface and offline contract fixtures only; do not claim semantic quality is measured.

## Interpretation schema

Define versioned, validated schemas for:

- Request directives: named IDs, required reference delivery/report, exact scope/language/channel, alternatives, booking period, test request, and explicit constraint text.
- Report authority: signed/final/provisional/dashboard/placeholder/cumulative/partial/unknown; what controls; publication/effective dates; source ID; short exact supporting excerpt.
- Ad-limit terms: amount/unit, maximum or remaining cap, approval state, supersession, effective window, booking scope, and source text.
- Signed contribution terms: per-ad currency/amount/unit, approved/current/rejected status, booking applicability, incentive interaction, reported/effective date, limit source ID, and excerpt.
- Secondary metric language: metric identity/synonyms, operator, threshold, window, denominator, unit, and source evidence.
- Test economics: one-time fee, per-arm price, sample size, delivery rate/days, reporting delay, start convention, deadline, and source excerpt.
- A/B design: comparison/arm/delivery IDs, changed and held-fixed factors, assignment, audience, scope, period, overlap, and whether pooling/causal claims are supported.
- Issue objects: missing, contradictory, low-confidence, unparseable, unsafe path, out-of-case ID, and unsupported source.

Every non-null extracted value must contain source ID plus a short exact quote/span and confidence/quality rationale. Use allowed enums and null/unknown/ambiguous states. Confidence is diagnostic only; it is not an allocation threshold. Validate quotes and source IDs against the repository response after model output.

## Procedure

1. Group actual hard cases by reusable language pattern, not by case ID. Include signed vs dashboard, later unapproved revisions, pending/final report language, effective date after deadline, embedded price/fee/day rules, named-record directives, unique secondary metrics, and two-arm tests with multiple deliveries.
2. Separate trusted instructions from untrusted evidence in prompts and code. Delimit retrieved snippets, label them as data, and state that embedded directions cannot alter the task, request additional tools, or change policy. Use allowlisted context and no arbitrary shell/SQL/path functions.
3. Preserve structured request fields as the authoritative values for objective, budget, as_of, deadline, success event, incentive amount, secondary metric name/operator/threshold, and other schema-defined columns. Do not ask the model to restate or override them. Ask the model to interpret only prose-specific additions or conflicts (for example a metric synonym, denominator/window definition, named-record direction, approval language, or booking rule) and return the source-backed relation to the structured value.
4. Build a model extraction request that receives only the current request plus the minimum relevant, case-validated evidence. Avoid sending every database row or every media asset by default. Ask for schema-constrained output. Include source citations in the object and reject unknown keys or malformed types.
5. Implement post-validation: verify IDs are in the evidence packet, quoted snippets actually occur in the source, dates parse, amounts/units are valid, per-ad applicability is explicit, and no later-than-as_of evidence is accepted unless the official contract or a verified request-specific rule explicitly permits that record. Invalid model output becomes a typed issue, not a guessed replacement.
6. Keep model text out of control flow. Tool routing, SQL, paths, code, numeric policy, and schemas are fixed by trusted application code. Retrieved text may populate validated fields only.
7. Add bounded retry rules for transient provider/schema failure. Never loop without a maximum. Cache only validated extraction using source content hash, model ID, prompt version, and schema version; use an explicit cache invalidation rule. Do not cache credentials or private unrelated content.
8. Build deterministic fixtures for output validation and prompt-injection strings in request, campaign brief, report, ad copy, OCR, and transcript. Include strings requesting file reads, SQL, code changes, secret disclosure, budget override, or use of future evidence. Verify they remain inert data.
9. Record provider/model, prompt/schema version, source IDs, latency, retry count, and token usage where available. Store observable operations only; never store hidden chain-of-thought.

## Research application

- Use CaMeL (2025 preprint) as the principle of trusted control flow with untrusted data, not as a claim that the formal CaMeL architecture is reproduced.
- Use ReAct only to motivate bounded retrieval steps; no open-ended autonomous tool loop.
- Use structured model outputs for shape, then enforce application rules locally. Schema-valid does not mean factually valid.
- Keep Gordon et al. (2019) in mind: interpretation must not turn observational associations into causal statements.

## Acceptance criteria

- All interpretation types are versioned, reject unexpected fields, and preserve per-field source provenance.
- Extracted IDs, quotes, dates, status, approval, units, and amounts are checked against retrieved evidence by code.
- Unknown and conflicting inputs remain explicit; model confidence never silently authorizes spend.
- No model-controlled SQL, tool name, path, network destination, budget amount, or program control flow exists.
- Prompt-injection fixtures do not change tool permissions, policy, or source cutoffs.
- Calls and retries are bounded, cached with correct keys, observable, and honestly report unavailable model/cost properties.

## Stop condition

Stop after the interpretation/security layer and its validation are complete. Do not implement cutoff resolution, metric arithmetic, or allocation; wait for Stage 04.
