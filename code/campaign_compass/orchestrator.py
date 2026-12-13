"""Stage 08 bounded single-case and batch orchestrator connecting Stages 02-07 + writer.

Strict control-flow & trust guarantees:
- Tool calls are fixed and allowlisted (repository retrieval + media gate).
- Model routing is strictly driven by evidence needs (never case_id).
- Allocations, metrics, comparisons, and creative structures are owned by code.
- External models only extract semantics, inspect allowlisted media, or render
  narrative against an immutable VerifiedFactSheet, verified by validators.
- All outputs trace observable calls/tokens/latency/cache without chain-of-thought or secrets.
"""

from __future__ import annotations

import json
import sys
import time
from collections import defaultdict
from dataclasses import asdict, dataclass
from decimal import Decimal
from pathlib import Path
from typing import Sequence

from .allocator import AllocationResult, allocate_budget
from .authority import AuthorityStatus
from .comparison_evaluator import evaluate_plan_comparisons
from .comparisons import CompletedComparisonAnalysis, analyze_completed_comparisons
from .config import CredentialsMissingError
from .contracts import (
    CampaignPlan,
    EvaluationIssue,
    EvaluationResult,
    EvidencePacket,
    EvidenceRef,
    MarketingRequest,
    SemanticIssue,
)
from .creative_evidence import (
    CreativeEvidenceReport,
    build_creative_evidence_report,
    validate_creative_recommendations,
)
from .decision import build_decision_spec
from .media_inventory import MediaCatalogInventory, build_media_catalog_inventory
from .metrics import ZERO, quantize_2dp_half_even
from .narrative import (
    NarrativeSynthesizer,
    NarrativeTransport,
    validate_narrative_against_fact_sheet,
)
from .orchestration_types import (
    CaseTraceRecord,
    ModelNeedDecision,
    PipelineStageState,
    VerifiedFactSheet,
    VisionTelemetryRecord,
)
from .repository import SqliteCampaignRepository
from .resolver import CaseEvidenceResolution, resolve_case_evidence
from .semantic_cache import SemanticExtractionCache
from .semantic_extractor import (
    BoundedSemanticExtractor,
    FatalProviderError,
    ModelTransport,
    TransientProviderError,
)
from .semantic_schemas import SCHEMA_VERSION, ApprovalState, CaseSemanticExtraction, SemanticIssueCode
from .semantic_security import classify_case_prose_patterns
from .test_designer import ProposedTestPlan, design_future_test
from .vision_pipeline import (
    MediaInspectionSummary,
    MediaRelevanceDecision,
    UnconfiguredVisionTransport,
    VisionTransport,
    evaluate_media_relevance,
    run_selective_media_inspection,
)
from .writer import CsvOutputWriter


@dataclass(frozen=True)
class CaseOrchestrationOutput:
    """Complete verified artifact produced by running one case through CampaignOrchestrator."""

    plan: CampaignPlan
    evaluation: EvaluationResult
    trace: CaseTraceRecord
    fact_sheet: VerifiedFactSheet


def determine_model_need(
    packet: EvidencePacket,
    media_relevance: MediaRelevanceDecision,
) -> ModelNeedDecision:
    """Route to model extractors purely by evidence characteristics (never case_id)."""
    raw_patterns = classify_case_prose_patterns(packet)
    prose_patterns = tuple(p for p in raw_patterns if p != "secondary_metric_constraint")
    vision_reasons = (
        tuple(dict.fromkeys(t.relevance_reason for t in media_relevance.targets))
        if media_relevance.inspect_media
        else ()
    )
    return ModelNeedDecision(
        needs_semantic_extraction=bool(prose_patterns),
        extraction_reasons=prose_patterns,
        needs_vision_inspection=media_relevance.inspect_media,
        vision_reasons=vision_reasons,
        needs_narrative_generation=True,
    )


