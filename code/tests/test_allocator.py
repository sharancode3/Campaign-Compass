"""Stage 05 unit, adversarial, sample-regression, and invariance tests."""

from __future__ import annotations

import csv
import dataclasses
import json
import sys
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CODE_DIR = REPO_ROOT / "code"
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from campaign_compass.allocator import allocate_budget, build_candidate_options
from campaign_compass.contracts import (
    AdLimitRecord,
    AdRecord,
    CampaignBriefRecord,
    CaseScopeRecord,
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
from campaign_compass.decision import AllocationMode, build_decision_spec
from campaign_compass.recovery import generate_and_validate_recovery_output
from campaign_compass.repository import SqliteCampaignRepository
from campaign_compass.resolver import resolve_case_evidence


def _prov(sid: str, stype: str, cid: str = "case_syn") -> Provenance:
    return Provenance(case_id=cid, source_type=stype, source_id=sid, source_location=f"syn:{sid}")


def _make_syn_packet(
    *,
    case_id: str = "case_syn",
    question: str = "Allocate budget optimally.",
    budget_usd: str = "100",
    objective: ObjectiveType = ObjectiveType.COST_PER_OUTCOME,
    outcome_value_usd: str | None = None,
    incentive_cost_usd: str | None = None,
    sec_metric: str | None = "return_rate",
    sec_op: SecondaryOperator | None = SecondaryOperator.LTE,
    sec_limit: str | None = "10",
    as_of: date = date(2026, 6, 10),
    dl: date = date(2026, 6, 15),
    scopes: tuple[CaseScopeRecord, ...],
    ads: tuple[AdRecord, ...],
    deliveries: tuple[DeliveryRecord, ...],
    outcomes: tuple[OutcomeReportRecord, ...],
    secondary_reports: tuple[SecondaryReportRecord, ...] = (),
    ad_limits: tuple[AdLimitRecord, ...] = (),
) -> EvidencePacket:
    req = MarketingRequest(
        case_id=case_id,
        campaign_id="camp_syn",
        question=question,
        as_of=as_of,
        decision_deadline=dl,
        budget_usd=Decimal(budget_usd),
        objective=objective,
        success_event="qualifying_order",
        outcome_value_usd=Decimal(outcome_value_usd) if outcome_value_usd is not None else None,
        incentive_cost_usd=Decimal(incentive_cost_usd) if incentive_cost_usd is not None else None,
        secondary_metric=sec_metric,
        secondary_operator=sec_op,
        secondary_limit_pct=Decimal(sec_limit) if sec_limit is not None else None,
        provenance=_prov(case_id, "request", case_id),
    )
    brief = CampaignBriefRecord(
        campaign_id="camp_syn",
        file_name="camp_syn.md",
        title="Synthetic Brief",
        markdown_text="# Brief\nSynthetic campaign.",
        provenance=_prov("camp_syn", "campaign_brief", case_id),
    )
    return EvidencePacket(
        request=req,
        brief=brief,
        scopes=scopes,
        campaign_ads=ads,
        deliveries=deliveries,
        outcome_reports=outcomes,
        secondary_reports=secondary_reports,
        ad_limits=ad_limits,
    )


def _scope(sid: str, cap: str | None = "100", eligible: bool = True, region: str = "Austin") -> CaseScopeRecord:
    return CaseScopeRecord(
        scope_id=sid,
        case_id="case_syn",
        country="US",
        region=region,
        audience="all",
        platform="Instagram",
        channel="feed",
        device="mobile",
        os="all",
        language="en",
        age_band="18-54",
        eligible=eligible,
        max_spend_usd=Decimal(cap) if cap is not None else None,
        provenance=_prov(sid, "case_scope"),
    )


def _ad(aid: str) -> AdRecord:
    return AdRecord(
        ad_id=aid,
        campaign_id="camp_syn",
        ad_source="campaign",
        brand="SynBrand",
        ad_copy="Buy now",
        cta="Shop Now",
        media_paths=(),
        media_refs=(),
        provenance=_prov(aid, "ad"),
    )


def _deliv(did: str, sid: str, aid: str, spend: str, clicks: int = 50, dt: date = date(2026, 6, 1)) -> DeliveryRecord:
    return DeliveryRecord(
        delivery_id=did,
        scope_id=sid,
        ad_id=aid,
        case_id="case_syn",
        delivery_date=dt,
        impressions=1000,
        clicks=clicks,
        interactions=clicks,
        video_starts=None,
        spend_usd=Decimal(spend),
        is_peer=False,
        provenance=_prov(did, "delivery"),
    )


def _out(rid: str, did: str, count: int | None, rep_on: date = date(2026, 6, 8), defn: str | None = None, settles: date | None = None) -> OutcomeReportRecord:
    return OutcomeReportRecord(
        report_id=rid,
        delivery_id=did,
        event="qualifying_order",
        stage="outcome",
        count=count,
        reported_on=rep_on,
        settles_on=settles or rep_on,
        measurement_definition=defn,
        provenance=_prov(rid, "outcome_report"),
    )


def _sec(rid: str, did: str, num: int | None, den: int, rep_on: date = date(2026, 6, 8), settles: date | None = None) -> SecondaryReportRecord:
    return SecondaryReportRecord(
        report_id=rid,
        delivery_id=did,
        metric="return_rate",
        numerator=num,
        denominator=den,
        window_days=7,
        reported_on=rep_on,
        settles_on=settles or rep_on,
        provenance=_prov(rid, "secondary_report"),
    )


def _lim(lid: str, sid: str, aid: str, cap: str | None, reason: str, rep: date = date(2026, 6, 9), eff: date = date(2026, 6, 9), rem: int | None = None) -> AdLimitRecord:
    return AdLimitRecord(
        limit_id=lid,
        scope_id=sid,
        ad_id=aid,
        max_spend_usd=Decimal(cap) if cap is not None else None,
        remaining_capacity=rem,
        effective_on=eff,
        reported_on=rep,
        reason=reason,
        provenance=_prov(lid, "ad_limit"),
    )


class AllocatorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.repo = SqliteCampaignRepository(REPO_ROOT / "dataset")

    @classmethod
    def tearDownClass(cls) -> None:
        cls.repo.close()

    def test_sample_37_exact_allocations_and_decision_metrics(self) -> None:
        sample_reqs = self.repo.load_requests(REPO_ROOT / "dataset" / "sample_marketing_requests.csv")
        with (REPO_ROOT / "dataset" / "sample_output.csv").open(encoding="utf-8", newline="") as fh:
            sample_outs = {r["case_id"]: r for r in csv.DictReader(fh)}
        self.assertEqual(len(sample_reqs), 37)
        for req in sample_reqs:
            pkt = self.repo.build_evidence_packet(req)
            res = resolve_case_evidence(pkt)
            spec = build_decision_spec(pkt, res)
            alloc = allocate_budget(pkt, res, spec)

            got = {(a.ad_variant_id, a.scope.scope_id): a.allocation_usd for a in alloc.allocations}
            exp_raw = json.loads(sample_outs[req.case_id]["allocations_json"])
            exp = {(x["ad_variant_id"], x["scope"]["scope_id"]): Decimal(str(x["allocation_usd"])) for x in exp_raw}
            exp_unalloc = Decimal(sample_outs[req.case_id]["unallocated_budget_usd"])

            self.assertEqual(got, exp, f"Allocation mismatch on {req.case_id}")
            self.assertEqual(alloc.unallocated_budget_usd, exp_unalloc, f"Unalloc mismatch on {req.case_id}")
            self.assertEqual(
                sum((a.allocation_usd for a in alloc.allocations), start=Decimal("0")) + alloc.unallocated_budget_usd,
                req.budget_usd,
            )

            exp_dms = {(d["ad_variant_id"], d["scope"]["scope_id"]): d for d in json.loads(sample_outs[req.case_id]["decision_metrics_json"])}
            got_dms = {(d.ad_variant_id, d.scope.scope_id): d for d in alloc.decision_metrics}
            self.assertEqual(set(got_dms), set(exp_dms), f"DM key mismatch on {req.case_id}")
            for k, ed in exp_dms.items():
                gd = got_dms[k]
                self.assertEqual(gd.primary.status.value, ed["primary"]["status"])
                ev = Decimal(str(ed["primary"]["value"])) if ed["primary"]["value"] is not None else None
                gv = Decimal(str(gd.primary.value)) if gd.primary.value is not None else None
                self.assertEqual(gv, ev, f"Primary value mismatch on {req.case_id} {k}")

    def test_row_order_and_case_id_mutation_invariance(self) -> None:
        scored = {r.case_id: r for r in self.repo.load_requests()}
        target_ids = ("case_54", "case_59", "case_161", "case_293", "case_442", "case_470", "case_638")
        for idx, cid in enumerate(target_ids):
            pkt = self.repo.build_evidence_packet(scored[cid])
            res_orig = resolve_case_evidence(pkt)
            spec_orig = build_decision_spec(pkt, res_orig)
            alloc_orig = allocate_budget(pkt, res_orig, spec_orig)

            # Mutate case_id AND reverse every sequence inside packet
            mutated_req = dataclasses.replace(pkt.request, case_id=f"mutated_probe_{999 - idx}")
            mutated_pkt = dataclasses.replace(
                pkt,
                request=mutated_req,
                scopes=tuple(reversed(pkt.scopes)),
                campaign_ads=tuple(reversed(pkt.campaign_ads)),
                deliveries=tuple(reversed(pkt.deliveries)),
                outcome_reports=tuple(reversed(pkt.outcome_reports)),
                secondary_reports=tuple(reversed(pkt.secondary_reports)),
                ad_limits=tuple(reversed(pkt.ad_limits)),
                ab_tests=tuple(reversed(pkt.ab_tests)),
            )
            res_mut = resolve_case_evidence(mutated_pkt)
            spec_mut = build_decision_spec(mutated_pkt, res_mut)
            alloc_mut = allocate_budget(mutated_pkt, res_mut, spec_mut)

            self.assertEqual(alloc_orig.allocations, alloc_mut.allocations, f"Order/ID mutation shifted {cid}")
            self.assertEqual(alloc_orig.unallocated_budget_usd, alloc_mut.unallocated_budget_usd)
            self.assertEqual(alloc_orig.allocation_mode, alloc_mut.allocation_mode)

    def test_click_winner_vs_outcome_winner_and_cap_spill(self) -> None:
        pkt = _make_syn_packet(
            budget_usd="100",
            scopes=(_scope("sc_1", "120"),),
            ads=(_ad("ad_clicks"), _ad("ad_outcomes")),
            deliveries=(
                _deliv("d_c", "sc_1", "ad_clicks", "100", clicks=500),
                _deliv("d_o", "sc_1", "ad_outcomes", "100", clicks=30),
            ),
            outcomes=(
                _out("or_c", "d_c", 5),
                _out("or_o", "d_o", 25),
            ),
            secondary_reports=(
                _sec("sr_c", "d_c", 2, 100),
                _sec("sr_o", "d_o", 5, 100),
            ),
            ad_limits=(
                _lim("l_o", "sc_1", "ad_outcomes", "60", "Signed cap"),
            ),
        )
        res = resolve_case_evidence(pkt)
        alloc = allocate_budget(pkt, res, build_decision_spec(pkt, res))
        self.assertEqual(
            [(a.ad_variant_id, a.scope.scope_id, a.allocation_usd) for a in alloc.allocations],
            [("ad_outcomes", "sc_1", Decimal("60.00")), ("ad_clicks", "sc_1", Decimal("40.00"))],
        )
        self.assertEqual(alloc.unallocated_budget_usd, Decimal("0.00"))

    def test_secondary_boundary_and_competing_scope_cap(self) -> None:
        pkt = _make_syn_packet(
            budget_usd="100",
            sec_limit="10",
            scopes=(_scope("sc_1", "70"), _scope("sc_2", "100")),
            ads=(_ad("ad_fail_pct"), _ad("ad_pass_10"), _ad("ad_second")),
            deliveries=(
                _deliv("d_f", "sc_1", "ad_fail_pct", "50"),
                _deliv("d_p", "sc_1", "ad_pass_10", "50"),
                _deliv("d_s", "sc_1", "ad_second", "50"),
            ),
            outcomes=(
                _out("or_f", "d_f", 25),
                _out("or_p", "d_p", 10),
                _out("or_s", "d_s", 8),
            ),
            secondary_reports=(
                _sec("sr_f", "d_f", 1001, 10000),  # 10.01% > 10%
                _sec("sr_p", "d_p", 100, 1000),    # exact 10.00% <= 10%
                _sec("sr_s", "d_s", 2, 100),
            ),
        )
        res = resolve_case_evidence(pkt)
        alloc = allocate_budget(pkt, res, build_decision_spec(pkt, res))
        # ad_pass_10 consumes full sc_1 cap ($70); ad_second in same sc_1 gets 0 because scope_rem==0!
        self.assertEqual(
            [(a.ad_variant_id, a.scope.scope_id, a.allocation_usd) for a in alloc.allocations],
            [("ad_pass_10", "sc_1", Decimal("70.00"))],
        )
        self.assertEqual(alloc.unallocated_budget_usd, Decimal("30.00"))

    def test_pending_zero_unknown_and_ambiguous_outcomes_unallocated(self) -> None:
        pkt = _make_syn_packet(
            budget_usd="90",
            scopes=(_scope("sc_1", "90"),),
            ads=(_ad("ad_pending"), _ad("ad_zero"), _ad("ad_missing"), _ad("ad_ambig")),
            deliveries=(
                _deliv("d_p", "sc_1", "ad_pending", "30"),
                _deliv("d_z", "sc_1", "ad_zero", "30"),
                _deliv("d_m", "sc_1", "ad_missing", "30"),
                _deliv("d_a", "sc_1", "ad_ambig", "30"),
            ),
            outcomes=(
                _out("or_p", "d_p", None, settles=date(2026, 6, 20)),
                _out("or_z", "d_z", 0),
                _out("or_a1", "d_a", 12, defn="Signed report A."),
                _out("or_a2", "d_a", 18, defn="Signed report B."),
            ),
            secondary_reports=(
                _sec("sr_p", "d_p", 1, 100),
                _sec("sr_z", "d_z", 1, 100),
                _sec("sr_m", "d_m", 1, 100),
                _sec("sr_a", "d_a", 1, 100),
            ),
        )
        res = resolve_case_evidence(pkt)
        alloc = allocate_budget(pkt, res, build_decision_spec(pkt, res))
        self.assertEqual(alloc.allocations, ())
        self.assertEqual(alloc.unallocated_budget_usd, Decimal("90.00"))

    def test_tie_rank_order_invariant(self) -> None:
        pkt = _make_syn_packet(
            budget_usd="60",
            scopes=(_scope("sc_1", "60"),),
            ads=(_ad("ad_b"), _ad("ad_a")),
            deliveries=(
                _deliv("d_b", "sc_1", "ad_b", "50"),
                _deliv("d_a", "sc_1", "ad_a", "50"),
            ),
            outcomes=(
                _out("or_b", "d_b", 10),
                _out("or_a", "d_a", 10),
            ),
            secondary_reports=(
                _sec("sr_b", "d_b", 1, 100),
                _sec("sr_a", "d_a", 1, 100),
            ),
        )
        res = resolve_case_evidence(pkt)
        alloc = allocate_budget(pkt, res, build_decision_spec(pkt, res))
        # Deterministic lexical winner ad_a < ad_b, independent of delivery list order
        self.assertEqual(alloc.allocations[0].ad_variant_id, "ad_a")
        self.assertEqual(alloc.allocations[0].allocation_usd, Decimal("60.00"))

    def test_incentive_full_budget_at_most_one_floor_and_threshold_boundary(self) -> None:
        # 1) Exactly at break-even (net == 0.00) must be REJECTED (require positive net value)
        # floor(100 * 10 / 100) = 10 outcomes; contrib=$12, inc=$2 => per_order=$10 => 10*10 - 100 = 0
        pkt_zero = _make_syn_packet(
            question=(
                "The reservations are full-budget alternatives. Use at most one and leave the budget "
                "unallocated if neither offers positive net value."
            ),
            budget_usd="100",
            objective=ObjectiveType.NET_VALUE,
            outcome_value_usd=None,
            incentive_cost_usd="2.00",
            scopes=(_scope("sc_1", "100"),),
            ads=(_ad("ad_break_even"),),
            deliveries=(_deliv("d_1", "sc_1", "ad_break_even", "100"),),
            outcomes=(_out("or_1", "d_1", 10),),
            secondary_reports=(_sec("sr_1", "d_1", 1, 100),),
            ad_limits=(
                _lim(
                    "lim_1",
                    "sc_1",
                    "ad_break_even",
                    "100",
                    "Signed account finance terms for this full $100 booking. Contribution is $12.00 per qualifying order.",
                ),
            ),
        )
        res_zero = resolve_case_evidence(pkt_zero)
        alloc_zero = allocate_budget(pkt_zero, res_zero, build_decision_spec(pkt_zero, res_zero))
        self.assertEqual(alloc_zero.allocations, ())
        self.assertEqual(alloc_zero.unallocated_budget_usd, Decimal("100.00"))

        # 2) Two positive alternatives + an unapproved next-cycle revision ($99.00) -> pick signed winner ONLY once!
        # Floor test: spend=100, hist_out=9 => 100 * 9/100 = 9.0, spend=99.90 with 99.9 -> test fractional floor:
        # ad_x: hist_spend=100, hist_outcomes=11 -> raw=11.0 -> floor=11 -> 11*(15-2)-100 = +$43
        # ad_y: hist_spend=100, hist_outcomes=15.99? use 300 spend, 47 outcomes => 100*47/300 = 15.666 -> floor=15 -> 15*(12-2)-100 = +$50 wins!
        pkt_two = _make_syn_packet(
            question=(
                "The reservations are full-budget alternatives. Use at most one and leave the budget "
                "unallocated if neither offers positive net value."
            ),
            budget_usd="100",
            objective=ObjectiveType.NET_VALUE,
            outcome_value_usd=None,
            incentive_cost_usd="2.00",
            scopes=(_scope("sc_1", "100"),),
            ads=(_ad("ad_x"), _ad("ad_y")),
            deliveries=(
                _deliv("d_x", "sc_1", "ad_x", "100"),
                _deliv("d_y", "sc_1", "ad_y", "300"),
            ),
            outcomes=(
                _out("or_x", "d_x", 11),
                _out("or_y", "d_y", 47),
            ),
            secondary_reports=(
                _sec("sr_x", "d_x", 1, 100),
                _sec("sr_y", "d_y", 1, 100),
            ),
            ad_limits=(
                _lim(
                    "lim_x_signed",
                    "sc_1",
                    "ad_x",
                    "100",
                    "Signed account finance terms for this full $100 booking. Contribution is $15.00 per qualifying order.",
                    rep=date(2026, 6, 8),
                ),
                _lim(
                    "lim_x_unapproved",
                    "sc_1",
                    "ad_x",
                    "100",
                    "Next-cycle finance revision: contribution is $99.00 per qualifying order. Not approved for the current booking.",
                    rep=date(2026, 6, 10),
                ),
                _lim(
                    "lim_y_signed",
                    "sc_1",
                    "ad_y",
                    "100",
                    "Signed account finance terms for this full $100 booking. Contribution is $12.00 per qualifying order.",
                    rep=date(2026, 6, 8),
                ),
            ),
        )
        res_two = resolve_case_evidence(pkt_two)
        alloc_two = allocate_budget(pkt_two, res_two, build_decision_spec(pkt_two, res_two))
        self.assertEqual(alloc_two.allocation_mode, AllocationMode.INCENTIVE_FULL_BUDGET_ALTERNATIVES)
        self.assertEqual(len(alloc_two.allocations), 1)
        self.assertEqual(alloc_two.allocations[0].ad_variant_id, "ad_y")
        self.assertEqual(alloc_two.allocations[0].allocation_usd, Decimal("100.00"))
        self.assertEqual(alloc_two.unallocated_budget_usd, Decimal("0.00"))

    def test_prose_signed_post_cutoff_rejected(self) -> None:
        pkt = _make_syn_packet(
            question=(
                "The signed contribution terms published and effective on 2026-06-11 "
                "are $25 per qualifying unit for ad_1."
            ),
            as_of=date(2026, 6, 10),
            objective=ObjectiveType.NET_VALUE,
            outcome_value_usd=None,
            scopes=(_scope("sc_1", "100"),),
            ads=(_ad("ad_1"),),
            deliveries=(_deliv("d_1", "sc_1", "ad_1", "100"),),
            outcomes=(_out("or_1", "d_1", 10),),
            secondary_reports=(_sec("sr_1", "d_1", 1, 100),),
        )
        res = resolve_case_evidence(pkt)
        spec = build_decision_spec(pkt, res)
        alloc = allocate_budget(pkt, res, spec)
        self.assertTrue(any(i.code == "post_cutoff_prose_signed_term" for i in spec.issues))
        self.assertEqual(alloc.allocations, ())
        self.assertEqual(alloc.unallocated_budget_usd, Decimal("100.00"))

    def test_knapsack_293_vs_442_generalized(self) -> None:
        scored = {r.case_id: r for r in self.repo.load_requests()}
        for cid, exp_pairs, exp_unalloc in (
            ("case_293", {("ad_12", "scope_292"): Decimal("60.00"), ("ad_13", "scope_291"): Decimal("60.00")}, Decimal("0.00")),
            ("case_442", {("ad_12", "scope_294"): Decimal("58.00"), ("ad_13", "scope_293"): Decimal("42.00")}, Decimal("20.00")),
        ):
            pkt = self.repo.build_evidence_packet(scored[cid])
            res = resolve_case_evidence(pkt)
            spec = build_decision_spec(pkt, res)
            alloc = allocate_budget(pkt, res, spec)
            got = {(a.ad_variant_id, a.scope.scope_id): a.allocation_usd for a in alloc.allocations}
            self.assertEqual(alloc.allocation_mode, AllocationMode.FIXED_BUNDLE_KNAPSACK)
            self.assertEqual(got, exp_pairs, f"Knapsack mismatch on {cid}")
            self.assertEqual(alloc.unallocated_budget_usd, exp_unalloc)

    def test_min_confirmed_outcomes_gate_and_pooled_multi_delivery(self) -> None:
        # ad_fast has only 7 outcomes (fails >=9 gate), ad_proven has 9 outcomes (passes >=9 gate)
        pkt = _make_syn_packet(
            question="Require at least 9 confirmed outcomes before funding an unproven option.",
            budget_usd="100",
            scopes=(_scope("sc_1", "100"),),
            ads=(_ad("ad_fast"), _ad("ad_proven")),
            deliveries=(
                _deliv("d_fast", "sc_1", "ad_fast", "20"),
                _deliv("d_prov", "sc_1", "ad_proven", "45"),
            ),
            outcomes=(
                _out("or_f", "d_fast", 7),
                _out("or_p", "d_prov", 9),
            ),
            secondary_reports=(
                _sec("sr_f", "d_fast", 1, 100),
                _sec("sr_p", "d_prov", 2, 100),
            ),
        )
        res = resolve_case_evidence(pkt)
        alloc = allocate_budget(pkt, res, build_decision_spec(pkt, res))
        self.assertEqual([(a.ad_variant_id, a.allocation_usd) for a in alloc.allocations], [("ad_proven", Decimal("100.00"))])

        # Incompatible multi-delivery candidate (different delivery dates & no disjoint arm proof) is rejected
        pkt_dup = _make_syn_packet(
            budget_usd="100",
            scopes=(_scope("sc_1", "100"),),
            ads=(_ad("ad_dup"),),
            deliveries=(
                _deliv("d_1", "sc_1", "ad_dup", "50", dt=date(2026, 6, 1)),
                _deliv("d_2", "sc_1", "ad_dup", "50", dt=date(2026, 6, 3)),
            ),
            outcomes=(
                _out("or_1", "d_1", 10),
                _out("or_2", "d_2", 12),
            ),
            secondary_reports=(
                _sec("sr_1", "d_1", 1, 100),
                _sec("sr_2", "d_2", 1, 100),
            ),
        )
        res_dup = resolve_case_evidence(pkt_dup)
        cands = build_candidate_options(pkt_dup, res_dup, build_decision_spec(pkt_dup, res_dup))
        self.assertFalse(cands[0].feasible)
        self.assertIn("incompatible_multi_delivery_candidate", cands[0].rejection_reasons)

    def test_recovery_output_500_cases_zero_violations(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_csv = Path(tmp) / "recovery_output.csv"
            summary = generate_and_validate_recovery_output(
                dataset_dir=REPO_ROOT / "dataset",
                input_csv=REPO_ROOT / "dataset" / "marketing_requests.csv",
                output_path=out_csv,
            )
            self.assertEqual(summary.total_cases, 500)
            self.assertEqual(summary.violations, (), f"Violations: {summary.violations[:10]}")
            self.assertTrue(out_csv.is_file())


if __name__ == "__main__":
    unittest.main()
