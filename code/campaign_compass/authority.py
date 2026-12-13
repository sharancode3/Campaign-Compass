"""Deterministic authority precedence resolver for reports and ad limits.

Never collapses conflicting reports to a blind latest-wins selection.
Uses validated Stage 03 semantic extractions when present, or explicit
deterministic rules over verified source stage/definition wording, and marks
unresolved conflicts as AuthorityStatus.AMBIGUOUS.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum
from typing import Sequence

from .contracts import AdLimitRecord, OutcomeReportRecord
from .semantic_schemas import (
    AdLimitTermExtraction,
    ApprovalState,
    AuthorityKind,
    ReportAuthorityExtraction,
)
from .temporal import DateContext, ExclusionRecord, is_effective_for_booking


class AuthorityStatus(str, Enum):
    RESOLVED = "resolved"
    PENDING = "pending"
    UNAVAILABLE = "unavailable"
    PARTIAL_WINDOW = "partial_window"
    AMBIGUOUS = "ambiguous"


# Higher rank wins over lower rank regardless of later reported_on date.
AUTHORITY_PRECEDENCE: dict[AuthorityKind, int] = {
    AuthorityKind.SIGNED: 5,
    AuthorityKind.FINAL: 5,
    AuthorityKind.UNKNOWN: 3,  # standard unqualified outcome/funnel row
    AuthorityKind.CUMULATIVE: 2,
    AuthorityKind.PROVISIONAL: 2,
    AuthorityKind.DASHBOARD: 1,
    AuthorityKind.PARTIAL: 1,
    AuthorityKind.PLACEHOLDER: 0,
}

LIMIT_PRECEDENCE: dict[ApprovalState, int] = {
    ApprovalState.APPROVED_CURRENT: 4,
    ApprovalState.UNKNOWN: 2,
    ApprovalState.PROVISIONAL: 1,
    ApprovalState.SUPERSEDED: 0,
    ApprovalState.NOT_APPROVED_FUTURE: 0,
    ApprovalState.REJECTED: 0,
}

WINDOW_DATES_REGEX = re.compile(r"(\d{4}-\d{2}-\d{2})\s+through\s+(\d{4}-\d{2}-\d{2})")
SIGNED_WORD_REGEX = re.compile(r"\bsigned\b")
PROVISIONAL_WORD_REGEX = re.compile(
    r"\b(provisional|preliminary|unsigned|working draft|mock-up|initial order|temporary)\b"
)


@dataclass(frozen=True)
class ReportResolution:
    """Resolved authoritative outcome or funnel report for one (delivery_id, event, stage)."""

    delivery_id: str
    event: str
    stage: str
    status: AuthorityStatus
    chosen_report: OutcomeReportRecord | None
    authority_kind: AuthorityKind
    measurement_window: tuple[str, str] | None
    excluded: tuple[ExclusionRecord, ...]
    reason: str


@dataclass(frozen=True)
class LimitResolution:
    """Resolved applicable ad limit terms for one (scope_id, ad_id)."""

    scope_id: str
    ad_id: str
    status: AuthorityStatus
    chosen_limit: AdLimitRecord | None
    approval_state: ApprovalState
    excluded: tuple[ExclusionRecord, ...]
    reason: str


def classify_outcome_definition_text(
    report: OutcomeReportRecord,
    semantic_map: dict[str, ReportAuthorityExtraction] | None = None,
) -> tuple[AuthorityKind, bool, bool]:
    """Classify (authority_kind, explicit_replaces_or_controls, is_partial_or_open)."""
    defn = (report.measurement_definition or "").strip().lower()
    if not defn:
        det_kind, det_replaces, det_partial = AuthorityKind.UNKNOWN, False, False
    elif "placeholder" in defn:
        det_kind, det_replaces, det_partial = AuthorityKind.PLACEHOLDER, False, False
    elif "qualification review still open" in defn or report.count is None:
        det_kind, det_replaces, det_partial = AuthorityKind.PROVISIONAL, False, True
    elif "partial" in defn or "incomplete" in defn:
        det_kind, det_replaces, det_partial = AuthorityKind.PARTIAL, False, True
    elif "operational dashboard" in defn or ("dashboard" in defn and not SIGNED_WORD_REGEX.search(defn)):
        det_kind, det_replaces, det_partial = AuthorityKind.DASHBOARD, False, False
    elif SIGNED_WORD_REGEX.search(defn):
        replaces = "replacing" in defn or "supersedes" in defn or "controls" in defn
        det_kind, det_replaces, det_partial = AuthorityKind.SIGNED, replaces, False
    elif "final attributed outcome" in defn or "final unique qualifying outcomes" in defn:
        det_kind, det_replaces, det_partial = AuthorityKind.FINAL, "reconciliation" in defn, False
    elif PROVISIONAL_WORD_REGEX.search(defn):
        det_kind, det_replaces, det_partial = AuthorityKind.PROVISIONAL, False, False
    else:
        det_kind, det_replaces, det_partial = AuthorityKind.UNKNOWN, False, False

    if semantic_map and report.report_id in semantic_map:
        ext = semantic_map[report.report_id]
        sem_replaces = bool(ext.supersedes_or_replaces or (ext.what_controls and "control" in ext.what_controls.lower()))
        sem_partial = bool(ext.is_partial_or_open or ext.authority_kind == AuthorityKind.PARTIAL)
        resolved_kind = (
            det_kind
            if det_kind != AuthorityKind.UNKNOWN
            else ext.authority_kind
        )
        return resolved_kind, (det_replaces or sem_replaces), (det_partial or sem_partial)

    return det_kind, det_replaces, det_partial


def _extract_window(defn: str | None) -> tuple[str, str] | None:
    if not defn:
        return None
    m = WINDOW_DATES_REGEX.search(defn)
    if m:
        return (m.group(1), m.group(2))
    return None


def resolve_outcome_reports(
    knowable_reports: Sequence[OutcomeReportRecord],
    *,
    delivery_id: str,
    event: str,
    stage: str,
    semantic_authorities: Sequence[ReportAuthorityExtraction] = (),
) -> ReportResolution:
    """Resolve authority among as_of-valid reports for one (delivery_id, event, stage)."""
    semantic_map = {s.report_id: s for s in semantic_authorities}
    candidates = [
        r
        for r in knowable_reports
        if r.delivery_id == delivery_id and r.event == event and r.stage == stage
    ]
    if not candidates:
        return ReportResolution(
            delivery_id=delivery_id,
            event=event,
            stage=stage,
            status=AuthorityStatus.UNAVAILABLE,
            chosen_report=None,
            authority_kind=AuthorityKind.UNKNOWN,
            measurement_window=None,
            excluded=(),
            reason="no_knowable_report",
        )

    classified = [(r, *classify_outcome_definition_text(r, semantic_map)) for r in candidates]
    excluded: list[ExclusionRecord] = []

    # Separate placeholders immediately: they explicitly defer to signed reports.
    non_placeholder = []
    for rep, kind, replaces, partial in classified:
        if kind == AuthorityKind.PLACEHOLDER:
            excluded.append(
                ExclusionRecord(
                    source_id=rep.report_id,
                    source_type="outcome_report",
                    reason_code="placeholder_not_authoritative",
                    detail=rep.measurement_definition or "Dashboard placeholder",
                    reported_on=rep.reported_on,
                )
            )
        else:
            non_placeholder.append((rep, kind, replaces, partial))

    if not non_placeholder:
        return ReportResolution(
            delivery_id=delivery_id,
            event=event,
            stage=stage,
            status=AuthorityStatus.UNAVAILABLE,
            chosen_report=None,
            authority_kind=AuthorityKind.PLACEHOLDER,
            measurement_window=None,
            excluded=tuple(excluded),
            reason="only_placeholder_reports_available",
        )

    # If the only settled/highest-priority entries are pending (count is None & settles_on is not None)
    # check if a higher-precedence settled report exists first.
    settled_candidates = [item for item in non_placeholder if item[0].count is not None]
    pending_candidates = [item for item in non_placeholder if item[0].count is None]

    if not settled_candidates:
        # Pending review (count is None)
        chosen_pending = sorted(pending_candidates, key=lambda x: (x[0].reported_on, x[0].report_id))[-1]
        return ReportResolution(
            delivery_id=delivery_id,
            event=event,
            stage=stage,
            status=AuthorityStatus.PENDING,
            chosen_report=chosen_pending[0],
            authority_kind=chosen_pending[1],
            measurement_window=_extract_window(chosen_pending[0].measurement_definition),
            excluded=tuple(excluded),
            reason="qualification_review_pending",
        )

    # Mark pending rows as superseded/excluded when a settled report exists
    for rep, _, _, _ in pending_candidates:
        excluded.append(
            ExclusionRecord(
                source_id=rep.report_id,
                source_type="outcome_report",
                reason_code="pending_superseded_by_settled",
                detail="Open review superseded by settled report at cutoff",
                reported_on=rep.reported_on,
            )
        )

    max_rank = max(AUTHORITY_PRECEDENCE[item[1]] for item in settled_candidates)
    top_tier = [item for item in settled_candidates if AUTHORITY_PRECEDENCE[item[1]] == max_rank]
    for rep, kind, _, _ in settled_candidates:
        if AUTHORITY_PRECEDENCE[kind] < max_rank:
            excluded.append(
                ExclusionRecord(
                    source_id=rep.report_id,
                    source_type="outcome_report",
                    reason_code="lower_authority_tier",
                    detail=f"authority={kind.value} outranked by tier {max_rank}",
                    reported_on=rep.reported_on,
                )
            )

    if len(top_tier) == 1:
        winner, kind, _, partial = top_tier[0]
        status = AuthorityStatus.PARTIAL_WINDOW if partial else AuthorityStatus.RESOLVED
        return ReportResolution(
            delivery_id=delivery_id,
            event=event,
            stage=stage,
            status=status,
            chosen_report=winner,
            authority_kind=kind,
            measurement_window=_extract_window(winner.measurement_definition),
            excluded=tuple(excluded),
            reason="single_top_authority_report",
        )

    # Multiple reports in top tier: check explicit replacement language or strictly newer signed reconciliation.
    explicit_replacements = [item for item in top_tier if item[2]]
    if len(explicit_replacements) == 1:
        winner, kind, _, partial = explicit_replacements[0]
        for rep, _, _, _ in top_tier:
            if rep.report_id != winner.report_id:
                excluded.append(
                    ExclusionRecord(
                        source_id=rep.report_id,
                        source_type="outcome_report",
                        reason_code="superseded_by_explicit_replacement",
                        detail=f"Replaced by {winner.report_id}",
                        reported_on=rep.reported_on,
                    )
                )
        return ReportResolution(
            delivery_id=delivery_id,
            event=event,
            stage=stage,
            status=AuthorityStatus.PARTIAL_WINDOW if partial else AuthorityStatus.RESOLVED,
            chosen_report=winner,
            authority_kind=kind,
            measurement_window=_extract_window(winner.measurement_definition),
            excluded=tuple(excluded),
            reason="explicit_replacement_controls",
        )

    # Check if top tier has distinct counts on same date or conflicting unknown-tier definitions -> AMBIGUOUS.
    counts_set = {item[0].count for item in top_tier}
    dates_sorted = sorted(top_tier, key=lambda x: (x[0].reported_on, x[0].report_id))
    newest = dates_sorted[-1]
    prev = dates_sorted[-2]
    # Only allow newer signed/final report over older signed/final report if both are SIGNED/FINAL and dates strictly differ.
    if (
        len(counts_set) == 1
        or (
            newest[1] in (AuthorityKind.SIGNED, AuthorityKind.FINAL)
            and newest[0].reported_on > prev[0].reported_on
            and (newest[2] or len(explicit_replacements) == len(top_tier))
        )
    ):
        for rep, _, _, _ in dates_sorted[:-1]:
            excluded.append(
                ExclusionRecord(
                    source_id=rep.report_id,
                    source_type="outcome_report",
                    reason_code="older_same_tier_report",
                    detail=f"Superseded by newer {newest[0].report_id}",
                    reported_on=rep.reported_on,
                )
            )
        winner, kind, _, partial = newest
        return ReportResolution(
            delivery_id=delivery_id,
            event=event,
            stage=stage,
            status=AuthorityStatus.PARTIAL_WINDOW if partial else AuthorityStatus.RESOLVED,
            chosen_report=winner,
            authority_kind=kind,
            measurement_window=_extract_window(winner.measurement_definition),
            excluded=tuple(excluded),
            reason="consistent_or_newer_signed_reconciliation",
        )

    # Unresolved conflict among equal-authority reports: return AMBIGUOUS rather than blind latest-wins.
    for rep, kind, _, _ in top_tier:
        excluded.append(
            ExclusionRecord(
                source_id=rep.report_id,
                source_type="outcome_report",
                reason_code="ambiguous_authority_conflict",
                detail=f"Unresolved conflict in top tier ({kind.value}, count={rep.count})",
                reported_on=rep.reported_on,
            )
        )
    return ReportResolution(
        delivery_id=delivery_id,
        event=event,
        stage=stage,
        status=AuthorityStatus.AMBIGUOUS,
        chosen_report=None,
        authority_kind=AuthorityKind.UNKNOWN,
        measurement_window=None,
        excluded=tuple(excluded),
        reason="ambiguous_top_tier_conflict",
    )


def classify_ad_limit_approval(
    limit: AdLimitRecord,
    semantic_map: dict[str, AdLimitTermExtraction] | None = None,
) -> ApprovalState:
    """Classify approval state from validated extraction or explicit source wording.

    Note: scheduled future releases ('Next release...', 'Next allocation window...')
    are NOT automatically marked unapproved here so that effective_on vs booking_window
    determines whether they are in-window or out-of-window. Only explicit rejection /
    non-approval ('Not approved for the current booking', 'Next-cycle finance revision')
    is classified as NOT_APPROVED_FUTURE regardless of booking window.
    """
    reason = limit.reason.lower()
    if (
        "next-cycle" in reason
        or "not approved for the current booking" in reason
        or "next booking proposal" in reason
    ):
        det_state = ApprovalState.NOT_APPROVED_FUTURE
    elif "superseded by" in reason or "earlier provisional" in reason:
        det_state = ApprovalState.SUPERSEDED if "superseded by" in reason else ApprovalState.PROVISIONAL
    elif PROVISIONAL_WORD_REGEX.search(reason):
        det_state = ApprovalState.PROVISIONAL
    elif SIGNED_WORD_REGEX.search(reason) or any(
        tok in reason
        for tok in (
            "updated operations approval",
            "current approved",
            "placement approval for this variant",
            "approved local backup",
            "next release",
            "next allocation window",
            "clearance",
            "is cleared",
            "paid unit accepts",
            "direct-booking flight",
            "reserved destination requires",
            "follow-up only",
        )
    ):
        det_state = ApprovalState.APPROVED_CURRENT
    else:
        det_state = ApprovalState.UNKNOWN

    if semantic_map and limit.limit_id in semantic_map:
        sem_state = semantic_map[limit.limit_id].approval_state
        if det_state in (
            ApprovalState.NOT_APPROVED_FUTURE,
            ApprovalState.REJECTED,
            ApprovalState.SUPERSEDED,
        ):
            return det_state
        if det_state == ApprovalState.UNKNOWN and sem_state != ApprovalState.UNKNOWN:
            return sem_state
    return det_state


def resolve_ad_limit(
    knowable_limits: Sequence[AdLimitRecord],
    *,
    scope_id: str,
    ad_id: str,
    date_ctx: DateContext,
    semantic_limits: Sequence[AdLimitTermExtraction] = (),
) -> LimitResolution:
    """Resolve applicable limit for (scope_id, ad_id) keeping reported_on and effective_on separate."""
    semantic_map = {s.limit_id: s for s in semantic_limits}
    matching = [
        lim for lim in knowable_limits if lim.scope_id == scope_id and lim.ad_id == ad_id
    ]
    if not matching:
        return LimitResolution(
            scope_id=scope_id,
            ad_id=ad_id,
            status=AuthorityStatus.UNAVAILABLE,
            chosen_limit=None,
            approval_state=ApprovalState.UNKNOWN,
            excluded=(),
            reason="no_ad_limit_present",
        )

    excluded: list[ExclusionRecord] = []
    applicable: list[tuple[AdLimitRecord, ApprovalState]] = []

    for lim in matching:
        state = classify_ad_limit_approval(lim, semantic_map)
        if state in (ApprovalState.NOT_APPROVED_FUTURE, ApprovalState.REJECTED, ApprovalState.SUPERSEDED):
            excluded.append(
                ExclusionRecord(
                    source_id=lim.limit_id,
                    source_type="ad_limit",
                    reason_code=f"limit_{state.value}",
                    detail=lim.reason,
                    reported_on=lim.reported_on,
                    effective_on=lim.effective_on,
                )
            )
            continue
        in_win, win_reason = is_effective_for_booking(lim.effective_on, date_ctx)
        if not in_win:
            excluded.append(
                ExclusionRecord(
                    source_id=lim.limit_id,
                    source_type="ad_limit",
                    reason_code="out_of_booking_window",
                    detail=win_reason,
                    reported_on=lim.reported_on,
                    effective_on=lim.effective_on,
                )
            )
            continue
        applicable.append((lim, state))

    if not applicable:
        return LimitResolution(
            scope_id=scope_id,
            ad_id=ad_id,
            status=AuthorityStatus.UNAVAILABLE,
            chosen_limit=None,
            approval_state=ApprovalState.NOT_APPROVED_FUTURE,
            excluded=tuple(excluded),
            reason="no_approved_in_window_limit",
        )

    max_rank = max(LIMIT_PRECEDENCE[state] for _, state in applicable)
    top = [(lim, st) for lim, st in applicable if LIMIT_PRECEDENCE[st] == max_rank]
    for lim, st in applicable:
        if LIMIT_PRECEDENCE[st] < max_rank:
            excluded.append(
                ExclusionRecord(
                    source_id=lim.limit_id,
                    source_type="ad_limit",
                    reason_code="superseded_by_higher_authority_limit",
                    detail=f"Outranked by approval tier {max_rank}",
                    reported_on=lim.reported_on,
                    effective_on=lim.effective_on,
                )
            )

    if len(top) == 1:
        chosen, st = top[0]
        return LimitResolution(
            scope_id=scope_id,
            ad_id=ad_id,
            status=AuthorityStatus.RESOLVED,
            chosen_limit=chosen,
            approval_state=st,
            excluded=tuple(excluded),
            reason="resolved_single_top_limit",
        )

    # Check if all top rows agree on effective terms, a superseding handoff exists,
    # or a newer scheduled release starts right at/before booking_window_start replacing an earlier window.
    top_sorted = sorted(top, key=lambda x: (x[0].effective_on, x[0].reported_on, x[0].limit_id))
    distinct_caps = {(lim.max_spend_usd, lim.remaining_capacity) for lim, _ in top_sorted}
    newest_lim, newest_st = top_sorted[-1]
    prev_lim, _ = top_sorted[-2]
    scheduled_window_takeover = (
        newest_lim.effective_on > prev_lim.effective_on
        and date_ctx.booking_window_start >= newest_lim.effective_on
        and ("next release" in newest_lim.reason.lower() or "next allocation window" in newest_lim.reason.lower())
    )
    if (
        len(distinct_caps) == 1
        or scheduled_window_takeover
        or any("supersede" in lim.reason.lower() or "replacing" in lim.reason.lower() for lim, _ in top_sorted)
    ):
        chosen, st = newest_lim, newest_st
        for lim, _ in top_sorted[:-1]:
            excluded.append(
                ExclusionRecord(
                    source_id=lim.limit_id,
                    source_type="ad_limit",
                    reason_code="superseded_same_tier_limit",
                    detail=f"Superseded by {chosen.limit_id}",
                    reported_on=lim.reported_on,
                    effective_on=lim.effective_on,
                )
            )
        return LimitResolution(
            scope_id=scope_id,
            ad_id=ad_id,
            status=AuthorityStatus.RESOLVED,
            chosen_limit=chosen,
            approval_state=st,
            excluded=tuple(excluded),
            reason="resolved_latest_consistent_or_superseding_limit",
        )

    for lim, _ in top_sorted:
        excluded.append(
            ExclusionRecord(
                source_id=lim.limit_id,
                source_type="ad_limit",
                reason_code="ambiguous_limit_conflict",
                detail=f"Conflicting caps in same authority tier: max={lim.max_spend_usd}, rem={lim.remaining_capacity}",
                reported_on=lim.reported_on,
                effective_on=lim.effective_on,
            )
        )
    return LimitResolution(
        scope_id=scope_id,
        ad_id=ad_id,
        status=AuthorityStatus.AMBIGUOUS,
        chosen_limit=None,
        approval_state=ApprovalState.UNKNOWN,
        excluded=tuple(excluded),
        reason="ambiguous_conflicting_limits",
    )
