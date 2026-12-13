# Campaign Compass — Solution Code

## Current Stage
**Stage 10 — Release Candidate** (upstream starter baseline commit `44cc3a7d4938176de59dc28420d9ce95839f380a`).

## Overview & Architecture Boundary
Campaign Compass is a bounded hybrid Python batch decision agent and structurally independent evaluator for HackerRank Orchestrate December 2026 (*"Are the Campaigns Working?"*).

- **Trusted control flow owns retrieval, cutoffs, math, constraints, and serialization:**
  - `campaign_compass/config.py`, `contracts.py`, `ports.py`, `repository.py`: Fail-closed config (`CAMPAIGN_COMPASS_PROVIDER`, `CAMPAIGN_COMPASS_MODEL`, env API keys), typed domain contracts with provenance, allowlisted parameterized SQLite (`?mode=ro`, `PRAGMA query_only = ON`) queries with strict cross-case boundary checks, and canonical media path validation confined under `dataset/media/`.
  - `campaign_compass/temporal.py`, `authority.py`, `metrics.py`, `resolver.py`: Enforces `reported_on <= as_of` cutoffs before authority precedence (`SIGNED`/`FINAL` > standard > `CUMULATIVE`/`PROVISIONAL` > `DASHBOARD`/`PARTIAL` > `PLACEHOLDER`, failing safely to `AMBIGUOUS` on unresolved conflicts), separates `effective_on` booking windows, preserves `confirmed`/`pending`/`unavailable`/`partial_window`/`projected` and measured `0` vs `null`, and computes all currency/rate arithmetic in `Decimal` (`ROUND_HALF_EVEN` at `0.01`, `ROUND_FLOOR` whole-outcome projections).
  - `campaign_compass/decision.py`, `allocator.py`: Explicit objective branches (`cost_per_outcome`, `max_confirmed_outcomes` standard/indivisible/knapsack, `net_value` standard/incentive-full-budget/prose-signed), enforcing secondary constraints, scope/ad/shared caps, and exact budget conservation (`allocations + unallocated = budget`).
  - `campaign_compass/semantic_schemas.py`, `semantic_security.py`, `semantic_cache.py`, `semantic_extractor.py`: CaMeL-inspired separation of untrusted prose inside delimited tags from trusted control flow, strict schema validation, source-hash/prompt/schema-versioned disk cache, bounded retries, and deterministic rule fallback when provider credentials are unconfigured.
  - `campaign_compass/media_inventory.py`, `vision_pipeline.py`, `creative_evidence.py`: Read-only media inventory (all 88 dataset assets verified), selective decision-relevance gating, bounded video frame extraction outside `dataset/`, observable-only visual schema, content-addressed cache, and `UnconfiguredVisionTransport` honesty without pixel fabrication.
  - `campaign_compass/orchestration_types.py`, `narrative.py`, `orchestrator.py`, `writer.py`: Bounded state machine, code-owned `VerifiedFactSheet`, CRITIC fact-sheet validation on narrative output, sanitized JSONL trace (`CaseTraceRecord`, zero chain-of-thought or secrets), and UTF-8/LF RFC 4180 CSV writer.

## How the Solution Uses A/B Comparisons & Future Tests
- `campaign_compass/comparisons.py`: Queries `ab_tests.sqlite` per request (`98` total comparisons, each strictly two arms; `14` arms contain multiple deliveries). Aggregates multiple deliveries within an arm **only** when assignment, population, period, metric definition, and disjointness are verified compatible (`9` pooled, `1` pending, `4` blocked as non-disjoint/incompatible), diffs creative copy/CTA/media metadata to prevent single-factor causal overclaiming when >1 attribute changed, and checks ad copy vs audience language compatibility.
- `campaign_compass/test_designer.py`: Parses requested or quoted A/B tests, adds both arm costs plus setup fees, verifies daily capacity/duration/reporting delay against the deadline, suppresses overconfident claims on zero-outcome/unconfirmed inputs, and keeps proposed test costs (`available_for_test_usd`, `fits_budget`) separate from rollout `unallocated_budget_usd`.
- `campaign_compass/comparison_evaluator.py`: Rejects missing arms, unsupported multi-delivery pooling, unnegated multi-factor causal claims, false deadline/budget fit, and rollout/test double counting.

## How the Independent Evaluator Reviews Decisions
- `evaluation/independent_verifier.py` imports **only** Python stdlib and optional `av` — it never imports `allocator`, `decision`, `comparisons`, `test_designer`, `resolver`, `metrics`, or `orchestrator`.
- Re-reads input CSVs, `output.csv`, and all 8 read-only SQLite databases independently (`?mode=ro`) to check UTF-8/LF encoding, column header/coverage, strict JSON (`NaN`/`Infinity` rejected), source provenance & `as_of` cutoffs, limit approvals/caps/shared caps, `Decimal` incentive net-value > 0 exclusivity, primary/secondary metric recomputation (`cost_per_outcome`, `max_confirmed_outcomes`, secondary rates), comparison discipline, media path confinement & video timestamp bounds, inline rationale IDs, and 12 generic risk strata (`evaluation/evaluation.md`).

## Setup & Reproduction Commands

### Prerequisites
- Python `3.10.11+` (`pip install -r code/requirements.txt` for optional media libraries `Pillow`, `av`, `opencv-python-headless`, and optional `openai`; core offline pipeline also runs cleanly with stdlib alone).
- Official `dataset/` folder placed at `<repo_root>/dataset/` (excluded from `code.zip` as required).

### Reproduce `output.csv`, Traces, Evaluation & Tests
From `<repo_root>` (where `dataset/` and extracted `code/` reside side by side):

