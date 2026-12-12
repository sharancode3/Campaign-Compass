"""Stage 04 tests: cutoffs, authority precedence, effective windows, statuses, and Decimal metrics."""

from __future__ import annotations

import csv
import json
import sys
import unittest
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CODE_DIR = REPO_ROOT / "code"
DATASET_DIR = REPO_ROOT / "dataset"
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from campaign_compass.authority import (
    AuthorityStatus,
    resolve_ad_limit,
    resolve_outcome_reports,
)
from campaign_compass.contracts import (
    AdLimitRecord,
    DeliveryRecord,
    MetricStatus,
    OutcomeReportRecord,
    Provenance,
    SecondaryOperator,
    SecondaryReportRecord,
)
from campaign_compass.metrics import (
    MetricComputationError,
    PoolingInputItem,
    compute_cost_per_outcome,
    compute_net_value_projected,
    compute_secondary_metric,
    evaluate_secondary_operator,
    pool_compatible_outcomes,
    project_whole_outcomes,
    quantize_2dp_half_even,
)
from campaign_compass.repository import SqliteCampaignRepository
from campaign_compass.resolver import resolve_case_evidence
from campaign_compass.temporal import DateContext, is_effective_for_booking


def _prov(sid: str, stype: str, *, rep: date | None = None, eff: date | None = None) -> Provenance:
    return Provenance(
        case_id="case_syn",
        source_type=stype,
        source_id=sid,
        source_location="synthetic",
        reported_on=rep,
        effective_on=eff,
    )


def _deliv(did: str, spend: str) -> DeliveryRecord:
    return DeliveryRecord(
        delivery_id=did,
        scope_id="scope_1",
        ad_id="ad_1",
        case_id="case_syn",
        delivery_date=date(2026, 6, 1),
        impressions=1000,
        clicks=50,
        interactions=60,
        video_starts=None,
        spend_usd=Decimal(spend),
        is_peer=False,
        provenance=_prov(did, "delivery"),
    )


class ResolverAndMetricsOfficialDatasetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.repo = SqliteCampaignRepository(DATASET_DIR)
        cls.scored = {r.case_id: r for r in cls.repo.load_requests(DATASET_DIR / "marketing_requests.csv")}
        cls.samples = {
            r.case_id: r for r in cls.repo.load_requests(DATASET_DIR / "sample_marketing_requests.csv")
        }
        with (DATASET_DIR / "sample_output.csv").open("r", encoding="utf-8", newline="") as f:
            cls.sample_out = {r["case_id"]: r for r in csv.DictReader(f)}

    @classmethod
    def tearDownClass(cls) -> None:
        cls.repo.close()

    def test_all_37_samples_match_sample_output_decision_metrics_exactly(self) -> None:
        checked = 0
        for cid, req in self.samples.items():
            pkt = self.repo.build_evidence_packet(req)
            resolved = resolve_case_evidence(pkt)
            by_ad_scope = {
                (dres.delivery.ad_id, dres.delivery.scope_id): dres
                for dres in resolved.delivery_resolutions.values()
            }
            expected_items = json.loads(self.sample_out[cid]["decision_metrics_json"])
            for exp in expected_items:
                key = (exp["ad_variant_id"], exp["scope"]["scope_id"])
                dres = by_ad_scope[key]
                checked += 1
                self.assertEqual(dres.primary_metric.status.value, exp["primary"]["status"], f"{cid} {key}")
                if exp["primary"]["value"] is not None:
                    self.assertEqual(
                        float(dres.primary_metric.value),
                        float(exp["primary"]["value"]),
                        f"{cid} {key} primary mismatch",
                    )
                if exp.get("secondary"):
                    self.assertIsNotNone(dres.secondary_metric, f"{cid} {key}")
                    self.assertEqual(
                        dres.secondary_metric.status.value,
                        exp["secondary"]["status"],
                        f"{cid} {key} sec status",
                    )
                    self.assertEqual(
                        dres.secondary_metric.meets_limit,
                        exp["secondary"]["meets_limit"],
                        f"{cid} {key} meets_limit",
                    )
                    if exp["secondary"]["value"] is not None:
                        self.assertEqual(
                            float(dres.secondary_metric.value),
                            float(exp["secondary"]["value"]),
                            f"{cid} {key} sec val",
                        )
        self.assertGreaterEqual(checked, 250)

    def test_real_authority_conflicts_later_dashboard_cannot_beat_signed(self) -> None:
        # case_164: outcome-report_5212 (2026-01-29 operational dashboard, 27) vs outcome-report_1879 (2026-01-26 signed, 23)
        pkt164 = self.repo.build_evidence_packet(self.scored["case_164"])
        res164 = resolve_case_evidence(pkt164)
        chosen_reports_164 = {
            dres.outcome_resolution.chosen_report.report_id
            for dres in res164.delivery_resolutions.values()
            if dres.outcome_resolution.chosen_report
        }
        self.assertIn("outcome-report_1879", chosen_reports_164)
        self.assertNotIn("outcome-report_5212", chosen_reports_164)

        # case_323: outcome-report_2200 (13, Signed review replacing) beats both 2197 (23) and dashboard 5211 (27)
        pkt323 = self.repo.build_evidence_packet(self.scored["case_323"])
        res323 = resolve_case_evidence(pkt323)
        chosen_reports_323 = {
            dres.outcome_resolution.chosen_report.report_id
            for dres in res323.delivery_resolutions.values()
            if dres.outcome_resolution.chosen_report
        }
        self.assertIn("outcome-report_2200", chosen_reports_323)
        self.assertNotIn("outcome-report_5211", chosen_reports_323)
        self.assertNotIn("outcome-report_2197", chosen_reports_323)

        # case_247 (delivery_1000): outcome-report_2059 (2026-08-28) is AFTER as_of=2026-08-27 -> must be excluded post_as_of!
        pkt247 = self.repo.build_evidence_packet(self.scored["case_247"])
        res247 = resolve_case_evidence(pkt247)
        d1000 = res247.delivery_resolutions["delivery_1000"]
        self.assertEqual(d1000.outcome_resolution.chosen_report.report_id, "outcome-report_2056")
        self.assertEqual({e.source_id: e.reason_code for e in res247.excluded_records}["outcome-report_2059"], "post_as_of")

        # case_54: outcome-report_1654 (108, 2026-03-18 <= as_of 2026-03-26, signed replacing) beats cumulative 1651 (228)
        pkt54 = self.repo.build_evidence_packet(self.scored["case_54"])
        res54 = resolve_case_evidence(pkt54)
        chosen_reports_54 = {
            dres.outcome_resolution.chosen_report.report_id: dres.outcome_resolution.chosen_report.count
            for dres in res54.delivery_resolutions.values()
            if dres.outcome_resolution.chosen_report
        }
        self.assertEqual(chosen_reports_54.get("outcome-report_1654"), 108)
        self.assertNotIn("outcome-report_1651", chosen_reports_54)

    def test_real_effective_after_deadline_and_post_cutoff_exclusions(self) -> None:
        # case_62: ad-limit_139 effective_on=2026-10-11 > decision_deadline=2026-10-10
        pkt62 = self.repo.build_evidence_packet(self.scored["case_62"])
        res_default = resolve_case_evidence(pkt62)
        pair = ("scope_674", "ad_135")
        self.assertEqual(res_default.limit_resolutions[pair].chosen_limit.limit_id, "ad-limit_138")
        self.assertEqual(res_default.limit_resolutions[pair].chosen_limit.max_spend_usd, Decimal("0"))
        self.assertIn("ad-limit_139", {e.source_id for e in res_default.limit_resolutions[pair].excluded})

        # Same knowable records, when booking window covers 2026-10-11..2026-10-14, ad-limit_139 is in-window
        res_next_week = resolve_case_evidence(
            pkt62,
            booking_window=(date(2026, 10, 11), date(2026, 10, 14)),
        )
        self.assertEqual(res_next_week.limit_resolutions[pair].chosen_limit.limit_id, "ad-limit_139")
        self.assertEqual(res_next_week.limit_resolutions[pair].chosen_limit.max_spend_usd, Decimal("125"))

        # case_59: ad-limit_738 (reported 2026-07-25 > as_of 2026-07-24) excluded as post_as_of
        pkt59 = self.repo.build_evidence_packet(self.scored["case_59"])
        res59 = resolve_case_evidence(pkt59)
        excl_map = {e.source_id: e.reason_code for e in res59.excluded_records}
        self.assertEqual(excl_map["ad-limit_738"], "post_as_of")
        self.assertEqual(res59.limit_resolutions[("scope_340", "ad_101")].chosen_limit.limit_id, "ad-limit_737")

        # case_625: unsigned version (ad-limit_691) superseded by direct-booking flight (ad-limit_692)
        pkt625 = self.repo.build_evidence_packet(self.scored["case_625"])
        res625 = resolve_case_evidence(pkt625)
        self.assertEqual(res625.limit_resolutions[("scope_1375", "ad_76")].chosen_limit.limit_id, "ad-limit_692")

    def test_hand_calculated_case59_incentive_net_value_projection(self) -> None:
        pkt59 = self.repo.build_evidence_packet(self.scored["case_59"])
        res59 = resolve_case_evidence(pkt59)
        # Inspect actual delivery for ad_101 and ad_102 in scope_340
        by_ad = {d.delivery.ad_id: d for d in res59.delivery_resolutions.values() if d.delivery.scope_id == "scope_340"}
        d101 = by_ad["ad_101"]
        nv101 = compute_net_value_projected(
            reservation_usd=Decimal("135"),
            hist_outcomes=d101.outcome_resolution.chosen_report.count,
            hist_spend_usd=d101.delivery.spend_usd,
            signed_contribution_per_order=Decimal("9.20"),
            incentive_cost_usd=Decimal("0.55"),
            outcome_status=MetricStatus.CONFIRMED,
            source_ids=["ad-limit_737", d101.delivery.delivery_id],
        )
        expected_proj = int((Decimal("135") * Decimal(d101.outcome_resolution.chosen_report.count) / d101.delivery.spend_usd).to_integral_value())
        expected_net = quantize_2dp_half_even(Decimal(expected_proj) * (Decimal("9.20") - Decimal("0.55")) - Decimal("135"))
        self.assertEqual(nv101.status, MetricStatus.PROJECTED)
        self.assertEqual(nv101.inputs["projected_whole_outcomes"], expected_proj)
        self.assertEqual(nv101.value, expected_net)

    def test_real_pending_vs_zero_and_partial_window_cases(self) -> None:
        # case_260 delivery_1010: at actual as_of=2026-08-19, 2082 (None) is PENDING and 2083 (2026-08-24) is post_as_of
        pkt260 = self.repo.build_evidence_packet(self.scored["case_260"])
        res_actual = resolve_case_evidence(pkt260)
        self.assertEqual(res_actual.delivery_resolutions["delivery_1010"].primary_metric.status, MetricStatus.PENDING)
        self.assertEqual({e.source_id: e.reason_code for e in res_actual.excluded_records}["outcome-report_2083"], "post_as_of")

        # When as_of reaches 2026-08-24 (with consistent decision_deadline), 2083 count=0 settled -> measured zero preserved, CPO UNAVAILABLE
        later_pkt = replace(
            pkt260,
            request=replace(
                pkt260.request,
                as_of=date(2026, 8, 24),
                decision_deadline=date(2026, 8, 27),
            ),
        )
        res_later = resolve_case_evidence(later_pkt)
        d1010 = res_later.delivery_resolutions["delivery_1010"]
        self.assertEqual(d1010.outcome_resolution.chosen_report.count, 0)
        self.assertEqual(d1010.primary_metric.status, MetricStatus.UNAVAILABLE)
        self.assertEqual(d1010.primary_metric.note, "zero_qualifying_outcomes_denominator")

        # case_99 delivery_2004 funnel report is PARTIAL_WINDOW
        pkt99 = self.repo.build_evidence_packet(self.scored["case_99"])
        ev_2004 = next(r.event for r in pkt99.outcome_reports if r.delivery_id == "delivery_2004" and r.stage == "funnel")
        funnel_res = resolve_outcome_reports(
            pkt99.outcome_reports,
            delivery_id="delivery_2004",
            event=ev_2004,
            stage="funnel",
        )
        self.assertEqual(funnel_res.status, AuthorityStatus.PARTIAL_WINDOW)


