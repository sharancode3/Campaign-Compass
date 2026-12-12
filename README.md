# Campaign Compass

**Research-backed handoff for the HackerRank Orchestrate December 2026 challenge, “Are the Campaigns Working?”**

This repository records the challenge interpretation, research, design decisions, conversation handoff, and a small Python scaffold so an independent reviewer can assess the direction before full implementation.

> **Status: review-stage foundation.** This is not a finished challenge submission. The agent, data adapters, complete evaluator, model integration, scored output, and submission archives are not implemented. Files under `code/` are interfaces and examples only.

## 1. Challenge in plain language

The challenge asks us to build two related things:

1. A campaign-planning agent that reads a client request and its campaign evidence, then recommends which ads to fund, where to run them, and how to divide the remaining budget.
2. An evaluator that reviews the agent’s complete work: what evidence it retrieved, whether its reasoning and comparisons follow from that evidence, and whether its final plan respects the request’s limits.

There are 30 client campaigns, 500 scored requests, and 37 sample requests with worked plans. Each request is an independent decision with its own case ID, decision date (the `as_of` cutoff), budget, goal, qualifying outcome, and secondary metric limit. An answer may fund more than one eligible ad and scope, recommend a creative change, or propose a future comparison. If the evidence does not support spending the full amount, the remainder should stay unallocated and the rationale should say what additional evidence could change the recommendation.

The task is not “choose the ad with the most clicks.” The client may care about fulfilled orders, qualified downloads, or another defined outcome while keeping a secondary metric such as return rate or cost per outcome within a limit. Clicks and video engagement are useful funnel or creative signals; they are not automatically the client’s business result.

