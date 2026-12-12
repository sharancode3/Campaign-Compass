"""Stage 06 unit, adversarial, and evaluator-failure tests for completed comparisons & test design."""

from __future__ import annotations

import dataclasses
import sys
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CODE_DIR = REPO_ROOT / "code"
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from campaign_compass.allocator import allocate_budget
from campaign_compass.comparison_evaluator import evaluate_plan_comparisons
from campaign_compass.comparisons import analyze_completed_comparisons, audit_ab_test_catalog
from campaign_compass.contracts import (
    AbTestArmRecord,
    AbTestGroup,
    AbTestRowRecord,
    AdLimitRecord,
    AdRecord,
    CampaignBriefRecord,
    CampaignPlan,
    CaseScopeRecord,
    ComparisonEntry,
    ComparisonStatus,
    DeliveryRecord,
    EvidencePacket,
    MarketingRequest,
    MetricStatus,
    ObjectiveType,
    OutcomeReportRecord,
    Provenance,
    SecondaryOperator,
    SecondaryReportRecord,
)
from campaign_compass.decision import build_decision_spec
from campaign_compass.repository import SqliteCampaignRepository
from campaign_compass.resolver import resolve_case_evidence
from campaign_compass.test_designer import design_future_test


def _p(sid: str, stype: str, cid: str = "case_syn6") -> Provenance:
    return Provenance(case_id=cid, source_type=stype, source_id=sid, source_location=f"syn6:{sid}")


