"""Bounded single-case orchestration boundary (Stage 01 foundation)."""

from __future__ import annotations

from dataclasses import dataclass

from .contracts import CampaignPlan, EvaluationResult, MarketingRequest
from .ports import CampaignEvaluator, CampaignPlanner, CampaignRepository


@dataclass(frozen=True)
class CaseExecution:
    """Result of executing retrieval, planning, and evaluation for one request."""

    plan: CampaignPlan
    evaluation: EvaluationResult


class CampaignPipeline:
    """Trusted control-flow coordinator for one campaign decision."""

    def __init__(
        self,
        repository: CampaignRepository,
        planner: CampaignPlanner,
        evaluator: CampaignEvaluator,
    ) -> None:
        self._repository = repository
        self._planner = planner
        self._evaluator = evaluator

    def run_case(self, request: MarketingRequest) -> CaseExecution:
        """Execute bounded case retrieval -> planning -> independent evaluation."""
        packet = self._repository.build_evidence_packet(request)
        plan = self._planner.create_plan(request, packet)
        evaluation = self._evaluator.evaluate(request, packet, plan)
        return CaseExecution(plan=plan, evaluation=evaluation)
