"""Markdown report generators for Stage 09 evaluation.md and usage_report.md.

Generates structurally independent human-readable + machine-auditable reports:
- `evaluation.md`: Executive summary, failure breakdown, 12-stratum primary-source
  semantic review table, advisory judge status, and one verdict per scored case.
- `usage_report.md`: Exact run command, code/dataset SHA-256 baseline, schema/prompt
  versions, trace-aggregated call counts/tokens/retries/cache/fallbacks/cost (never
  fabricating model tokens when provider credentials are unconfigured), and
  reproducibility hash comparison.
"""

from __future__ import annotations

import csv
import hashlib
import json
import os
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from campaign_compass import __version__
from campaign_compass.config import is_local_base_url
from campaign_compass.narrative import NARRATIVE_PROMPT_VERSION
from campaign_compass.semantic_extractor import estimate_openai_cost_usd
from campaign_compass.semantic_schemas import SCHEMA_VERSION
from campaign_compass.vision_pipeline import VISION_PROMPT_VERSION, VISION_SCHEMA_VERSION
from .independent_verifier import DatasetEvalSummary

PROVIDER_ENV_KEYS: tuple[str, ...] = ("OPENAI_API_KEY",)

STRATUM_DESCRIPTIONS: dict[str, str] = {
    "ab_multi_delivery_pooling": "Two-arm comparisons with multiple delivery rows per arm requiring compatibility/disjointness audit",
    "creative_and_media_claims": "Video segment engagement or image/video creative claims bound to verified asset/timestamps",
    "future_effective_limits": "Ad limits reported before as_of whose effective_on date falls after decision_deadline",
    "incentive_economics": "Full-budget signed-contribution net_value alternatives requiring whole-outcome floor and >0 gate",
    "language_and_market_eligibility": "Language or market mismatch / multi-market eligibility boundary",
    "named_reference_directive": "Request explicitly naming a specific delivery, report, limit, or comparison ID",
    "pending_zero_or_partial": "Pending (unsettled null), measured 0, or partial_window outcome records",
    "repeated_outcome_snapshots": "Multiple outcome snapshots for the same delivery requiring authoritative pre-as_of selection",
    "signed_vs_dashboard": "Authority conflicts between signed handoffs, placeholders, provisional sheets, and dashboards",
    "test_cost_and_deadline": "Proposed future tests with per-arm spend, setup fees, run duration, and deadline fit",
    "unallocated_or_partial_budget": "Requests reserving unsupported budget or leaving valid unallocated funds",
    "unique_secondary_metrics": "Non-default secondary operators (>=, >, =, <) or non-7-day measurement windows",
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _ro_conn(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{path.resolve().as_posix()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _detect_configured_providers() -> list[str]:
    return [k for k in PROVIDER_ENV_KEYS if os.environ.get(k, "").strip()]


def _escape_md_cell(text: str, *, max_len: int = 180) -> str:
    clean = " ".join(str(text).replace("|", "\\|").split())
    if len(clean) > max_len:
        clean = clean[: max_len - 3] + "..."
    return clean


def _build_primary_source_stratum_notes(
    *,
    dataset_dir: Path,
    input_csv: Path,
    output_csv: Path,
    stratified_review_ids: dict[str, tuple[str, ...]],
) -> list[dict[str, str]]:
    """Inspect primary SQLite/CSV records directly for each stratum representative."""
    with input_csv.open("r", encoding="utf-8", newline="") as fh:
        req_by_id = {r["case_id"]: r for r in csv.DictReader(fh)}
    out_by_id: dict[str, dict[str, str]] = {}
    if output_csv.is_file():
        with output_csv.open("r", encoding="utf-8", newline="") as fh:
            out_by_id = {r["case_id"]: r for r in csv.DictReader(fh)}

    sc_conn = _ro_conn(dataset_dir / "case_scopes.sqlite")
    del_conn = _ro_conn(dataset_dir / "delivery_report.sqlite")
    or_conn = _ro_conn(dataset_dir / "outcome_reports.sqlite")
    al_conn = _ro_conn(dataset_dir / "ad_limits.sqlite")
    ab_conn = _ro_conn(dataset_dir / "ab_tests.sqlite")
    try:
        rows: list[dict[str, str]] = []
        used_cids: set[str] = set()
        for stratum in sorted(stratified_review_ids, key=lambda k: len(stratified_review_ids[k])):
            cids = stratified_review_ids[stratum]
            if not cids:
                continue
            rep_cid = next((c for c in cids if c not in used_cids), cids[0])
            used_cids.add(rep_cid)
            req = req_by_id.get(rep_cid, {})
            out = out_by_id.get(rep_cid, {})
            scope_ids = [
                r["scope_id"]
                for r in sc_conn.execute("SELECT scope_id FROM case_scopes WHERE case_id = ?", (rep_cid,)).fetchall()
            ]
            deliv_ids: list[str] = []
            if scope_ids:
                ph = ",".join("?" for _ in scope_ids)
                deliv_ids = [
                    r["delivery_id"]
                    for r in del_conn.execute(
                        f"SELECT delivery_id FROM delivery_report WHERE scope_id IN ({ph})", scope_ids
                    ).fetchall()
                ]
            lim_cnt = 0
            if scope_ids:
                ph = ",".join("?" for _ in scope_ids)
                lim_cnt = al_conn.execute(
                    f"SELECT COUNT(*) AS n FROM ad_limits WHERE scope_id IN ({ph})", scope_ids
                ).fetchone()["n"]
            ab_ids: list[str] = []
            if deliv_ids:
                ph = ",".join("?" for _ in deliv_ids)
                ab_ids = sorted(
                    {
                        r["comparison_id"]
                        for r in ab_conn.execute(
                            f"SELECT DISTINCT comparison_id FROM ab_tests WHERE delivery_id IN ({ph})", deliv_ids
                        ).fetchall()
                    }
                )
            out_cnt = 0
            if deliv_ids:
                ph = ",".join("?" for _ in deliv_ids)
                out_cnt = or_conn.execute(
                    f"SELECT COUNT(*) AS n FROM outcome_reports WHERE delivery_id IN ({ph})", deliv_ids
                ).fetchone()["n"]

            allocs = json.loads(out.get("allocations_json", "[]") or "[]")
            unalloc = out.get("unallocated_budget_usd", "N/A")
            alloc_desc = ", ".join(
                f"{a.get('ad_variant_id')}@${a.get('allocation_usd')}" for a in allocs
            ) or "none ($0 allocated)"

            rows.append(
                {
                    "stratum": stratum,
                    "description": STRATUM_DESCRIPTIONS.get(stratum, stratum),
                    "case_id": rep_cid,
                    "objective": req.get("objective", ""),
                    "as_of": req.get("as_of", ""),
                    "deadline": req.get("decision_deadline", ""),
                    "source_profile": (
                        f"scopes={len(scope_ids)}, delivs={len(deliv_ids)}, "
                        f"outcomes={out_cnt}, limits={lim_cnt}, ab_tests={ab_ids or []}"
                    ),
                    "emitted_plan": f"{alloc_desc}; unallocated=${unalloc}",
                }
            )
        rows.sort(key=lambda r: r["stratum"])
        return rows
    finally:
        for conn in (sc_conn, del_conn, or_conn, al_conn, ab_conn):
            conn.close()


def write_evaluation_markdown(
    *,
    summary: DatasetEvalSummary,
    dataset_dir: Path,
    input_csv: Path,
    output_csv: Path,
    report_path: Path,
    trace_jsonl: Path | None = None,
    code_commit: str | None = None,
) -> Path:
    """Write complete evaluation.md with executive summary, 12-stratum audit, and all verdicts."""
    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    configured_keys = _detect_configured_providers()
    judge_status = (
        f"available ({', '.join(configured_keys)})"
        if configured_keys
        else "disabled_unconfigured (no provider API key configured; advisory judge omitted without fabricating scores)"
    )

    stratum_notes = _build_primary_source_stratum_notes(
        dataset_dir=dataset_dir,
        input_csv=input_csv,
        output_csv=output_csv,
        stratified_review_ids=summary.stratified_review_ids,
    )

    lines: list[str] = [
        "# Independent Campaign Compass Evaluation Report",
        "",
        f"- **Generated At (UTC):** `{now_utc}`",
        f"- **Code Commit:** `{code_commit or 'unknown'}`",
        f"- **Input CSV:** `{input_csv.as_posix()}`",
        f"- **Evaluated Output CSV:** `{output_csv.as_posix()}`",
        f"- **Trace JSONL:** `{trace_jsonl.as_posix() if trace_jsonl else 'none'}`",
        f"- **Advisory Model Judge Status:** `{judge_status}`",
        "",
        "## Executive Summary",
        "",
        "| Metric | Value |",
        "| --- | ---: |",
        f"| Total Scored Requests | {summary.total_cases} |",
        f"| PASS Verdicts | {summary.pass_count} |",
        f"| FAIL Verdicts | {summary.fail_count} |",
        f"| WARN Verdicts | {summary.warn_count} |",
        f"| File-Level Structural Errors | {len(summary.structural_errors)} |",
        "",
        "> **Evaluator Scope Note:** A `PASS` verdict verifies structural CSV/JSON validity, case provenance and `as_of` cutoff discipline, eligibility and cap compliance, deterministic `Decimal` arithmetic/net-value reconciliation, A/B arm/pooling discipline, grounded creative/media references, and numeric fact-sheet consistency. When **Advisory Model Judge Status** is `disabled_unconfigured`, `PASS` does not represent a live LLM judge or human semantic optimality grade.",
        "",
    ]

    if summary.structural_errors:
        lines.append("### Structural Errors")
        lines.append("")
        for err in summary.structural_errors:
            lines.append(f"- `{err}`")
        lines.append("")

    lines.extend(["## Rule Failure Category Counts", ""])
    if summary.failure_category_counts:
        lines.append("| Rule ID | Count |")
        lines.append("| --- | ---: |")
        for rule_id, cnt in sorted(summary.failure_category_counts.items()):
            lines.append(f"| `{rule_id}` | {cnt} |")
    else:
        lines.append("Zero rule failures detected (`{}`).")
    lines.append("")

    lines.extend(
        [
            "## Stratified Semantic Audit (Primary Source Cross-Check)",
            "",
            "Representative cases selected purely by generic structural/evidence predicates (no case-ID hardcoding) and verified directly against read-only CSV/SQLite inputs:",
            "",
            "| Stratum | Case ID | Objective (`as_of` / `deadline`) | Primary Source Profile | Emitted Plan | Stratum Focus |",
            "| --- | --- | --- | --- | --- | --- |",
        ]
    )
    for item in stratum_notes:
        lines.append(
            f"| `{item['stratum']}` | `{item['case_id']}` | "
            f"`{item['objective']}` (`{item['as_of']}` / `{item['deadline']}`) | "
            f"{_escape_md_cell(item['source_profile'])} | "
            f"{_escape_md_cell(item['emitted_plan'])} | "
            f"{_escape_md_cell(item['description'])} |"
        )
    lines.append("")

    lines.extend(
        [
            f"## Per-Request Independent Verdicts ({len(summary.verdicts)} Cases)",
            "",
            "| case_id | verdict | failed_rules | warning_rules | source_ids | trace_status | reason |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
    )
    for v in summary.verdicts:
        failed = ", ".join(v.failed_rules) if v.failed_rules else "-"
        warns = ", ".join(v.warning_rules) if v.warning_rules else "-"
        sids = ", ".join(v.source_ids[:8]) if v.source_ids else "-"
        tstat = v.trace_status or "none"
        reason = _escape_md_cell(v.summary_reason, max_len=200)
        lines.append(f"| `{v.case_id}` | **{v.verdict}** | `{failed}` | `{warns}` | `{sids}` | `{tstat}` | {reason} |")

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return report_path


def _resolve_stage_cost(
    explicit_cost: Any,
    *,
    provider_label: str,
    model_name: str,
    input_tokens: int,
    output_tokens: int,
    base_url_env: str | None,
) -> Decimal | None:
    """Resolve stage USD cost cleanly once, never double-counting explicit and estimated costs."""
    if explicit_cost is not None:
        return Decimal(str(explicit_cost))
    if provider_label in ("rule_fallback", "deterministic_fallback", "unconfigured", "offline"):
        return None
    if provider_label == "ollama_openai_compatible" or is_local_base_url(base_url_env):
        return Decimal("0")
    eff_cost, _ = estimate_openai_cost_usd(
        model_name, input_tokens, output_tokens, base_url=base_url_env
    )
    return eff_cost


def write_usage_report_markdown(
    *,
    report_path: Path,
    run_command: str,
    code_commit: str,
    dataset_dir: Path,
    input_csv: Path,
    output_csv: Path,
    trace_jsonl: Path,
    started_at_utc: str,
    finished_at_utc: str,
    elapsed_seconds: float,
    repro_csv: Path | None = None,
    repro_numeric_match: bool | None = None,
    pricing_note: str = "Offline deterministic fallback executed ($0.0000 live API spend; no provider keys set).",
) -> Path:
    """Aggregate exact model/provider/token/retry/cache/fallback metrics from trace JSONL."""
    traces: list[dict[str, Any]] = []
    if trace_jsonl.is_file():
        for ln in trace_jsonl.read_text(encoding="utf-8").splitlines():
            if ln.strip():
                traces.append(json.loads(ln))

    total_reqs = len(traces)
    state_counts = Counter(t.get("final_state", "unknown") for t in traces)
    fallback_rows = sum(1 for t in traces if t.get("fallback_applied"))
    validator_pass_rows = sum(1 for t in traces if t.get("validator_passed"))
    error_code_counts: Counter[str] = Counter()
    fallback_reason_counts: Counter[str] = Counter()

    # Track per-(stage, provider, model) real call stats
    stage_stats: dict[tuple[str, str, str], dict[str, Any]] = defaultdict(
        lambda: {
            "calls": 0,
            "live_api_calls": 0,
            "cache_hits": 0,
            "retries": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "cost_usd": Decimal("0"),
            "fallback_count": 0,
        }
    )

    total_input_tokens = 0
    total_output_tokens = 0
    total_live_api_calls = 0
    total_cost_usd = Decimal("0")
    base_url_env = os.environ.get("OPENAI_BASE_URL", "").strip() or None

    for t in traces:
        for ec in t.get("error_codes") or []:
            error_code_counts[str(ec)] += 1
        for fr in t.get("fallback_reasons") or []:
            fallback_reason_counts[str(fr)] += 1

        ext = t.get("extraction_telemetry")
        if isinstance(ext, dict):
            prov = str(ext.get("provider") or "unknown")
            mod = str(ext.get("model_name") or "unknown")
            st = stage_stats[("semantic_extraction", prov, mod)]
            st["calls"] += 1
            is_live = prov not in ("rule_fallback", "deterministic_fallback", "unconfigured", "offline")
            ext_failed = (
                not is_live
                or "semantic_extraction_fallback_unparseable" in (t.get("fallback_reasons") or [])
                or str(ext.get("cost_status") or "") == "unavailable"
            )
            if ext_failed:
                st["fallback_count"] += 1
            if is_live and not ext.get("cache_hit") and ext.get("input_tokens") is not None:
                st["live_api_calls"] += 1
                total_live_api_calls += 1
            if ext.get("cache_hit"):
                st["cache_hits"] += 1
            st["retries"] += int(ext.get("retry_count") or 0)
            in_tok = int(ext.get("input_tokens") or 0)
            out_tok = int(ext.get("output_tokens") or 0)
            st["input_tokens"] += in_tok
            st["output_tokens"] += out_tok
            total_input_tokens += in_tok
            total_output_tokens += out_tok
            stage_cost = _resolve_stage_cost(
                ext.get("estimated_cost_usd"),
                provider_label=prov,
                model_name=mod,
                input_tokens=in_tok,
                output_tokens=out_tok,
                base_url_env=base_url_env,
            )
            if stage_cost is not None:
                st["cost_usd"] += stage_cost
                total_cost_usd += stage_cost

        vis = t.get("vision_telemetry")
        if isinstance(vis, dict) and (
            int(vis.get("inspected_frames_count") or 0) > 0
            or int(vis.get("prompt_tokens") or 0) > 0
            or int(vis.get("cache_hits") or 0) > 0
            or int(vis.get("cache_misses") or 0) > 0
            or bool(vis.get("limitations"))
        ):
            mod = str(vis.get("model_id") or "unconfigured")
            raw_prov = str(vis.get("provider_label") or "").strip()
            if raw_prov and raw_prov != "unconfigured":
                prov = raw_prov
            elif vis.get("capability_available"):
                prov = "ollama_openai_compatible" if is_local_base_url(base_url_env) else "openai"
            else:
                prov = raw_prov or "unconfigured"
            st = stage_stats[("vision_inspection", prov, mod)]
            st["calls"] += 1
            cache_misses = int(vis.get("cache_misses") or 0)
            if vis.get("capability_available") and cache_misses > 0:
                st["live_api_calls"] += cache_misses
                total_live_api_calls += cache_misses
            if not vis.get("capability_available"):
                st["fallback_count"] += 1
            st["cache_hits"] += int(vis.get("cache_hits") or 0)
            st["retries"] += int(vis.get("retry_count") or 0)
            in_tok = int(vis.get("prompt_tokens") or 0)
            out_tok = int(vis.get("completion_tokens") or 0)
            st["input_tokens"] += in_tok
            st["output_tokens"] += out_tok
            total_input_tokens += in_tok
            total_output_tokens += out_tok
            stage_cost = _resolve_stage_cost(
                vis.get("estimated_cost_usd"),
                provider_label=prov,
                model_name=mod,
                input_tokens=in_tok,
                output_tokens=out_tok,
                base_url_env=base_url_env,
            )
            if stage_cost is not None:
                st["cost_usd"] += stage_cost
                total_cost_usd += stage_cost

        nar = t.get("narrative_telemetry")
        if isinstance(nar, dict):
            prov = str(nar.get("provider") or "unknown")
            mod = str(nar.get("model_name") or "unknown")
            st = stage_stats[("narrative_synthesis", prov, mod)]
            st["calls"] += 1
            is_live = not nar.get("fallback_used") and prov not in ("deterministic_fallback", "unconfigured", "offline")
            if is_live and not nar.get("cache_hit"):
                st["live_api_calls"] += 1
                total_live_api_calls += 1
            if nar.get("cache_hit"):
                st["cache_hits"] += 1
            if nar.get("fallback_used"):
                st["fallback_count"] += 1
            st["retries"] += int(nar.get("retry_count") or 0)
            in_tok = int(nar.get("input_tokens") or 0)
            out_tok = int(nar.get("output_tokens") or 0)
            st["input_tokens"] += in_tok
            st["output_tokens"] += out_tok
            total_input_tokens += in_tok
            total_output_tokens += out_tok
            stage_cost = _resolve_stage_cost(
                nar.get("estimated_cost_usd"),
                provider_label=prov,
                model_name=mod,
                input_tokens=in_tok,
                output_tokens=out_tok,
                base_url_env=base_url_env,
            )
            if stage_cost is not None:
                st["cost_usd"] += stage_cost
                total_cost_usd += stage_cost

    out_sha = sha256_file(output_csv) if output_csv.is_file() else "missing"
    in_sha = sha256_file(input_csv) if input_csv.is_file() else "missing"
    repro_sha = sha256_file(repro_csv) if (repro_csv and repro_csv.is_file()) else None

    configured = _detect_configured_providers()
    denom = max(total_reqs, 1)
    avg_in = total_input_tokens / denom
    avg_out = total_output_tokens / denom
    avg_tot = (total_input_tokens + total_output_tokens) / denom
    avg_cost = total_cost_usd / Decimal(denom)

    dataset_hashes: list[tuple[str, int, str]] = []
    for f in sorted(dataset_dir.iterdir()):
        if f.is_file() and f.suffix in (".csv", ".sqlite"):
            dataset_hashes.append((f.name, f.stat().st_size, sha256_file(f)))

    lines: list[str] = [
        "# Campaign Compass Usage & Reproducibility Report",
        "",
        "## Exact Production Run Metadata",
        "",
        f"- **Exact Run Command:** `{run_command}`",
        f"- **Git Commit SHA:** `{code_commit}`",
        f"- **Package Version:** `{__version__}`",
        f"- **Extraction Schema Version:** `{SCHEMA_VERSION}`",
        f"- **Narrative Prompt Version:** `{NARRATIVE_PROMPT_VERSION}`",
        f"- **Vision Prompt / Schema Version:** `{VISION_PROMPT_VERSION}` / `{VISION_SCHEMA_VERSION}`",
        f"- **Started At (UTC):** `{started_at_utc}`",
        f"- **Finished At (UTC):** `{finished_at_utc}`",
        f"- **Total Wall Runtime (seconds):** `{elapsed_seconds:.3f}`",
        f"- **Configured Provider Env Vars:** `{configured if configured else 'none (all unset)'}`",
        f"- **Input CSV (`{input_csv.as_posix()}` SHA-256):** `{in_sha}`",
        f"- **Output CSV (`{output_csv.as_posix()}` SHA-256):** `{out_sha}`",
    ]
    if repro_sha is not None:
        exact_match = repro_sha == out_sha
        lines.append(f"- **Clean Reproducibility Check (`{repro_csv.as_posix()}` SHA-256):** `{repro_sha}` (byte_identical=`{exact_match}`, numeric_decisions_identical=`{repro_numeric_match}`)")
    lines.append("")

    lines.extend(
        [
            "## Aggregate Usage, Token, Cost & Reliability Metrics",
            "",
            "| Metric | Observed Value |",
            "| --- | ---: |",
            f"| Total Requests Processed | {total_reqs} |",
            f"| Validator Pass Count | {validator_pass_rows} |",
            f"| Fallback / Degraded Rows (Any Stage) | {fallback_rows} |",
            f"| Live External LLM API Calls | {total_live_api_calls} |",
            f"| Total Input Tokens | {total_input_tokens} |",
            f"| Total Output Tokens | {total_output_tokens} |",
            f"| Total Combined Tokens | {total_input_tokens + total_output_tokens} |",
            f"| Average Input Tokens / Request | {avg_in:.4f} |",
            f"| Average Output Tokens / Request | {avg_out:.4f} |",
            f"| Average Total Tokens / Request | {avg_tot:.4f} |",
            f"| Total Estimated API Cost (USD) | ${total_cost_usd:.4f} |",
            f"| Average Estimated Cost / Request (USD) | ${avg_cost:.6f} |",
            "",
            f"> **Pricing & Limitation Note:** {pricing_note}",
            "",
            "## Provider / Model Breakdown (From Trace JSONL)",
            "",
            "| Stage | Provider | Model | Calls | Live API Calls | Fallbacks | Cache Hits | Retries | Input Tokens | Output Tokens | Est. Cost (USD) |",
            "| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
    )
    if stage_stats:
        for (stage, prov, mod), st in sorted(stage_stats.items()):
            lines.append(
                f"| `{stage}` | `{prov}` | `{mod}` | {st['calls']} | {st['live_api_calls']} | "
                f"{st['fallback_count']} | {st['cache_hits']} | {st['retries']} | "
                f"{st['input_tokens']} | {st['output_tokens']} | ${st['cost_usd']:.4f} |"
            )
    else:
        lines.append("| - | `none` | `none` | 0 | 0 | 0 | 0 | 0 | 0 | 0 | $0.0000 |")
    lines.append("")

    lines.extend(["## Final State & Fallback Reasons", "", "| Category | Key | Count |", "| --- | --- | ---: |"])
    for k, v in sorted(state_counts.items()):
        lines.append(f"| `final_state` | `{k}` | {v} |")
    for k, v in sorted(fallback_reason_counts.items()):
        lines.append(f"| `fallback_reason` | `{k}` | {v} |")
    for k, v in sorted(error_code_counts.items()):
        lines.append(f"| `error_code` | `{k}` | {v} |")
    lines.append("")

    lines.extend(["## Dataset Baseline Hashes (Immutable Inputs)", "", "| File | Bytes | SHA-256 |", "| --- | ---: | --- |"])
    for fname, sz, sh in dataset_hashes:
        lines.append(f"| `{fname}` | {sz} | `{sh}` |")

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return report_path
