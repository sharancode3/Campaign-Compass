# Stage 02 — Typed data repository and evidence contract

## Objective

Implement reliable, read-only, case-bound access to the official CSV/SQLite inputs. Preserve every source identifier and date needed for later decisions. This stage retrieves and validates evidence; it does not interpret ambiguous prose, calculate campaign decisions, or allocate budget.

## Required reading

Read CONTEXT.md, Stage 00 findings, Stage 01 report, this prompt, official input list, actual CSV headers, every SQLite schema, campaign briefs, and the required output guide. Reconfirm the exact upstream baseline and log this user turn before work.

## Procedure

1. Inventory every input path from the official problem statement. Compare the filesystem with the documented list. Record missing, extra, empty, duplicate, and unsupported items. Do not modify any input.
2. Read CSV encoding, dialect, headers, row counts, null conventions, unique keys, and duplicate keys. Parse with the standard library or the smallest existing dependency; do not silently coerce nulls, IDs, units, or dates.
3. Inspect each database’s tables, columns, primary/foreign-key-like fields, row counts, unique IDs, nulls, date formats, and join multiplicities. Record assumptions and confirm them with queries. Use SQLite read-only mode and parameterized SQL. Allow only enumerated tables and columns.
4. Define typed domain models for the request, campaign brief, eligible scope, ad, delivery, outcome report, secondary report, ad limit, comparison, test arm, and media reference. Keep raw source rows and normalized fields/provenance available together. Preserve reported_on, effective_on, decision_deadline, booking periods, metric names/units, and source text separately.
5. Implement a narrow repository interface whose methods require a request/case context. Each retrieval must return the case ID, source type, stable source ID, parent IDs, source path/table, and relevant dates. Validate returned rows belong to that case or documented shared campaign/peer set. Prevent arbitrary caller SQL.
6. Implement ID joins from the observed schemas, not guessed names. Add explicit handling for one-to-many joins and duplicate deliveries. Do not aggregate values in this stage.
7. Create read-only fixtures for sample cases and high-risk requests. Add tests for known row counts, no case leakage, invalid IDs, bad dates, duplicate keys, empty data, missing tables, path traversal, and query parameterization. Use synthetic tests for failures rather than altering source datasets.
8. Add a read-only data audit command that prints safe counts and schema summary; ensure it does not expose secrets or copy data into the submission package. Check databases’ file hashes before and after read-only access if this helps verify immutability.

## Research and design application

- Direct keyed SQLite/CSV access is preferred because the starter provides exact identifiers and relational structure. Do not add vector retrieval.
- Typed evidence packets support tool-grounded reasoning and later independent verification (ReAct, CRITIC, and τ-bench are workflow references, not libraries to copy).
- Preserve provenance now so the model cannot later make untraceable claims.

## Acceptance criteria

- Each documented dataset loads with explicit schema/encoding checks and has stable identifiers.
- Read-only repository methods retrieve the correct case/campaign evidence and prevent cross-case joins.
- Nulls, IDs, date fields, and source authority remain distinguishable; no metric calculation or allocation happens here.
- Query/table interfaces are allowlisted and parameterized; there is no model-generated SQL.
- Read-only audit output is reproducible and inputs remain byte-identical.
- Tests pass for joins, key uniqueness, nulls, date parsing, malformed input, and injection attempts; failures are reported accurately.
- log.txt records this stage, commands, actual validation outcomes, and any missing data.

## Stop condition

Stop after data access and evidence contract are complete. Do not write model prompts, choose winning ads, compute allocations, generate output.csv, or continue to Stage 03.
