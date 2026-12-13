"""Typed domain and output-contract models for Campaign Compass.

Stage 02 defines full read-only input & provenance records aligned with the
actual CSV, SQLite, brief, and media schemas while keeping Stage 01 output
contract models intact. Pure data definitions only; no campaign calculations.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Literal


class MetricStatus(str, Enum):
    """Official status enum from dataset/output_json.md."""

    CONFIRMED = "confirmed"
    PENDING = "pending"
    UNAVAILABLE = "unavailable"
    PARTIAL_WINDOW = "partial_window"
    PROJECTED = "projected"


class ObjectiveType(str, Enum):
    """Observed request objective values in marketing_requests.csv."""

    COST_PER_OUTCOME = "cost_per_outcome"
    MAX_CONFIRMED_OUTCOMES = "max_confirmed_outcomes"
    NET_VALUE = "net_value"


class ComparisonStatus(str, Enum):
    """Official status values for comparisons_json entries."""

    ANALYZED = "analyzed"
    PROPOSED = "proposed"


class SecondaryOperator(str, Enum):
    """Comparison operators for secondary metric constraints."""

    LTE = "<="
    LT = "<"
    GTE = ">="
    GT = ">"
    EQ = "="


@dataclass(frozen=True)
class Provenance:
    """Immutable provenance attached to every retrieved domain record."""

    case_id: str | None
    source_type: str
    source_id: str
    source_location: str
    parent_ids: dict[str, str] = field(default_factory=dict)
    reported_on: date | None = None
    effective_on: date | None = None
    settles_on: date | None = None
    delivery_date: date | None = None


@dataclass(frozen=True)
class MarketingRequest:
    """Typed representation of one row from marketing_requests.csv or sample_marketing_requests.csv."""

    case_id: str
    campaign_id: str
    question: str
    as_of: date
    decision_deadline: date
    budget_usd: Decimal
    objective: ObjectiveType
    success_event: str
    outcome_value_usd: Decimal | None = None
    incentive_cost_usd: Decimal | None = None
    secondary_metric: str | None = None
    secondary_operator: SecondaryOperator | None = None
    secondary_limit_pct: Decimal | None = None
    provenance: Provenance | None = None
    raw: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class CampaignBriefRecord:
    """Typed shared brief loaded from dataset/campaign_briefs/*.md."""

    campaign_id: str
    file_name: str
    title: str
    markdown_text: str
    provenance: Provenance


@dataclass(frozen=True)
class MediaReference:
    """Canonicalized, security-checked reference to a local creative asset."""

    ad_id: str
    raw_path: str
    relative_path: str
    resolved_path: Path | None
    media_type: Literal["image", "video", "unknown"]
    exists: bool
    valid_under_media_root: bool
    error: str | None = None
    provenance: Provenance | None = None


@dataclass(frozen=True)
class CaseScopeRecord:
    """Typed row from case_scopes.sqlite (client scope or peer scope with case_id=None)."""

    scope_id: str
    case_id: str | None
    country: str
    region: str
    audience: str
    platform: str
    channel: str
    device: str
    os: str
    language: str | None
    age_band: str
    eligible: bool | None
    max_spend_usd: Decimal | None
    provenance: Provenance
    raw: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class AdRecord:
    """Typed row from ads.sqlite with validated media references."""

    ad_id: str
    campaign_id: str
    ad_source: Literal["campaign", "peer"]
    brand: str
    ad_copy: str | None
    cta: str | None
    media_paths: tuple[str, ...]
    media_refs: tuple[MediaReference, ...]
    provenance: Provenance
    raw: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class DeliveryRecord:
    """Typed row from delivery_report.sqlite."""

    delivery_id: str
    scope_id: str
    ad_id: str
    case_id: str | None
    delivery_date: date
    impressions: int
    clicks: int
    interactions: int
    video_starts: int | None
    spend_usd: Decimal
    is_peer: bool
    provenance: Provenance
    raw: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class OutcomeReportRecord:
    """Typed row from outcome_reports.sqlite preserving count=None vs 0 and authority text."""

    report_id: str
    delivery_id: str
    event: str
    stage: str
    count: int | None
    reported_on: date
    settles_on: date | None
    measurement_definition: str | None
    provenance: Provenance
    raw: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class SecondaryReportRecord:
    """Typed row from secondary_reports.sqlite preserving numerator=None vs 0 and window_days."""

    report_id: str
    delivery_id: str
    metric: str
    numerator: int | None
    denominator: int
    window_days: int
    reported_on: date
    settles_on: date | None
    provenance: Provenance
    raw: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class AdLimitRecord:
    """Typed row from ad_limits.sqlite keeping reported_on, effective_on, and reason distinct."""

    limit_id: str
    scope_id: str
    ad_id: str
    max_spend_usd: Decimal | None
    remaining_capacity: int | None
    effective_on: date
    reported_on: date
    reason: str
    provenance: Provenance
    raw: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class AbTestRowRecord:
    """One row from ab_tests.sqlite linking comparison_id + arm_id -> delivery_id."""

    comparison_id: str
    arm_id: str
    delivery_id: str
    assignment_method: str
    changed_element: str
    held_fixed: str
    reported_on: date
    provenance: Provenance
    raw: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class AbTestArmRecord:
    """One arm in a completed comparison, preserving single or multi-delivery membership."""

    comparison_id: str
    arm_id: str
    delivery_ids: tuple[str, ...]
    rows: tuple[AbTestRowRecord, ...]
    provenance: Provenance


@dataclass(frozen=True)
class AbTestGroup:
    """Completed comparison grouped by comparison_id with explicit arms."""

    comparison_id: str
    arms: tuple[AbTestArmRecord, ...]
    reported_on: date
    provenance: Provenance


@dataclass(frozen=True)
class VideoSegmentMetricRecord:
    """Typed row from video_segment_metrics.sqlite preserving original millisecond bounds."""

    segment_report_id: str
    delivery_id: str
    segment_start_ms: int
    segment_end_ms: int
    playbacks_at_start: int
    playbacks_at_end: int
    cta_clicks: int
    reported_on: date
    provenance: Provenance
    raw: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class DuplicateScopeAdDeliveries:
    """Explicit record of (scope_id, ad_id) pairs backed by multiple delivery_report rows."""

    scope_id: str
    ad_id: str
    delivery_ids: tuple[str, ...]


@dataclass(frozen=True)
class EvidencePacket:
    """Case-scoped, read-only retrieved records passed to downstream interpretation/planning."""

    request: MarketingRequest
    brief: CampaignBriefRecord
    scopes: tuple[CaseScopeRecord, ...] = ()
    peer_scopes: tuple[CaseScopeRecord, ...] = ()
    campaign_ads: tuple[AdRecord, ...] = ()
    peer_ads: tuple[AdRecord, ...] = ()
    deliveries: tuple[DeliveryRecord, ...] = ()
    peer_deliveries: tuple[DeliveryRecord, ...] = ()
    outcome_reports: tuple[OutcomeReportRecord, ...] = ()
    secondary_reports: tuple[SecondaryReportRecord, ...] = ()
    ad_limits: tuple[AdLimitRecord, ...] = ()
    ab_tests: tuple[AbTestGroup, ...] = ()
    video_segment_metrics: tuple[VideoSegmentMetricRecord, ...] = ()
    duplicate_delivery_scope_ads: tuple[DuplicateScopeAdDeliveries, ...] = ()
    provenance_index: dict[str, Provenance] = field(default_factory=dict)
    retrieved_at: datetime | None = None


@dataclass(frozen=True)
class EvidenceRef:
    """One item in evidence_refs_json."""

    source_id: str
    detail: str


@dataclass(frozen=True)
class ScopeRef:
    """Official nested scope reference: {"scope_id": "..."}."""

    scope_id: str


@dataclass(frozen=True)
class AllocationEntry:
    """One item in allocations_json."""

    ad_variant_id: str
    scope: ScopeRef
    allocation_usd: Decimal


@dataclass(frozen=True)
class PrimaryMetricEntry:
    """Primary metric payload inside decision_metrics_json."""

    name: str
    value: Decimal | int | None
    unit: str
    status: MetricStatus


@dataclass(frozen=True)
class SecondaryMetricEntry:
    """Secondary metric payload inside decision_metrics_json."""

    name: str
    value: Decimal | int | None
    unit: str
    status: MetricStatus
    operator: SecondaryOperator
    limit: Decimal | int
    meets_limit: bool | None


@dataclass(frozen=True)
class DecisionMetricEntry:
    """One item in decision_metrics_json."""

    ad_variant_id: str
    scope: ScopeRef
    primary: PrimaryMetricEntry
    secondary: SecondaryMetricEntry | None = None


@dataclass(frozen=True)
class CreativeRecommendationEntry:
    """One item in creative_recommendations_json."""

    ad_variant_id: str | None
    element: str
    proposed_change: str
    reference: str | None = None


@dataclass(frozen=True)
class ComparisonEntry:
    """One item in comparisons_json (analyzed or proposed)."""

    status: ComparisonStatus
    comparison_id: str | None
    arms: tuple[str, ...]
    varied: tuple[str, ...]
    held_fixed: tuple[str, ...]
    finding: str | None = None
    decision_rule: str | None = None
    estimated_cost_usd: Decimal | None = None
    available_for_test_usd: Decimal | None = None
    fits_budget: bool | None = None
    fits_deadline: bool | None = None


@dataclass(frozen=True)
class SemanticIssue:
    """Explicit unresolved, ambiguous, or invalid semantic extraction finding."""

    code: str
    message: str
    source_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class SemanticInterpretation:
    """Validated untrusted-prose/media extraction output (no control-flow authority)."""

    case_id: str
    schema_version: str
    issues: tuple[SemanticIssue, ...] = ()
    extracted_fields: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class CampaignPlan:
    """Complete output record for one scored or sample case."""

    case_id: str
    allocations: tuple[AllocationEntry, ...]
    unallocated_budget_usd: Decimal
    decision_metrics: tuple[DecisionMetricEntry, ...]
    creative_recommendations: tuple[CreativeRecommendationEntry, ...]
    comparisons: tuple[ComparisonEntry, ...]
    evidence_refs: tuple[EvidenceRef, ...]
    rationale: str


@dataclass(frozen=True)
class EvaluationIssue:
    """One finding raised by the independent evaluator."""

    code: str
    severity: Literal["error", "warning", "info"]
    message: str
    source_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class EvaluationResult:
    """Independent per-case evaluation verdict."""

    case_id: str
    passed: bool
    issues: tuple[EvaluationIssue, ...] = ()
    checks: dict[str, bool] = field(default_factory=dict)
