# Coding-agent brief: build a reliable campaign decision agent

**Purpose:** Give the coding agent implementing HackerRank Orchestrate December 2026 a concrete, research-informed target. This is an implementation brief, not a guarantee of a contest score. Keep the official challenge instructions authoritative.

**Research reviewed:** 12 December 2026. This repository is a reviewer handoff; the official starter and dataset remain separate. Before implementation, work from the official challenge checkout, read its `AGENTS.md`, `problem_statement.md`, `README.md`, `SUBMISSION.md`, and output guide, and follow its transcript requirements.

## 1. Product definition

Build a **local, reproducible Python batch agent**. It reads one structured marketing request at a time, gathers relevant evidence from supplied CSV/SQLite/media files, recommends a constrained budget plan, validates that plan, and writes the required `output.csv` plus the required evaluator and usage reports.

It is not a website, a live ad-buying system, or a free-roaming computer-use agent. The campaign plan is a recommendation; it must not spend money or mutate campaign systems. The challenge gives 500 scored requests, 37 sample requests with worked plans, 30 campaign briefs, and requires an evaluator and supporting trace/report files. Its scoring contract explicitly values eligibility, budget reconciliation, objective/guardrail fit, evidence available by `as_of`, and supported comparisons/creative recommendations. Follow the official [problem statement](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/problem_statement.md) and [README](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/README.md).

## 2. Design verdict

Use a **bounded LLM orchestrator wrapped around deterministic data and decision code**. Start with one model and a small, well-defined tool set. Add another model, a VLM, an agent framework, MCP, or multi-agent coordination only if a task-specific evaluation shows a material benefit.

