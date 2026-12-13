"""Independent Stage 06 evaluator checks for completed comparisons and proposed tests.

Enforces fail-closed validation against source ab_tests, deliveries,
Stage 04 resolutions, allocation sums, and Stage 06 analyses:
- invalid comparison/arm/delivery IDs & non-two-arm comparisons
- missing second-arm metrics or hidden pending/failed statuses
- unsupported multi-delivery pooling
- unsupported single-element causal claims on confounded/observational data
- false test-budget/inventory/deadline feasibility or invented pricing
- rollout + test budget double-counting
"""

from __future__ import annotations

import re
from decimal import Decimal

from .allocator import AllocationResult
from .comparisons import CompletedComparisonAnalysis, analyze_completed_comparisons
from .contracts import (
    CampaignPlan,
    ComparisonEntry,
    ComparisonStatus,
    EvaluationIssue,
    EvaluationResult,
    EvidencePacket,
    MetricStatus,
)
from .metrics import ZERO, quantize_2dp_half_even
from .resolver import CaseEvidenceResolution
from .test_designer import ProposedTestPlan, design_future_test

_DELIV_ID_RE = re.compile(r"\bdelivery_\w+\b")
_ARM_ID_RE = re.compile(r"\barm_\w+\b")

# Positive causal phrases that are invalid unless negated
_CAUSAL_CLAIM_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?<!not\s)\b(?:caused\s+by|proves\s+that|causal\s+lift|solely\s+due\s+to)\b", re.IGNORECASE),
    re.compile(r"(?<!not\s)(?<!cannot\s)\bisolated\s+the\s+effect\s+of\b", re.IGNORECASE),
    re.compile(r"(?<!not\s)\bsingle\s+edit\s+(?:caused|drove|improved|produced)\b", re.IGNORECASE),
    re.compile(r"\bcausal\s+proof\b", re.IGNORECASE),
)

_POSITIVE_POOLED_RE = re.compile(r"(?<!not\s)\bpooled\b", re.IGNORECASE)


_CAUSAL_NEGATIONS: tuple[str, ...] = (
    "do not attribute",
    "cannot establish causal",
    "does not establish causal",
    "unable to establish causal",
    "not establish causal",
    "not attribute",
    "cannot isolate",
    "does not isolate",
    "no single",
    "not causal",
    "descriptive association only",
    "not a causal",
    "cannot prove causal",
    "does not prove causal",
    "no causal lift",
    "causal lift cannot",
    "cannot claim causal",
    "cannot infer causal",
    "does not claim causal",
    "does not demonstrate causal",
    "cannot demonstrate causal",
    "without establishing causal",
)


def _has_unnegated_causal_claim(text: str) -> bool:
    for sentence in re.split(r"[.!?\n]+", text):
        low = sentence.lower()
        if any(neg in low for neg in _CAUSAL_NEGATIONS):
            continue
        for pat in _CAUSAL_CLAIM_PATTERNS:
            if pat.search(sentence):
                return True
    return False


def evaluate_plan_comparisons(
    packet: EvidencePacket,
    resolved: CaseEvidenceResolution,
    alloc_result: AllocationResult,
    plan: CampaignPlan,
    *,
    completed_analyses: tuple[CompletedComparisonAnalysis, ...] | None = None,
    proposed_plan: ProposedTestPlan | None = None,
) -> EvaluationResult:
    """Audit CampaignPlan.comparisons against Stage 06 source evidence and budget constraints."""
    req = packet.request
    analyses = (
        completed_analyses
        if completed_analyses is not None
        else analyze_completed_comparisons(packet, resolved)
    )
    prop = (
        proposed_plan
        if proposed_plan is not None
        else design_future_test(packet, resolved, alloc_result, analyses)
    )

    by_cmp_id = {a.comparison_id: a for a in analyses}
    knowable_raw_ids = {
        g.comparison_id: g for g in packet.ab_tests if g.reported_on <= req.as_of
    }
    valid_delivery_ids = {d.delivery_id for d in packet.deliveries}

    issues: list[EvaluationIssue] = []
    checks: dict[str, bool] = {
        "valid_arm_and_delivery_ids": True,
        "second_arm_metrics_present": True,
        "valid_pooling_claims": True,
        "causal_discipline_respected": True,
        "honest_test_feasibility": True,
        "no_rollout_test_double_counting": True,
    }

    rollout_allocated = quantize_2dp_half_even(
        sum((a.allocation_usd for a in plan.allocations), start=ZERO)
    )
    true_remaining_budget = quantize_2dp_half_even(req.budget_usd - rollout_allocated)

    for idx, entry in enumerate(plan.comparisons):
        if len(entry.arms) != 2:
            checks["valid_arm_and_delivery_ids"] = False
            issues.append(
                EvaluationIssue(
                    code="invalid_arm_count",
                    severity="error",
                    message=f"Comparison[{idx}] has {len(entry.arms)} arms; expected exactly 2.",
                    source_ids=(entry.comparison_id or req.case_id,),
                )
            )

        if entry.status == ComparisonStatus.ANALYZED:
            _check_analyzed_entry(
                entry=entry,
                by_cmp_id=by_cmp_id,
                knowable_raw_ids=knowable_raw_ids,
                valid_delivery_ids=valid_delivery_ids,
                rationale=plan.rationale,
                checks=checks,
                issues=issues,
            )
        else:
            _check_proposed_entry(
                entry=entry,
                budget_usd=req.budget_usd,
                rollout_allocated=rollout_allocated,
                true_remaining_budget=true_remaining_budget,
                prop=prop,
                case_id=req.case_id,
                checks=checks,
                issues=issues,
            )

    passed = all(checks.values()) and not any(i.severity == "error" for i in issues)
    return EvaluationResult(
        case_id=req.case_id,
        passed=passed,
        issues=tuple(issues),
        checks=checks,
    )


