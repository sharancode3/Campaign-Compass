"""Conceptual typed contracts for the planned campaign decision pipeline.

These objects must be checked against the official request/JSON schemas before
they are treated as final API contracts.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Literal


class MetricStatus(str, Enum):
    CONFIRMED = "confirmed"
    PENDING = "pending"
    UNAVAILABLE = "unavailable"
    PARTIAL_WINDOW = "partial_window"
    PROJECTED = "projected"


class EvidenceStrength(str, Enum):
    EXPERIMENTAL = "experimental"
    COMPARABLE_OBSERVATIONAL = "comparable_observational"
    DESCRIPTIVE = "descriptive"
    PEER_BENCHMARK = "peer_benchmark"
    INSUFFICIENT = "insufficient"


@dataclass(frozen=True)
class DecisionSpec:
    case_id: str
    campaign_id: str
    as_of: date
    budget_usd: Decimal
    primary_metric: str
    primary_direction: Literal["maximize", "minimize"]
    qualifying_outcome: str
    secondary_metric: str | None = None
    secondary_operator: Literal["<=", "<", ">=", ">", "="] | None = None
    secondary_limit: Decimal | None = None
    deadline: date | None = None
    request_text: str = ""


@dataclass(frozen=True)
class MetricFact:
    name: str
    value: Decimal | int | float | None
    unit: str
    status: MetricStatus
    source_ids: tuple[str, ...]
    numerator: int | None = None
    denominator: int | None = None
    published_at: datetime | None = None
    window_start: date | None = None
    window_end: date | None = None


@dataclass(frozen=True)
class EvidenceRecord:
    source_id: str
    source_type: str
    detail: str
    published_at: datetime | None
    measurement_window: tuple[date, date] | None = None
    scope_id: str | None = None
    ad_variant_id: str | None = None
    strength: EvidenceStrength = EvidenceStrength.DESCRIPTIVE


@dataclass(frozen=True)
class CandidateEvidence:
    ad_variant_id: str
    scope_id: str
    eligible: bool
    primary: MetricFact
    secondary: MetricFact | None
    spend_cap_usd: Decimal | None
    evidence_refs: tuple[str, ...] = ()
    exclusion_reason: str | None = None


@dataclass(frozen=True)
class ComparisonEvidence:
    comparison_id: str | None
    status: Literal["analyzed", "proposed"]
    arm_labels: tuple[str, ...]
    varied: tuple[str, ...]
    held_fixed: tuple[str, ...]
    finding: str | None = None
    decision_rule: str | None = None
    source_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class EvidencePacket:
    spec: DecisionSpec
    candidates: tuple[CandidateEvidence, ...]
    records: tuple[EvidenceRecord, ...]
    comparisons: tuple[ComparisonEvidence, ...] = ()
    creative_notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class Allocation:
    ad_variant_id: str
    scope_id: str
    amount_usd: Decimal


@dataclass(frozen=True)
class CampaignPlan:
    case_id: str
    allocations: tuple[Allocation, ...]
    unallocated_budget_usd: Decimal
    rationale: str
    cited_source_ids: tuple[str, ...] = ()
    creative_recommendations: tuple[dict[str, object], ...] = ()
    comparisons: tuple[ComparisonEvidence, ...] = ()
    decision_metrics: tuple[MetricFact, ...] = ()


@dataclass(frozen=True)
class EvaluationIssue:
    code: str
    severity: Literal["error", "warning", "info"]
    message: str
    source_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class EvaluationResult:
    case_id: str
    passed: bool
    issues: tuple[EvaluationIssue, ...] = ()
    checks: dict[str, bool] = field(default_factory=dict)

