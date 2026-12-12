# Proposed architecture

## Summary

Use a local Python batch pipeline with a bounded LLM planner, narrow read-only tools, deterministic metrics and constraints, and an independent evaluator. The planner recommends allocations; it does not spend money. This structure keeps factual calculations auditable while reserving the model for interpretation and explanation.

## Case flow

```text
One marketing request
        │
        ▼
Request compiler ──► typed DecisionSpec (goal, guardrail, budget, deadline, as_of)
        │
        ▼
Scoped data repository ──► brief, eligible scopes, deliveries, metrics, tests, limits
        │
        ▼
Evidence ledger ──► source IDs, publication dates, windows, denominators, status
        │
        ▼
Hard feasibility gates ──► eligible and constraint-compliant candidates
        │
        ▼
Decision engine ──► primary-goal ranking, guardrail checks, Pareto set, stability check
        │
        ▼
LLM planner ──► cited recommendation, rationale, useful creative/test proposal
        │
        ▼
Independent evaluator ──► pass/fail checks and precise repair findings
        │
        ▼
CSV writer + per-case trace
```

## Component boundaries

| Component | Responsibility | Must not do |
|---|---|---|
| Request compiler | Normalize request fields into a typed case specification. | Guess fields that are already available in the request or brief. |
| Data repository | Read the supplied CSV/SQLite/media inputs, join by documented keys, scope evidence to one case, return stable source IDs and timestamps. | Permit arbitrary model-written SQL or mutate source data. |
| Evidence ledger | Preserve each fact’s origin, metric definition, denominator, window, publication date, status, and comparability. | Collapse pending/missing/unavailable into zero. |
| Metric layer | Compute funnel rates, costs, comparisons, and compatible aggregates in code. | Ask the LLM to do arithmetic or combine incompatible populations/windows. |
| Feasibility/decision layer | Enforce eligibility, budget, scope/ad/fulfillment caps, secondary limits, and conservative support rules. | Hide hard rules inside arbitrary weighted scores or extrapolate unsupported marginal returns. |
| LLM planner | Select relevant evidence, interpret nuance, describe the plan, suggest a supported test/creative, cite source IDs. | Invent facts, sources, calculations, caps, or causal claims. |
| Evaluator | Independently check contract, math, constraints, cutoff, evidence support, comparisons, and rationale. | Pass an invalid plan because it sounds convincing. |
| Output writer | Serialize the exact CSV and nested JSON contract. | Hand-patch individual output rows. |

## Proposed Evidence-Constrained Pareto Planning

This is a challenge-specific engineering synthesis. It is not presented as a new academic algorithm or as an established causal estimator.

1. Compile the request into a `DecisionSpec`: IDs, cutoff, primary metric and direction, qualifying outcome, secondary metric/operator/limit, budget, constraints, deadline, test costs, and requested deliverables.
2. Retrieve only case-relevant evidence and exclude anything not available by `as_of`.
3. Normalize source facts into an evidence ledger. Preserve numerator, denominator, units, measurement window, publication date, status, and source ID.
4. Calculate metrics from compatible counts/windows in Python. Do not average rates with incompatible denominators.
5. Apply hard eligibility and limit gates. Exclude infeasible candidates with recorded reasons.
6. Compare feasible choices on the primary objective and guardrail. Keep non-dominated choices visible rather than combining unrelated units using made-up weights. Where every candidate meets a hard secondary limit, use the margin to that limit as a robustness signal, not as a substitute objective.
7. Test whether reasonable uncertainty or a pending/partial report could flip the choice. Use confidence intervals only where the available counts and assumptions warrant them; otherwise run transparent sensitivity scenarios.
8. If the decision is fragile or evidence is insufficient, allocate conservatively and propose a test that could change the plan.
9. Ask the model to narrate only from the evidence ledger and return schema-constrained data.
10. Run all hard validators independently; allow at most a targeted repair and validate again.

## Evidence-strength discipline

Prefer a relevant completed experiment/comparison over a raw observational difference when its design supports the comparison. Treat within-campaign descriptive observations as directional evidence only when scope and windows match. Treat peer ads as inspiration or benchmark evidence only when objective, audience, and measurement window are comparable. Never infer that a headline caused lift when headline, offer, audience, or placement all changed.

## Efficiency and cost controls

- Build one compact evidence packet per case in deterministic code before model invocation.
- Let the model request a small bounded number of follow-up facts only when the missing fact could change the decision.
- Avoid sending the full dataset or every media asset to the model.
- Reuse/calculate shared campaign briefs and metadata once; cache creative descriptions by asset hash plus model/prompt version.
- Default to one primary model. Route ambiguous creative or high-risk semantic cases to a stronger/vision call only if evaluations justify it.
- Use hard-coded validators for exact checks. Use an LLM judge only for nuanced semantic support and calibrate it against a human-reviewed sample.
- Record actual model, prompt/version, calls, input/output tokens, and cost during the scored run.

## Technology choices

- Python, with the standard-library `sqlite3`, `csv`, `json`, `pathlib`, `logging`, typing, and `decimal.Decimal` as the default base.
- Pydantic or the starter’s existing schema library for typed validation; use provider-native structured output when available, followed by local validation.
- One direct model SDK behind a small provider interface. Avoid a large orchestration framework unless the starter already uses one and it measurably improves reliability.
- No vector database by default: evidence is keyed by case, campaign, delivery, ad, and scope IDs in structured CSV/SQLite files.
- No long-term conversation memory: cases are independent and must not share evidence accidentally.
- MCP is an optional integration layer; it is not the agent’s decision logic and is not required by the published submission path.
- Do not add Rust for the first version. Use it only for a measured CPU-bound hotspot if profiling demonstrates a meaningful end-to-end gain.

## Evaluation design

Use exact code checks for:

- exact output header/order, parseable CSV/JSON, and exactly 500 unique scored case IDs;
- eligible ad/scope references and correct cap/limit checks;
- total allocations and unallocated budget reconciliation;
- cutoff and evidence-source validity;
- metric calculations and status/value distinctions;
- comparison arms and isolated-factor claims;
- creative citation existence and timestamp/copy alignment.

Use a rubric-based semantic evaluator only for rationale quality, whether an evidence-supported creative recommendation follows from a cited visual detail, and whether the plan clearly explains what could change. Validate that evaluator against human-reviewed cases; judge consistency alone is not proof of validity.

Stress cases should cover click-vs-outcome conflicts, late/pending/partial reports, zero denominators, guardrail failures, multiple delivery arms, incomparable audiences/languages/regions, creative changes that are not isolated, peer mismatches, binding caps, test cost/deadline conflicts, and wholly unsupported spend.

## Non-goals for the first version

- Live ad-platform operations or spending.
- Training a contextual-bandit or causal model from scratch.
- Multi-agent orchestration, broad autonomous browsing, vector search, or a website UI.
- Treating a model-generated rationale or a single model judge as evidence of correctness.
- Copying challenge data into the review repository.