def _check_analyzed_entry(
    *,
    entry: ComparisonEntry,
    by_cmp_id: dict[str, CompletedComparisonAnalysis],
    knowable_raw_ids: dict[str, object],
    valid_delivery_ids: set[str],
    rationale: str,
    checks: dict[str, bool],
    issues: list[EvaluationIssue],
) -> None:
    cid = entry.comparison_id
    if not cid or cid not in knowable_raw_ids:
        checks["valid_arm_and_delivery_ids"] = False
        issues.append(
            EvaluationIssue(
                code="invalid_or_post_cutoff_comparison_id",
                severity="error",
                message=f"Analyzed comparison_id {cid!r} not in knowable source ab_tests.",
                source_ids=(cid or "missing",),
            )
        )
        return

    analysis = by_cmp_id.get(cid)
    if analysis is None:
        checks["valid_arm_and_delivery_ids"] = False
        issues.append(
            EvaluationIssue(
                code="non_two_arm_source_comparison",
                severity="error",
                message=f"Source comparison {cid} does not have 2 valid arms.",
                source_ids=(cid,),
            )
        )
        return

    expected_arms = {arm.arm_id for arm in analysis.arms}
    if set(entry.arms) != expected_arms:
        checks["valid_arm_and_delivery_ids"] = False
        issues.append(
            EvaluationIssue(
                code="invalid_arm_id",
                severity="error",
                message=f"{cid}: reported arms {entry.arms!r} do not match source {sorted(expected_arms)!r}.",
                source_ids=(cid,),
            )
        )

    finding = entry.finding or ""
    allowed_delivs = {did for arm in analysis.arms for did in arm.delivery_ids}
    for found_did in _DELIV_ID_RE.findall(finding):
        if found_did not in valid_delivery_ids or found_did not in allowed_delivs:
            checks["valid_arm_and_delivery_ids"] = False
            issues.append(
                EvaluationIssue(
                    code="invalid_delivery_id_in_finding",
                    severity="error",
                    message=f"{cid}: finding references unknown/unlinked {found_did!r}.",
                    source_ids=(cid,),
                )
            )
    for found_aid in _ARM_ID_RE.findall(finding):
        if found_aid not in expected_arms:
            checks["valid_arm_and_delivery_ids"] = False
            issues.append(
                EvaluationIssue(
                    code="invalid_arm_id_in_finding",
                    severity="error",
                    message=f"{cid}: finding references non-existent {found_aid!r}.",
                    source_ids=(cid,),
                )
            )

    # Check both arms' metrics/statuses are represented in finding
    low_find = finding.lower()
    for arm in analysis.arms:
        if arm.arm_id.lower() not in low_find:
            checks["second_arm_metrics_present"] = False
            issues.append(
                EvaluationIssue(
                    code="missing_second_arm_metrics",
                    severity="error",
                    message=f"{cid}: finding omits {arm.arm_id} metrics/status.",
                    source_ids=(cid,),
                )
            )
        if arm.primary_status == MetricStatus.PENDING and "pending" not in low_find and "open" not in low_find:
            checks["second_arm_metrics_present"] = False
            issues.append(
                EvaluationIssue(
                    code="hidden_pending_arm_status",
                    severity="error",
                    message=f"{cid}: {arm.arm_id} is pending at cutoff but finding omits pending status.",
                    source_ids=(cid,),
                )
            )

    # Pooling discipline (Procedure 4 & 10)
    for arm in analysis.arms:
        if arm.pooling_status == "unpooled_incompatible":
            if _POSITIVE_POOLED_RE.search(finding) and "not pooled" not in low_find and "cannot be validly pooled" not in low_find:
                checks["valid_pooling_claims"] = False
                issues.append(
                    EvaluationIssue(
                        code="unsupported_pooling",
                        severity="error",
                        message=f"{cid}: finding claims pooled metrics despite incompatible multi-delivery {arm.arm_id}.",
                        source_ids=(cid, *arm.delivery_ids),
                    )
                )
            if not all(did in finding for did in arm.delivery_ids):
                checks["valid_pooling_claims"] = False
                issues.append(
                    EvaluationIssue(
                        code="unsupported_pooling",
                        severity="error",
                        message=f"{cid}: unpooled {arm.arm_id} must report constituent deliveries {arm.delivery_ids}.",
                        source_ids=(cid, *arm.delivery_ids),
                    )
                )
        elif arm.pooling_status == "pooled" and len(arm.delivery_ids) > 1:
            if not all(did in finding for did in arm.delivery_ids):
                checks["valid_pooling_claims"] = False
                issues.append(
                    EvaluationIssue(
                        code="unidentified_pooled_deliveries",
                        severity="error",
                        message=f"{cid}: pooled {arm.arm_id} must identify deliveries {arm.delivery_ids}.",
                        source_ids=(cid, *arm.delivery_ids),
                    )
                )

    # Causal wording discipline (Procedure 3 & 10)
    if analysis.attribution_scope != "single_factor_isolated":
        if _has_unnegated_causal_claim(finding) or _has_unnegated_causal_claim(rationale):
            checks["causal_discipline_respected"] = False
            issues.append(
                EvaluationIssue(
                    code="unsupported_causal_wording",
                    severity="error",
                    message=(
                        f"{cid}: causal lift wording forbidden under attribution_scope={analysis.attribution_scope}."
                    ),
                    source_ids=(cid,),
                )
            )


