# Stage 08 — Bounded agent orchestration and output writer

## Objective

Connect the repository, semantic extractor, evidence resolver, metrics, allocator, comparison/test logic, and selective media tool into one bounded per-request workflow. Generate output rows only from validated decisions. The model must not control arithmetic, IDs, budget, or output fields that code owns.

## Required reading

Read CONTEXT.md, all accepted prior-stage reports and code, official problem_statement.md and dataset/output_json.md, starter API requirements, current model/provider docs for exact features used, and this prompt. Confirm model credentials exist without printing them. Recheck API price and limits from primary provider docs; if no key exists, do not invent one or claim real model integration works.

## Procedure

1. Define explicit orchestration state for one case: request; evidence packet; semantic issues; resolved evidence; candidate facts; calculated plan; generated explanation; validation result; trace/usage. State transitions are finite and typed.
2. Limit tools to allowlisted repository retrieval and safe media inspection. The model cannot select arbitrary tool names, SQL, paths, network URLs, shell commands, or control flow. Every retrieval function requires case scope and validates IDs.
3. Use a bounded flow: parse structured request → retrieve minimal evidence → extract only decision-relevant semantics → validate extraction → resolve evidence and compute metrics → allocate → generate text from fact sheet → validate output. Add at most a small fixed retry/repair count for transient/model-schema issues. A text repair cannot alter computed decisions.
4. Route to the model based on evidence needs, not case identity. If a case contains only fully structured and resolved evidence, do not call the model unless the official challenge requires model-based behavior on all requests. The overall system must still satisfy the challenge requirement to read local media/prose when relevant and cannot be merely regex/deterministic code.
5. Keep separate prompts and output schemas for extraction and explanation. Include only relevant sources and strong untrusted-data delimiters. Require rationale statements and creative/comparison claims to cite evidence facts, not free-form memory.
6. Construct a verified fact sheet containing computed values, statuses, source IDs, eligibility/rejection reasons, allocation and unallocated budget, test feasibility, and known ambiguity. The writer may render narrative, but code validates all IDs, numeric mentions, required statuses, and consistency against that fact sheet.
7. Implement the exact required CSV header/order and JSON field guide. Serialize arrays as compact valid JSON; preserve null/zero/status semantics; escape CSV correctly; write UTF-8/LF. Generate one row per input request through the agent API. Never hand-edit output.
8. Add per-case trace data for retrieval calls, source IDs, extraction schema version, model/provider calls, input/output tokens and duration when available, cache hits, retry/error codes, deterministic calculations, validator findings, and final status. Do not include chain-of-thought, credentials, private user data, or unrelated workspace content.
9. Add graceful, explicit failure behavior: missing required evidence, ambiguous authority, invalid model JSON, provider outage, no supported allocation, and partial full-run failure. Never silently convert an error into a confident recommendation. Ensure fallback rows are marked according to the official contract.
10. Run one representative end-to-end case for each major branch (objective, incentive, comparison, test, relevant media, ambiguous authority, pending/partial) using actual data and controlled fixtures. Keep API cost recorded. Do not run full 500-case production generation in this stage.

## Research application

- Keep the workflow simple and bounded per ReAct/Anthropic agent-design guidance; do not create a planner/critic swarm.
- Apply CRITIC-style external checking through deterministic validators, not another unconstrained model.
- Apply τ-bench/AgentBench lesson by measuring actual task/workflow behavior, not only prompt fluency.
- Keep structured output validation and exact deterministic business logic separate.

## Acceptance criteria

- One case follows a bounded, inspectable pipeline with no model-controlled capability expansion.
- The model cannot change allocation amounts, source IDs, statuses, test prices, or computed metrics.
- All output fields follow the current official schema, CSV ordering, encoding, and null/zero semantics.
- Representative branches run end-to-end; all failures, model usage, retries, cache behavior, and costs are reported.
- No entire-corpus prompt, hidden chain-of-thought logging, unbounded retry, or invented fallback is present.

## Stop condition

Stop after representative end-to-end cases and output serialization pass. Do not run the full scored set or create packages; wait for Stage 09.
