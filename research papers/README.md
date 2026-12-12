# Research index

This folder contains annotated research selected to guide Campaign Compass. Eight campaign and measurement papers and seven agent and evaluation papers are available as background. The independent review added a measurement paper and changed the active engineering plan. Papers are references for assumptions and failure modes; they are not instructions to copy algorithms without checking the challenge data.

## Folder contents

- [Campaign decision papers](campaign%20decision%20papers.md): advertising allocation, causal measurement, geo experiments, offline evaluation, experiment sensitivity, and observational measurement limits.
- [Agent papers](agent%20papers.md): tool use, bounded workflows, external verification, task evaluation, and judge reliability.
- [Coding-agent brief](coding-agent%20brief.md): current engineering boundary, model and code roles, safety rules, evaluation and stage execution order.

## Current research conclusions

1. Treat the task as an offline batch of 500 decisions. Online bandits, off-policy estimators, and CUPED do not apply unless the exact assignment, logging-propensity, unit-level, and pre-period data assumptions are verified.
2. Use the 37/37 sample-allocation match as a regression baseline only. It does not cover all scored cases, including signed per-ad contribution and per-order incentive rules.
3. Keep numerical and policy calculations deterministic and auditable. Use a model to interpret unstructured evidence and explain a computed plan, with source references and explicit unknowns.
4. Do not use Evidence-Constrained Pareto Planning or an uncertainty penalty as the active allocation method. The simple rank-and-fill rule reproduces worked plans, but still needs separate, evidence-backed logic for the scored hard-case families.
5. Gordon et al. (2019) warns that commonly used observational approaches may fail to recover experimental advertising effects. This limits causal claims; it does not make valid descriptive evidence useless.
6. Apply CaMeL’s principle that untrusted retrieved text must not control trusted program flow. This is a design principle, not a claim that the full CaMeL system is implemented.
7. A model judge is optional and advisory. Agreement on repeated runs does not establish validity; calibrate against human review and check order and presentation bias.

## Recommended reading order

1. Read the challenge source and official output guide before implementing any method.
2. Read constrained allocation, then Gordon et al. and the causal and geo experiment papers to understand both decision constraints and evidence limits.
3. Read agent tool-use and evaluation papers before defining a bounded model workflow and evaluator.
4. Read the coding-agent brief and current prompts before implementation. Follow one stage at a time.

## Primary challenge sources

- [Official challenge](https://www.hackerrank.com/contests/hackerrank-orchestrate-december26/challenges/are-the-campaigns-working)
- [Official problem statement](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/problem_statement.md)
- [Official starter repository README](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/README.md)
- [Official JSON field guide](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/dataset/output_json.md)
- [Official submission guide](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/SUBMISSION.md)

