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

# 2. Reproduce output.csv and scored traces in deterministic offline mode (no API keys required)
python3 code/main.py --allow-offline-fallback --output output.csv --trace-output code/evaluation/scored_traces.jsonl

#    (Or run with live OpenAI credentials configured via environment or .env:)
#    CAMPAIGN_COMPASS_PROVIDER=openai CAMPAIGN_COMPASS_MODEL=gpt-4.1-mini OPENAI_API_KEY=... python3 code/main.py --output output.csv --trace-output code/evaluation/scored_traces.jsonl

# 3. Run the independent Stage 09/10 evaluator and generate evaluation.md
python3 code/evaluation/main.py --output output.csv --trace-jsonl code/evaluation/scored_traces.jsonl --report-md code/evaluation/evaluation.md

# 4. Run full automated unit, evaluator & security test suite (75 tests)
python3 -m unittest discover -s code/tests -v
```

If `code.zip` is extracted into an arbitrary folder alongside an external `dataset/` path, run `python3 main.py --allow-offline-fallback --dataset-dir /path/to/dataset --output /path/to/output.csv`. On Windows, use `python` or `py` in place of `python3`.

## Configuration, Model Costs & Reproducibility / Nondeterminism
- Configuration templates: `code/.env.example` and `code/config.example.json` (placeholders only; never store keys in files).
- **Release Run Execution & Cost (`evaluation/usage_report.md`):** No live LLM provider keys (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `GOOGLE_API_KEY`, `OPENROUTER_API_KEY`) were configured in the build/release environment. The release `output.csv` was generated reproducibly using deterministic rule extraction, `UnconfiguredVisionTransport`, and `DeterministicFactSheetRenderer` (`0` live external API calls, `0` input/output tokens, `$0.0000` live spend, `500` deterministic fallback narratives, `125` media-gated requests explicitly flagged without fabricated visual observations).
- **Reproducibility & Nondeterminism:** Under the released deterministic configuration (`--allow-offline-fallback`), independent clean runs are byte-for-byte identical (identical SHA-256). If optional live LLM extraction, vision, or narrative models are enabled via environment keys, phrasing in `rationale` and visual descriptions may vary across model calls (`temperature=0`), while deterministic code locks all IDs, cutoffs, metric arithmetic, caps, and allocation dollars (`VerifiedFactSheet` + validator boundary).