The complete canonical wording is available in the [official problem statement](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/problem_statement.md) and on the [HackerRank challenge page](https://www.hackerrank.com/contests/hackerrank-orchestrate-december26/challenges/are-the-campaigns-working). This README is a detailed paraphrase and reviewer guide, not a reproduction of the entire statement.

### Screenshots and official source repository

The four user-provided challenge-page screenshots are preserved in [`docs/challenge-page-evidence.md`](docs/challenge-page-evidence.md), with captions and their capture-date limitation. They document the overview, agent/evaluator requirements, input requirements, and submission/interview section.

The complete [HackerRank starter repository](https://github.com/interviewstreet/hackerrank-orchestrate-december26) is included as the `official-starter/` Git submodule, pinned to upstream commit `44cc3a7d4938176de59dc28420d9ce95839f380a` (the upstream `main` head checked on 12 December 2026). It contains the original starter, instructions, dataset, and media. Clone this repository with submodules enabled:

```bash
git clone --recurse-submodules https://github.com/sharancode3/Campaign-Compass.git
```

For an existing clone, run `git submodule update --init --recursive`. The submodule preserves the official source and identifies the exact upstream revision used for this handoff. The review notes and scaffold in this repository are separate from the official starter.

## 2. What evidence the agent must use

The official starter provides CSV, SQLite, campaign brief, and media inputs. The agent must inspect the starter’s actual schemas and JSON field guide before implementing calculations or locking its domain types.

| Input or relationship | What it is used for |
|---|---|
| `marketing_requests.csv` | The 500 scored decision requests, including case IDs, budgets, goals/limits, and decision cutoffs. |
| `sample_marketing_requests.csv` and `sample_output.csv` | 37 sample requests and worked plans for initial behavior checks. They are examples, not a substitute for full-run evaluation. |
| Campaign briefs | Shared campaign objective, audience, qualifying outcome, budget, and deadline. Join with `campaign_id`. |
| `case_scopes.sqlite` | Case-specific markets, audiences, placements, eligibility, and scope caps. Join using the case/scope identifiers. |
| `ad_limits.sqlite` | Ad-specific spend or fulfillment limits. |
| `ads.sqlite` and `media/` | Client and peer ad records, copy, creative metadata, and paths to images/videos. Delivery records join to ads by `ad_id`; `ad_source` distinguishes campaign and peer ads. |
| `delivery_report.sqlite` | Where/when/to-whom each ad ran, with impressions, engagement, and spend. Delivery IDs link the delivery to outcome reports. |
| `outcome_reports.sqlite` | Funnel and qualifying-outcome counts, publication dates, and measurement definitions. |
| `secondary_reports.sqlite` | Secondary metric values/counts, denominators, statuses, and observation windows. |
| `ab_tests.sqlite` | Completed comparison designs and the delivery records assigned to both arms. |
| `video_segment_metrics.sqlite` | Timestamp ranges and engagement counts for selected video deliveries. |

The intended lookup path is: use `case_id` for the request’s eligible scopes and case evidence; use `scope_id` for scope-specific deliveries; use `campaign_id` for the shared brief; use `ad_id` to join delivery to the ad catalog; and use the delivery ID to retrieve its outcome and secondary reports. Never let evidence from one client/request silently leak into another.

### Evidence rules that change the recommendation

- Respect each request’s `as_of` date. A report published after the decision cutoff cannot support the plan.
- Preserve the difference between a confirmed zero, pending report, unavailable value, partial measurement window, and projection. Missing or pending does not mean zero.
- Recompute rates from compatible counts and denominators. Do not average rates across incompatible populations, dates, or windows.
- Judge both the primary objective and secondary limit. Enforce eligibility, request budget, scope/ad caps, fulfillment limits, and deadline constraints.
- Treat observational performance as association, not causal lift. Prefer a relevant completed experiment when its design supports the claim.
- In a creative A/B comparison, attribute a result to one element only if that element was isolated. If headline, offer, audience, and placement all changed, describe a whole-ad comparison.
- For language comparisons, check both the ad-copy language and audience language setting.
- Use both arms of a relevant completed comparison; explain how primary and secondary metrics moved and whether the result changes the plan.
- A future test should say what changes, what stays fixed, what result would change the recommendation, expected cost for both arms and fees, and whether delivery plus reporting fit the budget and deadline. The official definition of unallocated budget uses rollout allocations alone; do not subtract proposed test spend from it.
- Use peer ads as a benchmark only when goal, audience, and measurement window are comparable. Otherwise treat them as creative inspiration, not direct proof.
- Inspect an image or video only when the detail could change funding or test design. Cite the exact copy line, image detail, or video timestamp/window that supports the recommendation. Use segment engagement to choose what to test; use qualifying outcomes to decide what to fund.
- A new-creative recommendation must give a usable brief (scene/image, headline or copy, and call to action as applicable) and cite the evidence behind the idea.

## 3. Required output and evaluation

The generated root-level `output.csv` must have exactly this header, in this order:

`case_id,allocations_json,unallocated_budget_usd,decision_metrics_json,creative_recommendations_json,comparisons_json,evidence_refs_json,rationale`

There must be exactly one row for each of the 500 scored `case_id` values. The JSON columns contain arrays of objects. They describe allocations (ad, scope, amount), decision metrics and secondary-limit checks, creative suggestions, completed findings or proposed comparisons, and source references. Follow the [official JSON field guide](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/dataset/output_json.md) for nested fields, status values, and examples. Generate every row through code; do not hand-edit individual output rows.

The evaluator must review every scored case from retrieval through decision:

- **Evidence:** correct case/brief/scope, relevant reports and creatives, valid source references, and no evidence after `as_of`.
- **Reasoning:** correct metrics and denominators; comparisons match their test design; creative claims match the cited asset; proposed tests account for cost and timing when specified.
- **Decision:** eligible ad/scope, client objective and secondary limit, caps, and budget reconciliation.
- **Format:** exact header/order, valid CSV and JSON, one row per scored case, and all required fields.

The official package has three deliverables:

| Deliverable | Required contents |
|---|---|
| `code.zip` | Runnable agent, evaluator, tools, prompts/config template, solution README, traces, and evaluation reports. Include `evaluation/evaluation.md` with one verdict per scored case and `evaluation/usage_report.md` with actual provider/model, call count, input/output/total tokens, estimated total cost, and per-request averages. |
| `output.csv` | The 500 generated campaign plans. |
| `chat_transcript.zip` | Append-only `log.txt` plus `agent-trace.zip` at the archive root, following the official transcript and trace instructions. |

Follow the official [starter README](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/README.md), [submission guide](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/SUBMISSION.md), and [trace export instructions](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/agent_trace_instructions.md). The code archive excludes the supplied dataset, virtual environments, caches/build artifacts, generated submissions, and secrets.

## 4. Proposed system

This is a local batch program, not a website and not software that operates a live advertising account. It reads the supplied files, creates one evidence-grounded plan per request, checks those plans, and writes the required output. The LLM is one bounded reasoning component inside the system; data access, calculations, allocation constraints, validation, and output generation remain explicit code.

### Proposed case flow

```text
Request → typed decision specification → case-scoped data lookup
        → source-linked evidence ledger → metric calculations
        → eligibility/limit gates → feasible allocation choices
        → bounded LLM explanation and test/creative suggestion
        → independent validator → CSV row + observable trace
```

### Evidence-Constrained Pareto Planning

**Evidence-Constrained Pareto Planning (ECPP)** is our engineering synthesis for this challenge. It is not a published algorithm and we do not claim new theoretical guarantees for it.

1. Parse the request into a typed decision specification: IDs, `as_of` cutoff, primary metric/direction, qualifying outcome, secondary metric/operator/limit, budget, deadline, eligible scopes, and relevant test/creative requests.
2. Retrieve only records linked to that case/campaign and available by the cutoff.
3. Create an evidence ledger. Each fact carries a stable source ID, publication date, metric definition, units, numerator/denominator, window, status, and comparability note.
4. Compute funnel metrics and compatible comparisons in deterministic code. Keep incompatible windows/populations separate.
5. Apply hard gates for eligibility, request budget, ad/scope/fulfillment limits, and the client’s secondary limit. Record why a candidate was excluded.
6. Compare feasible choices on the primary goal and guardrail. Show non-dominated choices rather than blending unlike units into an arbitrary score. A margin to a hard limit can indicate robustness, but does not replace the client’s primary goal.
7. Check whether plausible uncertainty, pending reports, or partial windows could change the preferred option. Use statistical intervals only when the data and assumptions support them; otherwise show a transparent sensitivity scenario.
8. If the evidence is weak or the preferred action is fragile, allocate conservatively and propose a future test only when its result could change the plan.
9. Give the model a compact evidence packet and feasible choices. Ask it for a structured, cited plan and explanation. It must not invent source IDs, metrics, caps, or causal claims.
10. Run independent deterministic checks. If a hard check fails, allow at most one targeted repair and validate the corrected plan again.

### Research-to-design map

| Research area | How it informs this system | Limits we will respect |
|---|---|---|
| Contextual and constrained allocation | Compare ad/scope choices using campaign context, objective, uncertainty, and budget/cap constraints. | Most bandit results assume an online feedback loop. This challenge is a static batch; do not claim online-learning guarantees. |
| Causal advertising and geo experiments | Distinguish lift from correlation, interpret completed tests correctly, and design a useful follow-up test. | Aggregated historical reports or two different regions alone do not establish causality. |
| Offline policy evaluation and CUPED | Check experiment assignment, pre-period data, variance, and windows before claiming policy value or adjusted significance. | These methods require randomization/propensities or unit-linked pre-period data that may not exist in the provided schema. |
| Tool-use agents and external correction | Use narrow typed tools, short bounded actions/observations, stateful traces, and validator-guided repair. | Do not train a model or use open-ended autonomous loops for this deadline. |
| Agent evaluation and judge validity | Evaluate complete task workflows and calibrate semantic review against human checks; keep exact rules in executable code. | A repeatable LLM judge can still be biased or wrong; it is not the authority for arithmetic, dates, or eligibility. |

## 5. Research selected and how each paper is used

Papers are references for design decisions, not code to copy wholesale. Full annotations, caveats, and links are in `research papers/`.

### Campaign allocation, causal evidence, and experiments

| Paper | Design use |
|---|---|
| Han and Gabor, [Contextual Bandits for Advertising Budget Allocation](https://www.adkdd.org/papers/contextual-bandits-for-advertising-budget-allocation/2020), AdKDD 2020 | Campaign context and uncertainty matter; historical averages do not prove marginal returns. Borrow the framing, not online Thompson Sampling. |
| Ge et al., [Multi-Task Combinatorial Bandits for Budget Allocation](https://arxiv.org/abs/2409.00561), 2024 preprint | Budget splits are combinations of choices; transfer evidence only across meaningfully similar goals/audiences/placements. |
| Agrawal and Devanur, [Linear Contextual Bandits with Knapsacks](https://proceedings.neurips.cc/paper/2016/hash/f3144cefe89a60d6a1afaf7859c5076b-Abstract.html), NeurIPS 2016 | Separate the primary reward from resource limits and guardrails; enforce feasibility before ranking. The online assumptions do not directly transfer. |
| Waisman, Nair, and Carrion, [Online Causal Inference for Advertising in Real-Time Bidding Auctions](https://pubsonline.informs.org/doi/10.1287/mksc.2022.0406), Marketing Science 2023 | Exposure can be confounded; do not claim that observed conversions were caused by the ad without a supporting design. |
| Barajas, Zida, and Bay, [Advertising Incrementality Measurement using Controlled Geo-Experiments](https://www.adkdd.org/papers/advertising-incrementality-measurement-using-controlled-geo-experiments%3A-the-universal-app-campaign-case-study/2020), AdKDD 2020 | Make test/control markets and measurement choices explicit; two different markets are not automatically an experiment. |
| Li et al., [Unbiased Offline Evaluation of Contextual-bandit-based News Article Recommendation Algorithms](https://arxiv.org/abs/1003.5956), SIGIR 2011 | Offline policy evaluation needs a suitable randomized logging policy and propensities; do not promise unbiased evaluation if the data lacks them. |
| Deng et al., [Improving the Sensitivity of Online Controlled Experiments by Utilizing Pre-Experiment Data](https://doi.org/10.1145/2433396.2433413), WSDM 2013 | CUPED-style variance reduction requires suitable unit-level pre-experiment measurements; preserve uncertainty and windows otherwise. |

### Agents, tool use, and evaluation

| Paper | Design use |
|---|---|
| Yao et al., [ReAct: Synergizing Reasoning and Acting in Language Models](https://arxiv.org/abs/2210.03629), ICLR 2023 | A short tool/observation loop can gather missing decision evidence. Log actions and observations, not hidden chain-of-thought. |
| Schick et al., [Toolformer: Language Models Can Teach Themselves to Use Tools](https://arxiv.org/abs/2302.04761), NeurIPS 2023 | Keep tool names, arguments, and return types explicit. Use ordinary typed tools; model training is out of scope. |
| Gou et al., [CRITIC: Large Language Models Can Self-Correct with Tool-Interactive Critiquing](https://arxiv.org/abs/2305.11738), ICLR 2024 | Use external validator feedback for a bounded repair attempt and rerun the checks. Do not treat self-critique alone as proof. |
| Liu et al., [AgentBench: Evaluating LLMs as Agents](https://proceedings.iclr.cc/paper_files/paper/2024/hash/e9df36b21ff4ee211a8b71ee8b7e9f57-Abstract-Conference.html), ICLR 2024 | Evaluate tool use and task completion, not prose alone; adapt to this challenge’s requests and constraints. |
| Yao et al., [τ-bench: A Benchmark for Tool-Agent-User Interaction in Real-World Domains](https://arxiv.org/abs/2406.12045), ICLR 2025 | Treat tool workflows and repeatability as part of evaluation; use task-specific cases rather than generic agent scores. |
| Yehudai et al., [Survey on Evaluation of LLM-based Agents](https://arxiv.org/abs/2503.16416), 2025 | Measure distinct dimensions such as task success, tool correctness, robustness, latency, and cost. |
| Norman, Rivera, and Hughes, [Reliability without Validity: A Systematic, Large-Scale Evaluation of LLM-as-a-Judge Models Across Agreement, Consistency, and Bias](https://arxiv.org/abs/2606.19544), 2026 preprint | Judge agreement does not establish validity; keep hard checks in code and calibrate semantic judging independently. |

Industry implementation guidance from [Anthropic](https://www.anthropic.com/research/building-effective-agents) and [OpenAI](https://openai.com/business/guides-and-resources/a-practical-guide-to-building-ai-agents/) supports beginning with a simple workflow, narrow tools, and evaluation-driven complexity. Those guides inform engineering practice; they are not academic papers or proof that this design will score well.

## 6. Decisions made so far

| Decision | Why | What would change it |
|---|---|---|
| Use Python for v1. | The work is structured data access, model/API latency, metrics, and validation. Python matches the starter and keeps iteration quick. | Profile a real end-to-end run and identify a CPU-bound bottleneck. |
| Do not build a Rust/Python hybrid initially. | Rust adds a build and interface boundary; it is not expected to help when model/I/O dominate. | A measured bottleneck with a clear end-to-end gain and enough time to validate the extension. |
| Start with one primary model. | Multiple models add cost, latency, disagreement, and evaluation burden. | A benchmark proves a second model improves a specific hard route enough to justify its cost. |
| Put hard rules and arithmetic in code. | Budgets, eligibility, dates, metrics, and schema validity must be reproducible and exact. | No change expected for exact checks. |
| Use CSV/SQLite keyed lookups instead of vector search by default. | Inputs are structured with case, campaign, ad, scope, and delivery IDs. | Actual schema inspection reveals material unstructured retrieval needs. |
| Inspect visuals selectively. | Vision is useful when a specific creative detail can change spend/test decisions. | The case requires it; always ground the claim in the cited asset/segment. |
| Keep MCP optional and outside core decision logic. | The normal local submission should work first; MCP is an integration/submission option. | Current official instructions or a validated workflow require more. |
| Call the method ECPP, an engineering synthesis. | It summarizes the evidence-ledger, hard-gate, Pareto, and stability-check proposal. | Rename or simplify after reviewer feedback and schema/sample validation. |
| “Campaign Compass” is an optional project/agent label. | The published output schema has no agent-name field. | User preference; it does not alter the required challenge fields. |
| The earlier timebox assumed 22 hours plus a one-hour buffer. | That was the planning window discussed before repository handoff. | Re-check the live contest clock before scheduling implementation; it is not a current deadline claim. |

More detailed rationale and unresolved assumptions are in `docs/decision-log.md`. The method and component boundaries are in `docs/architecture.md`.

## 7. Repository contents

| Path | What a reviewer should find |
|---|---|
| `docs/problem-statement-summary.md` | Detailed challenge paraphrase, joins, evidence rules, output contract, scoring implications, and package requirements. |
| `docs/architecture.md` | Case-flow diagram, component boundaries, ECPP steps, efficiency controls, and evaluation design. |
| `docs/decision-log.md` | Accepted choices, assumptions, and questions still requiring schema or reviewer confirmation. |
| `docs/challenge-page-evidence.md` and `docs/challenge-screenshots/` | Four supplied challenge-page screenshots with captions and source link. |
| `official-starter/` | Pinned submodule containing the official HackerRank starter repository and dataset. |
| `.gitmodules` | Declares the official starter submodule source. |
| `research papers/README.md` | Research reading order and cross-paper synthesis. |
| `research papers/campaign decision papers.md` | Seven allocation/causality/experiment papers with use cases and limitations. |
| `research papers/agent papers.md` | Seven agent/tool/evaluation papers with application guidance and limitations. |
| `research papers/coding-agent brief.md` | Detailed implementation sequence, model bake-off, stack, code-quality contract, evaluator plan, and original timebox. |
| `chats/README.md` | Scope of the conversation record and the distinction between user decisions and official contest instructions. |
| `chats/handoff-summary.md` | Chronological summary from challenge verification through research, Python/Rust, model/MCP, agent name, and repository decisions. It is a summary, not a verbatim chat export. |
| `code/main.py` | Explicit placeholder CLI; running it only reports that the scaffold is not a solution. |
| `code/campaign_compass/contracts.py` | Conceptual types for requests, evidence, candidate choices, plans, and evaluation findings; refine after schema inspection. |
| `code/campaign_compass/ports.py` | Protocol boundaries for data access, planner, and evaluator implementations. |
| `code/campaign_compass/pipeline.py` | Minimal orchestration boundary for one case, with injected dependencies. |
| `code/campaign_compass/evaluator.py` | Initial deterministic checks; incomplete and not the contest evaluator. |
| `.gitignore` | Excludes local challenge data, generated submissions, environments, caches, and credentials. |

## 8. What is implemented and what is not

**Present:** challenge summary, annotated research, rationale linking papers to design, decision log, reviewer questions, conversation handoff, repository map, and a deliberately small Python interface scaffold.

**Available as a pinned source:** the complete official starter, instructions, dataset, and media are linked at `official-starter/`. A normal clone must initialize submodules before those files appear locally. The official starter’s `code/main.py` is currently blank.

**Not yet implemented in our solution:** finalized schema contracts, data loaders/joins, metric implementation, allocation algorithm, model/provider/API selection, vision integration, complete evaluator, unit/regression tests, 500-row `output.csv`, evaluation and usage reports, and the required submission archives. The root `code/` directory is still an architectural scaffold, not the contest solution.

No benchmark, score, run, model cost, or contest success is claimed. A reviewer should treat the code as architectural scaffolding. When implementation starts, use the official [starter repository](https://github.com/interviewstreet/hackerrank-orchestrate-december26) as the source of truth, preserve its inputs/templates, follow its `AGENTS.md` instructions, inspect the SQLite schemas and JSON field guide, then update these conceptual types from actual data.

## 9. First implementation steps after review

1. Clone/open the official starter and read its local instructions, submission rules, transcript format, and schema guide.
2. Inspect every request, brief, SQLite table, sample output, and media reference; write down keys, units, dates, denominators, statuses, and caps.
3. Build the read-only data repository and deterministic metrics first; verify joins and `as_of` behavior against sample cases.
4. Implement the exact output writer, hard constraints, and baseline evaluator before model integration.
5. Compare the deterministic baseline with worked samples and a small stress-case matrix; document mismatches rather than hardcoding sample answers.
6. Run a provider/model bake-off on representative requests using a fixed rubric for evidence correctness, tool selection, structured-output validity, repeatability, latency, and cost. Use only the provider credentials available to the team.
7. Add one bounded planner to cases where judgment helps; allow limited validator-guided repair. Add visual analysis only for decision-relevant assets.
8. Evaluate all 500 outputs, record actual usage/cost and failure categories, fix systemic issues in code, regenerate the output, and package only after full contract checks pass.
9. Revisit the plan using reviewer feedback and measured results. Add a second model, Rust component, RAG, multi-agent workflow, or MCP adapter only when a specific measured need justifies it.

## 10. Questions for the independent reviewer

Please challenge the plan rather than assume it is correct:

1. Does the proposed evidence ledger preserve all facts required by the actual source schemas and output JSON?
2. Is a deterministic constraint-aware allocator plus one LLM planner the right baseline for these one-shot offline requests?
3. Is Pareto filtering useful when some limits are hard pass/fail thresholds, and how should the allocator choose among non-dominated candidates without inventing weights?
4. What uncertainty method is valid for the provided counts, denominators, assignment design, and partial windows?
5. Which sample cases best expose failure modes, and what should count as a correct answer beyond matching the worked sample?
6. What model-evaluation rubric best predicts contest quality per dollar and per unit time?
7. Which parts of ECPP should be simplified, removed, or validated before coding?

## Official sources

- [HackerRank challenge](https://www.hackerrank.com/contests/hackerrank-orchestrate-december26/challenges/are-the-campaigns-working)
- [Official problem statement](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/problem_statement.md)
- [Official starter repository and README](https://github.com/interviewstreet/hackerrank-orchestrate-december26)
- [Pinned upstream starter revision](https://github.com/interviewstreet/hackerrank-orchestrate-december26/tree/44cc3a7d4938176de59dc28420d9ce95839f380a)
- [Official JSON output guide](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/dataset/output_json.md)
- [Official submission guide](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/SUBMISSION.md)
- [Official transcript instructions](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/AGENTS.md)
- [Official agent-trace export guide](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/agent_trace_instructions.md)


