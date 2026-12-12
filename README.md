# Campaign Compass

**Research and implementation handoff for HackerRank Orchestrate, December 2026: “Are the Campaigns Working?”**

**Current status:** Planning has been revised after an independent review and read-only verification against the pinned official starter. The campaign agent is not implemented. The current decision record is in [docs/review-decision.md](docs/review-decision.md); [docs/architecture.md](docs/architecture.md) and [docs/decision-log.md](docs/decision-log.md) reflect the current design.

## Challenge in brief

Build a campaign-planning agent that reads each marketing request and its campaign evidence, then recommends which ads to fund, where to run them, how to split the budget, and when to propose a creative change or test. It must preserve unsupported budget, respect each client’s qualifying outcome and secondary limit, use evidence available at the request’s as_of date, and explain its recommendations with traceable evidence.

The challenge also requires an evaluator covering the full workflow. The supplied output contract requires one CSV row for each of 500 scored requests, structured JSON arrays for allocations, metrics, creative recommendations, comparisons and evidence references, plus a rationale. The official challenge page and starter are authoritative:

- [Are the Campaigns Working?](https://www.hackerrank.com/contests/hackerrank-orchestrate-december26/challenges/are-the-campaigns-working)
- [Official problem statement](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/problem_statement.md)
- [Official starter repository](https://github.com/interviewstreet/hackerrank-orchestrate-december26)

The original user-provided page captures are in [docs/challenge-page-evidence.md](docs/challenge-page-evidence.md). In particular, screenshot 03 says to read the provided CSV and local media, include an evaluation workflow, avoid hardcoded labels or file-specific answers, and avoid a solution that is only deterministic or regex-based code.

## Data and joins

The official inputs are in the pinned starter under dataset/. Read the actual schemas before coding; this table summarizes the file families and their role.

| Input | Role |
|---|---|
| marketing_requests.csv | 500 scored request rows with case IDs, decision cutoffs, objectives, constraints, and budgets. |
| sample_marketing_requests.csv and sample_output.csv | 37 worked request/output examples for regression and format checks, not the full evaluation set. |
| campaign_briefs/*.md | Shared campaign goals, target, qualifying outcome, business constraints, and timing. |
| case_scopes.sqlite | Case-specific eligible markets, audiences, channels/placements, and scope limits. |
| ads.sqlite and media/ | Client and peer ad metadata/copy plus local image/video/carousel assets. |
| delivery_report.sqlite | Delivery, spend, market/audience/placement, and related identifiers. |
| outcome_reports.sqlite and secondary_reports.sqlite | Qualifying outcomes and guardrail metrics, definitions, status, date, and measurement windows. |
| ad_limits.sqlite | Ad-specific dollar, fulfillment, approval, and effective-date limits. |
| ab_tests.sqlite | Completed comparison design, two arms, and linked delivery records. |
| video_segment_metrics.sqlite | Timestamped video delivery/engagement observations for relevant creative analysis. |

Use case_id to find case scopes, scope_id to connect scoped delivery evidence, campaign_id to read the shared brief, ad_id to join delivery to the ad catalog, delivery IDs to find outcome/secondary reports, and comparison/arm IDs to find test assignments. Treat actual schema keys as authoritative. Enforce case boundaries on every lookup.

## Output and evaluation contract

The output CSV has exactly one data row for every scored case and this exact header/order:

case_id,allocations_json,unallocated_budget_usd,decision_metrics_json,creative_recommendations_json,comparisons_json,evidence_refs_json,rationale

Each JSON column is a JSON array of objects. Follow the official JSON field guide for nested keys and exact null/zero behavior. Preserve confirmed, pending, unavailable, partial_window, and projected statuses. A confirmed zero is numeric zero; missing, pending, or unavailable is not silently converted to zero. Generate rows only through code; do not hand-patch output.csv.

The official submission has three separate uploads: code.zip, output.csv, and chat_transcript.zip. code.zip contains runnable code, evaluator, dependency/config instructions, per-case evaluation verdicts, scored agent traces, and the full-run usage/cost report. chat_transcript.zip contains log.txt and agent-trace.zip at its root. The starter instructions govern exclusions, encoding, sizes, names, and local paths. See [docs/problem-statement-summary.md](docs/problem-statement-summary.md) for the fuller paraphrase and [official SUBMISSION.md](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/SUBMISSION.md) for the current exact packaging contract.

## Independent review: decisions now in force

The reviewer’s report and probe were checked against the pinned official data. The probe was run read-only and matched the 37 sample allocations exactly. This is a useful regression baseline, not proof that its policy works for every scored request.

Important verified facts:

- 248 scored cases have ad-level limits, compared with 7 samples.
- 136 scored cases contain repeated outcome snapshots, compared with none in samples.
- 64 scored cases have reports published after as_of; 74 have ad-limit records reported after as_of; 68 ad-limit rows take effect after the decision deadline.
- 23 secondary-metric names appear in scored requests but not in sample requests.
- There are 98 completed comparison IDs. Every supplied comparison has exactly two arm IDs. Fourteen arms span multiple delivery records. The independent review’s claim of 14 three-arm comparisons was incorrect.
- Ten scored net-value requests specify a per-order incentive and explicitly define how to calculate contribution. They need approved, per-ad signed contribution terms; their outcome_value_usd field is blank. The sample probe cannot calculate these cases correctly.

Read [docs/review-decision.md](docs/review-decision.md) for the complete verification notes, evidence rules, resolved corrections, and remaining checks.

## Current design

Use a bounded hybrid agent:

1. Python retrieves case-scoped evidence through read-only CSV/SQLite and media functions.
2. A model interprets decision-changing prose in measurement definitions, limit reasons, request questions, test descriptions, and relevant creative assets. It returns typed, source-linked values and explicit unknowns.
3. Deterministic code applies cutoffs and statuses, calculates metrics and money, enforces eligibility and caps, allocates budget, computes test costs, and serializes the required output.
4. The model writes the rationale and semantic recommendations from a verified fact sheet. It cannot invent IDs or change amounts.
5. An independent evaluator checks every output row and produces the required verdicts, reports, and traces.

The earlier Evidence-Constrained Pareto Planning proposal is retired. Pareto filtering is not part of the active allocation design. The sample-compatible rank-and-fill policy is a starting baseline only. Keep the required confirmed, pending, unavailable, partial_window, and projected statuses; do not turn statistical intervals into an unverified allocation gate.

For incentive net-value requests, the explicit question rules take priority: project whole qualifying outcomes using the reservation price and historical outcome-per-dollar rate; apply the approved signed contribution per qualifying order and the per-order incentive; subtract the reservation price; choose at most one full-budget alternative; fund only a positive net-value option that passes the secondary constraint.

## Research decisions

Research guides design choices; papers are not algorithms to copy without checking assumptions.

| Research | Application |
|---|---|
| Gordon et al. (2019), advertising measurement against 15 field experiments | Treat observational differences as descriptive evidence, not causal lift. Prefer a relevant, well-designed completed experiment for causal claims. |
| CaMeL (2025 preprint), prompt injection defense by design | Keep trusted program control separate from untrusted request, brief, report, ad-copy, OCR, and transcript text. Apply the principle without claiming the full CaMeL implementation. |
| CRITIC and τ-bench | Use bounded external validation and evaluate tool/evidence workflows, not prose alone. |
| Reliability without Validity (2026 preprint) | If an LLM judge is used, calibrate against humans and test order effects; the judge is advisory and never replaces hard checks. |
| Bandit, offline policy evaluation, CUPED, and geo-experiment papers | Use as background only where their assumptions fit. This task is a one-shot batch; the supplied database does not document propensities or unit-level pre-period data. |

Bibliographic notes: Waisman et al. was published online in 2024 and appears in Marketing Science 44(1), 176–195 (2025). The official AdKDD page lists “Tom Zida”; verify the original PDF before changing it to the reviewer’s suggested “Zidar.” Li et al.’s offline evaluation paper is WSDM 2011, not SIGIR. Detailed annotations are under [research papers](research%20papers/README.md).

## Repository map

| Path | Purpose |
|---|---|
| docs/review-decision.md | Verified review findings, final planning decisions, corrections, and remaining checks. |
| prompts/README.md and prompts/CONTEXT.md | Stage index and full coding-agent context. |
| prompts/stage-00 through stage-10 | Executable, bounded prompts for read-only audit, implementation, validation, packaging, and interview readiness. |
| docs/architecture.md | Current model/code boundaries, evidence policy, allocation approach, security, and evaluation. |
| docs/decision-log.md | Accepted decisions and the evidence behind them. |
| docs/problem-statement-summary.md | Detailed paraphrase of the challenge, data joins, output contract, and submission artifacts. |
| docs/challenge-page-evidence.md | Captions and limitations for the original challenge screenshots. |
| docs/challenge-screenshots/ | Four user-supplied captures of the challenge page. |
| official-starter/ | Pinned official HackerRank repository as a submodule; read its local instructions before implementation. |
| research papers/campaign decision papers.md | Campaign allocation, measurement, causal evidence, and experiment references. |
| research papers/agent papers.md | Agent architecture, tools, security, and evaluation references. |
| research papers/coding-agent brief.md | Current implementation requirements and engineering contract. |
| chats/handoff-summary.md | Chronological planning summary; not a verbatim conversation export. |
| code/ | Architectural scaffold only; not a working agent or submission. |

The official starter is pinned as a submodule. For a contest submission, create a fresh clone of the official starter and implement there; do not implement inside the submodule or turn this planning repository into the submission checkout.

## Implementation principles

- Start with the exact output schema, the data reader, a verified sample regression, and a hard validator.
- Produce an early all-request fallback, then add the model interpretation and creative work required by the challenge.
- Interpret snapshot authority and effective limits from source wording plus dates; never use “latest wins” blindly.
- Keep calculations pure, typed, currency-safe, reproducible, and separate from model calls.
- Treat all retrieved text and media-derived text as untrusted. Do not give the model arbitrary SQL, shell, path, or control-flow authority.
- Cache by prompt version, model ID, and source hash. Bound retries and record actual usage.
- Inspect creative assets when they could change spend or test decisions. Validate each cited image/video detail and timestamp.
- Evaluate all 500 rows with hard checks; hand-review a diverse set of high-risk cases.
- Do not spend time on Rust, RAG, multi-agent orchestration, a generic LLM-judge pipeline, or a model tournament unless a measured, challenge-specific need justifies it.
- No paper or architecture guarantees a win. Improve correctness, evidence support, safe behavior, runtime, code quality, and interview readiness, then report the actual limits honestly.

## Submission and time

The official starter defines the three upload artifacts: code.zip, output.csv, and chat_transcript.zip. It also requires an append-only log.txt and agent-trace.zip. Use the official starter’s AGENTS.md, SUBMISSION.md, and agent_trace_instructions.md for exact paths and contents. Do not manually patch output rows, include data files or secrets in code.zip, or submit without the user’s explicit confirmation.

The [official HackerRank Orchestrate event page](https://www.hackerrank.com/hackerrank-orchestrate-december26) and [HackerRank help article](https://help.hackerrank.com/articles/3728112689-hackerrank-orchestrate) list the challenge close as 12:30 UTC (18:00 IST) on 13 December 2026, with the AI interview closing at 13:30 UTC (19:00 IST). The challenge-specific live page could not be opened through the research browser; confirm its authenticated countdown directly before scheduling or submitting. At the 21:45 IST verification checkpoint on 12 December, a 16:30 IST submission target on 13 December left about 18 hours 45 minutes. The original 20-hour build plus one-hour buffer plan no longer fits. Protect at least 90 minutes before close for the final run, upload review, and interview start.

## Current implementation state

This repository contains research, planning, conversation summaries, and an architectural scaffold. It does not contain a working data adapter, allocator, model integration, full evaluator, generated 500-row output, usage report, traces, or submission archives. Do not describe it as a completed agent.

The ordered coding-agent prompt suite is available under [prompts/](prompts/README.md). It includes a detailed [context](prompts/CONTEXT.md), a strictly read-only [Stage 00 audit](prompts/stage-00-repository-and-evidence-audit.md), and Stages 01–10 with bounded goals, required source material, procedures, research applications, acceptance criteria, and stop conditions. Execute one stage at a time only after the user supplies its prompt. Stage 10 prepares local artifacts and interview notes but does not upload or final-submit.





