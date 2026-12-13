"""Official CSV contract writer for Campaign Compass (UTF-8, LF, exact JSON schema).

Produces rows solely from validated CampaignPlan objects:
- Exact header order matching dataset/output.csv
- Compact valid JSON arrays ([] for empty)
- Exact null vs measured 0 vs Decimal precision semantics
- RF 4180 CSV escaping with LF (\\n) line endings
"""

from __future__ import annotations

import csv
import json
from decimal import Decimal
from pathlib import Path
from typing import Any, Sequence

from .contracts import (
    CampaignPlan,
    ComparisonEntry,
    ComparisonStatus,
    CreativeRecommendationEntry,
    DecisionMetricEntry,
)
from .metrics import quantize_2dp_half_even

OUTPUT_CSV_COLUMNS: tuple[str, ...] = (
    "case_id",
    "allocations_json",
    "unallocated_budget_usd",
    "decision_metrics_json",
    "creative_recommendations_json",
    "comparisons_json",
    "evidence_refs_json",
    "rationale",
)

OUTPUT_CSV_HEADER: str = ",".join(OUTPUT_CSV_COLUMNS)


class CsvSerializationError(ValueError):
    """Raised when CampaignPlan serialization fails structural output checks."""


def decimal_to_json_number(val: Decimal | int | None) -> int | float | None:
    """Convert numeric metric/currency value to exact JSON int or 2dp float, preserving None/0."""
    if val is None:
        return None
    if isinstance(val, int) and not isinstance(val, bool):
        return val
    q = quantize_2dp_half_even(val)
    if q == q.to_integral_value():
        return int(q)
    return float(q)


def format_decimal_usd_str(val: Decimal) -> str:
    """Format Decimal USD currency cleanly for CSV unallocated_budget_usd column."""
    q = quantize_2dp_half_even(val)
    if q == q.to_integral_value():
        return str(int(q))
    return format(q.normalize(), "f")


def decision_metric_to_dict(entry: DecisionMetricEntry) -> dict[str, Any]:
    """Serialize one DecisionMetricEntry matching dataset/output_json.md."""
    payload: dict[str, Any] = {
        "ad_variant_id": entry.ad_variant_id,
        "scope": {"scope_id": entry.scope.scope_id},
        "primary": {
            "name": entry.primary.name,
            "value": decimal_to_json_number(entry.primary.value),
            "unit": entry.primary.unit,
            "status": entry.primary.status.value,
        },
    }
    if entry.secondary is not None:
        payload["secondary"] = {
            "name": entry.secondary.name,
            "value": decimal_to_json_number(entry.secondary.value),
            "unit": entry.secondary.unit,
            "status": entry.secondary.status.value,
            "operator": entry.secondary.operator.value,
            "limit": decimal_to_json_number(entry.secondary.limit),
            "meets_limit": entry.secondary.meets_limit,
        }
    return payload


def creative_recommendation_to_dict(entry: CreativeRecommendationEntry) -> dict[str, Any]:
    """Serialize one CreativeRecommendationEntry matching dataset/output_json.md."""
    payload: dict[str, Any] = {
        "ad_variant_id": entry.ad_variant_id,
        "element": entry.element,
        "proposed_change": entry.proposed_change,
    }
    if entry.reference is not None:
        payload["reference"] = entry.reference
    return payload


def comparison_to_dict(entry: ComparisonEntry) -> dict[str, Any]:
    """Serialize one ComparisonEntry matching analyzed vs proposed official fields."""
    payload: dict[str, Any] = {
        "status": entry.status.value,
        "comparison_id": entry.comparison_id,
        "arms": list(entry.arms),
        "varied": list(entry.varied),
        "held_fixed": list(entry.held_fixed),
    }
    if entry.status == ComparisonStatus.ANALYZED:
        payload["finding"] = entry.finding or ""
    else:
        payload["decision_rule"] = entry.decision_rule or ""
        if entry.estimated_cost_usd is not None:
            payload["estimated_cost_usd"] = decimal_to_json_number(entry.estimated_cost_usd)
        if entry.available_for_test_usd is not None:
            payload["available_for_test_usd"] = decimal_to_json_number(entry.available_for_test_usd)
        if entry.fits_budget is not None:
            payload["fits_budget"] = entry.fits_budget
        if entry.fits_deadline is not None:
            payload["fits_deadline"] = entry.fits_deadline
    return payload