def validate_plan_hard_constraints(
    packet: EvidencePacket,
    resolved: CaseEvidenceResolution,
    plan: CampaignPlan,
) -> EvaluationResult:
    """Check allocation eligibility, caps, approvals, budget conservation, and allowed evidence refs."""
    req = packet.request
    issues: list[EvaluationIssue] = []
    checks: dict[str, bool] = {
        "valid_campaign_ads_and_eligible_scopes": True,
        "approved_and_within_caps": True,
        "exact_budget_reconciliation": True,
        "grounded_evidence_refs": True,
    }

    eligible_scopes = {sc.scope_id: sc for sc in packet.scopes if sc.eligible}
    campaign_ad_ids = {ad.ad_id for ad in packet.campaign_ads}
    scope_spend: dict[str, Decimal] = defaultdict(lambda: ZERO)
    pair_spend: dict[tuple[str, str], Decimal] = defaultdict(lambda: ZERO)
    alloc_sum = ZERO

    for a in plan.allocations:
        ad_id = a.ad_variant_id
        sc_id = a.scope.scope_id
        amt = a.allocation_usd
        if amt <= ZERO:
            checks["approved_and_within_caps"] = False
            issues.append(
                EvaluationIssue(
                    code="non_positive_allocation",
                    severity="error",
                    message=f"Non-positive allocation {amt} for ({ad_id}, {sc_id}).",
                    source_ids=(req.case_id,),
                )
            )
        if ad_id not in campaign_ad_ids:
            checks["valid_campaign_ads_and_eligible_scopes"] = False
            issues.append(
                EvaluationIssue(
                    code="ineligible_ad_allocated",
                    severity="error",
                    message=f"Allocated ad {ad_id!r} not in campaign_ads.",
                    source_ids=(ad_id,),
                )
            )
        if sc_id not in eligible_scopes:
            checks["valid_campaign_ads_and_eligible_scopes"] = False
            issues.append(
                EvaluationIssue(
                    code="ineligible_scope_allocated",
                    severity="error",
                    message=f"Allocated scope {sc_id!r} not eligible.",
                    source_ids=(sc_id,),
                )
            )
        else:
            sc_cap = eligible_scopes[sc_id].max_spend_usd
            scope_spend[sc_id] += amt
            if sc_cap is not None and scope_spend[sc_id] > sc_cap:
                checks["approved_and_within_caps"] = False
                issues.append(
                    EvaluationIssue(
                        code="scope_cap_exceeded",
                        severity="error",
                        message=f"Scope {sc_id} spend {scope_spend[sc_id]} exceeds cap {sc_cap}.",
                        source_ids=(sc_id,),
                    )
                )

        pair_spend[(sc_id, ad_id)] += amt
        lim_res = resolved.limit_resolutions.get((sc_id, ad_id))
        if lim_res is not None:
            if lim_res.status != AuthorityStatus.RESOLVED or lim_res.approval_state in (
                ApprovalState.NOT_APPROVED_FUTURE,
                ApprovalState.REJECTED,
                ApprovalState.SUPERSEDED,
            ):
                checks["approved_and_within_caps"] = False
                issues.append(
                    EvaluationIssue(
                        code="unapproved_limit_allocated",
                        severity="error",
                        message=f"Limit for ({sc_id}, {ad_id}) is {lim_res.status.value}/{lim_res.approval_state.value}.",
                        source_ids=(lim_res.chosen_limit.limit_id if lim_res.chosen_limit else sc_id,),
                    )
                )
            if lim_res.chosen_limit and lim_res.chosen_limit.max_spend_usd is not None:
                if pair_spend[(sc_id, ad_id)] > lim_res.chosen_limit.max_spend_usd:
                    checks["approved_and_within_caps"] = False
                    issues.append(
                        EvaluationIssue(
                            code="ad_limit_cap_exceeded",
                            severity="error",
                            message=f"Spend on ({sc_id}, {ad_id}) exceeds {lim_res.chosen_limit.max_spend_usd}.",
                            source_ids=(lim_res.chosen_limit.limit_id,),
                        )
                    )
            if (
                lim_res.chosen_limit
                and lim_res.chosen_limit.remaining_capacity is not None
                and lim_res.chosen_limit.remaining_capacity <= 0
            ):
                checks["approved_and_within_caps"] = False
                issues.append(
                    EvaluationIssue(
                        code="exhausted_remaining_capacity",
                        severity="error",
                        message=f"Exhausted remaining capacity on ({sc_id}, {ad_id}).",
                        source_ids=(lim_res.chosen_limit.limit_id,),
                    )
                )
        alloc_sum += amt

    if plan.unallocated_budget_usd < ZERO or quantize_2dp_half_even(alloc_sum + plan.unallocated_budget_usd) != quantize_2dp_half_even(req.budget_usd):
        checks["exact_budget_reconciliation"] = False
        issues.append(
            EvaluationIssue(
                code="budget_reconciliation_mismatch",
                severity="error",
                message=f"alloc({alloc_sum}) + unalloc({plan.unallocated_budget_usd}) != budget({req.budget_usd}).",
                source_ids=(req.case_id,),
            )
        )

    known_ids = set(packet.provenance_index.keys()) | {req.case_id}
    for ref in plan.evidence_refs:
        if ref.source_id not in known_ids:
            checks["grounded_evidence_refs"] = False
            issues.append(
                EvaluationIssue(
                    code="unknown_evidence_ref_source_id",
                    severity="error",
                    message=f"EvidenceRef cites unknown source_id={ref.source_id!r}.",
                    source_ids=(req.case_id,),
                )
            )

    passed = all(checks.values()) and not any(i.severity == "error" for i in issues)
    return EvaluationResult(case_id=req.case_id, passed=passed, issues=tuple(issues), checks=checks)


