"""Stage 08 end-to-end bounded orchestration, CRITIC fact-sheet validator, trace, and CSV writer tests."""

from __future__ import annotations

import csv
import dataclasses
import json
import os
import subprocess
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

from campaign_compass.config import CredentialsMissingError
from campaign_compass.contracts import (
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
from campaign_compass.media_inventory import build_media_catalog_inventory
from campaign_compass.narrative import validate_narrative_against_fact_sheet
from campaign_compass.orchestration_types import PipelineStageState
from campaign_compass.orchestrator import CampaignOrchestrator, run_selected_cases
from campaign_compass.repository import SqliteCampaignRepository
from campaign_compass.semantic_extractor import TransientProviderError
from campaign_compass.writer import OUTPUT_CSV_HEADER, CsvOutputWriter, verify_serialized_csv_structure


class _MockNarrativeTransport:
    """Controllable NarrativeTransport verifying schema repair, validation, and budget lock."""

    def __init__(self, responses: list[str] | None = None, *, fail_transient: bool = False) -> None:
        self.responses = list(responses or [])
        self.calls = 0
        self.fail_transient = fail_transient

    @property
    def provider_name(self) -> str:
        return "mock-llm"

    @property
    def model_name(self) -> str:
        return "mock-narrator-v1"

    def generate_narrative_json(self, system_prompt: str, user_prompt: str):
        self.calls += 1
        if self.fail_transient:
            raise TransientProviderError("Mock simulated rate limit / outage")
        if self.responses:
            text = self.responses.pop(0)
        else:
            text = json.dumps(
                {
                    "rationale": "Grounded narrative summary using verified fact sheet numbers.",
                    "cited_source_ids": [],
                }
            )
        return text, 210, 45, 18.5, Decimal("0.0005"), "mock_estimated"


class Stage08OrchestrationAndWriterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.repo = SqliteCampaignRepository(REPO_ROOT / "dataset")
        cls.inventory = build_media_catalog_inventory(cls.repo)
        cls.scored = {r.case_id: r for r in cls.repo.load_requests()}

    @classmethod
    def tearDownClass(cls) -> None:
        cls.repo.close()

    def test_evidence_driven_routing_and_case_id_invariance(self) -> None:
        nar_mock = _MockNarrativeTransport()
        orch = CampaignOrchestrator(
            self.repo,
            inventory=self.inventory,
            narrative_transport=nar_mock,
            allow_offline_fallback=True,
        )

        # Clean structured cost_per_outcome case (case_38) skips semantic extraction & vision
        pkt38 = self.repo.build_evidence_packet(self.scored["case_38"])
        out38 = orch.execute_case(pkt38.request, preloaded_packet=pkt38)
        self.assertFalse(out38.trace.routing.needs_semantic_extraction)
        self.assertFalse(out38.trace.routing.needs_vision_inspection)
        self.assertEqual(out38.trace.final_state, PipelineStageState.OUTPUT_VALIDATED)
        self.assertTrue(out38.evaluation.passed, out38.evaluation.issues)

        # Mutate case_id arbitrarily: routing & allocations stay identical
        mut_req = dataclasses.replace(pkt38.request, case_id="renamed_route_check")
        mut_pkt = dataclasses.replace(pkt38, request=mut_req)
        out_mut = orch.execute_case(mut_req, preloaded_packet=mut_pkt)
        self.assertEqual(out_mut.trace.routing, out38.trace.routing)
        self.assertEqual(out_mut.plan.allocations, out38.plan.allocations)

        # Incentive / test / media cases trigger evidence-based routing flags
        pkt59 = self.repo.build_evidence_packet(self.scored["case_59"])
        out59 = orch.execute_case(pkt59.request, preloaded_packet=pkt59)
        self.assertTrue(out59.trace.routing.needs_semantic_extraction)
        self.assertFalse(out59.trace.routing.needs_vision_inspection)

        pkt236 = self.repo.build_evidence_packet(self.scored["case_236"])
        out236 = orch.execute_case(pkt236.request, preloaded_packet=pkt236)
        self.assertTrue(out236.trace.routing.needs_vision_inspection)
        self.assertGreater(len(out236.plan.creative_recommendations), 0)

    def test_critic_repair_and_fallback_never_alter_decisions(self) -> None:
        # Attempt 1: bad narrative tries to invent $999 and unknown delivery_99999 -> fails CRITIC check!
        # Attempt 2 (repair): returns clean narrative citing valid fact-sheet figures!
        bad_then_good = [
            json.dumps({"rationale": "Allocate $999 to ad_67 backed by delivery_99999.", "cited_source_ids": ["delivery_99999"]}),
            json.dumps({"rationale": "Fund ad_67 on scope_329 ($145) per verified metrics.", "cited_source_ids": ["case_38", "scope_329"]}),
        ]
        nar = _MockNarrativeTransport(bad_then_good)
        orch = CampaignOrchestrator(
            self.repo,
            inventory=self.inventory,
            narrative_transport=nar,
            allow_offline_fallback=True,
            max_retries=1,
        )
        out = orch.execute_case(self.scored["case_38"])
        self.assertEqual(nar.calls, 2)
        self.assertEqual(out.trace.narrative_telemetry.retry_count, 1)
        self.assertFalse(out.trace.narrative_telemetry.fallback_used)
        self.assertTrue(out.evaluation.passed, out.evaluation.issues)
        self.assertIn("ad_67", out.plan.rationale)
        self.assertEqual(out.plan.allocations[0].allocation_usd, Decimal("145.00"))

        # Persistent outage / bad JSON falls back gracefully without fabricating spend
        outage_nar = _MockNarrativeTransport(fail_transient=True)
        orch_outage = CampaignOrchestrator(
            self.repo,
            inventory=self.inventory,
            narrative_transport=outage_nar,
            allow_offline_fallback=True,
            max_retries=1,
        )
        out_deg = orch_outage.execute_case(self.scored["case_38"])
        self.assertTrue(out_deg.trace.fallback_applied)
        self.assertEqual(out_deg.trace.final_state, PipelineStageState.DEGRADED_FALLBACK)
        self.assertTrue(out_deg.evaluation.passed, out_deg.evaluation.issues)
        self.assertEqual(out_deg.plan.allocations, out.plan.allocations)

    def test_unconfigured_without_fallback_fails_closed(self) -> None:
        orch_strict = CampaignOrchestrator(
            self.repo,
            inventory=self.inventory,
            allow_offline_fallback=False,
        )
        with self.assertRaises(CredentialsMissingError):
            orch_strict.execute_case(self.scored["case_59"])

    def test_ambiguous_authority_and_partial_window_graceful_handling(self) -> None:
        cid = "case_ambig_partial"
        req = MarketingRequest(
            case_id=cid,
            campaign_id="camp_syn8",
            question="Allocate budget cleanly.",
            as_of=date(2026, 8, 10),
            decision_deadline=date(2026, 8, 15),
            budget_usd=Decimal("100"),
            objective=ObjectiveType.COST_PER_OUTCOME,
            success_event="qualifying_order",
            secondary_metric="return_rate",
            secondary_operator=SecondaryOperator.LTE,
            secondary_limit_pct=Decimal("10"),
            provenance=Provenance(cid, "request", cid, "syn8"),
        )
        pkt = EvidencePacket(
            request=req,
            brief=CampaignBriefRecord("camp_syn8", "b.md", "Brief", "# Brief", Provenance(cid, "brief", "b", "syn8")),
            scopes=(
                CaseScopeRecord("sc_1", cid, "US", "NYC", "all", "Instagram", "feed", "mobile", "all", "en-US", "18-54", True, Decimal("100"), Provenance(cid, "scope", "sc_1", "syn8")),
            ),
            campaign_ads=(
                AdRecord("ad_1", "camp_syn8", "campaign", "Syn", "Copy A", "Buy", (), (), Provenance(cid, "ad", "ad_1", "syn8")),
                AdRecord("ad_2", "camp_syn8", "campaign", "Syn", "Copy B", "Buy", (), (), Provenance(cid, "ad", "ad_2", "syn8")),
            ),
            deliveries=(
                DeliveryRecord("d_1", "sc_1", "ad_1", cid, date(2026, 8, 1), 1000, 40, 40, None, Decimal("50"), False, Provenance(cid, "deliv", "d_1", "syn8")),
                DeliveryRecord("d_2", "sc_1", "ad_2", cid, date(2026, 8, 1), 1000, 40, 40, None, Decimal("50"), False, Provenance(cid, "deliv", "d_2", "syn8")),
            ),
            outcome_reports=(
                OutcomeReportRecord("or_a1", "d_1", "qualifying_order", "outcome", 10, date(2026, 8, 8), date(2026, 8, 8), "Signed report A.", Provenance(cid, "out", "or_a1", "syn8")),
                OutcomeReportRecord("or_a2", "d_1", "qualifying_order", "outcome", 20, date(2026, 8, 8), date(2026, 8, 8), "Signed report B.", Provenance(cid, "out", "or_a2", "syn8")),
                OutcomeReportRecord("or_p", "d_2", "qualifying_order", "outcome", 12, date(2026, 8, 9), date(2026, 8, 9), "Partial window delivery report 2026-08-01 through 2026-08-05.", Provenance(cid, "out", "or_p", "syn8")),
            ),
            secondary_reports=(
                SecondaryReportRecord("sr_1", "d_1", "return_rate", 2, 100, 7, date(2026, 8, 8), date(2026, 8, 8), Provenance(cid, "sec", "sr_1", "syn8")),
                SecondaryReportRecord("sr_2", "d_2", "return_rate", 3, 100, 7, date(2026, 8, 8), date(2026, 8, 8), Provenance(cid, "sec", "sr_2", "syn8")),
            ),
        )
        nar = _MockNarrativeTransport(
            [json.dumps({"rationale": "Leave full $100 unallocated: ad_1 has ambiguous authority and ad_2 is partial_window.", "cited_source_ids": [cid, "sc_1"]})]
        )
        orch = CampaignOrchestrator(self.repo, inventory=self.inventory, narrative_transport=nar, allow_offline_fallback=True)
        out = orch.execute_case(req, preloaded_packet=pkt)
        self.assertEqual(out.plan.allocations, ())
        self.assertEqual(out.plan.unallocated_budget_usd, Decimal("100.00"))
        statuses = {dm.ad_variant_id: dm.primary.status for dm in out.plan.decision_metrics}
        self.assertEqual(statuses["ad_1"], MetricStatus.UNAVAILABLE)
        self.assertEqual(statuses["ad_2"], MetricStatus.PARTIAL_WINDOW)
        self.assertTrue(out.evaluation.passed, out.evaluation.issues)

    def test_representative_branches_end_to_end_csv_and_trace_cli(self) -> None:
        env = os.environ.copy()
        env["CAMPAIGN_COMPASS_DISABLE_DOTENV"] = "1"
        for k in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "CAMPAIGN_COMPASS_MODEL"):
            env.pop(k, None)
        with tempfile.TemporaryDirectory() as tmp:
            out_csv = Path(tmp) / "rep_output.csv"
            trace_jsonl = Path(tmp) / "rep_trace.jsonl"
            usage_md = Path(tmp) / "usage_rep.md"
            proc = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    str(CODE_DIR / "main.py"),
                    "--representative",
                    "--allow-offline-fallback",
                    "--output",
                    str(out_csv),
                    "--trace-output",
                    str(trace_jsonl),
                    "--usage-report",
                    str(usage_md),
                ],
                cwd=str(REPO_ROOT),
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            summary = json.loads(proc.stdout)
            self.assertEqual(summary["cases_run"], 9)
            self.assertEqual(summary["passed"], 9)
            self.assertEqual(summary["failed"], 0)
            self.assertFalse(summary["credentials_configured"])
            self.assertTrue(usage_md.is_file())
            self.assertIn("Total Requests Processed | 9", usage_md.read_text(encoding="utf-8"))

            # Verify exact CSV structure, LF line endings, header order, and JSON arrays
            verify_serialized_csv_structure(out_csv)
            raw = out_csv.read_bytes()
            self.assertEqual(raw.count(b"\r\n"), 0)
            with out_csv.open("r", encoding="utf-8", newline="") as fh:
                rows = list(csv.DictReader(fh))
            self.assertEqual(len(rows), 9)
            by_cid = {r["case_id"]: r for r in rows}

            # Verify representative branches serialized properly
            self.assertEqual(json.loads(by_cid["case_470"]["allocations_json"]), [])
            self.assertEqual(by_cid["case_470"]["unallocated_budget_usd"], "135")
            self.assertTrue(json.loads(by_cid["case_50"]["comparisons_json"]))
            self.assertTrue(json.loads(by_cid["case_236"]["creative_recommendations_json"]))

            # Verify trace JSONL has sanitized telemetry without CoT or secrets
            trace_lines = [json.loads(ln) for ln in trace_jsonl.read_text(encoding="utf-8").splitlines() if ln.strip()]
            self.assertEqual(len(trace_lines), 9)
            for tr in trace_lines:
                self.assertIn("extraction_schema_version", tr)
                self.assertIn("routing", tr)
                self.assertTrue(tr["validator_passed"])
                self.assertNotIn("chain_of_thought", tr)

    def test_csv_writer_quoting_unicode_and_zero_vs_null(self) -> None:
        outputs, _ = run_selected_cases(
            dataset_dir=REPO_ROOT / "dataset",
            input_csv=REPO_ROOT / "dataset" / "marketing_requests.csv",
            output_csv=Path(tempfile.gettempdir()) / "cc_writer_check.csv",
            case_ids=("case_638",),
            allow_offline_fallback=True,
        )
        out = outputs[0]
        # Add tricky rationale with quotes, commas, and Marathi text
        tricky = dataclasses.replace(
            out.plan,
            rationale='Marathi "पार्लर" check, with comma, quotes, and zero unallocated.',
        )
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "tricky.csv"
            CsvOutputWriter().write_csv(p, [tricky])
            verify_serialized_csv_structure(p, ["case_638"])
            with p.open("r", encoding="utf-8", newline="") as fh:
                row = next(csv.DictReader(fh))
            self.assertIn('"पार्लर"', row["rationale"])
            self.assertEqual(row["unallocated_budget_usd"], "0")
        temp_chk = Path(tempfile.gettempdir()) / "cc_writer_check.csv"
        if temp_chk.is_file():
            temp_chk.unlink()

    def test_inline_source_id_ignores_schema_words_and_catches_fake_ids(self) -> None:
        nar = _MockNarrativeTransport(
            [
                json.dumps(
                    {
                        "rationale": (
                            "For case_38, ad_67 on scope_329 uses allocation_usd $145 "
                            "(not historical ad_dollar or case_id / scope_id / ad_variant_id keys)."
                        ),
                        "cited_source_ids": ["case_38", "scope_329"],
                    }
                )
            ]
        )
        orch = CampaignOrchestrator(
            self.repo,
            inventory=self.inventory,
            narrative_transport=nar,
            allow_offline_fallback=True,
            max_retries=1,
        )
        out = orch.execute_case(self.scored["case_38"])
        self.assertTrue(out.evaluation.passed, out.evaluation.issues)
        self.assertFalse(out.trace.narrative_telemetry.fallback_used)

        # Still catch fabricated digit-containing inline IDs (e.g., ad_999999)
        bad_res = validate_narrative_against_fact_sheet(
            rationale="Allocate $145 to ad_999999.",
            cited_source_ids=(),
            fact_sheet=out.fact_sheet,
        )
        self.assertFalse(bad_res.passed)
        self.assertTrue(any(i.code == "unknown_cited_source_id_in_narrative" for i in bad_res.issues))
        # And still reject JSON key strings if explicitly placed inside cited_source_ids array
        bad_cited = validate_narrative_against_fact_sheet(
            rationale="Grounded $145 summary for ad_67.",
            cited_source_ids=("scope_id",),
            fact_sheet=out.fact_sheet,
        )
        self.assertFalse(bad_cited.passed)
        self.assertTrue(any(i.code == "unknown_cited_source_id_in_narrative" for i in bad_cited.issues))

    def test_causal_negation_discipline_allows_honest_caveats_and_rejects_overclaims(self) -> None:
        orch = CampaignOrchestrator(
            self.repo,
            inventory=self.inventory,
            allow_offline_fallback=True,
        )
        out58 = orch.execute_case(self.scored["case_58"])
        # Honest negated phrasing must pass
        good_res = validate_narrative_against_fact_sheet(
            rationale="Fund ad_131 ($120). Completed comparison ab-test_58 shows causal lift cannot be established and does not prove causal lift.",
            cited_source_ids=("case_58", "ab-test_58"),
            fact_sheet=out58.fact_sheet,
        )
        self.assertTrue(good_res.passed, good_res.issues)
        # Positive unnegated causal claim must fail
        overclaim_res = validate_narrative_against_fact_sheet(
            rationale="Fund ad_131 ($120). Comparison ab-test_58 proves that video opening drove causal lift.",
            cited_source_ids=("case_58", "ab-test_58"),
            fact_sheet=out58.fact_sheet,
        )
        self.assertFalse(overclaim_res.passed)
        self.assertTrue(any(i.code == "unsupported_causal_wording_in_narrative" for i in overclaim_res.issues))


if __name__ == "__main__":
    unittest.main()