def serialize_plan_to_csv_row(plan: CampaignPlan) -> list[str]:
    """Serialize one CampaignPlan into the exact 8 ordered CSV cells."""
    allocs_payload = [
        {
            "ad_variant_id": a.ad_variant_id,
            "scope": {"scope_id": a.scope.scope_id},
            "allocation_usd": decimal_to_json_number(a.allocation_usd),
        }
        for a in plan.allocations
    ]
    dm_payload = [decision_metric_to_dict(d) for d in plan.decision_metrics]
    cr_payload = [creative_recommendation_to_dict(c) for c in plan.creative_recommendations]
    cmp_payload = [comparison_to_dict(c) for c in plan.comparisons]
    ev_payload = [{"source_id": e.source_id, "detail": e.detail} for e in plan.evidence_refs]
    return [
        plan.case_id,
        json.dumps(allocs_payload, separators=(",", ":"), ensure_ascii=False),
        format_decimal_usd_str(plan.unallocated_budget_usd),
        json.dumps(dm_payload, separators=(",", ":"), ensure_ascii=False),
        json.dumps(cr_payload, separators=(",", ":"), ensure_ascii=False),
        json.dumps(cmp_payload, separators=(",", ":"), ensure_ascii=False),
        json.dumps(ev_payload, separators=(",", ":"), ensure_ascii=False),
        plan.rationale.replace("\r\n", " ").replace("\n", " ").strip(),
    ]


def verify_serialized_csv_structure(output_path: Path, expected_case_ids: Sequence[str] | None = None) -> None:
    """Fail closed if written CSV violates LF encoding, header order, JSON array types, or case_ids."""
    raw = output_path.read_bytes()
    if b"\r\n" in raw:
        raise CsvSerializationError(f"{output_path} contains CRLF endings instead of LF.")
    text = raw.decode("utf-8", errors="strict")
    lines = text.splitlines()
    if not lines or lines[0] != OUTPUT_CSV_HEADER:
        raise CsvSerializationError(f"Header mismatch in {output_path}: expected {OUTPUT_CSV_HEADER!r}")

    with output_path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        if tuple(reader.fieldnames or ()) != OUTPUT_CSV_COLUMNS:
            raise CsvSerializationError(f"Column order mismatch: {reader.fieldnames!r}")
        rows = list(reader)

    if expected_case_ids is not None:
        actual_ids = [r["case_id"] for r in rows]
        if actual_ids != list(expected_case_ids):
            raise CsvSerializationError(
                f"Expected {len(expected_case_ids)} rows with matching case_ids, got {len(actual_ids)}."
            )

    for row in rows:
        for col in (
            "allocations_json",
            "decision_metrics_json",
            "creative_recommendations_json",
            "comparisons_json",
            "evidence_refs_json",
        ):
            parsed = json.loads(row[col])
            if not isinstance(parsed, list):
                raise CsvSerializationError(f"{row['case_id']}: {col} is not a JSON array.")


class CsvOutputWriter:
    """Official CampaignPlan CSV writer producing validated UTF-8/LF outputs."""

    def write_csv(self, output_path: Path, plans: Sequence[CampaignPlan]) -> None:
        output_path.parent.mkdir(parents=True, exist_ok=True)
        rows = [serialize_plan_to_csv_row(p) for p in plans]
        with output_path.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh, lineterminator="\n")
            writer.writerow(list(OUTPUT_CSV_COLUMNS))
            writer.writerows(rows)
        verify_serialized_csv_structure(output_path, [p.case_id for p in plans])