```bash
# 1. Validate local config & immutable read-only dataset audit (zero API calls)
python3 code/main.py --validate-config
python3 code/main.py --audit-data

# 2A. Reproduce live with local Ollama (free local endpoint via OpenAI-compatible localhost server)
#     # Check available local models first: `ollama list`
#     # Set in `<repo_root>/.env` or shell (verified split text + vision setup):
#     #   CAMPAIGN_COMPASS_PROVIDER=openai
#     #   CAMPAIGN_COMPASS_MODEL=qwen3:4b-instruct-2507-q4_K_M
#     #   CAMPAIGN_COMPASS_VISION_MODEL=gemma3:4b
#     #   OPENAI_API_KEY=ollama
#     #   OPENAI_BASE_URL=http://localhost:11434/v1
#     python3 code/main.py --check-model
#     python3 code/main.py --representative --allow-offline-fallback --trace-output .cache/traces/rep_live_trace.jsonl
#     python3 code/main.py --input dataset/marketing_requests.csv --output output.csv --allow-offline-fallback --trace-output code/evaluation/scored_traces.jsonl --usage-report code/evaluation/usage_report.md
#
# 2B. Or run with hosted OpenAI credentials configured via shell env or `<repo_root>/.env`:
#     CAMPAIGN_COMPASS_PROVIDER=openai CAMPAIGN_COMPASS_MODEL=<active-openai-model-id> OPENAI_API_KEY=... python3 code/main.py --check-model
#     CAMPAIGN_COMPASS_PROVIDER=openai CAMPAIGN_COMPASS_MODEL=<active-openai-model-id> OPENAI_API_KEY=... python3 code/main.py --output output.csv --trace-output code/evaluation/scored_traces.jsonl --usage-report code/evaluation/usage_report.md
#
# 2C. Or run offline deterministic fallback mode without any local server or API keys:
python3 code/main.py --allow-offline-fallback --output output.csv --trace-output code/evaluation/scored_traces.jsonl --usage-report code/evaluation/usage_report.md

# 3. Run the independent Stage 09/10 evaluator and generate evaluation.md
python3 code/evaluation/main.py --output output.csv --trace-jsonl code/evaluation/scored_traces.jsonl --report-md code/evaluation/evaluation.md

# 4. Run full automated unit, evaluator & security test suite (84 tests)
python3 -m unittest discover -s code/tests -v
```

If `code.zip` is extracted into an arbitrary folder alongside an external `dataset/` path, run `python3 main.py --allow-offline-fallback --dataset-dir /path/to/dataset --output /path/to/output.csv`. On Windows, use `python` or `py` in place of `python3`.

## Configuration, Model Costs & Reproducibility / Nondeterminism
- Configuration templates: `code/.env.example` and `code/config.example.json` (placeholders only; never store keys in files).
- **Provider, Ollama & `.env` Loading Behavior:** `load_config()` automatically reads non-placeholder entries from `<repo_root>/.env` using `os.environ.setdefault` (existing shell variables take precedence; `replace-with-*` values are ignored; set `CAMPAIGN_COMPASS_DISABLE_DOTENV=1` to isolate tests). The implemented transport uses the `openai` SDK (`OPENAI_API_KEY` + optional `OPENAI_BASE_URL`), supporting both hosted OpenAI and local OpenAI-compatible servers such as Ollama (`http://localhost:11434/v1` with `OPENAI_API_KEY=ollama`). Configuring unimplemented provider names (`anthropic`, `gemini`, `openrouter`, etc.) fails closed. Local localhost endpoints report `ollama_openai_compatible` and `$0.0000` (`local_endpoint_zero_cost`) in traces/usage reports. Verify any chosen model before running all 500 cases via `--check-model`.
- **Evaluator Scope Note:** An independent `PASS` in `evaluation/evaluation.md` means the output row passed structural, provenance, cutoff, cap, secondary-limit, recomputed-metric, comparison, and media-reference constraint checks; when live model credentials are unset, the advisory model judge stays disabled rather than scoring semantic quality.
- **Research Traceability:** See [`RESEARCH_REFERENCES.md`](./RESEARCH_REFERENCES.md) for the exact mapping from agent/measurement literature to implemented modules and explicitly deferred estimators.
- **Scored Production Run Execution & Cost (`evaluation/usage_report.md` / `evaluation/evaluation.md`):** Executed live via local `ollama_openai_compatible` (`http://localhost:11434/v1`) with `CAMPAIGN_COMPASS_MODEL=qwen3:4b-instruct-2507-q4_K_M` (semantic extraction + narrative) and `CAMPAIGN_COMPASS_VISION_MODEL=gemma3:4b` (selective image/video-frame inspection) in `45,339.511s`: `500/500` requests processed (`378` fully live `output_validated` with `0` fallbacks, `122` `degraded_fallback` safely reverting unparseable/timed-out model payloads to deterministic code without violating budgets or IDs), `909` live external API calls (`479/500` live narratives, `257/361` live semantic extractions [`314` calls + `2` cache hits, `104` fallbacks], `125/125` live `gemma3:4b` vision-capable requests [`116` calls + `297` cache hits, `0` vision fallbacks, `226` inspected frames]), `1,559,294` input + `567,336` output = `2,126,630` total tokens (`4,253.26` avg tokens/request), `$0.0000` local API billing, and **`500 PASS / 0 FAIL / 0 WARN`** (`0` structural errors) in `evaluation/evaluation.md`. Using a hosted OpenAI API incurs published per-token pricing and bounded runtime variance while deterministic code still locks all IDs, cutoffs, metric arithmetic, caps, and allocation dollars (`VerifiedFactSheet` + validator boundary).
