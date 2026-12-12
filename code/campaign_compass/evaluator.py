"""Initial deterministic validation rules for the review scaffold.

This is intentionally incomplete. Metric definitions, secondary-limit scope,
measurement windows, output-schema checks, and all source relationships must be
refined from the official starter before a scored run.
"""

from __future__ import annotations

from decimal import Decimal

from .contracts import (
    CampaignPlan,
    DecisionSpec,
    EvaluationIssue,
    EvaluationResult,
    EvidencePacket,
)


def evaluate_plan(
    spec: DecisionSpec,
    packet: EvidencePacket,
    plan: CampaignPlan,
) -> EvaluationResult:
    """Check request identity, budget math, eligibility, caps, and cited sources."""
    issues: list[EvaluationIssue] = []

    if plan.case_id != spec.case_id:
        issues.append(
            EvaluationIssue(
                code="case_id_mismatch",
                severity="error",
                message="Plan case_id does not match its request.",
            )
        )

    zero = Decimal("0")
    allocated = sum((item.amount_usd for item in plan.allocations), start=zero)
    negative_allocations = [item for item in plan.allocations if item.amount_usd < zero]
    if negative_allocations:
        issues.append(
            EvaluationIssue(
                code="negative_allocation",
                severity="error",
                message="An allocation amount is negative.",
            )
        )

    if allocated > spec.budget_usd:
        issues.append(
            EvaluationIssue(
                code="budget_exceeded",
                severity="error",
                message="Total allocations exceed the request budget.",
            )
        )

    if plan.unallocated_budget_usd < zero:
        issues.append(
            EvaluationIssue(
                code="negative_unallocated_budget",
                severity="error",
                message="Unallocated budget cannot be negative.",
            )
        )

    if allocated + plan.unallocated_budget_usd != spec.budget_usd:
        issues.append(
            EvaluationIssue(
                code="budget_not_reconciled",
                severity="error",
                message="Allocations plus unallocated budget do not equal the request budget.",
            )
        )

    candidates = {
        (candidate.ad_variant_id, candidate.scope_id): candidate
        for candidate in packet.candidates
    }
    for allocation in plan.allocations:
        key = (allocation.ad_variant_id, allocation.scope_id)
        candidate = candidates.get(key)
        if candidate is None:
            issues.append(
                EvaluationIssue(
                    code="unknown_candidate",
                    severity="error",
                    message=f"Allocation references an unknown ad/scope pair: {key}.",
                )
            )
            continue
        if not candidate.eligible:
            issues.append(
                EvaluationIssue(
                    code="ineligible_candidate",
                    severity="error",
                    message=f"Allocation references an ineligible ad/scope pair: {key}.",
                )
            )
        if candidate.spend_cap_usd is not None and allocation.amount_usd > candidate.spend_cap_usd:
            issues.append(
                EvaluationIssue(
                    code="candidate_spend_cap_exceeded",
                    severity="error",
                    message=f"Allocation exceeds the documented cap for {key}.",
                )
            )

    records_by_id = {record.source_id: record for record in packet.records}
    cited_ids = set(plan.cited_source_ids)
    for record_id in cited_ids:
        record = records_by_id.get(record_id)
        if record is None:
            issues.append(
                EvaluationIssue(
                    code="unknown_evidence_reference",
                    severity="error",
                    message=f"Plan cites a source not present in its evidence packet: {record_id}.",
                    source_ids=(record_id,),
                )
            )
            continue
        if record.published_at is not None and record.published_at.date() > spec.as_of:
            issues.append(
                EvaluationIssue(
                    code="post_cutoff_evidence",
                    severity="error",
                    message=f"Plan cites evidence published after the as_of cutoff: {record_id}.",
                    source_ids=(record_id,),
                )
            )

    hard_failures = tuple(issue for issue in issues if issue.severity == "error")
    return EvaluationResult(
        case_id=spec.case_id,
        passed=not hard_failures,
        issues=tuple(issues),
        checks={
            "case_id_matches": plan.case_id == spec.case_id,
            "budget_reconciles": allocated + plan.unallocated_budget_usd == spec.budget_usd,
            "allocations_nonnegative": not negative_allocations,
            "eligible_candidates_and_caps": not any(
                issue.code in {"unknown_candidate", "ineligible_candidate", "candidate_spend_cap_exceeded"}
                for issue in issues
            ),
            "cited_sources_known_and_in_cutoff": not any(
                issue.code in {"unknown_evidence_reference", "post_cutoff_evidence"}
                for issue in issues
            ),
        },
    )

