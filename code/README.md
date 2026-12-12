# Code scaffold

This directory contains a small Python interface scaffold to make the proposed architecture concrete for review. It is **not a working campaign agent**: data loading, metric formulas, provider integration, decision logic, evaluator rules, and output serialization still need to be implemented against the official starter schemas.

The scaffold uses standard-library types and `Decimal` to keep early interfaces explicit without committing to a model SDK or large framework. Read [`docs/architecture.md`](../docs/architecture.md) and the official [`AGENTS.md`](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/AGENTS.md) before implementation.

## Planned modules

- `campaign_compass/contracts.py`: conceptual typed objects for requests, evidence, candidates, plans, and verdicts. Validate/refine these against the actual JSON field guide.
- `campaign_compass/ports.py`: dependency boundaries for the repository, planner, and evaluator.
- `campaign_compass/pipeline.py`: bounded orchestration sequence; receives a request, retrieves its evidence packet, drafts a plan, and evaluates it.
- `campaign_compass/evaluator.py`: initial hard checks for request identity, budget reconciliation, candidate eligibility/caps, and cited-source validity. It is not a complete challenge evaluator yet.
- `main.py`: future CLI entry point. It currently identifies the scaffold state and exits; it does not generate `output.csv`.

No provider credentials or challenge data belong in this repository. The official contest starter is the source of runtime inputs and output details.

