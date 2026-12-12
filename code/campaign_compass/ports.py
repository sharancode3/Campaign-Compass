"""Explicit dependency ports separating trusted control flow from I/O and model calls."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, Sequence

from .contracts import (
    AbTestGroup,
    AdLimitRecord,
    AdRecord,
    CampaignBriefRecord,
    CampaignPlan,
    CaseScopeRecord,
    DeliveryRecord,
    EvaluationResult,
    EvidencePacket,
    MarketingRequest,
    OutcomeReportRecord,
    SecondaryReportRecord,
    SemanticInterpretation,
    VideoSegmentMetricRecord,
)


class CampaignRepository(Protocol):
    """Read-only, case-scoped access to CSV, SQLite, briefs, and media."""

    def load_requests(self, csv_path: Path | None = None) -> tuple[MarketingRequest, ...]:
        """Load typed requests from marketing_requests.csv or sample_marketing_requests.csv."""
        ...

    def get_brief(self, request: MarketingRequest) -> CampaignBriefRecord:
        """Return the shared campaign brief matching request.campaign_id."""
        ...

    def get_case_scopes(self, request: MarketingRequest) -> tuple[CaseScopeRecord, ...]:
        """Return scopes owned strictly by request.case_id."""
        ...

    def get_campaign_ads(
        self, request: MarketingRequest
    ) -> tuple[tuple[AdRecord, ...], tuple[AdRecord, ...]]:
        """Return (campaign_ads, peer_ads) belonging to request.campaign_id."""
        ...

    def get_deliveries(self, request: MarketingRequest) -> tuple[DeliveryRecord, ...]:
        """Return client deliveries strictly within request.case_id."""
        ...

    def get_peer_context(
        self, request: MarketingRequest
    ) -> tuple[tuple[CaseScopeRecord, ...], tuple[DeliveryRecord, ...]]:
        """Return peer scopes (case_id=None) and deliveries linked to request.campaign_id peer ads."""
        ...

    def get_outcome_reports(
        self, request: MarketingRequest, delivery_ids: Sequence[str]
    ) -> tuple[OutcomeReportRecord, ...]:
        """Return outcome reports strictly for authorized delivery_ids of this request."""
        ...

    def get_secondary_reports(
        self, request: MarketingRequest, delivery_ids: Sequence[str]
    ) -> tuple[SecondaryReportRecord, ...]:
        """Return secondary reports strictly for authorized delivery_ids of this request."""
        ...

    def get_ad_limits(self, request: MarketingRequest) -> tuple[AdLimitRecord, ...]:
        """Return ad-level limits strictly for scopes owned by request.case_id."""
        ...

    def get_ab_tests(self, request: MarketingRequest) -> tuple[AbTestGroup, ...]:
        """Return completed A/B comparisons strictly scoped to request.case_id."""
        ...

    def get_video_segment_metrics(
        self, request: MarketingRequest, delivery_ids: Sequence[str]
    ) -> tuple[VideoSegmentMetricRecord, ...]:
        """Return video segment metrics strictly for authorized delivery_ids of this request."""
        ...

    def build_evidence_packet(self, request: MarketingRequest) -> EvidencePacket:
        """Return complete case-scoped evidence packet using read-only parameterized queries."""
        ...


class SemanticInterpreter(Protocol):
    """Bounded model adapter converting untrusted text/media into validated objects."""

    def interpret(self, packet: EvidencePacket) -> SemanticInterpretation:
        """Extract typed interpretations with source IDs; never controls flow or math."""
        ...


class CampaignPlanner(Protocol):
    """Orchestrates bounded semantic interpretation, deterministic metrics, and allocation."""

    def create_plan(self, request: MarketingRequest, packet: EvidencePacket) -> CampaignPlan:
        """Return a contract-compliant plan grounded in the case evidence packet."""
        ...


class CampaignEvaluator(Protocol):
    """Independent checker verifying constraints, cutoffs, provenance, and schema."""

    def evaluate(
        self,
        request: MarketingRequest,
        packet: EvidencePacket,
        plan: CampaignPlan,
    ) -> EvaluationResult:
        """Independently validate a single case plan."""
        ...


class OutputWriter(Protocol):
    """Serializes validated plans into the required root output.csv format."""

    def write_csv(self, output_path: Path, plans: Sequence[CampaignPlan]) -> None:
        """Write UTF-8 LF CSV with compact single-line JSON arrays."""
        ...
