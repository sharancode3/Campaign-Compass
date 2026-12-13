# Campaign Compass Usage & Reproducibility Report

## Exact Production Run Metadata

- **Exact Run Command:** `python code\main.py --input dataset\marketing_requests.csv --output output.csv --allow-offline-fallback --trace-output code\evaluation\scored_traces.jsonl --usage-report code\evaluation\usage_report.md`
- **Git Commit SHA:** `435a9c836541fc6c52100e5f79b890884e5adefd`
- **Package Version:** `0.1.0-foundation`
- **Extraction Schema Version:** `2026-12-12.v1`
- **Narrative Prompt Version:** `narrative-synth-v6`
- **Vision Prompt / Schema Version:** `stage07-vision-v2` / `2026-12-12.v1`
- **Started At (UTC):** `2026-12-12T22:29:39Z`
- **Finished At (UTC):** `2026-12-13T11:05:18Z`
- **Total Wall Runtime (seconds):** `45339.511`
- **Configured Provider Env Vars:** `['OPENAI_API_KEY']`
- **Input CSV (`C:/SHARAN PROJECTS/Campaign-Compass-Solution/dataset/marketing_requests.csv` SHA-256):** `bd60db76ca825e5ef6a67da01a16fa73d169baba00bd3cff5865db974f10e5a4`
- **Output CSV (`output.csv` SHA-256):** `c6a7985897ba473239d3867feee6ea9df246053cdbe9d77e4e8dd36e27cc6fdd`

## Aggregate Usage, Token, Cost & Reliability Metrics

| Metric | Observed Value |
| --- | ---: |
| Total Requests Processed | 500 |
| Validator Pass Count | 500 |
| Fallback / Degraded Rows (Any Stage) | 122 |
| Live External LLM API Calls | 909 |
| Total Input Tokens | 1559294 |
| Total Output Tokens | 567336 |
| Total Combined Tokens | 2126630 |
| Average Input Tokens / Request | 3118.5880 |
| Average Output Tokens / Request | 1134.6720 |
| Average Total Tokens / Request | 4253.2600 |
| Total Estimated API Cost (USD) | $0.0000 |
| Average Estimated Cost / Request (USD) | $0.000000 |

