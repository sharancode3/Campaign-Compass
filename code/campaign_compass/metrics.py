"""Pure deterministic Decimal metric engine, pooling checks, and evidence results.

Rounding contract (verified against all 244 sample decision_metrics entries):
- Serialization rounding for 2-decimal metrics (cost_per_outcome, secondary %):
  ROUND_HALF_EVEN to Decimal('0.01').
- Whole-outcome projection rounding:
  floor(reservation_usd * (hist_outcomes / hist_spend_usd)) using unrounded
  Decimal intermediate rate and ROUND_FLOOR to integer outcomes.
- No float arithmetic or float comparisons are used for money or thresholds.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, ROUND_FLOOR, ROUND_HALF_EVEN
from typing import Sequence

from .authority import AuthorityStatus
from .contracts import (
    DeliveryRecord,
    MetricStatus,
    SecondaryOperator,
    SecondaryReportRecord,
)
from .temporal import ExclusionRecord

COMPUTATION_VERSION = "2026-12-12.v1"
QUANT_2DP = Decimal("0.01")
HUNDRED = Decimal("100")
ZERO = Decimal("0")


class MetricComputationError(ValueError):
    """Raised on invalid arithmetic inputs such as negative spend or non-finite values."""


@dataclass(frozen=True)
class MetricComputationResult:
    """Computed primary or secondary metric with explicit inputs, status, and provenance."""

    name: str
    value: Decimal | int | None
    unit: str
    status: MetricStatus
    chosen_source_ids: tuple[str, ...]
    excluded_records: tuple[ExclusionRecord, ...] = ()
    inputs: dict[str, object] = field(default_factory=dict)
    measurement_window: tuple[str, str] | None = None
    window_days: int | None = None
    authority_status: AuthorityStatus = AuthorityStatus.RESOLVED
    meets_limit: bool | None = None
    computation_version: str = COMPUTATION_VERSION
    note: str | None = None


@dataclass(frozen=True)
class PoolingInputItem:
    """One constituent delivery record candidate for compatible count pooling."""

    delivery: DeliveryRecord
    outcomes: int | None
    outcome_status: MetricStatus
    event_name: str
    unit: str
    window_label: str
    population_label: str
    disjoint_roster_confirmed: bool
    source_ids: tuple[str, ...]


def _check_finite_non_negative_decimal(val: Decimal, label: str) -> Decimal:
    if not val.is_finite():
        raise MetricComputationError(f"Non-finite {label}: {val!r}")
    if val < ZERO:
        raise MetricComputationError(f"Negative {label} not allowed: {val!r}")
    return val


def quantize_2dp_half_even(value: Decimal) -> Decimal:
    """Single documented 2-decimal rounding boundary matching sample_output.csv."""
    if not value.is_finite():
        raise MetricComputationError(f"Cannot quantize non-finite value: {value!r}")
    return value.quantize(QUANT_2DP, rounding=ROUND_HALF_EVEN)


def evaluate_secondary_operator(
    observed_pct: Decimal,
    operator: SecondaryOperator,
    limit_pct: Decimal,
) -> bool:
    """Compare observed percentage against threshold using pure Decimal comparison."""
    if not observed_pct.is_finite() or not limit_pct.is_finite():
        raise MetricComputationError("Non-finite decimal in secondary operator evaluation.")
    if operator == SecondaryOperator.LTE:
        return observed_pct <= limit_pct
    if operator == SecondaryOperator.LT:
        return observed_pct < limit_pct
    if operator == SecondaryOperator.GTE:
        return observed_pct >= limit_pct
    if operator == SecondaryOperator.GT:
        return observed_pct > limit_pct
    if operator == SecondaryOperator.EQ:
        return observed_pct == limit_pct
    raise MetricComputationError(f"Unsupported secondary operator: {operator!r}")


def compute_cost_per_outcome(
    *,
    spend_usd: Decimal,
    outcomes: int | None,
    outcome_status: MetricStatus,
    authority_status: AuthorityStatus,
    source_ids: Sequence[str],
    excluded: Sequence[ExclusionRecord] = (),
    measurement_window: tuple[str, str] | None = None,
) -> MetricComputationResult:
    """Compute cost per qualifying outcome strictly preserving pending/unavailable/zero."""
    _check_finite_non_negative_decimal(spend_usd, "spend_usd")

    if authority_status == AuthorityStatus.AMBIGUOUS:
        return MetricComputationResult(
            name="cost_per_outcome",
            value=None,
            unit="USD",
            status=MetricStatus.UNAVAILABLE,
            chosen_source_ids=tuple(source_ids),
            excluded_records=tuple(excluded),
            inputs={"spend_usd": str(spend_usd), "outcomes": outcomes},
            measurement_window=measurement_window,
            authority_status=authority_status,
            note="ambiguous_report_authority",
        )

    if outcome_status == MetricStatus.PENDING or outcomes is None:
        final_status = (
            MetricStatus.PENDING
            if outcome_status == MetricStatus.PENDING
            else MetricStatus.UNAVAILABLE
        )
        return MetricComputationResult(
            name="cost_per_outcome",
            value=None,
            unit="USD",
            status=final_status,
            chosen_source_ids=tuple(source_ids),
            excluded_records=tuple(excluded),
            inputs={"spend_usd": str(spend_usd), "outcomes": None},
            measurement_window=measurement_window,
            authority_status=authority_status,
            note="outcomes_pending_or_missing",
        )

    if outcomes < 0:
        raise MetricComputationError(f"Negative outcomes count not allowed: {outcomes}")

    if outcomes == 0:
        return MetricComputationResult(
            name="cost_per_outcome",
            value=None,
            unit="USD",
            status=MetricStatus.UNAVAILABLE,
            chosen_source_ids=tuple(source_ids),
            excluded_records=tuple(excluded),
            inputs={"spend_usd": str(spend_usd), "outcomes": 0},
            measurement_window=measurement_window,
            authority_status=authority_status,
            note="zero_qualifying_outcomes_denominator",
        )

    if outcome_status == MetricStatus.PARTIAL_WINDOW:
        return MetricComputationResult(
            name="cost_per_outcome",
            value=quantize_2dp_half_even(spend_usd / Decimal(outcomes)),
            unit="USD",
            status=MetricStatus.PARTIAL_WINDOW,
            chosen_source_ids=tuple(source_ids),
            excluded_records=tuple(excluded),
            inputs={"spend_usd": str(spend_usd), "outcomes": outcomes},
            measurement_window=measurement_window,
            authority_status=authority_status,
        )

    cpo = quantize_2dp_half_even(spend_usd / Decimal(outcomes))
    return MetricComputationResult(
        name="cost_per_outcome",
        value=cpo,
        unit="USD",
        status=outcome_status,
        chosen_source_ids=tuple(source_ids),
        excluded_records=tuple(excluded),
        inputs={"spend_usd": str(spend_usd), "outcomes": outcomes},
        measurement_window=measurement_window,
        authority_status=authority_status,
    )


def compute_outcome_per_dollar(
    *,
    outcomes: int | None,
    spend_usd: Decimal,
    outcome_status: MetricStatus,
    source_ids: Sequence[str],
) -> MetricComputationResult:
    """Compute exact unrounded outcomes per ad dollar (used for projections)."""
    _check_finite_non_negative_decimal(spend_usd, "spend_usd")
    if outcome_status == MetricStatus.PENDING or outcomes is None:
        return MetricComputationResult(
            name="outcome_per_dollar",
            value=None,
            unit="outcomes_per_USD",
            status=MetricStatus.PENDING if outcome_status == MetricStatus.PENDING else MetricStatus.UNAVAILABLE,
            chosen_source_ids=tuple(source_ids),
            inputs={"outcomes": outcomes, "spend_usd": str(spend_usd)},
        )
    if outcomes < 0:
        raise MetricComputationError(f"Negative outcomes count not allowed: {outcomes}")
    if spend_usd == ZERO:
        return MetricComputationResult(
            name="outcome_per_dollar",
            value=None,
            unit="outcomes_per_USD",
            status=MetricStatus.UNAVAILABLE,
            chosen_source_ids=tuple(source_ids),
            inputs={"outcomes": outcomes, "spend_usd": "0"},
            note="zero_spend_denominator",
        )
    ratio = Decimal(outcomes) / spend_usd
    return MetricComputationResult(
        name="outcome_per_dollar",
        value=ratio,
        unit="outcomes_per_USD",
        status=outcome_status,
        chosen_source_ids=tuple(source_ids),
        inputs={"outcomes": outcomes, "spend_usd": str(spend_usd)},
    )


def project_whole_outcomes(
    *,
    reservation_usd: Decimal,
    hist_outcomes: int | None,
    hist_spend_usd: Decimal,
    outcome_status: MetricStatus,
    source_ids: Sequence[str],
) -> MetricComputationResult:
    """Project whole qualifying outcomes: floor(reservation_usd * (hist_outcomes / hist_spend_usd))."""
    _check_finite_non_negative_decimal(reservation_usd, "reservation_usd")
    rate_res = compute_outcome_per_dollar(
        outcomes=hist_outcomes,
        spend_usd=hist_spend_usd,
        outcome_status=outcome_status,
        source_ids=source_ids,
    )
    if rate_res.value is None or not isinstance(rate_res.value, Decimal):
        return MetricComputationResult(
            name="projected_qualifying_outcomes",
            value=None,
            unit="outcomes",
            status=rate_res.status,
            chosen_source_ids=tuple(source_ids),
            inputs={"reservation_usd": str(reservation_usd), **rate_res.inputs},
            note=rate_res.note,
        )
    if outcome_status == MetricStatus.PARTIAL_WINDOW:
        return MetricComputationResult(
            name="projected_qualifying_outcomes",
            value=None,
            unit="outcomes",
            status=MetricStatus.UNAVAILABLE,
            chosen_source_ids=tuple(source_ids),
            inputs={"reservation_usd": str(reservation_usd), **rate_res.inputs},
            note="cannot_project_from_partial_window",
        )
    raw_proj = (reservation_usd * Decimal(hist_outcomes)) / hist_spend_usd  # type: ignore[arg-type]
    floored = int(raw_proj.to_integral_value(rounding=ROUND_FLOOR))
    return MetricComputationResult(
        name="projected_qualifying_outcomes",
        value=floored,
        unit="outcomes",
        status=MetricStatus.PROJECTED,
        chosen_source_ids=tuple(source_ids),
        inputs={
            "reservation_usd": str(reservation_usd),
            "hist_outcomes": hist_outcomes,
            "hist_spend_usd": str(hist_spend_usd),
            "raw_projected": str(raw_proj),
        },
    )


def compute_net_value_historical(
    *,
    outcomes: int | None,
    spend_usd: Decimal,
    outcome_value_usd: Decimal,
    incentive_cost_usd: Decimal | None,
    outcome_status: MetricStatus,
    source_ids: Sequence[str],
) -> MetricComputationResult:
    """Compute historical net contribution: outcomes * (value - incentive) - spend_usd."""
    _check_finite_non_negative_decimal(spend_usd, "spend_usd")
    _check_finite_non_negative_decimal(outcome_value_usd, "outcome_value_usd")
    inc = _check_finite_non_negative_decimal(incentive_cost_usd or ZERO, "incentive_cost_usd")
    if outcome_status == MetricStatus.PENDING or outcomes is None:
        return MetricComputationResult(
            name="net_value",
            value=None,
            unit="USD",
            status=MetricStatus.PENDING if outcome_status == MetricStatus.PENDING else MetricStatus.UNAVAILABLE,
            chosen_source_ids=tuple(source_ids),
            inputs={"spend_usd": str(spend_usd), "outcomes": outcomes},
        )
    if outcomes < 0:
        raise MetricComputationError(f"Negative outcomes not allowed: {outcomes}")
    net = Decimal(outcomes) * (outcome_value_usd - inc) - spend_usd
    return MetricComputationResult(
        name="net_value",
        value=quantize_2dp_half_even(net),
        unit="USD",
        status=outcome_status,
        chosen_source_ids=tuple(source_ids),
        inputs={
            "outcomes": outcomes,
            "outcome_value_usd": str(outcome_value_usd),
            "incentive_cost_usd": str(inc),
            "spend_usd": str(spend_usd),
        },
    )


def compute_net_value_projected(
    *,
    reservation_usd: Decimal,
    hist_outcomes: int | None,
    hist_spend_usd: Decimal,
    signed_contribution_per_order: Decimal,
    incentive_cost_usd: Decimal | None,
    outcome_status: MetricStatus,
    source_ids: Sequence[str],
) -> MetricComputationResult:
    """Compute projected booking net value per verified incentive formula.

    Formula:
      projected = floor(reservation_usd * (hist_outcomes / hist_spend_usd))
      per_order_net = signed_contribution_per_order - incentive_cost_usd
      net_value = projected * per_order_net - reservation_usd
    """
    _check_finite_non_negative_decimal(reservation_usd, "reservation_usd")
    _check_finite_non_negative_decimal(signed_contribution_per_order, "signed_contribution_per_order")
    inc = _check_finite_non_negative_decimal(incentive_cost_usd or ZERO, "incentive_cost_usd")

    proj = project_whole_outcomes(
        reservation_usd=reservation_usd,
        hist_outcomes=hist_outcomes,
        hist_spend_usd=hist_spend_usd,
        outcome_status=outcome_status,
        source_ids=source_ids,
    )
    if proj.value is None:
        return MetricComputationResult(
            name="net_value",
            value=None,
            unit="USD",
            status=proj.status,
            chosen_source_ids=tuple(source_ids),
            inputs=proj.inputs,
            note=proj.note,
        )

    projected_count = int(proj.value)
    per_order_net = signed_contribution_per_order - inc
    net_val = Decimal(projected_count) * per_order_net - reservation_usd
    return MetricComputationResult(
        name="net_value",
        value=quantize_2dp_half_even(net_val),
        unit="USD",
        status=MetricStatus.PROJECTED,
        chosen_source_ids=tuple(source_ids),
        inputs={
            **proj.inputs,
            "projected_whole_outcomes": projected_count,
            "signed_contribution_per_order": str(signed_contribution_per_order),
            "incentive_cost_usd": str(inc),
            "per_order_net_usd": str(per_order_net),
        },
    )


def compute_secondary_metric(
    *,
    report: SecondaryReportRecord | None,
    metric_name: str,
    operator: SecondaryOperator,
    limit_pct: Decimal,
    as_of: date,
    excluded: Sequence[ExclusionRecord] = (),
) -> MetricComputationResult:
    """Compute secondary percentage from underlying numerator/denominator, preserving pending/zero/unavailable."""
    if not limit_pct.is_finite():
        raise MetricComputationError(f"Non-finite secondary limit_pct: {limit_pct!r}")

    if report is None:
        return MetricComputationResult(
            name=metric_name,
            value=None,
            unit="percent",
            status=MetricStatus.UNAVAILABLE,
            chosen_source_ids=(),
            excluded_records=tuple(excluded),
            inputs={"numerator": None, "denominator": None},
            meets_limit=None,
            note="missing_secondary_report_at_cutoff",
        )

    if report.reported_on > as_of:
        raise MetricComputationError(
            f"Post-cutoff secondary report {report.report_id} ({report.reported_on}) passed to compute_secondary_metric (as_of={as_of})"
        )

    if report.denominator < 0 or (report.numerator is not None and report.numerator < 0):
        raise MetricComputationError(f"Negative count in secondary report {report.report_id}")

    if report.numerator is None:
        return MetricComputationResult(
            name=metric_name,
            value=None,
            unit="percent",
            status=MetricStatus.PENDING,
            chosen_source_ids=(report.report_id,),
            excluded_records=tuple(excluded),
            inputs={
                "numerator": None,
                "denominator": report.denominator,
                "settles_on": report.settles_on.isoformat() if report.settles_on else None,
            },
            window_days=report.window_days,
            meets_limit=None,
            note="pending_secondary_numerator",
        )

    if report.denominator == 0:
        return MetricComputationResult(
            name=metric_name,
            value=None,
            unit="percent",
            status=MetricStatus.UNAVAILABLE,
            chosen_source_ids=(report.report_id,),
            excluded_records=tuple(excluded),
            inputs={"numerator": report.numerator, "denominator": 0},
            window_days=report.window_days,
            meets_limit=None,
            note="zero_denominator",
        )

    if report.settles_on is not None and report.settles_on > as_of:
        return MetricComputationResult(
            name=metric_name,
            value=None,
            unit="percent",
            status=MetricStatus.PENDING,
            chosen_source_ids=(report.report_id,),
            excluded_records=tuple(excluded),
            inputs={
                "numerator": report.numerator,
                "denominator": report.denominator,
                "settles_on": report.settles_on.isoformat(),
            },
            window_days=report.window_days,
            meets_limit=None,
            note="secondary_not_yet_settled",
        )

    exact_pct = (Decimal(report.numerator) * HUNDRED) / Decimal(report.denominator)
    rounded_pct = quantize_2dp_half_even(exact_pct)
    # Check limit against exact unrounded percentage (e.g. 10.01% vs <=10% fails, 10.00% passes)
    passes = evaluate_secondary_operator(exact_pct, operator, limit_pct)
    return MetricComputationResult(
        name=metric_name,
        value=rounded_pct,
        unit="percent",
        status=MetricStatus.CONFIRMED,
        chosen_source_ids=(report.report_id,),
        excluded_records=tuple(excluded),
        inputs={
            "numerator": report.numerator,
            "denominator": report.denominator,
            "exact_pct": str(exact_pct),
            "operator": operator.value,
            "limit_pct": str(limit_pct),
        },
        window_days=report.window_days,
        meets_limit=passes,
    )


def pool_compatible_outcomes(items: Sequence[PoolingInputItem]) -> MetricComputationResult:
    """Sum counts and spend before dividing ONLY when population, unit, window, and disjointness match."""
    if not items:
        return MetricComputationResult(
            name="cost_per_outcome",
            value=None,
            unit="USD",
            status=MetricStatus.UNAVAILABLE,
            chosen_source_ids=(),
            note="empty_pooling_inputs",
        )

    events = {x.event_name for x in items}
    units = {x.unit for x in items}
    windows = {x.window_label for x in items}
    pops = {x.population_label for x in items}
    all_src_ids = tuple(dict.fromkeys(sid for x in items for sid in x.source_ids))

    if len(events) > 1:
        return MetricComputationResult(
            name="cost_per_outcome",
            value=None,
            unit="USD",
            status=MetricStatus.UNAVAILABLE,
            chosen_source_ids=all_src_ids,
            note="incompatible_event_definitions",
        )
    if len(units) > 1:
        return MetricComputationResult(
            name="cost_per_outcome",
            value=None,
            unit="USD",
            status=MetricStatus.UNAVAILABLE,
            chosen_source_ids=all_src_ids,
            note="mixed_units",
        )
    if len(windows) > 1:
        return MetricComputationResult(
            name="cost_per_outcome",
            value=None,
            unit="USD",
            status=MetricStatus.UNAVAILABLE,
            chosen_source_ids=all_src_ids,
            note="incompatible_windows",
        )
    if len(pops) > 1 or not all(x.disjoint_roster_confirmed for x in items):
        return MetricComputationResult(
            name="cost_per_outcome",
            value=None,
            unit="USD",
            status=MetricStatus.UNAVAILABLE,
            chosen_source_ids=all_src_ids,
            note="overlapping_or_non_disjoint_population",
        )

    if any(x.outcome_status != MetricStatus.CONFIRMED or x.outcomes is None for x in items):
        has_pending = any(x.outcome_status == MetricStatus.PENDING or x.outcomes is None for x in items)
        return MetricComputationResult(
            name="cost_per_outcome",
            value=None,
            unit=items[0].unit,
            status=MetricStatus.PENDING if has_pending else MetricStatus.UNAVAILABLE,
            chosen_source_ids=all_src_ids,
            note="constituent_outcomes_not_confirmed",
        )

    total_spend = sum((_check_finite_non_negative_decimal(x.delivery.spend_usd, "spend_usd") for x in items), start=ZERO)
    total_outcomes = sum(int(x.outcomes) for x in items if x.outcomes is not None)
    return compute_cost_per_outcome(
        spend_usd=total_spend,
        outcomes=total_outcomes,
        outcome_status=MetricStatus.CONFIRMED,
        authority_status=AuthorityStatus.RESOLVED,
        source_ids=all_src_ids,
    )
