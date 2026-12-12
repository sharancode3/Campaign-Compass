"""Explicit date concepts, knowledge-cutoff filtering, and effective-window checks."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Sequence, TypeVar

from .contracts import (
    AbTestGroup,
    AdLimitRecord,
    OutcomeReportRecord,
    SecondaryReportRecord,
)

T = TypeVar("T")


@dataclass(frozen=True)
class DateContext:
    """Distinct temporal boundaries for a single campaign decision."""

    as_of: date
    decision_deadline: date
    booking_window_start: date
    booking_window_end: date
    test_result_deadline: date | None = None

    @classmethod
    def from_request_dates(
        cls,
        *,
        as_of: date,
        decision_deadline: date,
        booking_window_start: date | None = None,
        booking_window_end: date | None = None,
        test_result_deadline: date | None = None,
    ) -> DateContext:
        start = booking_window_start or as_of
        end = booking_window_end or decision_deadline
        if end < start:
            raise ValueError(f"Invalid booking window: end {end} precedes start {start}")
        return cls(
            as_of=as_of,
            decision_deadline=decision_deadline,
            booking_window_start=start,
            booking_window_end=end,
            test_result_deadline=test_result_deadline,
        )


@dataclass(frozen=True)
class ExclusionRecord:
    """Auditable trace of a record excluded during cutoff, authority, or window resolution."""

    source_id: str
    source_type: str
    reason_code: str
    detail: str
    reported_on: date | None = None
    effective_on: date | None = None


@dataclass(frozen=True)
class CutoffPartition:
    """Result of applying the strict as_of knowledge cutoff."""

    knowable: tuple[object, ...]
    excluded: tuple[ExclusionRecord, ...]


def filter_outcome_reports_by_cutoff(
    reports: Sequence[OutcomeReportRecord], as_of: date
) -> tuple[tuple[OutcomeReportRecord, ...], tuple[ExclusionRecord, ...]]:
    knowable: list[OutcomeReportRecord] = []
    excluded: list[ExclusionRecord] = []
    for rep in reports:
        if rep.reported_on <= as_of:
            knowable.append(rep)
        else:
            excluded.append(
                ExclusionRecord(
                    source_id=rep.report_id,
                    source_type="outcome_report",
                    reason_code="post_as_of",
                    detail=f"reported_on={rep.reported_on.isoformat()} > as_of={as_of.isoformat()}",
                    reported_on=rep.reported_on,
                )
            )
    return tuple(knowable), tuple(excluded)


def filter_secondary_reports_by_cutoff(
    reports: Sequence[SecondaryReportRecord], as_of: date
) -> tuple[tuple[SecondaryReportRecord, ...], tuple[ExclusionRecord, ...]]:
    knowable: list[SecondaryReportRecord] = []
    excluded: list[ExclusionRecord] = []
    for rep in reports:
        if rep.reported_on <= as_of:
            knowable.append(rep)
        else:
            excluded.append(
                ExclusionRecord(
                    source_id=rep.report_id,
                    source_type="secondary_report",
                    reason_code="post_as_of",
                    detail=f"reported_on={rep.reported_on.isoformat()} > as_of={as_of.isoformat()}",
                    reported_on=rep.reported_on,
                )
            )
    return tuple(knowable), tuple(excluded)


def filter_ad_limits_by_cutoff(
    limits: Sequence[AdLimitRecord], as_of: date
) -> tuple[tuple[AdLimitRecord, ...], tuple[ExclusionRecord, ...]]:
    knowable: list[AdLimitRecord] = []
    excluded: list[ExclusionRecord, ...] = []
    for lim in limits:
        if lim.reported_on <= as_of:
            knowable.append(lim)
        else:
            excluded.append(
                ExclusionRecord(
                    source_id=lim.limit_id,
                    source_type="ad_limit",
                    reason_code="post_as_of",
                    detail=f"reported_on={lim.reported_on.isoformat()} > as_of={as_of.isoformat()}",
                    reported_on=lim.reported_on,
                    effective_on=lim.effective_on,
                )
            )
    return tuple(knowable), tuple(excluded)


def filter_ab_tests_by_cutoff(
    tests: Sequence[AbTestGroup], as_of: date
) -> tuple[tuple[AbTestGroup, ...], tuple[ExclusionRecord, ...]]:
    knowable: list[AbTestGroup] = []
    excluded: list[ExclusionRecord] = []
    for grp in tests:
        if grp.reported_on <= as_of:
            knowable.append(grp)
        else:
            excluded.append(
                ExclusionRecord(
                    source_id=grp.comparison_id,
                    source_type="ab_test",
                    reason_code="post_as_of",
                    detail=f"reported_on={grp.reported_on.isoformat()} > as_of={as_of.isoformat()}",
                    reported_on=grp.reported_on,
                )
            )
    return tuple(knowable), tuple(excluded)


def is_effective_for_booking(
    effective_on: date,
    date_ctx: DateContext,
    *,
    effective_until: date | None = None,
) -> tuple[bool, str]:
    """Evaluate whether effective_on applies to the proposed booking window [start, end].

    Distinct from knowledge cutoff (reported_on <= as_of): terms published by as_of
    whose effective_on falls after the proposed booking window are excluded as
    out_of_booking_window, whereas terms effective on or before booking_window_end
    (and not expired before booking_window_start) apply.
    """
    if effective_on > date_ctx.booking_window_end:
        return (
            False,
            f"effective_on={effective_on.isoformat()} is after booking_window_end={date_ctx.booking_window_end.isoformat()}",
        )
    if effective_until is not None and effective_until < date_ctx.booking_window_start:
        return (
            False,
            f"effective_until={effective_until.isoformat()} ended before booking_window_start={date_ctx.booking_window_start.isoformat()}",
        )
    return True, "in_booking_window"
