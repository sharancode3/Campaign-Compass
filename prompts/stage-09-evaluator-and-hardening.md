# Stage 09 — Independent evaluator, adversarial hardening, and full-set validation

## Objective

Build and run an evaluator that independently checks every scored case and the agent workflow. Use deterministic code for exact constraints, a stratified human review for semantic claims, and an optional calibrated model judge only as a secondary flagger. Find and fix root causes, regenerate outputs, and measure the actual system.

## Required reading

Read CONTEXT.md, every prior stage report, current solution code, official output contract, sample outputs, official evaluator/tool requirements, and this prompt. Read the run log and any observed failure records. Confirm model, test, and full-run cost budgets before any paid run.

## Procedure

1. Keep the evaluator structurally independent from the allocator: recompute case coverage, metrics, caps, budget, source authority/cutoffs, secondary limits, test feasibility, and provenance from input/evidence records. Do not call the allocator’s calculation function as the evaluator’s only check.
2. Add hard structural checks: exact CSV header/order, one and only one row per scored case, no missing/extra/duplicate IDs, valid UTF-8/LF and CSV quoting, each JSON cell parses as required array/object, no invalid NaN/Infinity, and all required fields/status values conform to the current output guide.
3. Add independent evidence checks: source IDs exist, belong to the correct case/campaign/allowed peer context, report was available by as_of, effective term applies to booking, authority source is appropriate, rationale numbers match computed fact sheet, and media path/timestamp exists.
4. Recompute arithmetic independently: primary/secondary metrics, denominators/units/windows, per-order incentives, signed contribution selection, whole-outcome floor, net value, currencies, allocations, caps, test prices/fees, and budget reconciliation. Check alternative exclusivity and positive net-value gate.
5. Check comparison semantics: actual two arms, valid delivery membership, pooling justification, changed/held-fixed factors, pending/partial status, no unsupported causal attribution, and completed-versus-proposed status.
6. Produce one verdict per scored request in evaluation/evaluation.md. Include pass/fail/warning, concise reason, failed rule IDs, relevant source IDs, and trace location. Keep machine-readable evaluator results if useful. Do not omit failed cases or relabel them as passes.
7. Create a stratified semantic review set using generic criteria, not hardcoded scoring labels. Include signed/dashboard conflicts, incentive economics, future-effective limits, repeated snapshots, unique secondary metrics, pending/zero/partial results, named references, A/B multi-delivery pooling, test cost/deadline, language/market eligibility, creative-media claims, and unallocated-budget cases.
8. Human-review the stratified set against primary source evidence. If using an LLM judge, calibrate it against that human-reviewed set, randomize answer/presentation order, record disagreement and judge model/version, and keep it advisory. Do not use a second LLM to replace deterministic checks or to make unsupported causal findings.
9. Add robustness tests for prompt injection in all untrusted sources, malformed model objects, out-of-case IDs, source truncation, model outage, cache poisoning, retries, path traversal, hostile filenames, oversized media, SQLite read-only violations, and output serialization failures. Verify no secret appears in logs, traces, output, or archives.
10. Run regression against all 37 worked samples and the full 500-case input only after hard checks pass. Record exact run command, code revision, data revision, model/provider/version, prompt/schema version, time, input/output/total tokens where provided, cost estimate and pricing date, cache hits, retries, errors, fallback rows, and runtime in evaluation/usage_report.md.
11. Diagnose failures by category and root cause. Apply the smallest general fix, not a case-ID patch. Rerun affected tests, all samples, all hard validators, and the full set whenever the change can affect other cases. Preserve before/after evidence; do not select metrics that hide failures.
12. Run a final independent clean invocation from documented instructions and compare outputs/hashes where determinism is expected. If model nondeterminism changes text, confirm hard numerical decisions remain stable and record the actual variation.

## Research application

- Use CRITIC’s external-verification idea through code checks and source retrieval.
- Use τ-bench and AgentBench as workflow-evaluation motivation, not as benchmark scores to claim.
- Treat Reliability without Validity as a warning: judge consistency is not validity. Calibrate and check order bias.
- Use Gordon et al. when reviewing causal language.

## Acceptance criteria

- All 500 requests have evaluator verdicts and complete output coverage.
- Every hard rule has a deterministic check and actionable failure message.
- Human review covers the specified hard-case strata; semantic judge (if any) is calibrated/advisory.
- All sample, unit, security, robustness, and full-run checks have exact reported outcomes.
- One complete usage report matches the exact output-generating run; cost and failure counts are real, not estimates disguised as measurements.
- Every failure was fixed generally or clearly disclosed; output.csv has been regenerated by the pipeline, not patched by hand.

## Stop condition

Stop after full-set evaluation and hardening are complete. Do not create release archives or upload; wait for Stage 10.