> **Pricing & Limitation Note:** Executed locally via ollama_openai_compatible endpoint (http://localhost:11434/v1) with text model 'qwen3:4b-instruct-2507-q4_K_M' and vision model 'gemma3:4b'; $0.0000 cloud API billing.

## Provider / Model Breakdown (From Trace JSONL)

| Stage | Provider | Model | Calls | Live API Calls | Fallbacks | Cache Hits | Retries | Input Tokens | Output Tokens | Est. Cost (USD) |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `narrative_synthesis` | `ollama_openai_compatible` | `qwen3:4b-instruct-2507-q4_K_M` | 500 | 479 | 21 | 0 | 32 | 751717 | 150365 | $0.0000 |
| `semantic_extraction` | `ollama_openai_compatible` | `qwen3:4b-instruct-2507-q4_K_M` | 361 | 314 | 104 | 2 | 126 | 695074 | 391473 | $0.0000 |
| `vision_inspection` | `ollama_openai_compatible` | `gemma3:4b` | 125 | 116 | 0 | 297 | 2 | 112503 | 25498 | $0.0000 |

## Final State & Fallback Reasons

| Category | Key | Count |
| --- | --- | ---: |
| `final_state` | `degraded_fallback` | 122 |
| `final_state` | `output_validated` | 378 |
| `fallback_reason` | `semantic_extraction_fallback_unparseable` | 104 |
| `fallback_reason` | `ungrounded_dollar_amount_in_narrative` | 15 |
| `fallback_reason` | `unknown_cited_source_id_in_narrative` | 6 |
| `error_code` | `extraction_detail:JSONDecodeError: Expecting ',' delimiter: line 113 column 26 (char 5348)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Expecting ',' delimiter: line 147 column 6 (char 5255)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Expecting ',' delimiter: line 148 column 25 (char 5198)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Expecting ',' delimiter: line 151 column 26 (char 5167)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Expecting ',' delimiter: line 152 column 43 (char 5100)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Expecting property name enclosed in double quotes: line 126 column 27 (char 5511)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Expecting property name enclosed in double quotes: line 144 column 24 (char 5233)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Expecting property name enclosed in double quotes: line 145 column 55 (char 5371)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Expecting property name enclosed in double quotes: line 153 column 25 (char 5257)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Expecting property name enclosed in double quotes: line 156 column 117 (char 4964)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Expecting value: line 149 column 30 (char 5380)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Expecting value: line 149 column 7 (char 5178)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Expecting value: line 151 column 22 (char 5333)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Expecting value: line 152 column 17 (char 5361)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Expecting value: line 153 column 20 (char 5317)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Expecting value: line 159 column 22 (char 4839)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Expecting value: line 160 column 20 (char 5104)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Unterminated string starting at: line 119 column 33 (char 5297)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Unterminated string starting at: line 120 column 31 (char 5380)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Unterminated string starting at: line 121 column 22 (char 5479)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Unterminated string starting at: line 124 column 18 (char 5453)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Unterminated string starting at: line 131 column 9 (char 5338)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Unterminated string starting at: line 133 column 3 (char 5472)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Unterminated string starting at: line 140 column 3 (char 5429)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Unterminated string starting at: line 143 column 3 (char 5296)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Unterminated string starting at: line 144 column 3 (char 5256)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Unterminated string starting at: line 146 column 7 (char 5205)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Unterminated string starting at: line 148 column 9 (char 5321)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Unterminated string starting at: line 151 column 15 (char 5307)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Unterminated string starting at: line 152 column 18 (char 5243)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Unterminated string starting at: line 152 column 7 (char 5354)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Unterminated string starting at: line 152 column 7 (char 5391)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Unterminated string starting at: line 153 column 18 (char 5306)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Unterminated string starting at: line 154 column 18 (char 5216)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Unterminated string starting at: line 154 column 9 (char 5288)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Unterminated string starting at: line 155 column 9 (char 5027)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Unterminated string starting at: line 157 column 18 (char 5194)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Unterminated string starting at: line 162 column 7 (char 4954)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Unterminated string starting at: line 163 column 9 (char 5057)` | 1 |
| `error_code` | `extraction_detail:JSONDecodeError: Unterminated string starting at: line 163 column 9 (char 5149)` | 1 |
| `error_code` | `extraction_detail:SchemaValidationError: Unexpected key(s) in ad_limit_terms[0]: ['confidence', 'confidence_rationale', 'quote', 'source_id']` | 1 |
| `error_code` | `extraction_detail:SchemaValidationError: Unexpected key(s) in report_authorities[0]: ['authority_id', 'channel', 'jurisdiction', 'objective', 'role', 'success` | 1 |
| `error_code` | `extraction_detail:SchemaValidationError: Unexpected key(s) in report_authorities[0]: ['confidence', 'confidence_rationale', 'quote', 'source_id']` | 4 |
| `error_code` | `extraction_detail:TransientProviderError: Transient API error: APITimeoutError: Request timed out.` | 47 |
| `error_code` | `narrative_detail:Narrative dollar amount $10 not grounded in fact sheet.` | 1 |
| `error_code` | `narrative_detail:Narrative dollar amount $10 not grounded in fact sheet.; Narrative dollar amount $10 not grounded in fact sheet.` | 1 |
| `error_code` | `narrative_detail:Narrative dollar amount $10 not grounded in fact sheet.; Narrative dollar amount $6 not grounded in fact sheet.` | 1 |
| `error_code` | `narrative_detail:Narrative dollar amount $100 not grounded in fact sheet.` | 1 |
| `error_code` | `narrative_detail:Narrative dollar amount $105 not grounded in fact sheet.` | 1 |
| `error_code` | `narrative_detail:Narrative dollar amount $107 not grounded in fact sheet.; Narrative dollar amount $107 not grounded in fact sheet.` | 1 |
| `error_code` | `narrative_detail:Narrative dollar amount $112 not grounded in fact sheet.; Narrative dollar amount $112 not grounded in fact sheet.` | 1 |
| `error_code` | `narrative_detail:Narrative dollar amount $3 not grounded in fact sheet.` | 1 |
| `error_code` | `narrative_detail:Narrative dollar amount $4 not grounded in fact sheet.; Narrative dollar amount $6 not grounded in fact sheet.` | 1 |
| `error_code` | `narrative_detail:Narrative dollar amount $6 not grounded in fact sheet.; Narrative dollar amount $6 not grounded in fact sheet.; Narrative dollar amount $3 not grounded in fact sheet.` | 1 |
| `error_code` | `narrative_detail:Narrative dollar amount $7 not grounded in fact sheet.; Narrative dollar amount $10 not grounded in fact sheet.` | 1 |
| `error_code` | `narrative_detail:Narrative dollar amount $7 not grounded in fact sheet.; Narrative dollar amount $5 not grounded in fact sheet.` | 1 |
| `error_code` | `narrative_detail:Narrative dollar amount $720 not grounded in fact sheet.` | 1 |
| `error_code` | `narrative_detail:Narrative dollar amount $8 not grounded in fact sheet.; Narrative dollar amount $6 not grounded in fact sheet.` | 1 |
| `error_code` | `narrative_detail:Narrative dollar amount $8 not grounded in fact sheet.; Narrative dollar amount $6 not grounded in fact sheet.; Narrative dollar amount $3 not grounded in fact sheet.` | 1 |
| `error_code` | `narrative_detail:Narrative references source ID(s) outside verified fact sheet: ['ad-92', 'ad-93', 'campaign-20', 'case-529', 'outcome-report-3836', 'outcome-report-3837', 'outcome-report-3838', 'o` | 1 |
| `error_code` | `narrative_detail:Narrative references source ID(s) outside verified fact sheet: ['allocation_usd', 'allowed_source_ids', 'decision_metrics', 'primary.value', 'secondary-report_608-611', 'secondary.` | 1 |
| `error_code` | `narrative_detail:Narrative references source ID(s) outside verified fact sheet: ['allocation_usd']; Narrative dollar amount $107 not grounded in fact sheet.` | 1 |
| `error_code` | `narrative_detail:Narrative references source ID(s) outside verified fact sheet: ['allocations', 'budget_usd', 'unallocated_budget_usd']; Narrative dollar amount $102 not grounded in fact sheet.; Na` | 1 |
| `error_code` | `narrative_detail:Narrative references source ID(s) outside verified fact sheet: ['outcome-report_4896-4904']` | 1 |
| `error_code` | `narrative_detail:Narrative references source ID(s) outside verified fact sheet: ['unallocated_budget_usd']; Narrative dollar amount $135 not grounded in fact sheet.` | 1 |
| `error_code` | `semantic_extraction_unparseable:JSONDecodeError` | 40 |
| `error_code` | `semantic_extraction_unparseable:SchemaValidationError` | 6 |
| `error_code` | `semantic_extraction_unparseable:TransientProviderError` | 47 |
| `error_code` | `semantic_extraction_unparseable:UNPARSEABLE` | 11 |
| `error_code` | `ungrounded_dollar_amount_in_narrative` | 15 |
| `error_code` | `unknown_cited_source_id_in_narrative` | 6 |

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
