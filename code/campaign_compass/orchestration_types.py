"""Stage 08 finite pipeline states, evidence-driven routing, fact sheet, and safe trace models.

All numerical values, IDs, statuses, allocations, comparisons, and creative
items live on code-owned structures. External models may extract delimited
semantics or render narrative from VerifiedFactSheet, never control tool routing,
SQL, file paths, or arithmetic.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import Enum

from .contracts import (
    AllocationEntry,
    ComparisonEntry,
    CreativeRecommendationEntry,
    DecisionMetricEntry,
    EvidenceRef,
    ObjectiveType,
    SecondaryOperator,
    SemanticIssue,
)
from .semantic_schemas import CallTelemetry


class PipelineStageState(str, Enum):
    """Finite ordered orchestration states for a single request."""

    PARSED_REQUEST = "parsed_request"
    RETRIEVED_EVIDENCE = "retrieved_evidence"
    SEMANTIC_EXTRACTED = "semantic_extracted"
    MEDIA_INSPECTED = "media_inspected"
    EVIDENCE_RESOLVED = "evidence_resolved"
    DECISION_ALLOCATED = "decision_allocated"
    COMPARISONS_ANALYZED = "comparisons_analyzed"
    CREATIVE_SYNTHESIZED = "creative_synthesized"
    EXPLANATION_GENERATED = "explanation_generated"
    OUTPUT_VALIDATED = "output_validated"
    DEGRADED_FALLBACK = "degraded_fallback"
    FAILED_CLOSED = "failed_closed"


@dataclass(frozen=True)
class ModelNeedDecision:
    """Evidence-based routing decision (never depends on case_id)."""

    needs_semantic_extraction: bool
    extraction_reasons: tuple[str, ...]
    needs_vision_inspection: bool
    vision_reasons: tuple[str, ...]
    needs_narrative_generation: bool = True


@dataclass(frozen=True)
class VerifiedFactSheet:
    """Code-owned immutable truth packet used to build and validate narrative output."""

    case_id: str
    campaign_id: str
    as_of: date
    decision_deadline: date
    budget_usd: Decimal
    objective: ObjectiveType
    success_event: str
    secondary_metric: str | None
    secondary_operator: SecondaryOperator | None
    secondary_limit_pct: Decimal | None
    allocation_mode: str
    allocations: tuple[AllocationEntry, ...]
    unallocated_budget_usd: Decimal
    unallocated_reason: str
    decision_metrics: tuple[DecisionMetricEntry, ...]
    creative_recommendations: tuple[CreativeRecommendationEntry, ...]
    comparisons: tuple[ComparisonEntry, ...]
    evidence_refs: tuple[EvidenceRef, ...]
    allowed_source_ids: frozenset[str]
    known_ambiguities_and_exclusions: tuple[str, ...] = ()
    capability_limitations: tuple[str, ...] = ()
    unresolved_issues: tuple[SemanticIssue, ...] = ()
    has_non_isolated_or_obs_comparison: bool = False
    fallback_applied: bool = False
    fallback_reasons: tuple[str, ...] = ()


@dataclass(frozen=True)
class NarrativeTelemetry:
    """Observable execution telemetry for explanation synthesis (zero CoT, zero secrets)."""

    provider: str
    model_name: str
    prompt_version: str
    retry_count: int
    cache_hit: bool
    input_tokens: int | None = None
    output_tokens: int | None = None
    latency_ms: float | None = None
    estimated_cost_usd: Decimal | None = None
    cost_status: str = "unavailable"
    fallback_used: bool = False
    error_code: str | None = None
    error_detail: str | None = None


@dataclass(frozen=True)
class VisionTelemetryRecord:
    """Observable Stage 07 vision call telemetry (zero secrets)."""

    model_id: str
    capability_available: bool
    cache_hits: int
    cache_misses: int
    inspected_frames_count: int
    latency_ms: int
    prompt_tokens: int
    completion_tokens: int
    limitations: tuple[str, ...] = ()
    provider_label: str = "unconfigured"
    estimated_cost_usd: Decimal | None = None
    retry_count: int = 0


@dataclass(frozen=True)
class CaseTraceRecord:
    """Sanitized per-case execution trace for reproducibility and usage_report.md."""

    case_id: str
    final_state: PipelineStageState
    state_history: tuple[str, ...]
    retrieval_calls: int
    retrieved_source_ids: tuple[str, ...]
    routing: ModelNeedDecision
    extraction_schema_version: str
    extraction_telemetry: CallTelemetry | None
    vision_telemetry: VisionTelemetryRecord | None
    narrative_telemetry: NarrativeTelemetry | None
    validator_passed: bool
    validator_issue_codes: tuple[str, ...] = ()
    fallback_applied: bool = False
    fallback_reasons: tuple[str, ...] = ()
    error_codes: tuple[str, ...] = ()
