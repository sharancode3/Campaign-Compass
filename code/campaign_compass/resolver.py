"""Deterministic case evidence resolver combining cutoffs, authority, windows, and metrics.

Produces traceable EvidenceResolution objects without making allocation choices.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Sequence

from .authority import (
    AuthorityStatus,
    LimitResolution,
    ReportResolution,
    resolve_ad_limit,
    resolve_outcome_reports,
)
from .contracts import (
    DeliveryRecord,
    EvidencePacket,
    MetricStatus,
    ObjectiveType,
)
from .metrics import (
    COMPUTATION_VERSION,
    MetricComputationResult,
    compute_cost_per_outcome,
    compute_net_value_historical,
    compute_secondary_metric,
)
from .semantic_schemas import CaseSemanticExtraction
from .temporal import (
    DateContext,
    ExclusionRecord,
    filter_ab_tests_by_cutoff,
    filter_ad_limits_by_cutoff,
    filter_outcome_reports_by_cutoff,
    filter_secondary_reports_by_cutoff,
)


@dataclass(frozen=True)
class DeliveryEvidenceResolution:
    """Resolved outcome, secondary metric, and primary metric for a single delivery."""

    delivery: DeliveryRecord
    outcome_resolution: ReportResolution
    primary_metric: MetricComputationResult
    secondary_metric: MetricComputationResult | None
    chosen_source_ids: tuple[str, ...]
    excluded_records: tuple[ExclusionRecord, ...]
    computation_version: str = COMPUTATION_VERSION


@dataclass(frozen=True)
class CaseEvidenceResolution:
    """Complete deterministic resolution for a case without allocation ordering."""

    case_id: str
    date_context: DateContext
    delivery_resolutions: dict[str, DeliveryEvidenceResolution]
    limit_resolutions: dict[tuple[str, str], LimitResolution]
    knowable_comparison_ids: tuple[str, ...]
    excluded_records: tuple[ExclusionRecord, ...] = ()
    computation_version: str = COMPUTATION_VERSION


def _outcome_status_from_resolution(res: ReportResolution, as_of: date) -> MetricStatus:
    if res.status == AuthorityStatus.UNAVAILABLE or res.status == AuthorityStatus.AMBIGUOUS:
        return MetricStatus.UNAVAILABLE
    if res.status == AuthorityStatus.PENDING:
        return MetricStatus.PENDING
    if res.status == AuthorityStatus.PARTIAL_WINDOW:
        return MetricStatus.PARTIAL_WINDOW
    rep = res.chosen_report
    if rep is None or rep.count is None:
        return MetricStatus.PENDING if (rep and rep.settles_on and rep.settles_on > as_of) else MetricStatus.UNAVAILABLE
    if rep.settles_on is not None and rep.settles_on > as_of:
        return MetricStatus.PENDING
    return MetricStatus.CONFIRMED


def resolve_case_evidence(
    packet: EvidencePacket,
    *,
    extraction: CaseSemanticExtraction | None = None,
    booking_window: tuple[date, date] | None = None,
    test_result_deadline: date | None = None,
) -> CaseEvidenceResolution:
    """Resolve all cutoffs, authorities, effective windows, and metrics for one EvidencePacket."""
    req = packet.request
    date_ctx = DateContext.from_request_dates(
        as_of=req.as_of,
        decision_deadline=req.decision_deadline,
        booking_window_start=booking_window[0] if booking_window else None,
        booking_window_end=booking_window[1] if booking_window else None,
        test_result_deadline=test_result_deadline,
    )

    knowable_outcomes, ex_or = filter_outcome_reports_by_cutoff(packet.outcome_reports, req.as_of)
    knowable_secondary, ex_sr = filter_secondary_reports_by_cutoff(packet.secondary_reports, req.as_of)
    knowable_limits, ex_al = filter_ad_limits_by_cutoff(packet.ad_limits, req.as_of)
    knowable_tests, ex_ab = filter_ab_tests_by_cutoff(packet.ab_tests, req.as_of)

    all_excluded: list[ExclusionRecord] = list(ex_or) + list(ex_sr) + list(ex_al) + list(ex_ab)
    sem_auths = extraction.report_authorities if extraction is not None else ()
    sem_limits = extraction.ad_limit_terms if extraction is not None else ()

    delivery_resolutions: dict[str, DeliveryEvidenceResolution] = {}
    for deliv in packet.deliveries:
        out_res = resolve_outcome_reports(
            knowable_outcomes,
            delivery_id=deliv.delivery_id,
            event=req.success_event,
            stage="outcome",
            semantic_authorities=sem_auths,
        )
        all_excluded.extend(out_res.excluded)
        out_status = _outcome_status_from_resolution(out_res, req.as_of)
        outcomes_count = out_res.chosen_report.count if (out_res.chosen_report and out_res.status in (AuthorityStatus.RESOLVED, AuthorityStatus.PARTIAL_WINDOW)) else None

        src_ids: list[str] = [deliv.delivery_id]
        if out_res.chosen_report is not None:
            src_ids.append(out_res.chosen_report.report_id)

        if req.objective == ObjectiveType.NET_VALUE and req.outcome_value_usd is not None:
            primary = compute_net_value_historical(
                outcomes=outcomes_count,
                spend_usd=deliv.spend_usd,
                outcome_value_usd=req.outcome_value_usd,
                incentive_cost_usd=req.incentive_cost_usd,
                outcome_status=out_status,
                source_ids=src_ids,
            )
        elif req.objective == ObjectiveType.MAX_CONFIRMED_OUTCOMES:
            primary = MetricComputationResult(
                name="confirmed_outcomes",
                value=outcomes_count if out_status == MetricStatus.CONFIRMED else None,
                unit="outcomes",
                status=out_status,
                chosen_source_ids=tuple(src_ids),
                excluded_records=out_res.excluded,
                inputs={"outcomes": outcomes_count, "spend_usd": str(deliv.spend_usd)},
                measurement_window=out_res.measurement_window,
                authority_status=out_res.status,
            )
        else:
            primary = compute_cost_per_outcome(
                spend_usd=deliv.spend_usd,
                outcomes=outcomes_count,
                outcome_status=out_status,
                authority_status=out_res.status,
                source_ids=src_ids,
                excluded=out_res.excluded,
                measurement_window=out_res.measurement_window,
            )

        sec_res: MetricComputationResult | None = None
        if req.secondary_metric and req.secondary_operator is not None and req.secondary_limit_pct is not None:
            sec_candidates = sorted(
                (
                    r
                    for r in knowable_secondary
                    if r.delivery_id == deliv.delivery_id and r.metric == req.secondary_metric
                ),
                key=lambda r: (r.reported_on, r.report_id),
            )
            chosen_sr = sec_candidates[-1] if sec_candidates else None
            # Prefer settled row if both pending and settled exist at <= as_of
            settled_sr = [r for r in sec_candidates if r.numerator is not None]
            if settled_sr:
                chosen_sr = settled_sr[-1]
            sec_excl = [
                ExclusionRecord(
                    source_id=r.report_id,
                    source_type="secondary_report",
                    reason_code="post_as_of",
                    detail=f"reported_on={r.reported_on.isoformat()} > as_of={req.as_of.isoformat()}",
                    reported_on=r.reported_on,
                )
                for r in ex_sr_for_deliv(packet.secondary_reports, deliv.delivery_id, req.as_of)
            ]
            sec_res = compute_secondary_metric(
                report=chosen_sr,
                metric_name=req.secondary_metric,
                operator=req.secondary_operator,
                limit_pct=req.secondary_limit_pct,
                as_of=req.as_of,
                excluded=sec_excl,
            )
            src_ids.extend(sec_res.chosen_source_ids)

        delivery_resolutions[deliv.delivery_id] = DeliveryEvidenceResolution(
            delivery=deliv,
            outcome_resolution=out_res,
            primary_metric=primary,
            secondary_metric=sec_res,
            chosen_source_ids=tuple(dict.fromkeys(src_ids)),
            excluded_records=tuple(out_res.excluded) + (sec_res.excluded_records if sec_res else ()),
        )

    limit_pairs = sorted({(lim.scope_id, lim.ad_id) for lim in packet.ad_limits})
    limit_resolutions: dict[tuple[str, str], LimitResolution] = {}
    for scope_id, ad_id in limit_pairs:
        lres = resolve_ad_limit(
            knowable_limits,
            scope_id=scope_id,
            ad_id=ad_id,
            date_ctx=date_ctx,
            semantic_limits=sem_limits,
        )
        limit_resolutions[(scope_id, ad_id)] = lres
        all_excluded.extend(lres.excluded)

    return CaseEvidenceResolution(
        case_id=req.case_id,
        date_context=date_ctx,
        delivery_resolutions=delivery_resolutions,
        limit_resolutions=limit_resolutions,
        knowable_comparison_ids=tuple(grp.comparison_id for grp in knowable_tests),
        excluded_records=tuple(all_excluded),
    )


def ex_sr_for_deliv(
    all_reports: Sequence,
    delivery_id: str,
    as_of: date,
) -> list:
    return [r for r in all_reports if r.delivery_id == delivery_id and r.reported_on > as_of]
