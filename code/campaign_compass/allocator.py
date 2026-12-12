"""Stage 05 deterministic candidate builder, gatekeeper, and objective-specific allocator.

Pure functional allocation engine:
- Completely independent of input CSV row order and case_id string values.
- Strict Decimal/integer cents arithmetic with no float threshold comparisons.
- Separate paths for:
  1) cost_per_outcome (rank by spend/outcomes asc, dynamic scope/ad cap fill)
  2) max_confirmed_outcomes:
     - standard rank-and-fill (rank by outcomes/spend desc)
     - indivisible fixed blocks (at most 1 complete block maximizing floor projection)
     - discrete fixed-bundle knapsack (subsets respecting mutual exclusion, caps, market & combined secondary limits)
  3) net_value:
     - standard (outcomes * value - spend, ranked by net_value/spend desc, > 0 gate)
     - signed-incentive full-budget alternatives (floor projection * (signed - incentive) - reservation > 0, at most 1)
     - prose-signed unit contribution (approved as_of terms, ranked by net_value/spend desc, > 0 gate)
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal

from .authority import AuthorityStatus
from .contracts import (
    AllocationEntry,
    CaseScopeRecord,
    DecisionMetricEntry,
    DeliveryRecord,
    EvidencePacket,
    EvidenceRef,
    MetricStatus,
    ObjectiveType,
    PrimaryMetricEntry,
    ScopeRef,
    SecondaryMetricEntry,
    SecondaryOperator,
    SemanticIssue,
)
from .decision import (
    AllocationMode,
    DecisionSpec,
    FixedBundleOption,
)
from .metrics import (
    HUNDRED,
    ZERO,
    MetricComputationResult,
    PoolingInputItem,
    compute_cost_per_outcome,
    compute_net_value_projected,
    compute_secondary_metric,
    evaluate_secondary_operator,
    pool_compatible_outcomes,
    project_whole_outcomes,
    quantize_2dp_half_even,
)
from .resolver import CaseEvidenceResolution, DeliveryEvidenceResolution
from .semantic_schemas import ApprovalState


@dataclass(frozen=True)
class CandidateOption:
    """Aggregated candidate option for one (ad_variant_id, scope_id) pair."""

    ad_variant_id: str
    scope_id: str
    delivery_ids: tuple[str, ...]
    source_ids: tuple[str, ...]
    spend_usd: Decimal
    outcomes: int | None
    outcome_status: MetricStatus
    primary_metric_entry: PrimaryMetricEntry
    secondary_metric_entry: SecondaryMetricEntry | None
    secondary_exact_pct: Decimal | None
    secondary_meets_limit: bool | None
    scope_eligible: bool
    in_campaign_ads: bool
    limit_id: str | None
    ad_cap_usd: Decimal | None
    scope_cap_usd: Decimal | None
    remaining_capacity: int | None
    limit_status: AuthorityStatus
    limit_approval_state: ApprovalState
    projected_outcomes: int | None = None
    projected_net_value_usd: Decimal | None = None
    reservation_price_usd: Decimal | None = None
    historical_net_value_usd: Decimal | None = None
    rank_metric_value: Decimal | None = None
    rank_key: tuple[object, ...] | None = None
    feasible: bool = False
    rejection_reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class CandidateAuditRow:
    """Deterministic audit record explaining inclusion or exclusion of each candidate."""

    ad_variant_id: str
    scope_id: str
    delivery_ids: tuple[str, ...]
    feasible: bool
    rejection_reasons: tuple[str, ...]
    rank_metric_value: Decimal | None
    effective_cap_usd: Decimal | None
    remaining_capacity: int | None
    allocated_usd: Decimal
    source_ids: tuple[str, ...]


@dataclass(frozen=True)
class AllocationResult:
    """Complete deterministic allocation outcome ready for output/evaluation."""

    case_id: str
    allocation_mode: AllocationMode
    allocations: tuple[AllocationEntry, ...]
    unallocated_budget_usd: Decimal
    decision_metrics: tuple[DecisionMetricEntry, ...]
    candidate_audit: tuple[CandidateAuditRow, ...]
    evidence_refs: tuple[EvidenceRef, ...]
    issues: tuple[SemanticIssue, ...] = ()
    unallocated_reason: str = ""
    selected_bundle_option_ids: tuple[str, ...] = ()
    metric_details: dict[tuple[str, str], tuple[Decimal, int | None]] = field(default_factory=dict)


def _format_primary_name(objective: ObjectiveType) -> str:
    if objective == ObjectiveType.COST_PER_OUTCOME:
        return "cost_per_outcome"
    if objective == ObjectiveType.MAX_CONFIRMED_OUTCOMES:
        return "confirmed_outcomes"
    return "net_value"


def _arm_disjoint_confirmed(
    packet: EvidencePacket,
    delivery_ids: tuple[str, ...],
) -> bool:
    """Check whether all deliveries in a multi-delivery group belong to one compatible A/B arm."""
    target = set(delivery_ids)
    for grp in packet.ab_tests:
        if grp.reported_on > packet.request.as_of:
            continue
        for arm in grp.arms:
            if target.issubset(set(arm.delivery_ids)):
                # Confirm explicit matched-window / mutually-exclusive roster or identical delivery dates
                held = " ".join(r.held_fixed.lower() for r in arm.rows)
                if "mutually exclusive" in held or "matched" in held or "shared" in held:
                    return True
    return False


def _pool_group_evidence(
    packet: EvidencePacket,
    spec: DecisionSpec,
    group_resolutions: list[DeliveryEvidenceResolution],
) -> tuple[
    Decimal,
    int | None,
    MetricStatus,
    AuthorityStatus,
    MetricComputationResult | None,
    tuple[str, ...],
    tuple[str, ...],
]:
    """Combine single or compatible multi-delivery evidence for one (scope_id, ad_id)."""
    sorted_res = sorted(group_resolutions, key=lambda x: x.delivery.delivery_id)
    if len(sorted_res) == 1:
        r0 = sorted_res[0]
        raw_count = r0.primary_metric.inputs.get("outcomes")
        outcomes = int(raw_count) if raw_count is not None else None
        return (
            r0.delivery.spend_usd,
            outcomes,
            r0.primary_metric.status,
            r0.outcome_resolution.status,
            r0.secondary_metric,
            r0.chosen_source_ids,
            (),
        )

    # Multi-delivery arm / duplicate (scope_id, ad_id) check
    dids = tuple(r.delivery.delivery_id for r in sorted_res)
    disjoint_ok = _arm_disjoint_confirmed(packet, dids)
    deliv_dates = {r.delivery.delivery_date for r in sorted_res}
    pool_items: list[PoolingInputItem] = []
    source_ids: list[str] = []
    sec_reports_ok = True
    sec_win_days: set[int] = set()
    sec_num_sum = 0
    sec_den_sum = 0
    sec_status = MetricStatus.CONFIRMED
    sec_has_any = spec.secondary_metric is not None

    for r in sorted_res:
        source_ids.extend(r.chosen_source_ids)
        rep = r.outcome_resolution.chosen_report
        raw_count = rep.count if (rep is not None and r.outcome_resolution.status in (AuthorityStatus.RESOLVED, AuthorityStatus.PARTIAL_WINDOW)) else None
        out_status = r.primary_metric.status
        win_label = (
            f"{r.outcome_resolution.measurement_window[0]}..{r.outcome_resolution.measurement_window[1]}"
            if r.outcome_resolution.measurement_window
            else (
                f"date:{r.delivery.delivery_date.isoformat()}"
                if len(deliv_dates) == 1
                else f"date:{r.delivery.delivery_date.isoformat()}"
            )
        )
        pool_items.append(
            PoolingInputItem(
                delivery=r.delivery,
                outcomes=raw_count,
                outcome_status=out_status,
                event_name=spec.success_event,
                unit="outcomes",
                window_label=win_label,
                population_label=f"{r.delivery.scope_id}:{r.delivery.ad_id}",
                disjoint_roster_confirmed=disjoint_ok,
                source_ids=r.chosen_source_ids,
            )
        )
        if sec_has_any:
            sm = r.secondary_metric
            if sm is None or sm.status != MetricStatus.CONFIRMED:
                sec_reports_ok = False
                sec_status = sm.status if sm is not None else MetricStatus.UNAVAILABLE
            else:
                num = sm.inputs.get("numerator")
                den = sm.inputs.get("denominator")
                if num is None or den is None or int(den) <= 0:
                    sec_reports_ok = False
                    sec_status = MetricStatus.UNAVAILABLE
                else:
                    sec_num_sum += int(num)
                    sec_den_sum += int(den)
                    if sm.window_days is not None:
                        sec_win_days.add(sm.window_days)

    pooled_primary = pool_compatible_outcomes(pool_items)
    if pooled_primary.note in (
        "incompatible_event_definitions",
        "mixed_units",
        "incompatible_windows",
        "overlapping_or_non_disjoint_population",
    ):
        return (
            sum((r.delivery.spend_usd for r in sorted_res), start=ZERO),
            None,
            MetricStatus.UNAVAILABLE,
            AuthorityStatus.AMBIGUOUS,
            None,
            tuple(dict.fromkeys(source_ids)),
            ("incompatible_multi_delivery_candidate",),
        )

    total_spend = sum((r.delivery.spend_usd for r in sorted_res), start=ZERO)
    if pooled_primary.status != MetricStatus.CONFIRMED:
        pooled_sec: MetricComputationResult | None = None
        if sec_has_any and sec_reports_ok and sec_den_sum > 0 and len(sec_win_days) <= 1:
            exact_pct = (Decimal(sec_num_sum) * HUNDRED) / Decimal(sec_den_sum)
            passes = evaluate_secondary_operator(
                exact_pct,
                spec.secondary_operator,  # type: ignore[arg-type]
                spec.secondary_limit_pct,  # type: ignore[arg-type]
            )
            pooled_sec = MetricComputationResult(
                name=spec.secondary_metric or "secondary",
                value=quantize_2dp_half_even(exact_pct),
                unit="percent",
                status=MetricStatus.CONFIRMED,
                chosen_source_ids=tuple(dict.fromkeys(source_ids)),
                inputs={
                    "numerator": sec_num_sum,
                    "denominator": sec_den_sum,
                    "exact_pct": str(exact_pct),
                },
                window_days=next(iter(sec_win_days)) if sec_win_days else None,
                meets_limit=passes,
            )
        return (
            total_spend,
            None,
            pooled_primary.status,
            AuthorityStatus.PENDING if pooled_primary.status == MetricStatus.PENDING else AuthorityStatus.RESOLVED,
            pooled_sec,
            tuple(dict.fromkeys(source_ids)),
            (),
        )

    total_outcomes = int(pooled_primary.inputs["outcomes"])  # type: ignore[arg-type]
    pooled_sec_res: MetricComputationResult | None = None
    if sec_has_any:
        if not sec_reports_ok or len(sec_win_days) > 1 or sec_den_sum <= 0:
            pooled_sec_res = MetricComputationResult(
                name=spec.secondary_metric or "secondary",
                value=None,
                unit="percent",
                status=sec_status if not sec_reports_ok else MetricStatus.UNAVAILABLE,
                chosen_source_ids=tuple(dict.fromkeys(source_ids)),
                meets_limit=None,
                note="incompatible_or_incomplete_secondary_pool",
            )
        else:
            exact_pct = (Decimal(sec_num_sum) * HUNDRED) / Decimal(sec_den_sum)
            passes = evaluate_secondary_operator(
                exact_pct,
                spec.secondary_operator,  # type: ignore[arg-type]
                spec.secondary_limit_pct,  # type: ignore[arg-type]
            )
            pooled_sec_res = MetricComputationResult(
                name=spec.secondary_metric or "secondary",
                value=quantize_2dp_half_even(exact_pct),
                unit="percent",
                status=MetricStatus.CONFIRMED,
                chosen_source_ids=tuple(dict.fromkeys(source_ids)),
                inputs={
                    "numerator": sec_num_sum,
                    "denominator": sec_den_sum,
                    "exact_pct": str(exact_pct),
                },
                window_days=next(iter(sec_win_days)) if sec_win_days else None,
                meets_limit=passes,
            )

    return (
        total_spend,
        total_outcomes,
        MetricStatus.CONFIRMED,
        AuthorityStatus.RESOLVED,
        pooled_sec_res,
        tuple(dict.fromkeys(source_ids)),
        (),
    )


def _evaluate_standard_candidate(
    spec: DecisionSpec,
    *,
    ad_id: str,
    scope_id: str,
    scope: CaseScopeRecord | None,
    in_campaign_ads: bool,
    spend_usd: Decimal,
    outcomes: int | None,
    outcome_status: MetricStatus,
    outcome_auth_status: AuthorityStatus,
    sec_res: MetricComputationResult | None,
    limit_res_map: dict[tuple[str, str], object],
    source_ids: tuple[str, ...],
    extra_rejections: tuple[str, ...],
    delivery_ids: tuple[str, ...],
) -> CandidateOption:
    reasons: list[str] = list(extra_rejections)
    all_src = list(source_ids)

    scope_eligible = bool(scope is not None and scope.eligible is True)
    scope_cap_usd = scope.max_spend_usd if scope is not None else None
    if scope is not None:
        all_src.append(scope.scope_id)

    if not scope_eligible:
        reasons.append("ineligible_scope")
    if not in_campaign_ads:
        reasons.append("ineligible_ad_source")

    lim_res = resolved_lim = limit_res_map.get((scope_id, ad_id))
    limit_id: str | None = None
    ad_cap_usd: Decimal | None = None
    rem_cap: int | None = None
    limit_status = AuthorityStatus.RESOLVED
    limit_approval = ApprovalState.UNKNOWN

    if lim_res is not None:
        limit_status = lim_res.status  # type: ignore[attr-defined]
        limit_approval = lim_res.approval_state  # type: ignore[attr-defined]
        chosen_lim = lim_res.chosen_limit  # type: ignore[attr-defined]
        if chosen_lim is not None:
            limit_id = chosen_lim.limit_id
            ad_cap_usd = chosen_lim.max_spend_usd
            rem_cap = chosen_lim.remaining_capacity
            all_src.append(limit_id)
        if limit_status != AuthorityStatus.RESOLVED:
            reasons.append(f"unresolved_limit_authority:{limit_status.value}")
        if limit_approval in (
            ApprovalState.NOT_APPROVED_FUTURE,
            ApprovalState.REJECTED,
            ApprovalState.SUPERSEDED,
        ):
            reasons.append(f"unapproved_limit:{limit_approval.value}")
        if (rem_cap is not None and rem_cap <= 0) or (ad_cap_usd is not None and ad_cap_usd <= ZERO):
            reasons.append("exhausted_capacity_or_zero_cap")

    if scope_cap_usd is not None and scope_cap_usd <= ZERO:
        reasons.append("zero_scope_cap")

    if outcome_auth_status == AuthorityStatus.AMBIGUOUS:
        reasons.append("ambiguous_outcome_authority")

    if outcome_status != MetricStatus.CONFIRMED or outcomes is None:
        reasons.append(f"outcome_not_confirmed:{outcome_status.value}")
    elif outcomes <= 0:
        reasons.append("zero_confirmed_outcomes")

    if spec.min_confirmed_outcomes is not None:
        if outcomes is None or outcomes < spec.min_confirmed_outcomes:
            reasons.append(
                f"below_min_confirmed_outcomes:{outcomes}_lt_{spec.min_confirmed_outcomes}"
            )

    sec_entry: SecondaryMetricEntry | None = None
    sec_exact_pct: Decimal | None = None
    sec_meets: bool | None = None
    if spec.secondary_metric and spec.secondary_operator is not None and spec.secondary_limit_pct is not None:
        if sec_res is None:
            reasons.append("missing_secondary_metric")
            sec_entry = SecondaryMetricEntry(
                name=spec.secondary_metric,
                value=None,
                unit="percent",
                status=MetricStatus.UNAVAILABLE,
                operator=spec.secondary_operator,
                limit=spec.secondary_limit_pct,
                meets_limit=None,
            )
        else:
            sec_meets = sec_res.meets_limit
            raw_exact = sec_res.inputs.get("exact_pct")
            if raw_exact is not None:
                sec_exact_pct = Decimal(str(raw_exact))
            sec_entry = SecondaryMetricEntry(
                name=sec_res.name,
                value=sec_res.value,
                unit=sec_res.unit,
                status=sec_res.status,
                operator=spec.secondary_operator,
                limit=spec.secondary_limit_pct,
                meets_limit=sec_res.meets_limit,
            )
            if sec_res.status != MetricStatus.CONFIRMED or sec_res.meets_limit is not True:
                reasons.append(
                    f"secondary_limit_failed_or_unsettled:status={sec_res.status.value},meets={sec_res.meets_limit}"
                )

    # Objective-specific primary calculation & gate
    primary_name = _format_primary_name(spec.objective)
    primary_val: Decimal | int | None = None
    primary_unit = "outcomes" if spec.objective == ObjectiveType.MAX_CONFIRMED_OUTCOMES else "USD"
    primary_status = outcome_status

    projected_outcomes: int | None = None
    projected_net: Decimal | None = None
    reservation_usd: Decimal | None = None
    hist_net: Decimal | None = None
    rank_val: Decimal | None = None
    rank_key: tuple[object, ...] | None = None

    if spec.allocation_mode == AllocationMode.INDIVISIBLE_BLOCK_MAX_OUTCOMES:
        primary_name = "projected_qualifying_outcomes"
        primary_unit = "outcomes"
        if ad_cap_usd is None or ad_cap_usd <= ZERO:
            reasons.append("missing_or_zero_block_quote")
            primary_status = MetricStatus.UNAVAILABLE
        else:
            reservation_usd = ad_cap_usd
            if reservation_usd > spec.budget_usd:
                reasons.append("block_exceeds_budget")
            if scope_cap_usd is not None and reservation_usd > scope_cap_usd:
                reasons.append("block_exceeds_scope_cap")
            proj = project_whole_outcomes(
                reservation_usd=reservation_usd,
                hist_outcomes=outcomes,
                hist_spend_usd=spend_usd,
                outcome_status=outcome_status,
                source_ids=all_src,
            )
            primary_val = proj.value
            primary_status = proj.status
            if proj.value is None:
                reasons.append("unavailable_projection")
            else:
                projected_outcomes = int(proj.value)
                if projected_outcomes <= 0:
                    reasons.append("zero_projected_outcomes")
                rank_val = Decimal(projected_outcomes)
                # Higher projected outcomes, tie-break lower price then ad/scope ID
                rank_key = (-projected_outcomes, reservation_usd, ad_id, scope_id)

    elif spec.allocation_mode == AllocationMode.INCENTIVE_FULL_BUDGET_ALTERNATIVES:
        term = spec.ad_contribution_terms.get((scope_id, ad_id))
        if term is None:
            reasons.append("missing_approved_signed_contribution")
            primary_status = MetricStatus.UNAVAILABLE
        elif spec.incentive_cost_usd is None:
            reasons.append("missing_incentive_cost_usd")
            primary_status = MetricStatus.UNAVAILABLE
        else:
            reservation_usd = ad_cap_usd if ad_cap_usd is not None else spec.budget_usd
            if reservation_usd <= ZERO:
                reasons.append("zero_reservation_price")
            if reservation_usd > spec.budget_usd:
                reasons.append("reservation_exceeds_budget")
            if scope_cap_usd is not None and reservation_usd > scope_cap_usd:
                reasons.append("reservation_exceeds_scope_cap")
            net_res = compute_net_value_projected(
                reservation_usd=reservation_usd,
                hist_outcomes=outcomes,
                hist_spend_usd=spend_usd,
                signed_contribution_per_order=term.contribution_usd,
                incentive_cost_usd=spec.incentive_cost_usd,
                outcome_status=outcome_status,
                source_ids=all_src,
            )
            primary_val = net_res.value
            primary_status = net_res.status
            if net_res.inputs.get("projected_whole_outcomes") is not None:
                projected_outcomes = int(net_res.inputs["projected_whole_outcomes"])  # type: ignore[arg-type]
            if isinstance(net_res.value, Decimal):
                projected_net = net_res.value
                rank_val = projected_net
                if projected_net <= ZERO:
                    reasons.append("non_positive_net_value")
                rank_key = (
                    -projected_net,
                    -(projected_outcomes or 0),
                    reservation_usd,
                    ad_id,
                    scope_id,
                )
            else:
                reasons.append("unavailable_projected_net_value")

    elif spec.allocation_mode == AllocationMode.PROSE_SIGNED_NET_VALUE:
        term = spec.prose_signed_terms.get(ad_id)
        if term is None:
            reasons.append("missing_or_post_cutoff_prose_signed_term")
            primary_status = MetricStatus.UNAVAILABLE
        elif outcomes is None or outcome_status != MetricStatus.CONFIRMED:
            primary_status = outcome_status
        else:
            raw_net = Decimal(outcomes) * term.contribution_usd - spend_usd
            hist_net = quantize_2dp_half_even(raw_net)
            primary_val = hist_net
            primary_status = MetricStatus.CONFIRMED
            if spend_usd <= ZERO:
                reasons.append("zero_historical_spend")
            elif raw_net <= ZERO:
                reasons.append("non_positive_net_value")
            if spend_usd > ZERO:
                rank_val = raw_net / spend_usd
                rank_key = (-(raw_net / spend_usd), ad_id, scope_id)

    elif spec.objective == ObjectiveType.NET_VALUE:
        if spec.outcome_value_usd is None:
            reasons.append("missing_outcome_value_usd")
            primary_status = MetricStatus.UNAVAILABLE
        elif outcomes is None or outcome_status != MetricStatus.CONFIRMED:
            primary_status = outcome_status
        else:
            inc = spec.incentive_cost_usd or ZERO
            raw_net = Decimal(outcomes) * (spec.outcome_value_usd - inc) - spend_usd
            hist_net = quantize_2dp_half_even(raw_net)
            primary_val = hist_net
            primary_status = MetricStatus.CONFIRMED
            if spend_usd <= ZERO:
                reasons.append("zero_historical_spend")
            elif raw_net <= ZERO:
                reasons.append("non_positive_net_value")
            if spend_usd > ZERO:
                rank_val = raw_net / spend_usd
                rank_key = (-(raw_net / spend_usd), ad_id, scope_id)

    elif spec.objective == ObjectiveType.MAX_CONFIRMED_OUTCOMES:
        if outcomes is not None and outcome_status == MetricStatus.CONFIRMED:
            primary_val = outcomes
            primary_status = MetricStatus.CONFIRMED
            if spend_usd <= ZERO:
                reasons.append("zero_historical_spend")
            else:
                rank_val = Decimal(outcomes) / spend_usd
                rank_key = (-(Decimal(outcomes) / spend_usd), ad_id, scope_id)
        else:
            primary_val = None
            primary_status = outcome_status

    else:  # COST_PER_OUTCOME
        cpo_res = compute_cost_per_outcome(
            spend_usd=spend_usd,
            outcomes=outcomes,
            outcome_status=outcome_status,
            authority_status=outcome_auth_status,
            source_ids=all_src,
        )
        primary_val = cpo_res.value
        primary_status = cpo_res.status
        if outcomes is not None and outcomes > 0 and outcome_status == MetricStatus.CONFIRMED:
            exact_cpo = spend_usd / Decimal(outcomes)
            rank_val = exact_cpo
            rank_key = (exact_cpo, ad_id, scope_id)

    if spec.issues:
        reasons.extend(f"spec_issue:{iss.code}" for iss in spec.issues)

    feasible = len(reasons) == 0 and rank_key is not None
    primary_entry = PrimaryMetricEntry(
        name=primary_name,
        value=primary_val,
        unit=primary_unit,
        status=primary_status,
    )
    return CandidateOption(
        ad_variant_id=ad_id,
        scope_id=scope_id,
        delivery_ids=delivery_ids,
        source_ids=tuple(dict.fromkeys(all_src)),
        spend_usd=spend_usd,
        outcomes=outcomes,
        outcome_status=outcome_status,
        primary_metric_entry=primary_entry,
        secondary_metric_entry=sec_entry,
        secondary_exact_pct=sec_exact_pct,
        secondary_meets_limit=sec_meets,
        scope_eligible=scope_eligible,
        in_campaign_ads=in_campaign_ads,
        limit_id=limit_id,
        ad_cap_usd=ad_cap_usd,
        scope_cap_usd=scope_cap_usd,
        remaining_capacity=rem_cap,
        limit_status=limit_status,
        limit_approval_state=limit_approval,
        projected_outcomes=projected_outcomes,
        projected_net_value_usd=projected_net,
        reservation_price_usd=reservation_usd,
        historical_net_value_usd=hist_net,
        rank_metric_value=rank_val,
        rank_key=rank_key,
        feasible=feasible,
        rejection_reasons=tuple(dict.fromkeys(reasons)),
    )


def build_candidate_options(
    packet: EvidencePacket,
    resolved: CaseEvidenceResolution,
    spec: DecisionSpec,
) -> tuple[CandidateOption, ...]:
    """Build deterministic input-order-invariant CandidateOptions across case deliveries."""
    scope_by_id = {sc.scope_id: sc for sc in packet.scopes}
    campaign_ad_ids = {ad.ad_id for ad in packet.campaign_ads}

    grouped: dict[tuple[str, str], list[DeliveryEvidenceResolution]] = defaultdict(list)
    for deliv in sorted(packet.deliveries, key=lambda d: (d.scope_id, d.ad_id, d.delivery_id)):
        if deliv.is_peer:
            continue
        if deliv.delivery_id not in resolved.delivery_resolutions:
            continue
        grouped[(deliv.scope_id, deliv.ad_id)].append(
            resolved.delivery_resolutions[deliv.delivery_id]
        )

    candidates: list[CandidateOption] = []
    for scope_id, ad_id in sorted(grouped.keys(), key=lambda pair: (pair[1], pair[0])):
        grp = grouped[(scope_id, ad_id)]
        (
            spend_usd,
            outcomes,
            out_status,
            out_auth_status,
            sec_res,
            pool_sources,
            pool_rejections,
        ) = _pool_group_evidence(packet, spec, grp)
        cand = _evaluate_standard_candidate(
            spec,
            ad_id=ad_id,
            scope_id=scope_id,
            scope=scope_by_id.get(scope_id),
            in_campaign_ads=ad_id in campaign_ad_ids,
            spend_usd=spend_usd,
            outcomes=outcomes,
            outcome_status=out_status,
            outcome_auth_status=out_auth_status,
            sec_res=sec_res,
            limit_res_map=resolved.limit_resolutions,
            source_ids=pool_sources,
            extra_rejections=pool_rejections,
            delivery_ids=tuple(r.delivery.delivery_id for r in sorted(grp, key=lambda x: x.delivery.delivery_id)),
        )
        candidates.append(cand)

    return tuple(candidates)


def _solve_knapsack_allocation(
    packet: EvidencePacket,
    resolved: CaseEvidenceResolution,
    spec: DecisionSpec,
) -> tuple[
    tuple[AllocationEntry, ...],
    Decimal,
    tuple[DecisionMetricEntry, ...],
    tuple[CandidateAuditRow, ...],
    tuple[str, ...],
    str,
]:
    """Exact subset search over mutually-exclusive fixed discrete bundle options."""
    scope_by_id = {sc.scope_id: sc for sc in packet.scopes}
    campaign_ad_ids = {ad.ad_id for ad in packet.campaign_ads}
    opts = spec.fixed_bundle_options

    best_score: tuple[int, Decimal, tuple[str, ...]] | None = None
    best_subset: tuple[FixedBundleOption, ...] = ()

    n = len(opts)
    for mask in range(1, 1 << n):
        chosen = [opts[i] for i in range(n) if (mask & (1 << i))]
        chosen_ids = {o.option_id for o in chosen}

        # Check mutual exclusion
        if any(excl in chosen_ids for o in chosen for excl in o.mutually_exclusive_with):
            continue

        # Aggregate spend by (scope_id, ad_id) and scope_id and check limits + market caps
        spend_by_pair: dict[tuple[str, str], Decimal] = defaultdict(lambda: ZERO)
        spend_by_scope: dict[str, Decimal] = defaultdict(lambda: ZERO)
        total_spend = ZERO
        total_orders = 0
        total_sec_num = 0
        total_sec_den = 0
        feasible_subset = True

        for opt in chosen:
            for leg in opt.legs:
                sc = scope_by_id.get(leg.scope_id)
                if sc is None or not sc.eligible or leg.ad_id not in campaign_ad_ids:
                    feasible_subset = False
                    break
                spend_by_pair[(leg.scope_id, leg.ad_id)] += leg.spend_usd
                spend_by_scope[leg.scope_id] += leg.spend_usd
                total_spend += leg.spend_usd
                total_orders += leg.projected_outcomes
                total_sec_num += leg.secondary_numerator
                total_sec_den += leg.secondary_denominator

                if (
                    spec.every_market_secondary_limit_pct is not None
                    and spec.secondary_operator is not None
                    and leg.secondary_denominator > 0
                ):
                    leg_pct = (Decimal(leg.secondary_numerator) * HUNDRED) / Decimal(
                        leg.secondary_denominator
                    )
                    if not evaluate_secondary_operator(
                        leg_pct, spec.secondary_operator, spec.every_market_secondary_limit_pct
                    ):
                        feasible_subset = False
                        break
            if not feasible_subset:
                break

        if not feasible_subset or total_spend > spec.budget_usd or total_orders <= 0:
            continue

        # Check SQLite scope caps and current resolved ad_limit caps
        for (sc_id, ad_id), pair_spend in spend_by_pair.items():
            lim_res = resolved.limit_resolutions.get((sc_id, ad_id))
            if lim_res is not None:
                if lim_res.status != AuthorityStatus.RESOLVED or lim_res.approval_state in (
                    ApprovalState.NOT_APPROVED_FUTURE,
                    ApprovalState.REJECTED,
                    ApprovalState.SUPERSEDED,
                ):
                    feasible_subset = False
                    break
                if lim_res.chosen_limit and lim_res.chosen_limit.max_spend_usd is not None:
                    if pair_spend > lim_res.chosen_limit.max_spend_usd:
                        feasible_subset = False
                        break
            sc_cap = scope_by_id[sc_id].max_spend_usd
            if sc_cap is not None and spend_by_scope[sc_id] > sc_cap:
                feasible_subset = False
                break

        if not feasible_subset:
            continue

        # Check combined secondary threshold
        if spec.secondary_limit_pct is not None and spec.secondary_operator is not None:
            if total_sec_den <= 0:
                continue
            combined_pct = (Decimal(total_sec_num) * HUNDRED) / Decimal(total_sec_den)
            if not evaluate_secondary_operator(
                combined_pct, spec.secondary_operator, spec.secondary_limit_pct
            ):
                continue

        canonical_ids = tuple(sorted(chosen_ids))
        score = (total_orders, -total_spend, canonical_ids)
        if best_score is None or score > best_score:
            best_score = score
            best_subset = tuple(chosen)

    # Combine allocations by (ad_id, scope_id) deterministically
    alloc_map: dict[tuple[str, str], Decimal] = defaultdict(lambda: ZERO)
    dm_entries: list[DecisionMetricEntry] = []
    audit_rows: list[CandidateAuditRow] = []

    for opt in best_subset:
        for leg in opt.legs:
            alloc_map[(leg.ad_id, leg.scope_id)] += leg.spend_usd

    for opt in opts:
        selected = opt.option_id in {o.option_id for o in best_subset}
        for leg in opt.legs:
            leg_pct = (
                quantize_2dp_half_even(
                    (Decimal(leg.secondary_numerator) * HUNDRED) / Decimal(leg.secondary_denominator)
                )
                if leg.secondary_denominator > 0
                else None
            )
            exact_leg_pct = (
                (Decimal(leg.secondary_numerator) * HUNDRED) / Decimal(leg.secondary_denominator)
                if leg.secondary_denominator > 0
                else None
            )
            sec_limit = spec.every_market_secondary_limit_pct or spec.secondary_limit_pct
            meets = (
                evaluate_secondary_operator(exact_leg_pct, spec.secondary_operator, sec_limit)
                if (exact_leg_pct is not None and spec.secondary_operator is not None and sec_limit is not None)
                else None
            )
            dm_entries.append(
                DecisionMetricEntry(
                    ad_variant_id=leg.ad_id,
                    scope=ScopeRef(scope_id=leg.scope_id),
                    primary=PrimaryMetricEntry(
                        name="projected_qualifying_outcomes",
                        value=leg.projected_outcomes,
                        unit="outcomes",
                        status=MetricStatus.PROJECTED,
                    ),
                    secondary=(
                        SecondaryMetricEntry(
                            name=spec.secondary_metric,
                            value=leg_pct,
                            unit="percent",
                            status=MetricStatus.CONFIRMED if leg_pct is not None else MetricStatus.UNAVAILABLE,
                            operator=spec.secondary_operator,
                            limit=spec.secondary_limit_pct,
                            meets_limit=meets,
                        )
                        if spec.secondary_metric and spec.secondary_operator and spec.secondary_limit_pct is not None
                        else None
                    ),
                )
            )
            audit_rows.append(
                CandidateAuditRow(
                    ad_variant_id=leg.ad_id,
                    scope_id=leg.scope_id,
                    delivery_ids=(opt.option_id,),
                    feasible=True,
                    rejection_reasons=() if selected else ("not_selected_in_optimal_bundle",),
                    rank_metric_value=Decimal(leg.projected_outcomes),
                    effective_cap_usd=leg.spend_usd,
                    remaining_capacity=None,
                    allocated_usd=leg.spend_usd if selected else ZERO,
                    source_ids=opt.source_ids,
                )
            )

    allocations = tuple(
        AllocationEntry(
            ad_variant_id=ad_id,
            scope=ScopeRef(scope_id=sc_id),
            allocation_usd=quantize_2dp_half_even(amt),
        )
        for (ad_id, sc_id), amt in sorted(alloc_map.items())
        if amt > ZERO
    )
    total_allocated = sum((a.allocation_usd for a in allocations), start=ZERO)
    unallocated = quantize_2dp_half_even(spec.budget_usd - total_allocated)
    selected_ids = tuple(sorted(o.option_id for o in best_subset))
    reason = (
        f"selected_bundle:{'+'.join(selected_ids)}"
        if selected_ids
        else "no_feasible_fixed_bundle_subset"
    )
    return allocations, unallocated, tuple(dm_entries), tuple(audit_rows), selected_ids, reason


def allocate_budget(
    packet: EvidencePacket,
    resolved: CaseEvidenceResolution,
    spec: DecisionSpec,
) -> AllocationResult:
    """Compute a deterministic, constraint-safe budget allocation and audit table."""
    if spec.allocation_mode == AllocationMode.FIXED_BUNDLE_KNAPSACK and spec.fixed_bundle_options:
        allocs, unalloc, dms, audits, bundle_ids, reason = _solve_knapsack_allocation(
            packet, resolved, spec
        )
        ev_refs = tuple(
            EvidenceRef(source_id=sid, detail="Supporting request, scope, or limit record.")
            for sid in spec.evidence_source_ids
        )
        return AllocationResult(
            case_id=spec.case_id,
            allocation_mode=spec.allocation_mode,
            allocations=allocs,
            unallocated_budget_usd=unalloc,
            decision_metrics=dms,
            candidate_audit=audits,
            evidence_refs=ev_refs,
            issues=spec.issues,
            unallocated_reason=reason,
            selected_bundle_option_ids=bundle_ids,
        )

    candidates = build_candidate_options(packet, resolved, spec)
    feasible = sorted(
        [c for c in candidates if c.feasible and c.rank_key is not None],
        key=lambda c: c.rank_key,  # type: ignore[arg-type]
    )

    alloc_map: dict[tuple[str, str], Decimal] = {}
    remaining_budget = quantize_2dp_half_even(max(ZERO, spec.budget_usd))
    scope_remaining: dict[str, Decimal | None] = {
        sc.scope_id: (quantize_2dp_half_even(sc.max_spend_usd) if sc.max_spend_usd is not None else None)
        for sc in packet.scopes
        if sc.eligible
    }
    shared_remaining: list[tuple[frozenset[str], Decimal]] = [
        (frozenset(sc.ad_ids), quantize_2dp_half_even(sc.cap_usd))
        for sc in spec.shared_caps
    ]

    if spec.allocation_mode in (
        AllocationMode.INDIVISIBLE_BLOCK_MAX_OUTCOMES,
        AllocationMode.INCENTIVE_FULL_BUDGET_ALTERNATIVES,
    ):
        # Single winner (at most one block or full-budget alternative)
        if not spec.issues and feasible and remaining_budget > ZERO:
            winner = feasible[0]
            price = winner.reservation_price_usd or ZERO
            s_rem = scope_remaining.get(winner.scope_id)
            shared_ok = all(
                price <= sh_rem
                for ad_set, sh_rem in shared_remaining
                if winner.ad_variant_id in ad_set
            )
            if ZERO < price <= remaining_budget and (s_rem is None or price <= s_rem) and shared_ok:
                amt = quantize_2dp_half_even(price)
                alloc_map[(winner.ad_variant_id, winner.scope_id)] = amt
                remaining_budget = quantize_2dp_half_even(remaining_budget - amt)
                if s_rem is not None:
                    scope_remaining[winner.scope_id] = quantize_2dp_half_even(s_rem - amt)
                for idx, (ad_set, sh_rem) in enumerate(shared_remaining):
                    if winner.ad_variant_id in ad_set:
                        shared_remaining[idx] = (ad_set, quantize_2dp_half_even(sh_rem - amt))
    elif not spec.issues and remaining_budget > ZERO:
        for cand in feasible:
            if remaining_budget <= ZERO:
                break
            caps: list[Decimal] = [remaining_budget]
            if cand.ad_cap_usd is not None:
                caps.append(quantize_2dp_half_even(cand.ad_cap_usd))
            s_rem = scope_remaining.get(cand.scope_id)
            if s_rem is not None:
                caps.append(s_rem)
            for ad_set, sh_rem in shared_remaining:
                if cand.ad_variant_id in ad_set:
                    caps.append(sh_rem)
            max_alloc = min(caps)
            if max_alloc > ZERO:
                amt = quantize_2dp_half_even(max_alloc)
                alloc_map[(cand.ad_variant_id, cand.scope_id)] = amt
                remaining_budget = quantize_2dp_half_even(remaining_budget - amt)
                if s_rem is not None:
                    scope_remaining[cand.scope_id] = quantize_2dp_half_even(s_rem - amt)
                for idx, (ad_set, sh_rem) in enumerate(shared_remaining):
                    if cand.ad_variant_id in ad_set:
                        shared_remaining[idx] = (ad_set, quantize_2dp_half_even(sh_rem - amt))

    # Order allocations by winner selection order cleanly
    ordered_allocs: list[AllocationEntry] = []
    for cand in feasible:
        amt = alloc_map.get((cand.ad_variant_id, cand.scope_id), ZERO)
        if amt > ZERO:
            ordered_allocs.append(
                AllocationEntry(
                    ad_variant_id=cand.ad_variant_id,
                    scope=ScopeRef(scope_id=cand.scope_id),
                    allocation_usd=amt,
                )
            )

    total_allocated = sum((a.allocation_usd for a in ordered_allocs), start=ZERO)
    unallocated_budget = quantize_2dp_half_even(max(ZERO, spec.budget_usd) - total_allocated)

    # Emit decision_metrics for eligible-scope candidates (matching output_json contract);
    # fall back to all candidates only when no eligible-scope candidates exist.
    eligible_dms = [c for c in candidates if c.scope_eligible]
    dm_source = eligible_dms if eligible_dms else list(candidates)
    decision_metrics = tuple(
        DecisionMetricEntry(
            ad_variant_id=c.ad_variant_id,
            scope=ScopeRef(scope_id=c.scope_id),
            primary=c.primary_metric_entry,
            secondary=c.secondary_metric_entry,
        )
        for c in dm_source
    )
    metric_details = {
        (c.ad_variant_id, c.scope_id): (c.spend_usd, c.outcomes)
        for c in dm_source
    }

    audit_rows: list[CandidateAuditRow] = []
    for c in candidates:
        alloc_amt = alloc_map.get((c.ad_variant_id, c.scope_id), ZERO)
        eff_caps = [x for x in (c.ad_cap_usd, c.scope_cap_usd) if x is not None]
        eff_cap = min(eff_caps) if eff_caps else None
        extra_reasons = list(c.rejection_reasons)
        if c.feasible and alloc_amt == ZERO:
            if spec.allocation_mode in (
                AllocationMode.INDIVISIBLE_BLOCK_MAX_OUTCOMES,
                AllocationMode.INCENTIVE_FULL_BUDGET_ALTERNATIVES,
            ):
                extra_reasons.append("outranked_single_winner_only")
            else:
                extra_reasons.append("budget_or_scope_cap_exhausted_by_higher_ranked")
        audit_rows.append(
            CandidateAuditRow(
                ad_variant_id=c.ad_variant_id,
                scope_id=c.scope_id,
                delivery_ids=c.delivery_ids,
                feasible=c.feasible,
                rejection_reasons=tuple(extra_reasons),
                rank_metric_value=c.rank_metric_value,
                effective_cap_usd=eff_cap,
                remaining_capacity=c.remaining_capacity,
                allocated_usd=alloc_amt,
                source_ids=c.source_ids,
            )
        )

    # Gather traceable evidence refs
    seen_refs: dict[str, str] = {spec.case_id: f"Request objective {spec.objective.value}, budget ${spec.budget_usd}."}
    for c in candidates:
        for sid in c.source_ids:
            if sid not in seen_refs:
                seen_refs[sid] = f"Resolved evidence supporting {c.ad_variant_id} on {c.scope_id}."
    for lim_res in resolved.limit_resolutions.values():
        if lim_res.chosen_limit and lim_res.chosen_limit.limit_id not in seen_refs:
            seen_refs[lim_res.chosen_limit.limit_id] = lim_res.chosen_limit.reason[:120]

    evidence_refs = tuple(EvidenceRef(source_id=k, detail=v) for k, v in seen_refs.items())

    if unallocated_budget == ZERO:
        unalloc_reason = "budget_fully_allocated"
    elif spec.budget_usd == ZERO:
        unalloc_reason = "zero_request_budget"
    elif not feasible:
        unalloc_reason = "no_feasible_candidates"
    else:
        unalloc_reason = "remaining_budget_after_eligible_caps"

    return AllocationResult(
        case_id=spec.case_id,
        allocation_mode=spec.allocation_mode,
        allocations=tuple(ordered_allocs),
        unallocated_budget_usd=unallocated_budget,
        decision_metrics=decision_metrics,
        candidate_audit=tuple(audit_rows),
        evidence_refs=evidence_refs,
        issues=spec.issues,
        unallocated_reason=unalloc_reason,
        metric_details=metric_details,
    )
