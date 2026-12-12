# Campaign Compass Usage & Reproducibility Report

## Exact Production Run Metadata

- **Exact Run Command:** `python -B code/main.py --allow-offline-fallback --output output.csv --trace-output code/evaluation/scored_traces.jsonl`
- **Git Commit SHA:** `44cc3a7d4938176de59dc28420d9ce95839f380a`
- **Package Version:** `0.1.0-foundation`
- **Extraction Schema Version:** `2026-12-12.v1`
- **Narrative Prompt Version:** `narrative-synth-v1`
- **Vision Prompt / Schema Version:** `stage07-vision-v1` / `2026-12-12.v1`
- **Started At (UTC):** `2026-12-12T18:03:41Z`
- **Finished At (UTC):** `2026-12-12T18:04:03Z`
- **Total Wall Runtime (seconds):** `22.532`
- **Configured Provider Env Vars:** `none (all unset)`
- **Input CSV (`dataset/marketing_requests.csv` SHA-256):** `bd60db76ca825e5ef6a67da01a16fa73d169baba00bd3cff5865db974f10e5a4`
- **Output CSV (`output.csv` SHA-256):** `b41d776ad7cfb25b3299ca94865c3cbb9c32f4b21afc27a4d721e393da3d69d0`
- **Clean Reproducibility Check (`.cache/repro_output.csv` SHA-256):** `b41d776ad7cfb25b3299ca94865c3cbb9c32f4b21afc27a4d721e393da3d69d0` (byte_identical=`True`, numeric_decisions_identical=`True`)

## Aggregate Usage, Token, Cost & Reliability Metrics

| Metric | Observed Value |
| --- | ---: |
| Total Requests Processed | 500 |
| Validator Pass Count | 500 |
| Fallback / Degraded Narrative Rows | 500 |
| Live External LLM API Calls | 0 |
| Total Input Tokens | 0 |
| Total Output Tokens | 0 |
| Total Combined Tokens | 0 |
| Average Input Tokens / Request | 0.0000 |
| Average Output Tokens / Request | 0.0000 |
| Average Total Tokens / Request | 0.0000 |
| Total Estimated API Cost (USD) | $0.0000 |
| Average Estimated Cost / Request (USD) | $0.000000 |

> **Pricing & Limitation Note:** No live provider API key is set in the workspace environment (OPENAI_API_KEY, ANTHROPIC_API_KEY, GEMINI_API_KEY, GOOGLE_API_KEY, OPENROUTER_API_KEY are all unset). The clean 500-request production run executed deterministic rule extraction, UnconfiguredVisionTransport (capability_available=false), and DeterministicFactSheetRenderer fallback, incurring $0.0000 live token spend (0 input tokens, 0 output tokens across 0 live external API calls).

## Provider / Model Breakdown (From Trace JSONL)

| Stage | Provider | Model | Calls | Live API Calls | Fallbacks | Cache Hits | Retries | Input Tokens | Output Tokens | Est. Cost (USD) |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `narrative_synthesis` | `deterministic_fallback` | `offline_fact_sheet_renderer` | 500 | 0 | 500 | 0 | 0 | 0 | 0 | $0.0000 |
| `vision_inspection` | `unconfigured` | `unconfigured` | 125 | 0 | 0 | 0 | 0 | 0 | 0 | $0.0000 |

## Final State & Fallback Reasons

| Category | Key | Count |
| --- | --- | ---: |
| `final_state` | `degraded_fallback` | 500 |
| `fallback_reason` | `No vision API credentials configured; skipped remote pixel inspection without fabricating visual observations.` | 125 |
| `fallback_reason` | `narrative_credentials_unconfigured` | 500 |
| `fallback_reason` | `semantic_extraction_unconfigured_using_deterministic_rules` | 361 |
| `error_code` | `narrative_credentials_unconfigured` | 500 |

## Dataset Baseline Hashes (Immutable Inputs)

| File | Bytes | SHA-256 |
| --- | ---: | --- |
| `ab_tests.sqlite` | 221184 | `b6710b43a4bdd51d917506df2896c56ee8331ae3c1e54def7d15923df96a1cb9` |
| `ad_limits.sqlite` | 184320 | `eac1f09d82df866917ae7a4fd39e9e1f7ec14fd65e8f28cc3034b931868c15e2` |
| `ads.sqlite` | 81920 | `1d643d1cacc879c695c28936f6e266aba109cc5faaf305ee978781b0387c9d1a` |
| `case_scopes.sqlite` | 217088 | `ccfd591d053aedc31ed8deac245f63cdc1ffe395ec6df1a5864c911c165167c2` |
| `delivery_report.sqlite` | 204800 | `74f535b472627766b3ba6e24c1a17a5cf326e30935682937cc2584d9a31c78c1` |
| `marketing_requests.csv` | 264084 | `bd60db76ca825e5ef6a67da01a16fa73d169baba00bd3cff5865db974f10e5a4` |
| `outcome_reports.sqlite` | 921600 | `2fed5ee3fcdd6aaaf552dd4575508a0b2e94de55edee7746669274e71341bda0` |
| `output.csv` | 147 | `cfe8af54c123f8acc3902d08bf20f2186167f2a21cc9b96ee3de0c6a50ab0268` |
| `sample_marketing_requests.csv` | 20306 | `a094dd534a3aac58dacd851c9ab3e5f04766c89a572e1c3ddc6f98d1ce3fa4d5` |
| `sample_output.csv` | 204678 | `5b960ed99295102ab2a8cfcbfe37ecf639c28edd82d2d781ffebb94ec52aa93c` |
| `secondary_reports.sqlite` | 417792 | `da862c65115f33fcae075259ef8ed88999cb7489e0d83e9be8035fd1f4389465` |
| `video_segment_metrics.sqlite` | 106496 | `3c71be2355289c034c7e5116a1d53a9e8c329f794718ecb0b58343cf759806b1` |
