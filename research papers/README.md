# Research index

This folder contains annotated research selected to guide the Campaign Compass design. It includes seven campaign/measurement papers and seven agent/evaluation papers. Papers are organized by the concept they inform; they are not a recipe to copy algorithms without checking their assumptions against this challenge’s data.

## Folder contents

- [`campaign decision papers.md`](campaign%20decision%20papers.md): advertising budget allocation, resource constraints, causal inference, controlled geo tests, offline policy evaluation, and experiment measurement.
- [`agent papers.md`](agent%20papers.md): tool use, bounded reasoning/action loops, external verification, agent benchmarks, recent evaluation surveys, and judge reliability.
- [`coding-agent brief.md`](coding-agent%20brief.md): engineering synthesis, architecture, model-selection plan, technology choices, evaluation design, code-quality rules, and time plan.

## Central findings

1. The campaign papers describe valuable ideas in context-aware allocation and experiments. Many assume an online feedback loop or specific randomized/propensity data. The contest is a batch of offline decisions, so use context/constraints/uncertainty concepts without claiming online learning or causal guarantees that the supplied fields do not support.
2. The agent papers favor narrow tools, explicit workflow state, external verification, and task-specific evaluation. A large autonomous or multi-agent architecture is not justified without evidence that it improves this workload.
3. Use deterministic code for exact numerical and policy rules. A model judge may support semantic review but cannot be the authority for budgets, dates, eligibility, or source validity.
4. The proposed **Evidence-Constrained Pareto Planning** method is a design synthesis for this project: source-linked evidence ledger, hard feasibility gates, Pareto comparison, decision-stability check, and a grounded recommendation/test. It is not presented as an academic result.

## Recommended reading order

1. Start with contextual/combinatorial advertising allocation and constrained-bandit papers.
2. Read causal advertising/geo experiment papers before designing A/B or market comparisons.
3. Read ReAct, then τ-bench, AgentBench, and recent agent-evaluation research to design the tool loop and evaluator.
4. Read the coding-agent brief for the stage-by-stage implementation mapping.

## Primary challenge sources

- [Official problem statement](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/problem_statement.md)
- [Official starter repository README](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/README.md)
- [Official JSON field guide](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/dataset/output_json.md)
- [Official submission guide](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/SUBMISSION.md)