class ResolverAndMetricsSyntheticEdgeTests(unittest.TestCase):
    def test_all_secondary_operators_and_boundaries(self) -> None:
        self.assertTrue(evaluate_secondary_operator(Decimal("10.00"), SecondaryOperator.LTE, Decimal("10")))
        self.assertFalse(evaluate_secondary_operator(Decimal("10.01"), SecondaryOperator.LTE, Decimal("10")))
        self.assertTrue(evaluate_secondary_operator(Decimal("9.99"), SecondaryOperator.LT, Decimal("10")))
        self.assertFalse(evaluate_secondary_operator(Decimal("10.00"), SecondaryOperator.LT, Decimal("10")))
        self.assertTrue(evaluate_secondary_operator(Decimal("80.00"), SecondaryOperator.GTE, Decimal("80")))
        self.assertFalse(evaluate_secondary_operator(Decimal("79.99"), SecondaryOperator.GTE, Decimal("80")))
        self.assertTrue(evaluate_secondary_operator(Decimal("80.01"), SecondaryOperator.GT, Decimal("80")))
        self.assertFalse(evaluate_secondary_operator(Decimal("80.00"), SecondaryOperator.GT, Decimal("80")))
        self.assertTrue(evaluate_secondary_operator(Decimal("5.00"), SecondaryOperator.EQ, Decimal("5")))
        self.assertFalse(evaluate_secondary_operator(Decimal("5.01"), SecondaryOperator.EQ, Decimal("5")))

    def test_ambiguous_authority_unknown_authority_and_explicit_supersession(self) -> None:
        r1 = OutcomeReportRecord(
            report_id="or_1",
            delivery_id="d1",
            event="order",
            stage="outcome",
            count=15,
            reported_on=date(2026, 6, 1),
            settles_on=None,
            measurement_definition="Signed reconciliation A.",
            provenance=_prov("or_1", "outcome_report", rep=date(2026, 6, 1)),
        )
        r2 = OutcomeReportRecord(
            report_id="or_2",
            delivery_id="d1",
            event="order",
            stage="outcome",
            count=20,
            reported_on=date(2026, 6, 1),
            settles_on=None,
            measurement_definition="Signed reconciliation B.",
            provenance=_prov("or_2", "outcome_report", rep=date(2026, 6, 1)),
        )
        amb = resolve_outcome_reports([r1, r2], delivery_id="d1", event="order", stage="outcome")
        self.assertEqual(amb.status, AuthorityStatus.AMBIGUOUS)
        self.assertIsNone(amb.chosen_report)

        cpo = compute_cost_per_outcome(
            spend_usd=Decimal("100"),
            outcomes=15,
            outcome_status=MetricStatus.CONFIRMED,
            authority_status=amb.status,
            source_ids=["or_1", "or_2"],
        )
        self.assertEqual(cpo.status, MetricStatus.UNAVAILABLE)
        self.assertIsNone(cpo.value)

        # Explicit replacement breaks conflict
        r2_rep = replace(r2, measurement_definition="Signed review replacing r1.")
        resolved = resolve_outcome_reports([r1, r2_rep], delivery_id="d1", event="order", stage="outcome")
        self.assertEqual(resolved.status, AuthorityStatus.RESOLVED)
        self.assertEqual(resolved.chosen_report.report_id, "or_2")

    def test_effective_window_boundaries_and_limit_conflicts(self) -> None:
        ctx = DateContext.from_request_dates(
            as_of=date(2026, 6, 5),
            decision_deadline=date(2026, 6, 10),
        )
        self.assertTrue(is_effective_for_booking(date(2026, 6, 5), ctx)[0])
        self.assertTrue(is_effective_for_booking(date(2026, 6, 10), ctx)[0])
        self.assertFalse(is_effective_for_booking(date(2026, 6, 11), ctx)[0])
        self.assertFalse(
            is_effective_for_booking(date(2026, 6, 1), ctx, effective_until=date(2026, 6, 4))[0]
        )

        lim_a = AdLimitRecord(
            limit_id="l1", scope_id="s1", ad_id="a1",
            max_spend_usd=Decimal("50"), remaining_capacity=None,
            effective_on=date(2026, 6, 5), reported_on=date(2026, 6, 5),
            reason="Signed placement clearance.", provenance=_prov("l1", "ad_limit"),
        )
        lim_b = AdLimitRecord(
            limit_id="l2", scope_id="s1", ad_id="a1",
            max_spend_usd=Decimal("75"), remaining_capacity=None,
            effective_on=date(2026, 6, 5), reported_on=date(2026, 6, 5),
            reason="Signed placement clearance.", provenance=_prov("l2", "ad_limit"),
        )
        lres = resolve_ad_limit([lim_a, lim_b], scope_id="s1", ad_id="a1", date_ctx=ctx)
        self.assertEqual(lres.status, AuthorityStatus.AMBIGUOUS)
        self.assertIsNone(lres.chosen_limit)

    def test_zero_denominator_measured_zero_null_and_pooling_incompatibilities(self) -> None:
        zero_den = SecondaryReportRecord(
            report_id="sr_zero_den", delivery_id="d1", metric="ret",
            numerator=0, denominator=0, window_days=7,
            reported_on=date(2026, 6, 5), settles_on=None, provenance=_prov("sr_zero_den", "secondary_report"),
        )
        res_zd = compute_secondary_metric(
            report=zero_den, metric_name="ret", operator=SecondaryOperator.LTE,
            limit_pct=Decimal("10"), as_of=date(2026, 6, 5),
        )
        self.assertEqual(res_zd.status, MetricStatus.UNAVAILABLE)
        self.assertIsNone(res_zd.value)
        self.assertIsNone(res_zd.meets_limit)

        meas_zero = replace(zero_den, report_id="sr_zero", denominator=20)
        res_mz = compute_secondary_metric(
            report=meas_zero, metric_name="ret", operator=SecondaryOperator.LTE,
            limit_pct=Decimal("10"), as_of=date(2026, 6, 5),
        )
        self.assertEqual(res_mz.status, MetricStatus.CONFIRMED)
        self.assertEqual(res_mz.value, Decimal("0.00"))
        self.assertTrue(res_mz.meets_limit)

        # Pooling checks: mixed units, incompatible windows, non-disjoint, and valid pooling
        d1, d2 = _deliv("d1", "60"), _deliv("d2", "40")
        ok1 = PoolingInputItem(d1, 10, MetricStatus.CONFIRMED, "order", "USD", "w1", "pop1", True, ("d1", "or1"))
        ok2 = PoolingInputItem(d2, 10, MetricStatus.CONFIRMED, "order", "USD", "w1", "pop1", True, ("d2", "or2"))
        pooled = pool_compatible_outcomes([ok1, ok2])
        self.assertEqual(pooled.status, MetricStatus.CONFIRMED)
        self.assertEqual(pooled.value, Decimal("5.00"))

        bad_unit = pool_compatible_outcomes([ok1, replace(ok2, unit="INR")])
        self.assertEqual(bad_unit.status, MetricStatus.UNAVAILABLE)
        self.assertEqual(bad_unit.note, "mixed_units")

        bad_win = pool_compatible_outcomes([ok1, replace(ok2, window_label="w2")])
        self.assertEqual(bad_win.status, MetricStatus.UNAVAILABLE)
        self.assertEqual(bad_win.note, "incompatible_windows")

        bad_overlap = pool_compatible_outcomes([ok1, replace(ok2, disjoint_roster_confirmed=False)])
        self.assertEqual(bad_overlap.status, MetricStatus.UNAVAILABLE)
        self.assertEqual(bad_overlap.note, "overlapping_or_non_disjoint_population")

    def test_rounding_ties_whole_floor_and_negative_or_nonfinite_rejection(self) -> None:
        self.assertEqual(quantize_2dp_half_even(Decimal("5.125")), Decimal("5.12"))
        self.assertEqual(quantize_2dp_half_even(Decimal("5.135")), Decimal("5.14"))

        # Floor boundaries: 3.9999 -> 3, 4.0000 -> 4
        p_just_below = project_whole_outcomes(
            reservation_usd=Decimal("100"), hist_outcomes=1, hist_spend_usd=Decimal("25.001"),
            outcome_status=MetricStatus.CONFIRMED, source_ids=["d1"],
        )
        self.assertEqual(p_just_below.value, 3)
        p_exact = project_whole_outcomes(
            reservation_usd=Decimal("100"), hist_outcomes=1, hist_spend_usd=Decimal("25"),
            outcome_status=MetricStatus.CONFIRMED, source_ids=["d1"],
        )
        self.assertEqual(p_exact.value, 4)

        with self.assertRaises(MetricComputationError):
            compute_cost_per_outcome(
                spend_usd=Decimal("-1"), outcomes=5,
                outcome_status=MetricStatus.CONFIRMED,
                authority_status=AuthorityStatus.RESOLVED, source_ids=["d1"],
            )
        with self.assertRaises(MetricComputationError):
            quantize_2dp_half_even(Decimal("Infinity"))


if __name__ == "__main__":
    unittest.main()
