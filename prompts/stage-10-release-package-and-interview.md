# Stage 10 — Release candidate, package verification, and interview readiness

## Objective

Prepare a clean, reproducible release candidate that satisfies the current official artifact contract and can be defended truthfully in the AI interview. This stage may build and inspect local artifacts. It must not upload or final-submit to HackerRank.

## Required reading

Read CONTEXT.md, every accepted stage report, current official AGENTS.md, SUBMISSION.md, agent_trace_instructions.md, output_json.md, the live challenge-specific page/countdown, and this prompt. Recheck the current deadline and interview close in Asia/Kolkata time. The authenticated challenge page controls over saved timing notes. Confirm the user’s available provider/model limits and whether the required interview can still be completed before the official close.

## Release gate

Do not package a candidate while any required hard evaluator check fails, any of the 500 outputs is missing/duplicate, any high-risk case is unresolved without explicit safe fallback, or the run used to create output.csv lacks a complete truthful usage/evaluation record. If time makes a full solution impossible, produce the best honest release candidate from verified artifacts, document failures and fallback behavior, and do not claim readiness.

## Procedure

1. Freeze and record the exact solution commit/revision, starter/submodule commit, input hashes, configuration names (not secret values), model/provider/version, prompts/schema versions, run command, current time, and live deadlines.
2. Perform the final clean run using the documented command. Generate output.csv only through the agent API. Immediately run the independent evaluator against that exact CSV and exact data/model run. Do not alter a row after generation. If any code change occurs, regenerate output and reports.
3. Confirm CSV record count and case set by parsing CSV, not counting lines. Verify exact header/order, UTF-8/LF, one row per scored case, valid JSON arrays and required fields, status semantics, references, source dates, caps, allocation totals, unallocated budget, comparison/test values, and no unsupported rationale numbers.
4. Verify evaluation/evaluation.md has one honest verdict for every scored case and evaluation/usage_report.md reports actual measured calls, model/provider, token counts where supplied, pricing source/date, estimated and/or billed cost clearly labeled, runtime, cache, retries, failures, and fallback rows.
5. Complete the official append-only log.txt. Ensure the initial session-start entry exists and every coding/user turn is represented according to AGENTS.md. Include the actual prior planning/reviewer decisions if available. Mark reconstructed summaries, omissions, and redactions explicitly. Do not fabricate complete transcripts or say a trace exists if it does not.
6. Follow agent_trace_instructions.md to stage only relevant challenge sessions. Inspect every export for secrets, private data, unrelated conversations, and corruption. Keep original structured session files where available. If only this tool’s readable conversation export is available, note that limitation. Do not copy application credential/settings folders.
7. Create code.zip from a clean staging directory containing runnable solution source, dependency declarations/locks, runtime prompt templates, safe configuration example, reproduction README, required evaluator reports and scored traces. Exclude supplied data/media, .git, virtual environments, caches, outputs, secrets, scratch work, and unrelated files as the official guide requires. Do not include nested archives unless the official contract explicitly requires them.
8. Create chat_transcript.zip with exactly log.txt and agent-trace.zip at its root. Create output.csv separately. Follow current official maximum file size and naming requirements from the live page.
9. Inspect archive member lists; test archive integrity; extract each archive into a new clean temporary folder and verify file layout, README run command, and inner files. Do not recursively delete or overwrite a non-task-created folder. Record archive SHA-256, file size, and verification result.
10. Prepare a concise AI interview brief from implemented code and observed output: end-to-end architecture, why deterministic code owns the money, how semantic model work is bounded, source authority/cutoffs, untrusted prompt-injection boundary, key tradeoffs, tests and actual results, failure behavior, costs/latency, and the limitations or unresolved cases. Rehearse likely questions about retrieval, safety, testing/evaluation, monitoring, and what differentiates the approach. Do not claim an unimplemented feature or paper result as project work.
11. Perform a final release checklist and report all pass/fail/warning items, artifact names/sizes/hashes, commit and data revisions, live deadline check and interview window, outstanding risk, and whether a human must act.

## Submission boundary

This stage prepares local files only. Do not connect an upload tool, open submission in a way that commits an upload, transmit files, click final submit, approve MCP submission, or claim that HackerRank accepted the work. The user will make the external submission decision and perform or explicitly authorize that action separately.

## Research application

- The official challenge and starter define packaging and transcript behavior.
- Reproducibility and complete traces support the contest’s code/transcript/interview evaluation.
- The score and win are unknown until official evaluation. Report measured indicators and limits; do not promise a rank.

## Acceptance criteria

- A clean final run and independent evaluation produced the included output and reports.
- All official file names, schemas, package members, size rules, exclusions, logs, and traces are verified against current official instructions.
- Archives pass integrity and clean-extraction checks; code.zip can reproduce output with documented inputs/configuration.
- Interview notes reflect only implemented behavior and actual measurements.
- No external upload/final submission occurred.

## Stop condition

Stop after providing the verified release candidate and interview brief. Wait for the user’s explicit direction before any external submission action.