def _syn_ab_packet(
    *,
    question: str = "Analyze the comparison and decide next test.",
    budget: str = "100",
    as_of: date = date(2026, 7, 10),
    dl: date = date(2026, 7, 15),
    assignment1: str = "Arm A assigned at random from eligible users.",
    assignment2: str = "Arm B assigned at random from eligible users.",
    changed1: str = "Control headline.",
    changed2: str = "Treatment headline.",
    held_fixed: str = "audience, placement, offer, CTA label, delivery dates, spend, mutually exclusive assignment roster",
    arm2_deliveries: tuple[str, ...] = ("d_2",),
    deliveries: tuple[DeliveryRecord, ...] | None = None,
    outcomes: tuple[OutcomeReportRecord, ...] | None = None,
    secondary: tuple[SecondaryReportRecord, ...] | None = None,
    ads: tuple[AdRecord, ...] | None = None,
    scopes: tuple[CaseScopeRecord, ...] | None = None,
    limits: tuple[AdLimitRecord, ...] = (),
    include_third_arm: bool = False,
) -> EvidencePacket:
    cid = "case_syn6"
    req = MarketingRequest(
        case_id=cid,
        campaign_id="camp_syn6",
        question=question,
        as_of=as_of,
        decision_deadline=dl,
        budget_usd=Decimal(budget),
        objective=ObjectiveType.COST_PER_OUTCOME,
        success_event="qualifying_order",
        secondary_metric="return_rate",
        secondary_operator=SecondaryOperator.LTE,
        secondary_limit_pct=Decimal("10"),
        provenance=_p(cid, "request", cid),
    )
    brief = CampaignBriefRecord(
        campaign_id="camp_syn6",
        file_name="camp_syn6.md",
        title="Syn6 Brief",
        markdown_text="# Brief",
        provenance=_p("camp_syn6", "campaign_brief", cid),
    )
    use_scopes = scopes or (
        CaseScopeRecord(
            scope_id="sc_1",
            case_id=cid,
            country="US",
            region="Boston",
            audience="all",
            platform="Instagram",
            channel="feed",
            device="mobile",
            os="all",
            language="en-US",
            age_band="18-54",
            eligible=True,
            max_spend_usd=Decimal("100"),
            provenance=_p("sc_1", "case_scope", cid),
        ),
    )
    use_ads = ads or (
        AdRecord("ad_1", "camp_syn6", "campaign", "Syn", "Control copy", "Buy Now", ("media/a.jpg",), (), _p("ad_1", "ad", cid)),
        AdRecord("ad_2", "camp_syn6", "campaign", "Syn", "Treatment copy", "Buy Now", ("media/a.jpg",), (), _p("ad_2", "ad", cid)),
    )
    use_delivs = deliveries or (
        DeliveryRecord("d_1", "sc_1", "ad_1", cid, date(2026, 7, 1), 1000, 50, 50, None, Decimal("50"), False, _p("d_1", "delivery", cid)),
        DeliveryRecord("d_2", "sc_1", "ad_2", cid, date(2026, 7, 1), 1000, 60, 60, None, Decimal("50"), False, _p("d_2", "delivery", cid)),
    )
    use_outs = outcomes or (
        OutcomeReportRecord("or_1", "d_1", "qualifying_order", "outcome", 10, date(2026, 7, 8), date(2026, 7, 8), "Final signed reconciliation", _p("or_1", "outcome_report", cid)),
        OutcomeReportRecord("or_2", "d_2", "qualifying_order", "outcome", 15, date(2026, 7, 8), date(2026, 7, 8), "Final signed reconciliation", _p("or_2", "outcome_report", cid)),
    )
    use_sec = secondary if secondary is not None else (
        SecondaryReportRecord("sr_1", "d_1", "return_rate", 4, 100, 7, date(2026, 7, 8), date(2026, 7, 8), _p("sr_1", "secondary_report", cid)),
        SecondaryReportRecord("sr_2", "d_2", "return_rate", 5, 100, 7, date(2026, 7, 8), date(2026, 7, 8), _p("sr_2", "secondary_report", cid)),
    )
    row1 = AbTestRowRecord("ab_syn", "arm_01", "d_1", assignment1, changed1, held_fixed, date(2026, 7, 9), _p("ab_syn", "ab_test", cid))
    arm1 = AbTestArmRecord("ab_syn", "arm_01", ("d_1",), (row1,), _p("ab_syn", "ab_test", cid))
    arm2_rows = tuple(
        AbTestRowRecord("ab_syn", "arm_02", did, assignment2, changed2, held_fixed, date(2026, 7, 9), _p("ab_syn", "ab_test", cid))
        for did in arm2_deliveries
    )
    arm2 = AbTestArmRecord("ab_syn", "arm_02", arm2_deliveries, arm2_rows, _p("ab_syn", "ab_test", cid))
    arms = (arm1, arm2)
    if include_third_arm:
        row3 = AbTestRowRecord("ab_syn", "arm_03", "d_1", assignment2, "Extra arm", held_fixed, date(2026, 7, 9), _p("ab_syn", "ab_test", cid))
        arms = (arm1, arm2, AbTestArmRecord("ab_syn", "arm_03", ("d_1",), (row3,), _p("ab_syn", "ab_test", cid)))
    grp = AbTestGroup("ab_syn", arms, date(2026, 7, 9), _p("ab_syn", "ab_test", cid))
    return EvidencePacket(
        request=req,
        brief=brief,
        scopes=use_scopes,
        campaign_ads=use_ads,
        deliveries=use_delivs,
        outcome_reports=use_outs,
        secondary_reports=use_sec,
        ad_limits=limits,
        ab_tests=(grp,),
    )


class Stage06ComparisonAndTestDesignTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.repo = SqliteCampaignRepository(REPO_ROOT / "dataset")
        cls.scored = {r.case_id: r for r in cls.repo.load_requests()}
        cls.samples = {
            r.case_id: r for r in cls.repo.load_requests(REPO_ROOT / "dataset" / "sample_marketing_requests.csv")
        }

    @classmethod
    def tearDownClass(cls) -> None:
        cls.repo.close()

    def _run_case(self, req: MarketingRequest):
        pkt = self.repo.build_evidence_packet(req)
        res = resolve_case_evidence(pkt)
        spec = build_decision_spec(pkt, res)
        alloc = allocate_budget(pkt, res, spec)
        cmps = analyze_completed_comparisons(pkt, res)
        prop = design_future_test(pkt, res, alloc, cmps)
        entries = tuple([c.entry for c in cmps] + ([prop.entry] if prop.entry is not None else []))
        plan = CampaignPlan(
            case_id=req.case_id,
            allocations=alloc.allocations,
            unallocated_budget_usd=alloc.unallocated_budget_usd,
            decision_metrics=alloc.decision_metrics,
            creative_recommendations=(),
            comparisons=entries,
            evidence_refs=alloc.evidence_refs,
            rationale="Stage 06 unit test.",
        )
        ev = evaluate_plan_comparisons(pkt, res, alloc, plan, completed_analyses=cmps, proposed_plan=prop)
        return pkt, res, alloc, cmps, prop, plan, ev

    def test_official_catalog_profile_98_two_arm_14_multidelivery(self) -> None:
        cat = audit_ab_test_catalog(self.repo)
        self.assertEqual(cat["total_comparisons"], 98)
        self.assertEqual(cat["non_two_arm_comparisons"], [])
        self.assertEqual(cat["multi_delivery_arm_count"], 14)

    def test_real_poolable_vs_incompatible_and_pending_multidelivery_arms(self) -> None:
        # Poolable disjoint arms (case_638, case_161): sums counts & spend before dividing
        _, _, _, cmps638, _, _, ev638 = self._run_case(self.scored["case_638"])
        self.assertTrue(ev638.passed)
        arm2_638 = cmps638[0].arms[1]
        self.assertEqual(arm2_638.pooling_status, "pooled")
        self.assertEqual(arm2_638.outcomes, 27)
        self.assertEqual(arm2_638.spend_usd, Decimal("115.62"))
        self.assertEqual(arm2_638.primary_value, Decimal("4.28"))

        _, _, _, cmps161, _, _, ev161 = self._run_case(self.scored["case_161"])
        self.assertTrue(ev161.passed)
        self.assertEqual(cmps161[0].arms[1].pooling_status, "pooled")
        self.assertEqual(cmps161[0].arms[1].sec_pct, Decimal("10.46"))
        self.assertFalse(cmps161[0].arms[1].sec_meets_limit)

        # Pending multi-delivery arm (case_58) stays unpooled_pending
        _, _, _, cmps58, _, _, ev58 = self._run_case(self.scored["case_58"])
        self.assertTrue(ev58.passed)
        self.assertEqual(cmps58[0].arms[1].pooling_status, "unpooled_pending")
        self.assertEqual(cmps58[0].arms[1].primary_status, MetricStatus.PENDING)

        # Contaminated/overlapping/unlinked multi-delivery arms MUST NOT pool!
        for cid in ("case_52", "case_219", "case_541", "case_596"):
            _, _, _, cmps, _, _, ev = self._run_case(self.scored[cid])
            self.assertTrue(ev.passed, f"Evaluator failed on {cid}: {ev.issues}")
            self.assertEqual(cmps[0].arms[1].pooling_status, "unpooled_incompatible", cid)
            self.assertFalse(cmps[0].pooling_compatible, cid)

    def test_real_confounded_cta_vs_single_factor_isolated_and_languages(self) -> None:
        # case_632 only changed opening caption -> single factor isolated
        _, _, _, cmps632, _, _, ev632 = self._run_case(self.scored["case_632"])
        self.assertTrue(ev632.passed)
        self.assertTrue(cmps632[0].is_single_factor_isolated)

        # case_184 changed BOTH caption AND CTA in ads.sqlite -> whole package only!
        _, _, _, cmps184, _, _, ev184 = self._run_case(self.scored["case_184"])
        self.assertTrue(ev184.passed)
        self.assertFalse(cmps184[0].is_single_factor_isolated)
        self.assertEqual(cmps184[0].attribution_scope, "whole_package_or_confounded")

        # case_246 changed both media asset and CTA -> whole package only!
        _, _, _, cmps246, _, _, ev246 = self._run_case(self.scored["case_246"])
        self.assertTrue(ev246.passed)
        self.assertFalse(cmps246[0].is_single_factor_isolated)

        # Language mismatch checks verified on real Hindi/Marathi/Telugu/Spanish cases
        _, _, _, cmps638, _, _, _ = self._run_case(self.scored["case_638"])
        self.assertTrue(any("english" in msg.lower() for msg in cmps638[0].language_match_issues))

    def test_real_scheduled_test_pricing_deadlines_and_shared_caps(self) -> None:
        # case_50 ($51 avail >= $50, Jan 28+1+2=Jan 31 <= Jan 31) vs case_88 ($17 < $50, Jan 31 ok)
        _, _, _, _, prop50, _, ev50 = self._run_case(self.scored["case_50"])
        self.assertTrue(ev50.passed)
        self.assertEqual(prop50.entry.estimated_cost_usd, Decimal("50.00"))
        self.assertTrue(prop50.entry.fits_budget)
        self.assertTrue(prop50.entry.fits_deadline)

        _, _, _, _, prop88, _, ev88 = self._run_case(self.scored["case_88"])
        self.assertTrue(ev88.passed)
        self.assertEqual(prop88.entry.estimated_cost_usd, Decimal("50.00"))
        self.assertEqual(prop88.entry.available_for_test_usd, Decimal("17.00"))
        self.assertFalse(prop88.entry.fits_budget)
        self.assertTrue(prop88.entry.fits_deadline)

        # case_138 (Dec 10+3=Dec 13 fits) vs case_426 (Dec 11+3=Dec 14 fails)
        _, _, _, _, prop138, _, _ = self._run_case(self.scored["case_138"])
        self.assertTrue(prop138.entry.fits_budget)
        self.assertTrue(prop138.entry.fits_deadline)
        _, _, _, _, prop426, _, _ = self._run_case(self.scored["case_426"])
        self.assertTrue(prop426.entry.fits_budget)
        self.assertFalse(prop426.entry.fits_deadline)

        # case_433 (Standard Feb 26 > Feb 25; Accelerated 16<=17 Feb 25 <= Feb 25 -> Accelerated $22 wins)
        _, _, _, _, prop433, _, ev433 = self._run_case(self.scored["case_433"])
        self.assertTrue(ev433.passed)
        self.assertEqual(prop433.selected_slot.slot_name, "Accelerated")
        self.assertEqual(prop433.entry.estimated_cost_usd, Decimal("22.00"))
        self.assertTrue(prop433.entry.fits_budget)
        self.assertTrue(prop433.entry.fits_deadline)

        # case_459 (Standard Feb 26 fails deadline; Accelerated 16 > 13 fails inventory -> infeasible!)
        _, _, _, _, prop459, _, ev459 = self._run_case(self.scored["case_459"])
        self.assertTrue(ev459.passed)
        self.assertFalse(prop459.entry.fits_deadline)

        # case_636 vs case_637 ($25/arm -> $50 total vs $60 vs $30 balance)
        _, _, alloc636, _, prop636, _, ev636 = self._run_case(self.samples["case_636"])
        self.assertTrue(ev636.passed)
        self.assertEqual(prop636.entry.estimated_cost_usd, Decimal("50.00"))
        self.assertEqual(prop636.entry.available_for_test_usd, alloc636.unallocated_budget_usd)
        self.assertTrue(prop636.entry.fits_budget)
        self.assertIsNone(prop636.entry.fits_deadline)

        _, _, _, _, prop637, _, ev637 = self._run_case(self.samples["case_637"])
        self.assertTrue(ev637.passed)
        self.assertEqual(prop637.entry.estimated_cost_usd, Decimal("50.00"))
        self.assertFalse(prop637.entry.fits_budget)

        # Conditional zero-outcome gate: case_55 (settled count=0 -> proposes) vs case_83 (pending -> suppressed)
        _, _, _, _, prop55, _, _ = self._run_case(self.scored["case_55"])
        self.assertTrue(prop55.should_propose)
        _, _, _, _, prop83, _, _ = self._run_case(self.scored["case_83"])
        self.assertFalse(prop83.should_propose)

        # Shared cap ($110 in case_82 on budget $125 leaves $15 unallocated)
        _, _, alloc82, _, prop82, _, ev82 = self._run_case(self.scored["case_82"])
        self.assertEqual(alloc82.unallocated_budget_usd, Decimal("15.00"))
        self.assertTrue(prop82.awaiting_approval_only)
        self.assertTrue(ev82.passed)

    def test_synthetic_adversarial_comparisons_and_test_edges(self) -> None:
        # 1) Unrandomized observational comparison & non-disjoint / unlike windows / differing denominators
        pkt_obs = _syn_ab_packet(
            assignment1="Observational convenience sample from organic visitors.",
            assignment2="Observational convenience sample from organic visitors.",
        )
        res_obs = resolve_case_evidence(pkt_obs)
        cmps_obs = analyze_completed_comparisons(pkt_obs, res_obs)
        self.assertFalse(cmps_obs[0].is_randomized)
        self.assertEqual(cmps_obs[0].attribution_scope, "observational_non_causal")

        # 2) Unlike dates + different secondary denominators/windows within multi-delivery arm -> unpooled
        pkt_unlike = _syn_ab_packet(
            arm2_deliveries=("d_2a", "d_2b"),
            deliveries=(
                DeliveryRecord("d_1", "sc_1", "ad_1", "case_syn6", date(2026, 7, 1), 1000, 50, 50, None, Decimal("50"), False, _p("d_1", "delivery")),
                DeliveryRecord("d_2a", "sc_1", "ad_2", "case_syn6", date(2026, 7, 1), 500, 30, 30, None, Decimal("25"), False, _p("d_2a", "delivery")),
                DeliveryRecord("d_2b", "sc_1", "ad_2", "case_syn6", date(2026, 7, 3), 500, 30, 30, None, Decimal("25"), False, _p("d_2b", "delivery")),
            ),
            outcomes=(
                OutcomeReportRecord("or_1", "d_1", "qualifying_order", "outcome", 10, date(2026, 7, 8), date(2026, 7, 8), "Final", _p("or_1", "outcome_report")),
                OutcomeReportRecord("or_2a", "d_2a", "qualifying_order", "outcome", 6, date(2026, 7, 8), date(2026, 7, 8), "Final", _p("or_2a", "outcome_report")),
                OutcomeReportRecord("or_2b", "d_2b", "qualifying_order", "outcome", 9, date(2026, 7, 8), date(2026, 7, 8), "Final", _p("or_2b", "outcome_report")),
            ),
            secondary=(
                SecondaryReportRecord("sr_1", "d_1", "return_rate", 4, 100, 7, date(2026, 7, 8), date(2026, 7, 8), _p("sr_1", "secondary_report")),
                SecondaryReportRecord("sr_2a", "d_2a", "return_rate", 2, 50, 7, date(2026, 7, 8), date(2026, 7, 8), _p("sr_2a", "secondary_report")),
                SecondaryReportRecord("sr_2b", "d_2b", "return_rate", 3, 50, 14, date(2026, 7, 8), date(2026, 7, 8), _p("sr_2b", "secondary_report")),
            ),
        )
        res_u = resolve_case_evidence(pkt_unlike)
        cmps_u = analyze_completed_comparisons(pkt_unlike, res_u)
        self.assertEqual(cmps_u[0].arms[1].pooling_status, "unpooled_incompatible")
        self.assertFalse(cmps_u[0].pooling_compatible)

        # 3) No available test price -> estimated_cost_usd stays None (never invented)
        pkt_noprice = _syn_ab_packet(question="Propose a test of the opening line after reviewing results.", budget="100")
        res_np = resolve_case_evidence(pkt_noprice)
        alloc_np = allocate_budget(pkt_noprice, res_np, build_decision_spec(pkt_noprice, res_np))
        prop_np = design_future_test(pkt_noprice, res_np, alloc_np, analyze_completed_comparisons(pkt_noprice, res_np))
        self.assertTrue(prop_np.should_propose)
        self.assertIsNone(prop_np.entry.estimated_cost_usd)
        self.assertIsNone(prop_np.entry.fits_deadline)

        # 4) Simulated 3-arm comparison -> declined cleanly (non_two_arm_comparison)
        pkt_3arm = _syn_ab_packet(include_third_arm=True)
        res_3 = resolve_case_evidence(pkt_3arm)
        cmps_3 = analyze_completed_comparisons(pkt_3arm, res_3)
        self.assertEqual(cmps_3, ())

    def test_evaluator_catches_all_stage06_violations(self) -> None:
        # Prepare clean baseline packet for negative mutation tests
        pkt_obs = _syn_ab_packet(
            question="Assess a separate test slot. A useful comparison requires at least $30 of media per arm plus a one-time $10 setup fee.",
            budget="100",
            assignment1="Observational convenience cohort without random assignment.",
            assignment2="Observational convenience cohort without random assignment.",
        )
        res = resolve_case_evidence(pkt_obs)
        alloc = allocate_budget(pkt_obs, res, build_decision_spec(pkt_obs, res))
        cmps = analyze_completed_comparisons(pkt_obs, res)
        prop = design_future_test(pkt_obs, res, alloc, cmps)

        # 1) Unsupported causal wording on observational/non-randomized comparison
        bad_causal = ComparisonEntry(
            status=ComparisonStatus.ANALYZED,
            comparison_id="ab_syn",
            arms=("arm_01", "arm_02"),
            varied=("headline",),
            held_fixed=("offer",),
            finding="arm_01 spend $50 vs arm_02 spend $50; causal lift caused by headline change.",
        )
        plan_causal = CampaignPlan(pkt_obs.request.case_id, alloc.allocations, alloc.unallocated_budget_usd, alloc.decision_metrics, (), (bad_causal,), alloc.evidence_refs, "Headline caused lift.")
        ev_causal = evaluate_plan_comparisons(pkt_obs, res, alloc, plan_causal, completed_analyses=cmps, proposed_plan=prop)
        self.assertFalse(ev_causal.passed)
        self.assertTrue(any(i.code == "unsupported_causal_wording" for i in ev_causal.issues))

        # 2) Missing second-arm metrics & invalid arm/delivery IDs
        bad_arm = ComparisonEntry(
            status=ComparisonStatus.ANALYZED,
            comparison_id="ab_syn",
            arms=("arm_01", "arm_fake", "arm_03"),
            varied=("headline",),
            held_fixed=("offer",),
            finding="arm_01 had 10 outcomes on delivery_999.",
        )
        plan_bad_arm = CampaignPlan(pkt_obs.request.case_id, (), Decimal("100"), (), (), (bad_arm,), (), "ok")
        ev_bad_arm = evaluate_plan_comparisons(pkt_obs, res, alloc, plan_bad_arm, completed_analyses=cmps, proposed_plan=prop)
        codes = {i.code for i in ev_bad_arm.issues}
        self.assertIn("invalid_arm_count", codes)
        self.assertIn("invalid_arm_id", codes)
        self.assertIn("invalid_delivery_id_in_finding", codes)
        self.assertIn("missing_second_arm_metrics", codes)

        # 3) Unsupported pooling (case_219 unpooled arm described as pooled without deliveries)
        pkt219 = self.repo.build_evidence_packet(self.scored["case_219"])
        res219 = resolve_case_evidence(pkt219)
        alloc219 = allocate_budget(pkt219, res219, build_decision_spec(pkt219, res219))
        cmps219 = analyze_completed_comparisons(pkt219, res219)
        bad_pool = ComparisonEntry(
            status=ComparisonStatus.ANALYZED,
            comparison_id="ab-test_219",
            arms=("arm_01", "arm_02"),
            varied=("opening",),
            held_fixed=("offer",),
            finding="arm_01 cost $5 vs arm_02 pooled result cost $3.",
        )
        plan219 = CampaignPlan("case_219", alloc219.allocations, alloc219.unallocated_budget_usd, (), (), (bad_pool,), (), "ok")
        ev_pool = evaluate_plan_comparisons(pkt219, res219, alloc219, plan219, completed_analyses=cmps219)
        self.assertFalse(ev_pool.passed)
        self.assertTrue(any(i.code == "unsupported_pooling" for i in ev_pool.issues))

        # 4) False test feasibility + rollout/test budget double-counting
        bad_test = ComparisonEntry(
            status=ComparisonStatus.PROPOSED,
            comparison_id=None,
            arms=("A", "B"),
            varied=("opening",),
            held_fixed=("audience",),
            decision_rule="Switch if better.",
            estimated_cost_usd=Decimal("70.00"),
            available_for_test_usd=Decimal("100.00"),  # double-counts already allocated $100 rollout!
            fits_budget=True,
            fits_deadline=True,  # invented deadline!
        )
        plan_dbl = CampaignPlan(pkt_obs.request.case_id, alloc.allocations, alloc.unallocated_budget_usd, (), (), (bad_test,), (), "ok")
        ev_dbl = evaluate_plan_comparisons(pkt_obs, res, alloc, plan_dbl, completed_analyses=cmps, proposed_plan=prop)
        dbl_codes = {i.code for i in ev_dbl.issues}
        self.assertIn("rollout_test_budget_double_counting", dbl_codes)
        self.assertIn("invented_test_deadline", dbl_codes)


if __name__ == "__main__":
    unittest.main()
