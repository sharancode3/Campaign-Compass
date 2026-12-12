"""Independent Stage 09 evaluator CLI for Campaign Compass."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

# Allow direct invocation via `python code/evaluation/main.py`
CODE_DIR = Path(__file__).resolve().parents[1]
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from campaign_compass import __version__
from campaign_compass.config import ConfigurationError, load_config
from evaluation.independent_verifier import evaluate_output_csv
from evaluation.report_builder import write_evaluation_markdown


def _detect_git_commit(repo_root: Path) -> str:
    try:
        return (
            subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo_root, text=True, stderr=subprocess.DEVNULL)
            .strip()
        )
    except Exception:
        return "unknown"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="campaign-compass-eval",
        description="Campaign Compass independent Stage 09 evaluator CLI.",
    )
    parser.add_argument("--dataset-dir", type=Path, default=None, help="Path to official dataset directory.")
    parser.add_argument("--input", type=Path, default=None, help="Path to input marketing requests CSV.")
    parser.add_argument("--output", type=Path, default=None, help="Path to generated output.csv to evaluate.")
    parser.add_argument("--trace-jsonl", type=Path, default=None, help="Optional sanitized trace JSONL path.")
    parser.add_argument("--report-md", type=Path, default=None, help="Optional path to write evaluation.md.")
    parser.add_argument("--json-report", type=Path, default=None, help="Optional path to write JSON summary.")
    parser.add_argument("--eval-samples", action="store_true", help="Evaluate against sample_marketing_requests.csv.")
    parser.add_argument("--config", type=Path, default=None, help="Path to non-secret JSON config file.")
    parser.add_argument("--info", action="store_true", help="Print evaluator status and exit.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        config = load_config(
            dataset_dir=args.dataset_dir,
            output_csv=args.output,
            config_file=args.config,
        )
    except ConfigurationError as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        return 2

    if args.info:
        print(
            json.dumps(
                {
                    "version": __version__,
                    "evaluator_status": "independent-stage09-ready",
                    "config": config.redacted_summary(),
                },
                indent=2,
            )
        )
        return 0

    dataset_dir = config.dataset_dir
    input_csv = args.input
    output_csv = config.output_csv
    if args.eval_samples:
        input_csv = input_csv or (dataset_dir / "sample_marketing_requests.csv")
        if args.output is None:
            output_csv = dataset_dir / "sample_output.csv"
    else:
        input_csv = input_csv or (dataset_dir / "marketing_requests.csv")

    summary = evaluate_output_csv(
        dataset_dir=dataset_dir,
        input_csv=input_csv,
        output_csv=output_csv,
        trace_jsonl=args.trace_jsonl,
    )

    if args.report_md is not None:
        write_evaluation_markdown(
            summary=summary,
            dataset_dir=dataset_dir,
            input_csv=input_csv,
            output_csv=output_csv,
            report_path=args.report_md,
            trace_jsonl=args.trace_jsonl,
            code_commit=_detect_git_commit(CODE_DIR.parent),
        )

    if args.json_report is not None:
        args.json_report.parent.mkdir(parents=True, exist_ok=True)
        args.json_report.write_text(
            json.dumps(asdict(summary), indent=2),
            encoding="utf-8",
            newline="\n",
        )

    print(
        json.dumps(
            {
                "output_csv": summary.output_csv,
                "input_csv": summary.input_csv,
                "total_cases": summary.total_cases,
                "pass_count": summary.pass_count,
                "fail_count": summary.fail_count,
                "warn_count": summary.warn_count,
                "structural_errors": list(summary.structural_errors),
                "failure_category_counts": summary.failure_category_counts,
                "report_md": str(args.report_md) if args.report_md else None,
            },
            indent=2,
        )
    )

    return 0 if (not summary.structural_errors and summary.fail_count == 0) else 1


if __name__ == "__main__":
    raise SystemExit(main())
