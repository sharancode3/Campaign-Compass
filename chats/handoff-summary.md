# HackerRank Orchestrate conversation handoff

**Scope:** HackerRank Orchestrate December 2026 campaign-planning challenge, from initial problem understanding through the repository review handoff request. This is a reconstructed summary of the discussion, not a verbatim chat export.

## Timeline and decisions

### 1. Understand the challenge

**User intent:** Understand the “Are the Campaigns Working?” challenge before building an agent: what must be built, how the agent uses campaign data, what the evaluator checks, and what files must be submitted.

**Work completed:** The HackerRank challenge page and the public starter repository materials were reviewed. The task was summarized as 500 client decisions across 30 campaigns, with 37 sample requests/worked plans. The core output is one budget recommendation per request, grounded in campaign goals, qualifying outcomes, secondary metric limits, eligible scopes, report cutoffs, completed comparisons, and creative details when relevant. The submission also needs a full-run evaluator, `output.csv`, a runnable code archive, usage/evaluation reports, and transcript/trace artifacts.

**Key source pages:** [Challenge](https://www.hackerrank.com/contests/hackerrank-orchestrate-december26/challenges/are-the-campaigns-working), [problem statement](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/problem_statement.md), [starter README](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/README.md), [submission guide](https://github.com/interviewstreet/hackerrank-orchestrate-december26/blob/main/SUBMISSION.md).

### 2. Define what an “agent” means here

**User intent:** Clarify whether the challenge requires a website/application, a tool, or software that operates over another application.

**Decision:** Build a local Python batch program. The agent reads each request, uses functions/tools to retrieve evidence, reasons about the plan, and outputs a recommendation row. It does not operate a live advertising account or spend money. The AI model is one component; the data tools, decision code, evaluator, and output writer make up the agent system.

### 3. Research relevant concepts

**User intent:** Gather high-quality research and company practice to inform an efficient, reliable design and provide an organized handoff.

**Research completed:** Seven campaign/measurement papers and seven agent/evaluation papers were selected and organized in [`research papers/`](../research%20papers/README.md). The set covers contextual and combinatorial budget allocation, constrained allocation, causal measurement, geo tests, offline policy evaluation, experiment sensitivity, tool use, agent evaluation, tool-grounded correction, and judge reliability. Current industry design guides from Anthropic and OpenAI were also used to inform simplicity, bounded tool workflows, and trace-driven evaluation.

**Important interpretation:** Papers are design references, not code to copy wholesale. Online-bandit methods often require live decisions and feedback; this challenge asks for one-shot plans from a fixed archive. Causal estimators require appropriate experiment data. CUPED/off-policy methods should not be claimed if the dataset does not contain their required design inputs.

### 4. Connect research to the agent stages

**User intent:** Understand which concepts belong at each stage and how research affects the implementation.

**Decision:** Use narrow data tools and an evidence ledger, deterministic metric/constraint code, one LLM planner for interpretation and explanation, and an independent evaluator. The model should not calculate money, decide eligibility, or invent evidence references. Creative assets should be inspected selectively. Completed comparisons should be interpreted according to what their designs isolate.

### 5. Improve the proposed methodology and technology choices

**User intent:** Go beyond a generic agent plan; consider company practices, failure modes, architecture, model choice, code quality, and useful new ideas.

**Decision:** Propose **Evidence-Constrained Pareto Planning**, an engineering synthesis rather than a published algorithm: (1) compile each request into a typed decision spec; (2) build a source-linked evidence ledger; (3) apply hard feasibility gates; (4) compare feasible ads against goal and guardrail; (5) check whether reasonable uncertainty could flip the decision; (6) leave unsupported spend unallocated and propose a decision-changing test; (7) generate a cited plan; and (8) independently validate it.

**Technology direction:** Python, SQLite/CSV lookups, typed schemas, direct provider SDK, deterministic validation. Use one primary model initially and select it with a challenge-specific benchmark. Do not add RAG, long-term memory, multi-agent coordination, a heavy framework, or a second model unless an evaluation shows a measurable benefit. MCP is optional integration/upload support, not the decision logic.

### 6. Rust versus Python

**User intent:** Check whether Rust or a Rust/Python combination would make the system more efficient.

**Decision:** Python for the first version. Model calls and I/O are expected to dominate runtime for this 500-case workflow. A Rust extension or Rust-backed library is only worth considering if profiling demonstrates a real CPU-bound bottleneck; a hybrid adds build complexity.

### 7. Naming

**User intent:** Ask whether the agent requires a name.

**Decision:** No required agent-name field exists in the published output. “Campaign Compass” was suggested as an optional project/agent label. The required CSV columns must remain unchanged.

### 8. Project organization and repository handoff

**User intent:** Move the chat into the Hackerrank Orchestrator project, then create a professional repository so an independent person or AI can review the direction. Include a detailed README, research, code structure, and a `chats/` folder summarizing all decisions.

**Actions:** The chat was moved into the local **Hackerrank Orchestrator** project. The new public repository `sharancode3/Campaign-Compass` was checked and found empty, with push permission available for the authenticated GitHub user `sharancode3`. The review repository is being initialized with this handoff, annotated research, a problem summary, a decision log, and explicit scaffold code. The official HackerRank starter remains the canonical implementation/data source.

### 9. Official page captures and starter inclusion

**User intent:** Preserve the supplied screenshots of the live HackerRank challenge page and make the official starter codebase available alongside the review material, with clear links to the challenge and starter site.

**Decision and action:** Add all four screenshots to `docs/challenge-screenshots/` and caption them in `docs/challenge-page-evidence.md`. Include `https://www.hackerrank.com/contests/hackerrank-orchestrate-december26/challenges/are-the-campaigns-working` and the upstream GitHub link in the README. Add the official starter as a Git submodule at `official-starter/`, pinned to upstream `main` commit `44cc3a7d4938176de59dc28420d9ce95839f380a`, checked on 12 December 2026. Review docs and our scaffold remain clearly separated from upstream files. Cloning Campaign Compass with `--recurse-submodules` retrieves the starter and its dataset/media.

## User-approved direction at handoff

- Use Python for v1.
- Preserve a simple, bounded agent architecture with deterministic data/metric/constraint logic and an independent evaluator.
- Use the research to guide architecture and evaluation, but avoid unnecessary algorithms or integrations.
- Name the project/agent “Campaign Compass” if useful; naming is optional.
- Prepare this repository for read-only independent review before full implementation.
- Preserve the supplied challenge-page screenshots and include the official starter as a pinned submodule.

## Open issues for the reviewer and next implementation phase

1. Inspect the actual official starter/dataset schemas before locking the evidence model or formulas.
2. Validate the Pareto and uncertainty/stability approach against sample cases and metric definitions.
3. Choose a provider/model only after the user confirms available API access and a task-specific bake-off.
4. Implement and evaluate the full 500-case run; this repository does not claim that work is already done.
5. Capture actual development logs and tool traces in the format required by the contest.

