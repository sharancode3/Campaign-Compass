# Stage 01 — Fresh checkout and engineering foundation

## Objective

Create an isolated, reproducible implementation checkout from the official December starter, honor its instructions, establish the truthful development transcript immediately, and create only the minimal application foundation needed for later stages. Do not build campaign reasoning or produce scored output yet.

## Required reading

Read prompts/CONTEXT.md, the Stage 00 report, this prompt, and the official AGENTS.md, README.md, SUBMISSION.md, agent_trace_instructions.md, problem_statement.md, and dataset/output_json.md in the chosen fresh checkout. Recheck the challenge-specific live instructions and deadline. Resolve any Stage 00 blocker before changing files.

## Procedure

1. **Protect existing work.** Inspect the parent directory and target path. Create a new sibling checkout named Campaign-Compass-Solution from the official upstream repository with submodules initialized. If that path already exists, inspect it read-only; never overwrite or clean it. Choose a new unused path or stop and report the collision. Do not implement in the planning repository or its official-starter submodule.
2. **Pin the baseline.** Record the official upstream URL, cloned branch and commit SHA, submodule revisions, Python version, operating system, and relevant tool/provider availability. Do not update upstream after clone without recording the source and reason.
3. **Honor all starter instructions.** Confirm the starter data and templates are unchanged. Identify the required code entry point, API/call shape, output path, environment configuration, and exact artifact rules. Keep generated data, secrets, logs, caches, traces, and submission artifacts out of version control as directed.
4. **Create log.txt immediately beside the checkout’s top-level AGENTS.md.** Follow its exact UTF-8/LF, append-only format. Add the required session-start entry using real runtime metadata. Add a dated entry for this user turn. Summarize earlier planning/reviewer work only if it is available and useful; mark it as a summary, not a verbatim transcript. Never fabricate prompts, tool calls, exact timestamps, model identity, or complete history. Redact secrets and private data.
5. **Define the smallest maintainable structure.** Use the starter’s existing layout. Add only interfaces needed for settings, typed request/evidence/plan/verdict, read-only repository, agent orchestration, evaluator, writer, and CLI. Keep pure business logic separate from I/O. Do not add an agent framework or a new dependency until a measured requirement exists.
6. **Configuration and command contract.** Use environment variables for secrets and a committed example file containing placeholders only. Make a stable CLI with explicit input/output/config paths and a no-network help/info command. Fail closed when required model credentials are absent; provide a clear local validation mode that does not fabricate predictions.
7. **Record reproducibility.** Add pinned direct dependencies only when needed, a setup/run guide, ignore rules for secrets, caches, logs and generated artifacts, and a short architecture note if the starter allows it. No model call is required in this stage.
8. **Check the foundation.** Run only the setup/CLI checks named here and any required by the user; do not run an all-case agent. Inspect the full diff, verify the starter dataset is untouched, verify no secret entered Git, and confirm log.txt has a real session-start and this-turn entry with no placeholders.

## Research and design application

- Apply the bounded-tool workflow idea from ReAct as a small explicit pipeline, not an autonomous loop.
- Apply CaMeL’s untrusted-data/trusted-control separation to the module boundaries.
- Apply the coding-agent brief’s functional-core/imperative-shell approach.
- Do not implement ECPP, Pareto selection, a blanket uncertainty penalty, RAG, vector search, Rust, bandit learning, or a second model.

## Acceptance criteria

- A clean, separate official-starter checkout exists at an unused path and its exact commit is recorded.
- Official instructions and data remain intact; implementation files are in the required official code area.
- log.txt is beside AGENTS.md, append-only, UTF-8/LF, accurately records this turn, and contains no placeholders/secrets.
- The project has one documented entry point and deterministic config handling; CLI help succeeds without a model call or data mutation.
- Initial types/interfaces are narrow and typed; no campaign math or case-specific answer logic has been added.
- A clean diff and command results are reported; unresolved provider/access constraints are explicit.

## Stop condition

Stop after the foundation and requested checks. Do not add retrieval, prompt logic, metrics, allocation, media analysis, full evaluator, output.csv, package archives, or upload. Report the exact path/commit and wait for Stage 02.
