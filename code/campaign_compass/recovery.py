"""Stage 05 provisional recovery CSV generation and hard structural/constraint verification.

Produces a schema-valid, reproducible output.csv without LLM interpretation,
comparisons, or media checks (which remain pending Stages 06-08). Never alters
dataset inputs and checks every row against hard structural, eligibility,
cutoff, cap, and exact Decimal budget reconciliation rules.
"""

from __future__ import annotations

import csv
import json
from collections import defaultdict
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Sequence

from .allocator import AllocationResult, allocate_budget
from .contracts import (
    CampaignPlan,
    DecisionMetricEntry,
    EvidencePacket,
    MarketingRequest,
    MetricStatus,
)
from .decision import build_decision_spec
from .metrics import ZERO, quantize_2dp_half_even
from .repository import SqliteCampaignRepository
from .resolver import CaseEvidenceResolution, resolve_case_evidence
from .semantic_schemas import ApprovalState
from .writer import (
    OUTPUT_CSV_COLUMNS,
    OUTPUT_CSV_HEADER,
    decision_metric_to_dict,
    decimal_to_json_number,
    format_decimal_usd_str,
    serialize_plan_to_csv_row,
)


def _format_decimal_usd_str(val: Decimal) -> str:
    return format_decimal_usd_str(val)


def _build_provisional_rationale(req: MarketingRequest, alloc: AllocationResult) -> str:
    if alloc.allocations:
        parts = [
            f"{a.ad_variant_id}@{a.scope.scope_id}=${_format_decimal_usd_str(a.allocation_usd)}"
            for a in alloc.allocations
        ]
        summary = (
            f"Provisional Stage 05 allocation ({alloc.allocation_mode.value}) for "
            f"objective={req.objective.value}: {', '.join(parts)}; "
            f"unallocated=${_format_decimal_usd_str(alloc.unallocated_budget_usd)} "
            f"({alloc.unallocated_reason})."
        )
    else:
        summary = (
            f"Provisional Stage 05 allocation ({alloc.allocation_mode.value}) left full "
            f"${_format_decimal_usd_str(req.budget_usd)} unallocated "
            f"({alloc.unallocated_reason})."
        )
    return (
        f"{summary} Cutoff as_of={req.as_of.isoformat()} applied; "
        "Stage 06-08 comparisons, media checks, and narrative synthesis pending."
    )


def allocation_result_to_campaign_plan(
    req: MarketingRequest,
    alloc: AllocationResult,
) -> CampaignPlan:
    """Convert Stage 05 AllocationResult into a schema-valid CampaignPlan."""
    return CampaignPlan(
        case_id=req.case_id,
        allocations=alloc.allocations,
        unallocated_budget_usd=alloc.unallocated_budget_usd,
        decision_metrics=alloc.decision_metrics,
        creative_recommendations=(),
        comparisons=(),
        evidence_refs=alloc.evidence_refs,
        rationale=_build_provisional_rationale(req, alloc),
    )


def serialize_campaign_plan_csv_row(plan: CampaignPlan) -> list[str]:
    """Serialize one CampaignPlan using shared Stage 08 official CSV writer."""
    return serialize_plan_to_csv_row(plan)


@dataclass(frozen=True)
class RecoveryValidationSummary:
    """Summary returned by generate_and_validate_recovery_output."""

    output_path: Path
    total_cases: int
    cases_with_allocations: int
    cases_fully_unallocated: int
    violations: tuple[str, ...]
    mode_counts: dict[str, int]