This follows two current industry design guides: Anthropic recommends starting from an augmented LLM and increasing orchestration complexity only when needed; OpenAI describes agents as LLM-controlled workflows with tools and guardrails, and recommends inspecting traces and turning failures into repeatable evaluations. See [Anthropic: Building effective AI agents](https://www.anthropic.com/research/building-effective-agents), [OpenAI: A practical guide to building AI agents](https://openai.com/business/guides-and-resources/a-practical-guide-to-building-ai-agents/), and [OpenAI: Evaluate agent workflows](https://developers.openai.com/api/docs/guides/agent-evals).

```text
Request row
    ↓
Request compiler → typed goal, guardrail, budget, date, requested decision
    ↓
Evidence tools → relevant briefs, scopes, reports, tests, limits, creative facts
    ↓
Evidence ledger → provenance, time, metric definition, comparability, status
    ↓
Feasibility gate → eligible ad/scope options that meet hard constraints
    ↓
Decision engine → supported allocation + uncertainty/stability assessment
    ↓
LLM planner → concise rationale, test/creative proposal, evidence references
    ↓
Independent evaluator → pass/fail checks; targeted repair only if needed
    ↓
CSV writer → exact one-row-per-case output and trace
```

## 3. Proposed hackathon-specific method: Evidence-Constrained Pareto Planning

This is an engineering synthesis for this problem, not a claim of a new published algorithm.

```text
spec        = compile_request(request)
evidence    = retrieve_only_relevant(spec)
ledger      = normalize_with_provenance_and_cutoff(evidence, spec.as_of)
feasible    = enforce_eligibility_caps_and_guardrails(ledger, spec)
frontier    = pareto_filter(feasible, primary_goal, secondary_limit)
robustness  = test_decision_stability(frontier, evidence_uncertainty)
plan        = draft_grounded_plan(spec, ledger, frontier, robustness)
verdict     = independently_validate(plan, spec, ledger)
if verdict.hard_failures: plan = targeted_repair(plan, verdict); validate_again()
write(plan)
```

### Step A — Compile the request into a `DecisionSpec`

Parse structured fields from the request first. Use an LLM only for genuine natural-language ambiguity. The typed object should include at least:

- `case_id`, `campaign_id`, `as_of`;
- primary metric and whether to maximize/minimize it;
- qualifying outcome and metric unit;
- secondary metric, operator, limit, and scope (for example, campaign-wide or per ad);
- total budget, eligible scope IDs, ad/scope caps if specified;
- deadline, test cost/fees, and any requested creative or test work;
- output-specific requirements.

Never infer a field the data already specifies. If a required field cannot be established, record that uncertainty and do not silently guess.

### Step B — Build an evidence ledger, not a loose prompt dump

Represent each retrieved fact as a typed record containing:

`source_id`, `source_type`, `campaign_id`, `case_id` or delivery/test ID, `ad_variant_id`, `scope_id`, `metric_name`, `value`, `unit`, numerator/denominator when available, measurement window, publication time, `as_of` validity, status (`confirmed`, `pending`, `unavailable`, `partial_window`, `projected`), and comparability notes.

This is the new core concept: **every number and claim in the final plan should be traceable to a ledger entry**. The LLM should not cite a fact that the data layer did not retrieve. Keep raw data and derived data distinct. A measured zero is numeric `0`; missing, pending, or undefined values are not zero.

### Step C — Retrieve only evidence that may change the decision

Filter first by case/campaign/scope, eligible dates, relevant ad IDs, and `as_of`. Then fetch funnel and secondary metrics. Inspect A/B arms if a completed or requested comparison may change allocation. Inspect creative files only when the request or a specific decision hinge makes a visual/audio feature relevant. Avoid sending every database row and every media file to a model.

For a tool interface, prefer narrow read-only functions such as:

- `get_campaign_brief(campaign_id)`
- `get_case_scopes(case_id)`
- `get_delivery_metrics(scope_ids, ad_ids, as_of)`
- `get_outcome_metrics(delivery_ids, as_of)`
- `get_secondary_metrics(delivery_ids, as_of)`
- `get_ad_limits(ad_ids)`
- `get_ab_comparison(test_id, as_of)`
- `get_creative_evidence(ad_variant_id, requested_window=None)`

Tools must return typed values plus stable source IDs and date/window metadata. Keep SQLite access read-only and parameterized. Do not let a model execute arbitrary SQL, choose arbitrary filesystem paths, or write to campaign data.

**Efficiency rule:** Build a compact, case-scoped evidence packet in one deterministic data pass before calling the model. Then allow the model a small bounded number of follow-up tool calls only if a missing comparison or creative fact could change the decision. Do not make the model call seven tools one by one when the request already tells us which campaign and case to inspect. This is just-in-time context: retrieve the relevant slice, not the whole archive.

### Step D — Apply hard feasibility gates before ranking

Remove ad/scope choices that are ineligible, outside the reporting cutoff, over an applicable hard cap, or known to violate the secondary guardrail. Record why they were removed. Keep `budget`, `spend cap`, `fulfillment cap`, and `secondary limit` as explicit constraints; never bury them inside an opaque weighted score.

Calculate metric values in Python from counts and documented definitions. Do not average percentages across groups when the denominators differ; combine compatible counts, then calculate the rate. Keep incompatible time windows, populations, languages, placements, and platforms separate.

### Step E — Rank with a Pareto view and a stability check

For remaining choices, compare the client’s primary metric against the secondary guardrail. Keep the **Pareto frontier**: a candidate is dominated if another feasible candidate is at least as good on the primary metric and no worse on the guardrail, with one strict improvement. This avoids choosing arbitrary weights to combine unrelated units (for example, orders and return-rate percentage).

Then run a **decision-stability check**. Where the source counts/denominators and statistical assumptions permit, use a suitable uncertainty interval or sensitivity range. Otherwise run transparent what-if scenarios, such as pending reports resolving against the candidate or a partial-window rate changing. If the best option or guardrail status flips under plausible uncertainty, label the recommendation as fragile, allocate conservatively, and propose a test that could change it.

Do not fabricate marginal return curves. If reports show only average results at historical spend, they do not prove what the next dollar will produce. Allocate only within documented limits and evidence support. Leave the rest as unallocated when the next-dollar outcome cannot be justified. If the contest examples indicate another expected interpretation, follow the examples and official guide; document the rule.

### Step F — Analyze comparisons without overclaiming causality

For each relevant completed A/B comparison, load both arms, arm delivery IDs, audience/placement/offer, changed factors, measurement window, both primary and secondary outcomes, and publication time. Credit an individual creative element only if it was isolated. If multiple features changed, compare the full ads. Peer ads are idea/benchmark sources only when goal, audience, and measurement period are sufficiently comparable.

For proposed tests, specify the arms, changed factor, held-fixed factors, primary/guardrail decision rule, estimated cost of both arms plus fees, available budget after rollout, deadline fit, and what the result would change. Do not spend test budget inside `unallocated_budget_usd`; follow the official output guide.

The causal advertising, geo-experiment, CUPED, and offline-evaluation papers in [campaign decision papers](campaign%20decision%20papers.md) are useful here, but their estimators have design/data assumptions. Do not claim causal effects or off-policy guarantees unless the supplied comparison design and columns support them.

### Step G — Ask the LLM for a grounded plan, not math

The LLM receives the `DecisionSpec`, the compact evidence ledger, feasible candidates, comparison results, and the output schema. It decides which evidence matters, explains a choice, and drafts creative/test recommendations. It does not calculate costs, allocate cents, determine eligibility, or invent source IDs. Require every substantive factual claim to cite a ledger `source_id`.

Use the provider’s schema-constrained output/tool-call feature if available, then validate the returned object locally. Structured generation helps with field shape; it does **not** enforce campaign business rules. OpenAI’s current docs explicitly distinguish JSON Schema-constrained outputs from business-rule validation: [Structured model outputs](https://developers.openai.com/api/docs/guides/structured-outputs).

Default call budget: one main planning call per case after deterministic preprocessing, with at most one targeted follow-up for a decision-critical unknown. A relevant image/video inspection can be a separate call when required. Profile the actual runtime and token cost; if many cases are fully resolved by exact rules, route only cases requiring judgment to the model, provided the agent still produces complete, evidence-grounded plans and evaluation shows no loss.

### Step H — Independently evaluate and repair

Hard checks must be executable code, not LLM opinions:

1. Exact CSV header/order, valid one-line JSON arrays, UTF-8/LF, exactly 500 data rows, and all scored `case_id`s exactly once.
2. Every allocation references a real ad/scope and is eligible for that request.
3. Allocation totals reconcile with the request budget; per-scope/ad/fulfillment caps pass; currency is handled safely (use `Decimal` or integer cents, not binary floats).
4. No cited evidence is published after `as_of`; statuses and zero/missing/pending values are correct.
5. Metric values recompute from source counts and match units/windows.
6. Completed test claims match both arms and the design; isolated causal attribution is valid.
7. Creative claims quote/source a real copy line, image detail, or video timestamp when the output requires it.
8. Rationale does not claim more than its evidence supports.

If hard checks fail, stop or run one targeted repair using the evaluator’s exact error list, then repeat all checks. Never patch `output.csv` rows by hand. Keep a per-case trace with request ID, tool calls, source IDs, candidate summary, evaluator verdict, retry reason, and final result.

Use an LLM only for nuanced semantic checks (e.g. whether a creative recommendation follows from the cited visual). Calibrate it against a small human-reviewed set and retain a record of disagreements. A 2026 systematic study reports that repeatable judge results can still be biased or invalid; do not treat a single judge model as ground truth: [Reliability without Validity](https://arxiv.org/abs/2606.19544). For an agent-evaluation design, also see [τ-bench](https://arxiv.org/abs/2406.12045), [AgentBench](https://proceedings.iclr.cc/paper_files/paper/2024/hash/e9df36b21ff4ee211a8b71ee8b7e9f57-Abstract-Conference.html), and [the 2025 agent-evaluation survey](https://arxiv.org/abs/2503.16416).

## 4. What real systems teach us—and what to improve

| Prior practice/research | Useful lesson | Limitation for this challenge | Our improvement |
|---|---|---|---|
| [Amazon-authored multi-task bandit work](https://arxiv.org/abs/2409.00561) | Campaign context and shared learning can improve allocation when a live feedback loop exists. | Static reports are not live reward feedback; cross-campaign transfer may be invalid. | Use metadata for retrieval and comparability; keep each client’s decision evidence separate unless comparability is established. |
| [Google AdKDD geo-experiment case study](https://www.adkdd.org/papers/advertising-incrementality-measurement-using-controlled-geo-experiments%3A-the-universal-app-campaign-case-study/2020) | Geo holdouts can estimate incrementality when test/control selection and measurement are designed carefully. | Two regions with different results are not automatically a causal experiment. | Make the test design and held-fixed variables explicit; describe observational results cautiously. |
| [Microsoft CUPED work](https://doi.org/10.1145/2433396.2433413) | Pre-experiment data can reduce variance in randomized online tests. | Requires suitable unit-level pre-period data and experiment assignment. | Use only when columns support it; otherwise report the supplied outcome and its window without pretending to adjust significance. |
| Anthropic and OpenAI agent-building guides | Start with tools and a simple workflow; add autonomy, routing, or extra models only when evaluations justify it. | Complex agent graphs add debugging and latency. | One orchestrator, typed tools, deterministic gates, selective escalation. |
| Recent LLM-as-judge reliability research | Agreement/consistency alone does not prove judge validity. | A second LLM can repeat the same bias as the first. | Code-check exact rules; use a calibrated semantic judge as secondary evidence only. |

These are not reasons to ignore prior systems; they show the assumptions we must preserve. The differentiating contribution should be the **ledger + hard feasibility gate + Pareto comparison + decision-stability check + targeted test proposal** working as one auditable decision path.

## 5. Model and technology choices

### Model: one primary model by default

No model is universally “best” for this dataset, and model rankings/pricing change quickly. Do not choose from a generic benchmark table. First inspect which providers and model access the team actually has. Then run a small task-specific bake-off on representative examples.

Score each candidate model on:

- correct interpretation of primary goal and guardrail;
- tool choice and arguments (right data, right case, right cutoff);
- factual accuracy against evidence IDs and metric definitions;
- A/B isolation and no-causal-overclaim behavior;
- adherence to the required schema after native structured output **and** local validation;
- creative-detail accuracy when an image/video decision actually matters;
- repeat consistency on the same case;
- latency and actual token/API cost.

Use the model with the best **challenge-specific score per dollar/time**, not the highest general reasoning/vision rank. Keep temperature/effort and prompts fixed during comparison. Include 37 sample cases for functional comparison and add crafted stress cases; do not tune to hardcoded sample labels. Freeze a small calibration set and use different cases for final regression checks.

Default: **one primary model** that supports tool calls and schema-constrained output. Use the same model’s vision capability for a small number of decision-relevant assets if it is accurate enough. Add a second stronger model only for an explicit route (ambiguous/high-risk cases or a calibrated semantic audit), and only if it improves validated quality enough to justify cost. Do not use multiple models just to create a “panel”; more opinions do not guarantee correctness.

### Recommended technology stack

- **Python**, matching the starter command and data ecosystem.
- **Standard library first:** `sqlite3` read-only connections, `csv`, `json`, `pathlib`, `dataclasses`/typing, `logging`, `decimal.Decimal`, and `hashlib` for stable media/data cache keys.
- **Pydantic v2** (or the starter’s existing schema library) for typed request, evidence, plan, and evaluator objects. Use provider-native JSON schema/tool calls if available, then revalidate locally.
- **Direct provider SDK** behind a small `LLMClient` interface; avoid a large agent framework unless the starter already uses one and it improves the trace/evaluation workflow.
- `pytest` for fast unit and regression tests; `ruff` for lint/format if already available or quickly installable. Avoid adding type-checker or framework setup unless it pays back within the contest window.
- Keep data engines simple: the provided data is already CSV/SQLite. Add pandas/Polars/DuckDB only if profiling demonstrates a real speed/clarity benefit.
- For visual assets, use metadata/tags first. If a relevant image needs inspection, pass a resized image to a vision-capable model. For a relevant video window, extract a few time-stamped frames only if local `ffmpeg`/available tooling makes that reliable. Cache captions by asset hash and model/prompt version.
- Use environment variables for API keys; include only a `.env.example` or config template in the package, never real secrets.

**Do not add a vector database/RAG layer by default.** The supplied records have IDs, joins, dates, and structured metrics; keyed SQL retrieval is more precise, cheaper, and easier to audit. Do not add long-term conversational memory: the 500 cases are independent decisions, so keep each case’s context isolated to prevent evidence from one client leaking into another.

### MCP

MCP is an open standard for connecting AI applications to external data and tools; it is an integration layer, not the decision algorithm. See the [official MCP introduction](https://modelcontextprotocol.io/introduction). Keep MCP out of the core agent until the regular submission path works. The challenge’s submission guide offers manual upload and MCP-assisted upload; it does not require the campaign decision algorithm itself to be built on MCP. Implement tool functions locally first. An MCP adapter can wrap the same functions later without changing the data, model, allocator, or evaluator. Source: [submission guide](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/SUBMISSION.md).

## 6. Code-quality contract for the coding agent

- Read and obey all instructions in the official checkout before editing. Preserve starter data and templates.
- Use a **functional core, imperative shell**: pure, typed functions for parsing decisions, metrics, comparability, feasibility, allocation, and serialization; isolate database/model/network I/O behind adapters.
- Keep source IDs and typed domain objects from data extraction through final evaluation. Avoid passing unstructured mega-prompts and re-parsing model prose downstream.
- Use narrow interfaces and dependency injection for database paths, model client, clock/as-of, and output location. This makes failures reproducible and lets pure logic run without API calls.
- Separate `pending`, `unavailable`, `partial_window`, `confirmed zero`, and `projected`; no implicit coercion among them.
- Make model retries bounded, idempotent, and observable. Retry transient transport errors only. Never silently fall back to an invented plan when the model or a source fails.
- Store per-case JSONL traces and aggregate usage from the actual full run. Scrub secrets and follow the required transcript format.
- Trace observable steps (tool name/arguments, returned source IDs, validation results, retry reason, final allocation), not private chain-of-thought. The evaluator needs an auditable evidence trail, not a hidden-reasoning transcript.
- Generate `output.csv` only through the implemented pipeline. If a row fails, fix code and regenerate the file; never hand-patch output.
- Package only runnable agent/evaluator code, prompts, config template, README, traces, and required reports. Keep the dataset, environment, caches, and API secrets out of `code.zip` as directed by the official repo.

Suggested compact package boundaries (adapt to the starter rather than creating files mechanically):

```text
code/
  main.py                # CLI orchestration and run modes
  config.py              # paths, provider/model, budgets, settings
  domain.py              # typed Request, Evidence, Candidate, Plan, Verdict
  data_repository.py     # read-only CSV/SQLite access and provenance
  metrics.py             # funnel math, metric/window compatibility
  comparisons.py         # A/B arm analysis and evidence strength
  allocator.py           # hard feasibility, Pareto candidates, stability
  agent.py               # bounded model/tool loop and prompt templates
  evaluator.py           # independent rule and semantic evaluation
  output_writer.py        # schema-safe CSV serialization
  tests/                  # pure-function and edge-case regression tests
```

## 7. Evaluation and improvement loop

The contest examples are not a complete test strategy. Build a case matrix with at least:

- click winner conflicts with confirmed-outcome winner;
- guardrail passes one ad and fails another;
- report publication is after `as_of`;
- outcomes are pending or denominator is zero;
- partial measurement window;
- completed test isolates one element versus changes multiple elements;
- an A/B arm links to several deliveries;
- language/market/audience mismatch;
- peer comparison is and is not comparable;
- spend/fulfillment cap limits a promising choice;
- uncertain evidence changes the winner under sensitivity analysis;
- image/video evidence affects versus does not affect the decision;
- test cost or settlement time exceeds available budget/deadline;
- all funds unsupported, so some/all budget stays unallocated.

For each iteration, record: **failure → evidence/tool/logic/prompt/output root cause → smallest fix → same regression set → full sample rerun if safe**. Compare the proposed system against a transparent deterministic baseline, then ablate (remove vision, remove a second model, remove retrieval routing) to confirm each complexity adds value. Log success, failure types, hard-constraint violation rate, evidence-support score, repeat consistency, runtime, tokens, and cost.

Use deterministic assertions for hard facts, challenge sample outputs for behavior sanity, and a small human-reviewed subset for semantic evaluator calibration. Do not make a model judge the sole authority. If using repeated runs, report pass rate and worst-case failures, not just average score.

## 8. Time allocation under a 22-hour build window plus one-hour buffer

1. **Hours 0–2:** acquire checkout, read all local instructions, map schemas, join keys, date fields, and output contract.
2. **Hours 2–6:** implement data repository, evidence IDs, `as_of` filtering, correct metric aggregation, and source checks.
3. **Hours 6–9:** implement hard gates, simple transparent allocator/Pareto frontier, `Decimal` budget reconciliation, and schema writer.
4. **Hours 9–13:** add the single-model orchestrator with narrow tools and grounded structured output; get one row end-to-end.
5. **Hours 13–16:** implement evaluator and stress tests; compare 37 sample plans and diagnose systematic mismatches.
6. **Hours 16–19:** add selective creative inspection and test proposal support; run the full 500-case workflow and evaluate traces.
7. **Hours 19–21:** fix systemic issues, regenerate from code, produce actual usage/cost and per-case evaluation reports, package.
8. **Hours 21–22:** audit filenames/archives, upload through the selected path, check status and warnings.
9. **One-hour buffer:** reserve for environment/API/upload failures. Avoid broad model/framework changes at this point.

## 9. Definition of “done”

Do not call the run complete until:

- 500 distinct scored `case_id`s are present exactly once;
- required header, CSV, and every JSON field parse correctly;
- every allocation is eligible and within request, scope, ad, and fulfillment limits;
- budget balances reconcile and unsupported money is correctly unallocated;
- no post-cutoff report supports a recommendation;
- decision metrics are computed correctly and status/units/windows are preserved;
- comparisons, creative details, and evidence references support each claim;
- evaluator has one verdict per scored case and the required full-run usage/cost report exists;
- reproducible run commands work from a clean checkout;
- `code.zip`, `output.csv`, and `chat_transcript.zip` match the official packaging contract.

## References used for this brief

- [Problem statement](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/problem_statement.md), [README](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/README.md), [submission guide](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/SUBMISSION.md).
- [Anthropic: Building effective AI agents](https://www.anthropic.com/research/building-effective-agents).
- [Anthropic: Effective context engineering for AI agents](https://www.anthropic.com/research/effective-context-engineering-for-ai-agents).
- [OpenAI: A practical guide to building AI agents](https://openai.com/business/guides-and-resources/a-practical-guide-to-building-ai-agents/), [agent workflow evaluation](https://developers.openai.com/api/docs/guides/agent-evals), and [structured model outputs](https://developers.openai.com/api/docs/guides/structured-outputs).
- [Reliability without Validity](https://arxiv.org/abs/2606.19544), [τ-bench](https://arxiv.org/abs/2406.12045), [AgentBench](https://proceedings.iclr.cc/paper_files/paper/2024/hash/e9df36b21ff4ee211a8b71ee8b7e9f57-Abstract-Conference.html), and [Survey on Evaluation of LLM-based Agents](https://arxiv.org/abs/2503.16416).
- For advertising allocation, incrementality, causal inference, and experiments, see [campaign decision papers](campaign%20decision%20papers.md). For tool-use and agent architecture papers, see [agent papers](agent%20papers.md).