def _check_proposed_entry(
    *,
    entry: ComparisonEntry,
    budget_usd: Decimal,
    rollout_allocated: Decimal,
    true_remaining_budget: Decimal,
    prop: ProposedTestPlan,
    case_id: str,
    checks: dict[str, bool],
    issues: list[EvaluationIssue],
) -> None:
    if entry.available_for_test_usd is not None:
        av = quantize_2dp_half_even(entry.available_for_test_usd)
        if av > true_remaining_budget:
            checks["no_rollout_test_double_counting"] = False
            issues.append(
                EvaluationIssue(
                    code="rollout_test_budget_double_counting",
                    severity="error",
                    message=(
                        f"Proposed test reports available_for_test_usd={av} > "
                        f"budget({budget_usd}) - rollout({rollout_allocated}) = {true_remaining_budget}."
                    ),
                    source_ids=(case_id,),
                )
            )

    if entry.estimated_cost_usd is not None:
        est = quantize_2dp_half_even(entry.estimated_cost_usd)
        if not prop.slots:
            checks["honest_test_feasibility"] = False
            issues.append(
                EvaluationIssue(
                    code="invented_test_pricing",
                    severity="error",
                    message="Proposed test supplies estimated_cost_usd without source pricing.",
                    source_ids=(case_id,),
                )
            )
        if entry.fits_budget is True:
            if rollout_allocated + est > budget_usd:
                checks["no_rollout_test_double_counting"] = False
                issues.append(
                    EvaluationIssue(
                        code="rollout_test_budget_double_counting",
                        severity="error",
                        message=f"rollout({rollout_allocated}) + test({est}) > budget({budget_usd}).",
                        source_ids=(case_id,),
                    )
                )
            avail = entry.available_for_test_usd
            if avail is None or est > quantize_2dp_half_even(avail):
                checks["honest_test_feasibility"] = False
                issues.append(
                    EvaluationIssue(
                        code="false_test_feasibility",
                        severity="error",
                        message=f"fits_budget=True yet estimated_cost_usd={est} > available={avail}.",
                        source_ids=(case_id,),
                    )
                )
            # Also fail if ALL source slots lack inventory capacity
            if prop.slots and not any(s.fits_inventory is not False and s.fits_budget for s in prop.slots):
                checks["honest_test_feasibility"] = False
                issues.append(
                    EvaluationIssue(
                        code="false_test_feasibility",
                        severity="error",
                        message="fits_budget=True despite insufficient approved inventory in source slots.",
                        source_ids=(case_id,),
                    )
                )

    if entry.fits_deadline is not None:
        if prop.result_deadline is None:
            checks["honest_test_feasibility"] = False
            issues.append(
                EvaluationIssue(
                    code="invented_test_deadline",
                    severity="error",
                    message="fits_deadline populated without source test deadline.",
                    source_ids=(case_id,),
                )
            )
        elif entry.fits_deadline is True:
            if not any((s.fits_inventory is not False) and (s.fits_deadline is True) for s in prop.slots):
                checks["honest_test_feasibility"] = False
                issues.append(
                    EvaluationIssue(
                        code="false_test_feasibility",
                        severity="error",
                        message="fits_deadline=True yet no slot meets inventory and result deadline.",
                        source_ids=(case_id,),
                    )
                )
