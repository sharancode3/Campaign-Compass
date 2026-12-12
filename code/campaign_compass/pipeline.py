"""Bounded single-case orchestration interface; adapters remain unimplemented."""

from __future__ import annotations

from dataclasses import dataclass

from .contracts import CampaignPlan, DecisionSpec, EvaluationResult
from .ports import CampaignEvaluator, CampaignPlanner, CampaignRepository


@dataclass(frozen=True)
class CaseRun:
    plan: CampaignPlan
    evaluation: EvaluationResult


class CampaignAgent:
    """Coordinate retrieval, planning, and independent evaluation for one case."""

    def __init__(
        self,
        repository: CampaignRepository,
        planner: CampaignPlanner,
        evaluator: CampaignEvaluator,
    ) -> None:
        self._repository = repository
        self._planner = planner
        self._evaluator = evaluator

    def run_case(self, spec: DecisionSpec) -> CaseRun:
        packet = self._repository.build_evidence_packet(spec)
        plan = self._planner.create_plan(spec, packet)
        result = self._evaluator.evaluate(spec, packet, plan)
        return CaseRun(plan=plan, evaluation=result)

