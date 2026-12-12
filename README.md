# Campaign Compass

**A research-backed design handoff for the HackerRank Orchestrate December 2026 challenge.**

This repository captures the problem, research, technical decisions, conversation history, and proposed code structure so an independent reviewer can assess the direction before implementation begins.

> **Status:** review-stage foundation. The agent, evaluator, data adapters, and scored output are not implemented yet. The Python files under `code/` are interface scaffolding, not a working submission.

## The problem

The challenge, **“Are the Campaigns Working?”**, asks for one defensible marketing budget plan per request across 30 client campaigns. Each client has a goal, a budget, a qualifying outcome, and a secondary metric limit. The agent must recommend which ad variants to fund, where to run them, and how to divide the budget. It may recommend a creative change or a future test. Spending that the evidence does not support should remain unallocated.

The evidence comes from campaign briefs, eligible scopes, ad and creative records, delivery and outcome reports, secondary-metric reports, completed A/B tests, and (for some videos) timestamped segment metrics. Decisions must use reports available by each request’s `as_of` cutoff. Click volume alone is not enough when the client’s real objective is fulfilled orders or qualified downloads. Comparisons must be interpreted according to their design: credit an individual creative element only when the test isolates it; otherwise describe a whole-ad comparison. Peer ads are benchmarks only when the objective, audience, and measurement window are comparable.

The supplied archive has 500 scored requests and 37 sample requests with worked plans. The submission contract requires an exact eight-column `output.csv`, one row per scored request, plus a runnable agent/evaluator package, evaluation reports, traces, and a development transcript. The full canonical contract is at [the challenge problem statement](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/problem_statement.md); submission details are in the [starter repository README](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/README.md) and [submission guide](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/SUBMISSION.md).

This README intentionally gives a detailed paraphrase instead of copying the entire challenge statement verbatim. The linked challenge page remains the authoritative text.

## Proposed direction

Build a **local Python batch agent** with one bounded LLM planner, explicit read-only data tools, deterministic metric and constraint code, and an independent evaluator. It produces recommendations; it does not access live advertising accounts or spend money. A web application is not required.

The core design proposal is **Evidence-Constrained Pareto Planning**: compile each request into a typed decision specification; create a source-linked evidence ledger; filter infeasible ad/scope choices; compare the remaining choices against the client’s goal and guardrail; check whether uncertainty could change the choice; then generate a cited rationale and validate it. This is an engineering synthesis for this challenge, not a claim of a new published algorithm.

Key principles:

- Use Python for the first version. The work is structured data retrieval, model calls, metric calculation, and validation; Rust is not expected to reduce end-to-end time. Revisit a Rust component only if profiling finds a real CPU bottleneck.
- Use one primary model initially. Choose it with a challenge-specific bake-off based on evidence accuracy, tool selection, schema validity, repeatability, latency, and cost. Add another model only if it measurably improves a defined route.
- Keep arithmetic, eligibility, budget reconciliation, cutoffs, and hard rules in code. Use the LLM for interpretation, evidence selection, test/creative reasoning, and concise explanation.
- Prefer exact keyed CSV/SQLite retrieval over a vector database. Use selective vision only when a creative detail could change a decision.
- Treat MCP as an optional connection or upload mechanism; keep the local Python run as the source of truth.
- Do not infer causal lift from unmatched historical performance. Use completed test evidence appropriately, or propose a test that could change the decision.

## Repository map

| Path | Purpose |
|---|---|
| `docs/problem-statement-summary.md` | Detailed, faithful challenge summary, data inputs, output contract, scoring dimensions, and submission artifacts. |
| `docs/architecture.md` | Proposed end-to-end data flow, agent/evaluator responsibilities, and decision algorithm. |
| `docs/decision-log.md` | Accepted decisions, rejected alternatives, assumptions, and unresolved questions. |
| `research papers/README.md` | Research index and synthesis. |
| `research papers/campaign decision papers.md` | Seven papers on allocation, resource constraints, causal evidence, and experiments. |
| `research papers/agent papers.md` | Seven papers on tool-using agents, evaluation, and judge reliability. |
| `research papers/coding-agent brief.md` | Implementation guidance, model-selection method, technology choices, quality bar, and time plan. |
| `chats/README.md` | Scope and limits of the conversation handoff. |
| `chats/handoff-summary.md` | Chronological summary of the user’s HackerRank decisions and prior work; not a verbatim platform export. |
| `code/` | Python interface scaffold for the future agent. Not yet runnable as a campaign solution. |
| `.gitignore` | Keeps challenge inputs, credentials, generated submissions, and local artifacts out of this review repository. |

## Research connection

The papers are used as design evidence, not as algorithms to copy wholesale. Advertising-bandit work informs context, uncertainty, and constrained budget allocation, but its online-learning assumptions do not automatically fit this static, one-shot archive. Causal-advertising and geo-experiment work informs how to evaluate completed comparisons and avoid unsupported lift claims. Agent papers inform bounded tool use, observable traces, and full-workflow evaluation. A recent judge-reliability paper is why a model judge must not be the sole authority for correctness. Details and sources are in [`research papers/`](research%20papers/README.md).

The proposed improvement over a generic “LLM chooses the best ad” pattern is the combination of a provenance-bearing evidence ledger, hard feasibility gates, a Pareto view of eligible options, a decision-stability check, and targeted tests when uncertainty matters.

## Current implementation state

This repository is for independent review of the plan. It does **not** yet contain the official challenge dataset, a cloned copy of the challenge starter, a provider/API choice, a functioning agent, a completed evaluator, or `output.csv`. The official starter remains at [interviewstreet/hackerrank-orchestrate-december26](https://github.com/interviewstreet/hackerrank-orchestrate-december26). Its `AGENTS.md` and submission instructions must be followed when implementation starts.

The code scaffold documents boundaries and data contracts only. No score, benchmark result, cost report, or successful run is claimed here. The next implementation step is to obtain/use the official starter inputs, inspect their actual schemas, refine the contracts, and then implement the data/evaluation layer before connecting a model.

## Reviewer request

Please assess whether this direction is appropriate for the challenge, especially:

1. Whether the evidence-ledger and hard-gate design fits the request/report schemas.
2. Whether a deterministic constrained allocator plus one LLM planner is preferable to a learned bandit or a multi-agent system for a one-shot offline task.
3. Whether Pareto filtering and the proposed uncertainty/stability check are sound with the available outcome denominators and measurement windows.
4. Which parts should be built first, and which proposed components should be simplified or removed.
5. What model-selection and evaluator rubric would best predict the contest’s scoring.

## Sources

- [Challenge page](https://www.hackerrank.com/contests/hackerrank-orchestrate-december26/challenges/are-the-campaigns-working)
- [Official problem statement](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/problem_statement.md)
- [Official starter repository](https://github.com/interviewstreet/hackerrank-orchestrate-december26)
- [Submission requirements](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/SUBMISSION.md)

