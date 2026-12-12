"""Dependency interfaces for the planned agent.

Concrete adapters should be implemented after inspecting the official starter
schemas. Keeping these ports narrow makes model, data, and evaluation behavior
replaceable without coupling the decision logic to a provider SDK.
"""

from __future__ import annotations

from typing import Protocol

from .contracts import CampaignPlan, DecisionSpec, EvaluationResult, EvidencePacket


class CampaignRepository(Protocol):
    def build_evidence_packet(self, spec: DecisionSpec) -> EvidencePacket:
        """Return case-scoped, cutoff-valid evidence with stable source IDs."""
        ...


class CampaignPlanner(Protocol):
    def create_plan(
        self, spec: DecisionSpec, packet: EvidencePacket
    ) -> CampaignPlan:
        """Create a plan grounded only in the supplied evidence packet."""
        ...


class CampaignEvaluator(Protocol):
    def evaluate(
        self,
        spec: DecisionSpec,
        packet: EvidencePacket,
        plan: CampaignPlan,
    ) -> EvaluationResult:
        """Recompute hard rules and return specific issues for this case."""
        ...

