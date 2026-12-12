# Agent research: what to build and how to evaluate it

Research checked: 12 December 2026. The papers below are selected for architecture, tool use, verification, and evaluation. They are not a leaderboard of models; the best agent for this task is the smallest architecture that reliably produces valid, supported campaign plans.

## Classification by agent concept

| Concept | Papers | What to take from them |
|---|---|---|
| Bounded tool use and action/observation loops | 1–2 | Have the model request a specific tool, observe typed results, and continue from an explicit state. |
| Tool-grounded verification and repair | 3 | Correct drafts from external feedback and re-run validators after every repair. |
| End-to-end agent evaluation | 4–5 | Grade rule following, tool use, decisions, and repeated-run reliability—not just prose. |
| Recent evaluation synthesis | 6 | Separate quality dimensions and measure cost and robustness as well as task success. |
| Judge validity and bias | 7 | Consistency is not enough; validate a semantic evaluator against independent judgments and bias checks. |

## Papers to read

### 1. ReAct: Synergizing Reasoning and Acting in Language Models — Yao et al., ICLR 2023

[Paper](https://arxiv.org/abs/2210.03629) · [Project page](https://react-lm.github.io/)

**Core idea.** Interleave reasoning with actions: decide what information is missing, call a tool, inspect the observation, then update the plan. Tool feedback can reduce unsupported claims and make action sequences inspectable.

**Apply it here.** Implement a short, bounded loop: parse request → retrieve brief/scope → retrieve relevant metrics/comparisons → inspect a creative only if it could change the decision → draft plan. Keep a structured state object after every call. The model should receive facts returned by tools, not a giant prompt containing every database row.

**Do not copy literally.** Do not ask the model to reveal hidden chain-of-thought or let it loop without a limit. Store observable decisions, tool calls, source IDs, and concise rationale. Cap tool calls and require a final structured response.

### 2. Toolformer: Language Models Can Teach Themselves to Use Tools — Schick et al., NeurIPS 2023

[NeurIPS paper](https://papers.neurips.cc/paper_files/paper/2023/hash/d842425e4bf79ba039352da0f658a906-Abstract-Conference.html) · [arXiv](https://arxiv.org/abs/2302.04761)

**Core idea.** A language model can learn when an external API is useful, what arguments to pass, and how to use the result.

**Apply it here.** Tool selection should be explicit and typed: `get_campaign_brief(campaign_id)`, `get_eligible_scopes(case_id)`, `get_outcomes(delivery_ids, as_of)`, `get_ab_test(test_id)`, `get_creative(ad_variant_id)`. Validate tool arguments and return compact facts with source IDs.

**Do not copy literally.** Toolformer trains a model to learn API calls; this deadline does not justify training a model. Use the conceptual separation of tool selection and tool results with the model/API already available to the team.

### 3. CRITIC: Large Language Models Can Self-Correct with Tool-Interactive Critiquing — Gou et al., ICLR 2024

[ICLR paper](https://proceedings.iclr.cc/paper_files/paper/2024/hash/fef126561bbf9d4467dbb8d27334b8fe-Abstract-Conference.html) · [arXiv](https://arxiv.org/abs/2305.11738)

**Core idea.** Improve a draft by checking it against external feedback, correcting it, and verifying again. External evidence matters more than asking the same model to “think harder.”

**Apply it here.** Generate a candidate plan, pass it through deterministic checks and evidence-support checks, then ask the model to revise only the reported defects. Examples: allocation exceeds the budget; scope is ineligible; rationale cites a report after `as_of`; comparison says “the headline caused lift” although both headline and offer changed.

**Caution.** Self-correction can introduce new errors. Re-run all validators after every repair and stop after a small number of passes. Validators, not an ungrounded model critique, decide whether hard rules pass.

### 4. AgentBench: Evaluating LLMs as Agents — Liu et al., ICLR 2024

[ICLR paper](https://proceedings.iclr.cc/paper_files/paper/2024/hash/e9df36b21ff4ee211a8b71ee8b7e9f57-Abstract-Conference.html) · [Code and benchmark](https://github.com/THUDM/AgentBench)

**Core idea.** Test an agent in interactive environments rather than scoring only a static answer. The paper identifies instruction following, long-horizon reasoning, and decision making as common failure sources.

**Apply it here.** Test behaviors across deliberately different case types, not only “does it produce a row?” Make regression cases for cutoff dates, pending outcomes, multiple scope caps, conflicting click-versus-conversion signals, invalid A/B attribution, and creative evidence. Inspect traces for whether the agent requested the right evidence.

**Caution.** The benchmark’s broad environment scores do not predict this marketing task. Build a challenge-specific evaluator from the published contract.

### 5. τ-bench: A Benchmark for Tool-Agent-User Interaction in Real-World Domains — Yao et al., ICLR 2025

[arXiv paper](https://arxiv.org/abs/2406.12045) · [code](https://github.com/sierra-research/tau-bench)

**Core idea.** Evaluate tool-using agents against domain policies and end-state correctness, and measure repeatability across multiple runs (`pass^k`). A fluent response can still be wrong if the database state violates the rules.

**Apply it here.** Check campaign outcomes and constraints in executable code. For each row, compare the allocation to the actual request budget, eligible scopes, ad/scope caps, available evidence, and output schema. Use repeated sample runs to uncover stochastic failures, and report consistency as well as average correctness.

**Caution.** Its interactive airline/retail domains are not advertising evaluation data. Borrow the evaluator design, not its score or domain assumptions.

### 6. Survey on Evaluation of LLM-based Agents — Yehudai et al., 2025

[arXiv survey](https://arxiv.org/abs/2503.16416)

**Core idea.** Agent evaluation needs multiple dimensions: tool use, planning, memory, reliability, safety, task success, and evaluation cost. Static benchmark success alone misses robustness and operational behavior.

**Apply it here.** Score separate axes: (1) contract validity, (2) correct evidence retrieval, (3) numeric/constraint correctness, (4) comparison and causal-support quality, (5) creative recommendation grounding, (6) rationale quality, and (7) cost/runtime. Keep hard-rule scores distinct from semantic reviewer scores so a polished explanation cannot hide a budget violation.

**Why it is timely.** This 2025 survey is the most recent broad paper in this short list and directly supports making a task-specific evaluator rather than trusting a general model score.

### 7. Reliability without Validity: A Systematic, Large-Scale Evaluation of LLM-as-a-Judge Models Across Agreement, Consistency, and Bias — Norman, Rivera, and Hughes, 2026 preprint

[arXiv paper](https://arxiv.org/abs/2606.19544)

**Core idea.** Evaluates many judge models across agreement, repeatability, and bias, and shows that a judge can give consistent scores while still being biased or poorly aligned with valid judgments.

**Apply it here.** Do not let an LLM judge approve a campaign plan on its own. For semantic checks, use a fixed rubric and order-neutral evidence presentation, calibrate on a human-reviewed subset, and inspect disagreements. Keep hard checks in code.

**Why it is timely.** This is a 2026 preprint and the newest paper in this set. Its main warning directly affects the contest evaluator: a stable-looking score is not proof the judge is correct.

## What “agent” means for this project

An agent is software that receives a goal, observes information through tools, chooses next steps, and returns an action or plan. It is not necessarily a website, a chatbot, a collection of autonomous agents, or an LLM alone. For this challenge, the “action” is a proposed allocation and test plan; it does not actually spend campaign money.

```text
Request row
   ↓
Orchestrator (LLM): identify goal, constraints, missing evidence
   ↓ chooses bounded tools
Data tools: brief | eligible scopes | delivery/outcome metrics | limits | A/B arms | creative
   ↓ return typed facts + source IDs + dates
Decision layer: deterministic metric calculations + constrained allocator
   ↓ candidate plan
Evaluator: schema | budget | scope/caps | cutoff | evidence | claim support
   ↓ pass or one targeted repair-and-recheck
output.csv row + trace
```

### Keep responsibilities separate

| Component | Owns | Must not do |
|---|---|---|
| Python data tools | Joins, filtering by `as_of`, count aggregation, metric math, limits, provenance | Invent a result or silently relax a client limit |
| LLM orchestrator | Determine which evidence matters, interpret the brief, compare evidence, recommend a test/creative, explain | Recalculate financial metrics from prose or fabricate citations |
| Allocator | Apply explicit eligibility, spend/fulfillment caps, objective, guardrail, and conservative support policy | Treat clicks as the objective when the client goal is orders/downloads |
| Evaluator | Recompute hard rules independently and assess claim-to-evidence support | Accept a row merely because its rationale sounds confident |
| MCP adapter (optional) | Expose existing tools over the MCP protocol or assist an upload path | Replace the decision logic, evaluator, or local Python workflow |

### Recommended minimal agent behavior

1. Parse one case into a typed `CaseContext` (campaign/case IDs, `as_of`, primary metric, guardrail, budget, request-specific test/date conditions).
2. Fetch only that case's brief, eligible scopes, relevant ad variants and deliveries, caps, and reports.
3. Filter on report publication/cutoff and measurement window. Keep “pending,” “unavailable,” and measured zero distinct.
4. Compute funnel counts/rates/costs in Python. Combine counts before rates when windows and populations are compatible; never average percentages blindly.
5. Examine completed tests. Credit a creative element only if the test isolates that element; otherwise describe the finding as a whole-ad comparison.
6. Use an explicit constrained allocation policy. Fund supported choices within all caps; leave unsupported budget unallocated. If evidence is weak or conflicting, explain what evidence/test could change the plan.
7. Ask the LLM for a schema-constrained object containing decisions and cited source IDs. Validate and serialize in code.
8. Run the evaluator. Repair only concrete failures, then validate again. Save a trace showing inputs, tool results, validator findings, and final row.

### LLM evaluator versus real evaluator

Use code for things with exact answers: row count, required column order, parseable JSON, `case_id` coverage, allocation sums, budget reconciliation, allowed scopes, caps, date cutoff, required fields, source-ID existence, and computed metric values. A model-based judge can help assess nuanced rationale or creative relevance, but it should receive the request, cited evidence, and explicit rubric; record its verdict and reasoning; and never replace hard checks. Review a sample of its disagreements manually.

## Cost and reliability under the short deadline

- Do not send every database table or media file to an LLM. Pre-filter with SQL/Python and send only decision-relevant evidence.
- Use a cheap/fast model for extraction or routine cases and reserve stronger multimodal/reasoning calls for ambiguous evidence or relevant creative inspection, if model access permits.
- Cache campaign briefs, ad metadata, creative captions, and repeatable aggregates. Cache keys must include the cutoff/report version when results can change.
- Make tool calls idempotent and traceable. Never let the model issue arbitrary SQL or file paths.
- Run the 37 worked examples first; then add edge-case tests. Run all 500 only after the parser, allocator, and evaluator are stable.
- Report actual call counts, tokens, and cost from the final generation run; do not estimate from a small sample or invent usage figures.

## MCP: use it only where it helps

MCP is a protocol for making tools available to a compatible client. It is not an agent architecture and does not make the decisions smarter. The challenge’s submission instructions offer manual upload as well as MCP-assisted upload. Keep the normal local CLI pipeline as the source of truth; an MCP adapter can wrap the same tools later without changing the reasoning or evaluator.

