"""CLI entry point for Campaign Compass.

Supports --help, --info, and --validate-config without network calls or dataset
writes. Execution fails closed until credentials and downstream stages exist.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from campaign_compass import __version__
from campaign_compass.audit import audit_dataset
from campaign_compass.config import ConfigurationError, CredentialsMissingError, load_config
from campaign_compass.narrative import ExtractionAdapterAsNarrativeTransport
from campaign_compass.orchestrator import run_selected_cases
from campaign_compass.recovery import generate_and_validate_recovery_output
from campaign_compass.repository import DataIntegrityError
from campaign_compass.semantic_extractor import (
    FatalProviderError,
    OpenAIJsonTransport,
    verify_openai_model_json_compatibility,
)
from campaign_compass.vision_pipeline import OpenAIVisionTransport
from campaign_compass.writer import OUTPUT_CSV_HEADER

REPRESENTATIVE_CASE_IDS: tuple[str, ...] = (
    "case_38",   # cost_per_outcome clean structured (no semantic extraction needed)
    "case_54",   # max_confirmed_outcomes indivisible fixed block
    "case_293",  # max_confirmed_outcomes discrete fixed-bundle knapsack
    "case_59",   # net_value signed incentive full-budget alternatives
    "case_58",   # completed AB comparison with pending multi-delivery arm
    "case_161",  # completed AB comparison with pooled secondary failure
    "case_50",   # rollout + future test quote + deadline feasibility
    "case_236",  # selective media & video_segment_metrics recommendation
    "case_470",  # all-negative incentive alternatives -> full unallocated
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="campaign-compass",
        description="Campaign Compass CLI for HackerRank Orchestrate December 2026.",
    )
    parser.add_argument("--input", type=Path, default=None, help="Path to input requests CSV.")
    parser.add_argument("--output", type=Path, default=None, help="Path to output CSV.")
    parser.add_argument("--dataset-dir", type=Path, default=None, help="Path to official dataset directory.")
    parser.add_argument("--config", type=Path, default=None, help="Path to non-secret JSON config file.")
    parser.add_argument(
        "--info",
        action="store_true",
        help="Print resolved paths, output contract header, and redacted provider status without network calls.",
    )
    parser.add_argument(
        "--validate-config",
        action="store_true",
        help="Validate dataset layout and configuration locally without fabricating predictions.",
    )
    parser.add_argument(
        "--audit-data",
        action="store_true",
        help="Run a read-only schema, inventory, join, and SHA-256 immutability audit over the dataset.",
    )
    parser.add_argument(
        "--recovery-output",
        action="store_true",
        help="Generate and validate Stage 05 provisional deterministic recovery output CSV without LLM calls.",
    )
    parser.add_argument(
        "--cases",
        nargs="+",
        default=None,
        help="Optional subset of case_ids to run through the Stage 08 orchestrator.",
    )
    parser.add_argument(
        "--representative",
        action="store_true",
        help="Run representative end-to-end branches through the bounded Stage 08 orchestrator.",
    )
    parser.add_argument(
        "--trace-output",
        type=Path,
        default=None,
        help="Optional JSONL path for sanitized per-case trace telemetry.",
    )
    parser.add_argument(
        "--usage-report",
        type=Path,
        default=None,
        help="Optional Markdown path to write usage_report.md directly from this run's traces.",
    )
    parser.add_argument(
        "--check-model",
        action="store_true",
        help="Verify configured OpenAI model availability and JSON-mode compatibility with a tiny live probe.",
    )
    parser.add_argument(
        "--allow-offline-fallback",
        action="store_true",
        help="Allow graceful deterministic fallback when model API credentials are unconfigured.",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        config = load_config(
            dataset_dir=args.dataset_dir,
            input_csv=args.input,
            output_csv=args.output,
            config_file=args.config,
        )
    except ConfigurationError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2

    if args.info:
        payload = {
            "version": __version__,
            "output_csv_header": OUTPUT_CSV_HEADER,
            "config": config.redacted_summary(),
        }
        print(json.dumps(payload, indent=2))
        return 0

    if args.validate_config:
        missing = config.validate_dataset_layout()
        header_path = config.dataset_dir / "output.csv"
        header_matches = False
        if header_path.is_file():
            first_line = header_path.read_text(encoding="utf-8").splitlines()[0].strip()
            header_matches = first_line == OUTPUT_CSV_HEADER
        result = {
            "version": __version__,
            "dataset_valid": not missing and header_matches,
            "output_template_matches": header_matches,
            "missing": missing,
            "config": config.redacted_summary(),
        }
        print(json.dumps(result, indent=2))
        if missing or not header_matches:
            return 2
        return 0

    if args.check_model:
        try:
            probe = verify_openai_model_json_compatibility(config)
        except (CredentialsMissingError, FatalProviderError) as exc:
            print(f"Model check failed: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(probe, indent=2))
        return 0 if probe.get("json_mode_verified") else 2

    if args.audit_data:
        try:
            report = audit_dataset(config.dataset_dir)
        except DataIntegrityError as exc:
            print(f"Data audit failed: {exc}", file=sys.stderr)
            return 2
        print(json.dumps(report, indent=2))
        return 0 if report["immutability"]["hashes_unchanged"] else 2

    if args.recovery_output:
        missing = config.validate_dataset_layout()
        if missing:
            print("Dataset validation failed:", file=sys.stderr)
            for item in missing:
                print(f"  - {item}", file=sys.stderr)
            return 2
        summary = generate_and_validate_recovery_output(
            dataset_dir=config.dataset_dir,
            input_csv=config.input_csv,
            output_path=config.output_csv,
        )
        payload = {
            "stage": "stage-05-provisional-recovery",
            "output_path": str(summary.output_path),
            "total_cases": summary.total_cases,
            "cases_with_allocations": summary.cases_with_allocations,
            "cases_fully_unallocated": summary.cases_fully_unallocated,
            "mode_counts": summary.mode_counts,
            "violation_count": len(summary.violations),
            "violations": list(summary.violations[:20]),
        }
        print(json.dumps(payload, indent=2))
        return 0 if not summary.violations else 2

    missing = config.validate_dataset_layout()
    if missing:
        print("Dataset validation failed:", file=sys.stderr)
        for item in missing:
            print(f"  - {item}", file=sys.stderr)
        return 2

    case_filter = (
        list(REPRESENTATIVE_CASE_IDS)
        if args.representative
        else (list(args.cases) if args.cases else None)
    )
    out_csv = (
        args.output
        if args.output is not None
        else (
            config.repo_root / ".cache" / "representative_output.csv"
            if (args.representative or args.cases)
            else config.output_csv
        )
    )
    trace_path = (
        args.trace_output
        if args.trace_output is not None
        else (config.repo_root / ".cache" / "traces" / "run_trace.jsonl")
    )

    if config.has_credentials():
        try:
            config.require_credentials()
        except CredentialsMissingError as exc:
            print(f"Fail-closed: {exc}", file=sys.stderr)
            return 2
        ext_tr = OpenAIJsonTransport(config)
        nar_tr = ExtractionAdapterAsNarrativeTransport(ext_tr)
        vis_tr = OpenAIVisionTransport(model_id=config.effective_vision_model_name(), base_url=config.base_url)
    else:
        if not args.allow_offline_fallback:
            try:
                config.require_credentials()
            except CredentialsMissingError as exc:
                print(f"Fail-closed: {exc}", file=sys.stderr)
                return 2
        ext_tr = None
        nar_tr = None
        vis_tr = None

    started_dt = datetime.now(timezone.utc)
    t0_mono = time.perf_counter()
    outputs, written_trace = run_selected_cases(
        dataset_dir=config.dataset_dir,
        input_csv=config.input_csv,
        output_csv=out_csv,
        trace_jsonl=trace_path,
        case_ids=case_filter,
        extraction_transport=ext_tr,
        narrative_transport=nar_tr,
        vision_transport=vis_tr,
        allow_offline_fallback=args.allow_offline_fallback,
        progress=True,
    )
    elapsed_sec = round(time.perf_counter() - t0_mono, 3)
    finished_dt = datetime.now(timezone.utc)

    usage_report_written: str | None = None
    if args.usage_report is not None and written_trace is not None:
        from evaluation.report_builder import write_usage_report_markdown

        try:
            commit_sha = subprocess.check_output(
                ["git", "rev-parse", "HEAD"], cwd=config.repo_root, text=True, stderr=subprocess.DEVNULL
            ).strip()
        except Exception:
            commit_sha = "unknown"
        if config.is_local_openai_compatible_endpoint():
            vis_model = config.effective_vision_model_name()
            model_desc = (
                f"text model {config.model_name!r} and vision model {vis_model!r}"
                if vis_model != config.model_name
                else f"model {config.model_name!r}"
            )
            pricing_note = (
                f"Executed locally via {config.effective_transport_provider_label()} endpoint "
                f"({config.base_url}) with {model_desc}; $0.0000 cloud API billing."
            )
        elif config.has_credentials():
            pricing_note = (
                f"Executed via {config.provider} model {config.model_name!r}; "
                "USD estimate uses published non-cached token rates where configured."
            )
        else:
            pricing_note = (
                "No live provider credentials configured; executed deterministic offline fallback ($0.0000 spend)."
            )
        write_usage_report_markdown(
            report_path=args.usage_report,
            run_command="python " + " ".join(sys.argv),
            code_commit=commit_sha,
            dataset_dir=config.dataset_dir,
            input_csv=config.input_csv,
            output_csv=out_csv,
            trace_jsonl=written_trace,
            started_at_utc=started_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            finished_at_utc=finished_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
            elapsed_seconds=elapsed_sec,
            pricing_note=pricing_note,
        )
        usage_report_written = str(args.usage_report)

    passed_count = sum(1 for o in outputs if o.evaluation.passed)
    fallback_count = sum(1 for o in outputs if o.trace.fallback_applied)
    payload = {
        "stage": "stage-08-bounded-orchestration",
        "output_csv": str(out_csv),
        "trace_jsonl": str(written_trace) if written_trace else None,
        "usage_report_md": usage_report_written,
        "cases_run": len(outputs),
        "passed": passed_count,
        "failed": len(outputs) - passed_count,
        "fallback_cases": fallback_count,
        "elapsed_seconds": elapsed_sec,
        "provider_label": config.effective_transport_provider_label(),
        "credentials_configured": config.has_credentials(),
    }
    print(json.dumps(payload, indent=2))
    return 0 if passed_count == len(outputs) else 2


if __name__ == "__main__":
    raise SystemExit(main())