def validate_recovery_csv(
    output_path: Path,
    requests: Sequence[MarketingRequest],
    packets_and_resolutions: Sequence[tuple[EvidencePacket, CaseEvidenceResolution]],
) -> tuple[str, ...]:
    """Verify hard structural, ID, cutoff, eligibility, cap, and budget invariants on written CSV."""
    violations: list[str] = []
    raw_bytes = output_path.read_bytes()
    if b"\r\n" in raw_bytes:
        violations.append("Output CSV contains CRLF line endings instead of LF.")
    text = raw_bytes.decode("utf-8")
    lines = text.splitlines()
    if not lines or lines[0] != OUTPUT_CSV_HEADER:
        violations.append(f"Header mismatch: expected {OUTPUT_CSV_HEADER!r}")
        return tuple(violations)

    with output_path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        if tuple(reader.fieldnames or ()) != OUTPUT_CSV_COLUMNS:
            violations.append(f"CSV fieldnames mismatch: {reader.fieldnames!r}")
            return tuple(violations)
        rows = list(reader)

    expected_ids = [r.case_id for r in requests]
    actual_ids = [row["case_id"] for row in rows]
    if actual_ids != expected_ids:
        violations.append(
            f"case_id sequence mismatch: expected {len(expected_ids)} rows, got {len(actual_ids)}."
        )
        return tuple(violations)

    for row, (pkt, res) in zip(rows, packets_and_resolutions):
        req = pkt.request
        cid = req.case_id
        for col in (
            "allocations_json",
            "decision_metrics_json",
            "creative_recommendations_json",
            "comparisons_json",
            "evidence_refs_json",
        ):
            try:
                parsed = json.loads(row[col])
            except json.JSONDecodeError as exc:
                violations.append(f"{cid}: malformed JSON in {col}: {exc}")
                continue
            if not isinstance(parsed, list):
                violations.append(f"{cid}: {col} is not a JSON array")

        allocs = json.loads(row["allocations_json"])
        unalloc = Decimal(row["unallocated_budget_usd"])
        if unalloc < ZERO:
            violations.append(f"{cid}: negative unallocated_budget_usd={unalloc}")

        eligible_scopes = {sc.scope_id: sc for sc in pkt.scopes if sc.eligible}
        campaign_ad_ids = {ad.ad_id for ad in pkt.campaign_ads}
        scope_spend: dict[str, Decimal] = defaultdict(lambda: ZERO)
        pair_spend: dict[tuple[str, str], Decimal] = defaultdict(lambda: ZERO)
        alloc_sum = ZERO

        for a in allocs:
            ad_id = a.get("ad_variant_id")
            sc_obj = a.get("scope") or {}
            sc_id = sc_obj.get("scope_id")
            amt = Decimal(str(a.get("allocation_usd")))
            if amt <= ZERO:
                violations.append(f"{cid}: non-positive allocation_usd={amt} on ({ad_id}, {sc_id})")
            if ad_id not in campaign_ad_ids:
                violations.append(f"{cid}: allocated ad {ad_id!r} not in campaign_ads")
            if sc_id not in eligible_scopes:
                violations.append(f"{cid}: allocated scope {sc_id!r} not eligible")
            else:
                sc_cap = eligible_scopes[sc_id].max_spend_usd
                scope_spend[sc_id] += amt
                if sc_cap is not None and scope_spend[sc_id] > sc_cap:
                    violations.append(
                        f"{cid}: scope {sc_id} spend {scope_spend[sc_id]} exceeds cap {sc_cap}"
                    )
            pair_spend[(sc_id, ad_id)] += amt
            lim_res = res.limit_resolutions.get((sc_id, ad_id))
            if lim_res is not None:
                if lim_res.approval_state in (
                    ApprovalState.NOT_APPROVED_FUTURE,
                    ApprovalState.REJECTED,
                    ApprovalState.SUPERSEDED,
                ):
                    violations.append(f"{cid}: unapproved limit used for ({sc_id}, {ad_id})")
                if lim_res.chosen_limit and lim_res.chosen_limit.max_spend_usd is not None:
                    if pair_spend[(sc_id, ad_id)] > lim_res.chosen_limit.max_spend_usd:
                        violations.append(
                            f"{cid}: ({sc_id}, {ad_id}) spend exceeds ad cap {lim_res.chosen_limit.max_spend_usd}"
                        )
                if (
                    lim_res.chosen_limit
                    and lim_res.chosen_limit.remaining_capacity is not None
                    and lim_res.chosen_limit.remaining_capacity <= 0
                ):
                    violations.append(f"{cid}: exhausted remaining_capacity used for ({sc_id}, {ad_id})")
            alloc_sum += amt

        if quantize_2dp_half_even(alloc_sum + unalloc) != quantize_2dp_half_even(req.budget_usd):
            violations.append(
                f"{cid}: budget mismatch alloc({alloc_sum}) + unalloc({unalloc}) != budget({req.budget_usd})"
            )

        # Ensure evidence_refs cite only records in packet or case_id
        known_ids = set(pkt.provenance_index.keys()) | {req.case_id}
        for ref in json.loads(row["evidence_refs_json"]):
            sid = ref.get("source_id")
            if sid not in known_ids:
                violations.append(f"{cid}: unknown evidence source_id={sid!r}")

    return tuple(violations)


def generate_and_validate_recovery_output(
    *,
    dataset_dir: Path,
    input_csv: Path,
    output_path: Path,
) -> RecoveryValidationSummary:
    """Run deterministic Stage 05 allocation across all requests and write validated output.csv."""
    repo = SqliteCampaignRepository(dataset_dir)
    mode_counts: dict[str, int] = defaultdict(int)
    rows_to_write: list[list[str]] = []
    packets_and_res: list[tuple[EvidencePacket, CaseEvidenceResolution]] = []
    with_alloc = 0
    zero_alloc = 0

    try:
        requests = repo.load_requests(input_csv)
        for req in requests:
            packet = repo.build_evidence_packet(req)
            resolved = resolve_case_evidence(packet)
            spec = build_decision_spec(packet, resolved)
            alloc = allocate_budget(packet, resolved, spec)
            plan = allocation_result_to_campaign_plan(req, alloc)
            rows_to_write.append(serialize_campaign_plan_csv_row(plan))
            packets_and_res.append((packet, resolved))
            mode_counts[alloc.allocation_mode.value] += 1
            if alloc.allocations:
                with_alloc += 1
            else:
                zero_alloc += 1
    finally:
        repo.close()

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(list(OUTPUT_CSV_COLUMNS))
        writer.writerows(rows_to_write)

    violations = validate_recovery_csv(output_path, requests, packets_and_res)
    return RecoveryValidationSummary(
        output_path=output_path,
        total_cases=len(requests),
        cases_with_allocations=with_alloc,
        cases_fully_unallocated=zero_alloc,
        violations=violations,
        mode_counts=dict(sorted(mode_counts.items())),
    )