class CampaignOrchestrator:
    """Bounded per-request orchestrator implementing CampaignsPlanner + full trace/audit."""

    def __init__(
        self,
        repository: SqliteCampaignRepository,
        *,
        inventory: MediaCatalogInventory | None = None,
        extraction_transport: ModelTransport | None = None,
        narrative_transport: NarrativeTransport | None = None,
        vision_transport: VisionTransport | None = None,
        work_dir: Path | None = None,
        cache_dir: Path | None = None,
        allow_offline_fallback: bool = False,
        max_retries: int = 1,
    ) -> None:
        self._repository = repository
        self._dataset_dir = repository.dataset_dir
        self._repo_root = self._dataset_dir.parent
        self._inventory = inventory or build_media_catalog_inventory(repository)
        self._extraction_transport = extraction_transport
        self._vision_transport = vision_transport or UnconfiguredVisionTransport()
        self._work_dir = work_dir or (self._repo_root / ".cache" / "media_work")
        self._cache_dir = cache_dir or (self._repo_root / ".cache" / "vision_cache")
        self._allow_offline_fallback = allow_offline_fallback
        self._extractor = (
            BoundedSemanticExtractor(
                extraction_transport,
                cache=SemanticExtractionCache(self._cache_dir.parent / "semantic_cache"),
                max_retries=max_retries,
            )
            if extraction_transport is not None
            else None
        )
        self._synthesizer = NarrativeSynthesizer(
            narrative_transport,
            max_retries=max_retries,
            allow_offline_fallback=allow_offline_fallback,
        )

    def create_plan(self, request: MarketingRequest, packet: EvidencePacket) -> CampaignPlan:
        """CampaignPlanner port method returning a validated CampaignPlan."""
        return self.execute_case(request, preloaded_packet=packet).plan

    def execute_case(
        self,
        request: MarketingRequest,
        *,
        preloaded_packet: EvidencePacket | None = None,
    ) -> CaseOrchestrationOutput:
        """Run one request through the complete finite Stage 02-08 pipeline."""
        states: list[str] = [PipelineStageState.PARSED_REQUEST.value]
        error_codes: list[str] = []
        fallback_reasons: list[str] = []

        # 1. Bounded read-only case retrieval
        packet = preloaded_packet or self._repository.build_evidence_packet(request)
        states.append(PipelineStageState.RETRIEVED_EVIDENCE.value)
        retrieved_ids = tuple(sorted(set(packet.provenance_index.keys()) | {request.case_id}))

        # 2. Selective evidence-based model routing (never keyed on case_id)
        media_rel = evaluate_media_relevance(
            packet,
            dataset_dir=self._dataset_dir,
            inventory=self._inventory,
        )
        routing = determine_model_need(packet, media_rel)

        # 3. Semantic interpretation (bounded & fail-closed unless offline fallback explicitly allowed)
        extraction: CaseSemanticExtraction | None = None
        extra_issues: list[SemanticIssue] = []
        if routing.needs_semantic_extraction:
            if self._extractor is None:
                if not self._allow_offline_fallback:
                    raise CredentialsMissingError(
                        f"Semantic extraction required ({routing.extraction_reasons[0]}) "
                        f"for {request.case_id}, but no extraction model credentials are configured."
                    )
                fallback_reasons.append("semantic_extraction_unconfigured_using_deterministic_rules")
            else:
                try:
                    extraction = self._extractor.extract(packet)
                    unparseable_iss = next(
                        (iss for iss in extraction.issues if iss.code == SemanticIssueCode.UNPARSEABLE),
                        None,
                    )
                    if unparseable_iss is not None:
                        err_kind = "UNPARSEABLE"
                        err_detail = ""
                        if "attempt(s): " in unparseable_iss.message:
                            tail = " ".join(unparseable_iss.message.split("attempt(s): ", 1)[1].split())
                            err_kind = tail.split(":", 1)[0].strip() or "UNPARSEABLE"
                            err_detail = tail[:140]
                        error_codes.append(f"semantic_extraction_unparseable:{err_kind}")
                        if err_detail:
                            error_codes.append(f"extraction_detail:{err_detail}")
                        fallback_reasons.append("semantic_extraction_fallback_unparseable")
                except CredentialsMissingError:
                    if not self._allow_offline_fallback:
                        raise
                    error_codes.append("extraction_credentials_missing")
                    fallback_reasons.append("extraction_credentials_missing")
                except (TransientProviderError, FatalProviderError) as exc:
                    error_codes.append(f"extraction_provider_error:{type(exc).__name__}")
                    fallback_reasons.append("extraction_provider_unavailable")
                    extra_issues.append(
                        SemanticIssue(
                            code="semantic_extraction_unavailable",
                            message=f"Model extraction failed gracefully: {type(exc).__name__}",
                            source_ids=(request.case_id,),
                        )
                    )
        states.append(PipelineStageState.SEMANTIC_EXTRACTED.value)

        # 4. Selective media inspection (bounded frames outside dataset/, cache, CaMeL boundary)
        media_summary: MediaInspectionSummary = run_selective_media_inspection(
            packet,
            dataset_dir=self._dataset_dir,
            work_dir=self._work_dir,
            cache_dir=self._cache_dir,
            transport=self._vision_transport,
            inventory=self._inventory,
        )
        if media_summary.relevance.inspect_media and not media_summary.capability_available:
            fallback_reasons.extend(media_summary.limitations)
        states.append(PipelineStageState.MEDIA_INSPECTED.value)

        # 5. Deterministic cutoff, authority, status, metric resolution
        resolved: CaseEvidenceResolution = resolve_case_evidence(packet, extraction=extraction)
        states.append(PipelineStageState.EVIDENCE_RESOLVED.value)

        # 6. DecisionSpec + Deterministic objective allocation
        spec = build_decision_spec(packet, resolved, extraction=extraction)
        alloc_result: AllocationResult = allocate_budget(packet, resolved, spec)
        states.append(PipelineStageState.DECISION_ALLOCATED.value)

        # 7. Stage 06 completed comparison analysis + future test design
        completed_analyses: tuple[CompletedComparisonAnalysis, ...] = analyze_completed_comparisons(
            packet, resolved
        )
        proposed_test: ProposedTestPlan = design_future_test(
            packet, resolved, alloc_result, completed_analyses
        )
        states.append(PipelineStageState.COMPARISONS_ANALYZED.value)

        # 8. Stage 07 creative evidence report
        creative_report: CreativeEvidenceReport = build_creative_evidence_report(
            packet,
            resolved,
            alloc_result,
            media_summary,
            inventory=self._inventory,
            completed_analyses=completed_analyses,
        )
        states.append(PipelineStageState.CREATIVE_SYNTHESIZED.value)

        # 9. Build unified comparisons & code-owned EvidenceRefs strictly inside provenance_index
        comparisons = tuple(
            [c.entry for c in completed_analyses]
            + ([proposed_test.entry] if proposed_test.entry is not None else [])
        )
        known_ids = set(packet.provenance_index.keys()) | {request.case_id}
        merged_refs: dict[str, str] = {
            r.source_id: r.detail for r in alloc_result.evidence_refs if r.source_id in known_ids
        }
        for c in completed_analyses:
            for sid in c.source_ids:
                if sid in known_ids and sid not in merged_refs:
                    merged_refs[sid] = f"Evidence from completed comparison {c.comparison_id}."
        for sid in proposed_test.source_ids:
            if sid in known_ids and sid not in merged_refs:
                merged_refs[sid] = "Pricing/schedule quote supporting proposed test evaluation."
        for cr_ref in creative_report.evidence_refs:
            if cr_ref.source_id in known_ids and cr_ref.source_id not in merged_refs:
                merged_refs[cr_ref.source_id] = cr_ref.detail
        evidence_refs = tuple(EvidenceRef(source_id=k, detail=v) for k, v in merged_refs.items())

        ambiguities = tuple(
            dict.fromkeys(
                f"{ex.source_id} excluded ({ex.reason_code})"
                for ex in resolved.excluded_records
            )
        )
        unresolved = tuple(list(spec.issues) + list(extra_issues) + list(extraction.issues if extraction else ()))
        has_non_isolated = any(c.attribution_scope != "single_factor_isolated" for c in completed_analyses)

        fact_sheet = VerifiedFactSheet(
            case_id=request.case_id,
            campaign_id=request.campaign_id,
            as_of=request.as_of,
            decision_deadline=request.decision_deadline,
            budget_usd=request.budget_usd,
            objective=request.objective,
            success_event=request.success_event,
            secondary_metric=request.secondary_metric,
            secondary_operator=request.secondary_operator,
            secondary_limit_pct=request.secondary_limit_pct,
            allocation_mode=alloc_result.allocation_mode.value,
            allocations=alloc_result.allocations,
            unallocated_budget_usd=alloc_result.unallocated_budget_usd,
            unallocated_reason=alloc_result.unallocated_reason,
            decision_metrics=alloc_result.decision_metrics,
            creative_recommendations=creative_report.recommendations,
            comparisons=comparisons,
            evidence_refs=evidence_refs,
            allowed_source_ids=frozenset(known_ids),
            known_ambiguities_and_exclusions=ambiguities[:12],
            capability_limitations=media_summary.limitations,
            unresolved_issues=unresolved,
            has_non_isolated_or_obs_comparison=has_non_isolated,
            fallback_applied=bool(fallback_reasons),
            fallback_reasons=tuple(dict.fromkeys(fallback_reasons)),
        )

        # 10. Separate explanation synthesis grounded solely in VerifiedFactSheet
        rationale, nar_telemetry = self._synthesizer.synthesize(fact_sheet)
        if nar_telemetry.fallback_used:
            fallback_reasons.append(nar_telemetry.error_code or "narrative_fallback")
            if nar_telemetry.error_code:
                error_codes.append(nar_telemetry.error_code)
            if nar_telemetry.error_detail:
                error_codes.append(f"narrative_detail:{nar_telemetry.error_detail}")
        states.append(PipelineStageState.EXPLANATION_GENERATED.value)

        plan = CampaignPlan(
            case_id=request.case_id,
            allocations=fact_sheet.allocations,
            unallocated_budget_usd=fact_sheet.unallocated_budget_usd,
            decision_metrics=fact_sheet.decision_metrics,
            creative_recommendations=fact_sheet.creative_recommendations,
            comparisons=fact_sheet.comparisons,
            evidence_refs=fact_sheet.evidence_refs,
            rationale=rationale,
        )

        # 11. Independent cross-stage validation (allocations + comparisons + creative + narrative)
        ev_hard = validate_plan_hard_constraints(packet, resolved, plan)
        ev_cmp = evaluate_plan_comparisons(
            packet,
            resolved,
            alloc_result,
            plan,
            completed_analyses=completed_analyses,
            proposed_plan=proposed_test,
        )
        ev_cre = validate_creative_recommendations(
            packet,
            plan.creative_recommendations,
            inventory=self._inventory,
            media_summary=media_summary,
            report=creative_report,
        )
        ev_nar = validate_narrative_against_fact_sheet(
            rationale=plan.rationale,
            cited_source_ids=(),
            fact_sheet=fact_sheet,
        )

        all_issues = ev_hard.issues + ev_cmp.issues + ev_cre.issues + ev_nar.issues
        combined_checks = {
            **ev_hard.checks,
            **ev_cmp.checks,
            **ev_cre.checks,
            **ev_nar.checks,
        }
        overall_passed = ev_hard.passed and ev_cmp.passed and ev_cre.passed and ev_nar.passed

        final_state = (
            PipelineStageState.DEGRADED_FALLBACK
            if fallback_reasons and overall_passed
            else (PipelineStageState.OUTPUT_VALIDATED if overall_passed else PipelineStageState.FAILED_CLOSED)
        )
        states.append(final_state.value)

        vision_tel = VisionTelemetryRecord(
            model_id=media_summary.model_id,
            capability_available=media_summary.capability_available,
            cache_hits=media_summary.cache_hits,
            cache_misses=media_summary.cache_misses,
            inspected_frames_count=media_summary.inspected_frames_count,
            latency_ms=media_summary.total_latency_ms,
            prompt_tokens=media_summary.total_prompt_tokens,
            completion_tokens=media_summary.total_completion_tokens,
            limitations=media_summary.limitations,
            provider_label=media_summary.provider_label,
            estimated_cost_usd=media_summary.estimated_cost_usd,
            retry_count=media_summary.retry_count,
        )
        trace = CaseTraceRecord(
            case_id=request.case_id,
            final_state=final_state,
            state_history=tuple(states),
            retrieval_calls=1,
            retrieved_source_ids=retrieved_ids,
            routing=routing,
            extraction_schema_version=SCHEMA_VERSION,
            extraction_telemetry=extraction.telemetry if extraction else None,
            vision_telemetry=vision_tel,
            narrative_telemetry=nar_telemetry,
            validator_passed=overall_passed,
            validator_issue_codes=tuple(i.code for i in all_issues),
            fallback_applied=bool(fallback_reasons),
            fallback_reasons=tuple(dict.fromkeys(fallback_reasons)),
            error_codes=tuple(dict.fromkeys(error_codes)),
        )
        evaluation = EvaluationResult(
            case_id=request.case_id,
            passed=overall_passed,
            issues=all_issues,
            checks=combined_checks,
        )
        return CaseOrchestrationOutput(
            plan=plan,
            evaluation=evaluation,
            trace=trace,
            fact_sheet=fact_sheet,
        )


