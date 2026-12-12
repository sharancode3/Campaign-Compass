# Challenge summary: Are the Campaigns Working?

This document is a detailed paraphrase for review. The [official problem statement](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/problem_statement.md) and [live challenge page](https://www.hackerrank.com/contests/hackerrank-orchestrate-december26/challenges/are-the-campaigns-working) are canonical and should be checked before implementation. The statement is not reproduced in full here. Four user-provided captures of the challenge page are indexed in [`challenge-page-evidence.md`](challenge-page-evidence.md). The full upstream starter, including its source instructions and input data, is available in the repository’s pinned `official-starter/` submodule.

## Objective

For each marketing request, recommend where the client should put its next campaign dollars. Each request is a separate decision. The plan may fund multiple eligible ad variants and scopes, split the budget, recommend a supported creative edit, or propose a future comparison. If the evidence does not support spending the entire budget, the remainder should stay unallocated, with an explanation of what evidence could change the plan.

There are 30 client campaigns, multiple ad variants per campaign, and 500 scored requests. Clients may have different qualifying outcomes (for example, fulfilled orders or qualified downloads), primary metrics, secondary limits, budgets, and deadlines. A strong decision therefore depends on the client’s actual objective and guardrail, not a universal click-through-rate ranking.

## The two systems to build

### Campaign agent

The agent needs tools to:

- retrieve the campaign brief and request-specific constraints;
- identify eligible markets, audiences, placements, and ad/scope caps;
- query delivery, funnel, primary-outcome, and secondary-metric evidence;
- examine relevant copy, image, or video details;
- inspect both arms of a completed comparison or define a proposed test;
- produce a campaign plan supported by traceable evidence.

### Evaluator

The evaluator must assess the full scored run. It should check what evidence the agent retrieved, whether comparisons support the stated claims, whether the recommendation respects client limits, and whether the output is valid. The evaluator must cover each scored case, not just a few examples.

## Data and joining logic

The starter README describes 500 scored requests and 37 worked sample requests, along with campaign briefs, CSV/SQLite reports, and local creative assets. Core relationships from the statement:

- `case_id` identifies the case scopes and request-specific evidence.
- `scope_id` identifies the scope-specific deliveries.
- `campaign_id` finds the shared client brief.
- `ad_id` joins delivery records to the ad catalog; `ad_source` distinguishes client and peer ads.
- delivery IDs connect a specific delivery to outcome and secondary reports.

Potentially relevant delivery dimensions include geography, language, age band, platform, placement, date, and device environment. Creative details may include image subjects/backgrounds, video opening/story/audio, headline, offer, and call to action. Funnel evidence may include impressions, clicks, starts, confirmed outcomes, cost per confirmed outcome, and return rate. The actual schema and measurement definitions must be inspected in the starter before implementing joins or formulas.

## Evidence and comparison rules

- Treat each request’s `as_of` as the historical evidence cutoff. A report published later cannot justify the decision.
- Keep confirmed, pending, unavailable, partial-window, and projected values distinct. A missing or pending result is not a measured zero.
- Compare both the primary objective and the secondary limit. Clicks are an intermediate signal; they are not automatically the business goal.
- For a creative A/B test, hold audience, placement, and offer fixed when attempting to isolate a creative change. If several features differ, report a whole-ad comparison and avoid crediting one element.
- For language comparisons, consider both ad-copy language and the audience’s language setting.
- Use both arms of a completed test, including how primary and secondary metrics moved and whether the result changes the recommendation.
- A proposed test should identify the arms, what varies and stays fixed, the result that would change the plan, costs for both arms and fees, and whether delivery/reporting fit the remaining budget and deadline. The specified rollout-only definition of `unallocated_budget_usd` must be followed.
- Inspect actual creative evidence where it can change funding or testing. Cite an exact copy line, image detail, or linked-video timestamp as required. Segment engagement can help choose a test; qualifying outcome evidence should drive funding.
- Peer advertising can provide ideas or benchmarks only when goal, audience, and measurement window are comparable.
- For a new creative, give enough scene/copy/headline/call-to-action detail for the client to act on, and cite the evidence motivating it.

## Output contract

The output must be a root-level `output.csv` with these exact ordered columns:

```text
case_id,allocations_json,unallocated_budget_usd,decision_metrics_json,creative_recommendations_json,comparisons_json,evidence_refs_json,rationale
```

Each `_json` cell is a JSON array of objects. Use `[]` for no entries, `null` for unknown/pending/undefined values as specified by the field guide, and numeric `0` only for a measured zero. The CSV must contain exactly one data row for each of the 500 scored requests. The [JSON field guide](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/dataset/output_json.md) is the authority for nested object fields and statuses.

## Scoring implications

The official README says evaluation considers eligible ads/placements, budget reconciliation, support for the client’s objective and secondary limit, correct metrics, creative recommendations and comparison findings, citations, rationale, and whether evidence was available by `as_of`. The evaluator should mirror those dimensions. A fluent explanation cannot compensate for an ineligible allocation, a late report, a budget error, or a claim unsupported by its cited source.

## Submission artifacts

The official submission guide requires three prepared files:

1. `code.zip`: runnable agent/evaluator/tools, prompts, dependencies/config templates, solution README, scored traces, and evaluation reports.
2. `output.csv`: generated by the code for all 500 scored requests. The challenge instructs participants not to manually patch rows.
3. `chat_transcript.zip`: append-only `log.txt` plus `agent-trace.zip` at archive root.

The code archive must include `evaluation/evaluation.md` (one verdict per scored case) and `evaluation/usage_report.md` (actual model calls, tokens, and cost for the final run). It must exclude the supplied dataset, virtual environments, caches/build artifacts, generated submissions, and secrets. Follow the current [submission guide](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/SUBMISSION.md) and [trace instructions](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/agent_trace_instructions.md) when implementing the real entry.

## Related official pages

- [Challenge prompt](https://www.hackerrank.com/contests/hackerrank-orchestrate-december26/challenges/are-the-campaigns-working)
- [Problem statement](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/problem_statement.md)
- [Starter repository](https://github.com/interviewstreet/hackerrank-orchestrate-december26)
- [Submission guide](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/SUBMISSION.md)