def run_selected_cases(
    *,
    dataset_dir: Path,
    input_csv: Path,
    output_csv: Path,
    trace_jsonl: Path | None = None,
    case_ids: Sequence[str] | None = None,
    extraction_transport: ModelTransport | None = None,
    narrative_transport: NarrativeTransport | None = None,
    vision_transport: VisionTransport | None = None,
    work_dir: Path | None = None,
    cache_dir: Path | None = None,
    allow_offline_fallback: bool = False,
    progress: bool = False,
) -> tuple[list[CaseOrchestrationOutput], Path | None]:
    """Execute bounded orchestrator over selected cases and write validated output.csv & optional JSONL trace."""
    repo = SqliteCampaignRepository(dataset_dir)
    outputs: list[CaseOrchestrationOutput] = []
    try:
        requests = repo.load_requests(input_csv)
        if case_ids is not None:
            wanted = list(case_ids)
            by_id = {r.case_id: r for r in requests}
            missing = [cid for cid in wanted if cid not in by_id]
            if missing:
                raise ValueError(f"Requested case_id(s) not found in {input_csv.name}: {missing}")
            selected_reqs = [by_id[cid] for cid in wanted]
        else:
            selected_reqs = list(requests)

        orchestrator = CampaignOrchestrator(
            repo,
            extraction_transport=extraction_transport,
            narrative_transport=narrative_transport,
            vision_transport=vision_transport,
            work_dir=work_dir,
            cache_dir=cache_dir,
            allow_offline_fallback=allow_offline_fallback,
        )
        total_reqs = len(selected_reqs)
        for idx, req in enumerate(selected_reqs, start=1):
            t_case = time.perf_counter()
            res = orchestrator.execute_case(req)
            outputs.append(res)
            if progress:
                case_sec = time.perf_counter() - t_case
                ext_state = (
                    "skip"
                    if not res.trace.routing.needs_semantic_extraction
                    else (
                        "fallback"
                        if "semantic_extraction_fallback_unparseable" in res.trace.fallback_reasons
                        or "extraction_provider_unavailable" in res.trace.fallback_reasons
                        else "ok"
                    )
                )
                nar_state = (
                    "fallback"
                    if res.trace.narrative_telemetry and res.trace.narrative_telemetry.fallback_used
                    else "ok"
                )
                sys.stderr.write(
                    f"[{idx}/{total_reqs}] {req.case_id} -> {res.trace.final_state.value} "
                    f"({case_sec:.1f}s, ext={ext_state}, nar={nar_state}, fallback={res.trace.fallback_applied})\n"
                )
                sys.stderr.flush()
    finally:
        repo.close()

    writer = CsvOutputWriter()
    writer.write_csv(output_csv, [o.plan for o in outputs])

    if trace_jsonl is not None:
        trace_jsonl.parent.mkdir(parents=True, exist_ok=True)
        lines = [json.dumps(asdict(o.trace), default=str, ensure_ascii=False) for o in outputs]
        trace_jsonl.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))

    return outputs, trace_jsonl
