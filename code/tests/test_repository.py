"""Stage 02 repository, join, provenance, immutability, and security boundary tests."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CODE_DIR = REPO_ROOT / "code"
DATASET_DIR = REPO_ROOT / "dataset"
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from campaign_compass.audit import audit_dataset
from campaign_compass.contracts import ObjectiveType
from campaign_compass.repository import (
    CrossCaseAccessError,
    DataIntegrityError,
    PathSecurityError,
    SqliteCampaignRepository,
    resolve_safe_media_path,
)


def _create_minimal_sqlite(db_path: Path, sql: str) -> None:
    db_path.unlink(missing_ok=True)
    conn = sqlite3.connect(str(db_path))
    try:
        conn.executescript(sql)
        conn.commit()
    finally:
        conn.close()


def _create_synthetic_dataset(root: Path) -> None:
    (root / "campaign_briefs").mkdir(parents=True, exist_ok=True)
    (root / "media" / "brand").mkdir(parents=True, exist_ok=True)
    (root / "media" / "brand" / "img.jpg").write_bytes(b"\xff\xd8\xff\xd9")

    (root / "campaign_briefs" / "test.md").write_text(
        "# Test Brief\n\n- **Campaign ID** `campaign_01`\n", encoding="utf-8"
    )
    header = (
        "case_id,campaign_id,question,as_of,decision_deadline,budget_usd,"
        "objective,success_event,outcome_value_usd,incentive_cost_usd,"
        "secondary_metric,secondary_operator,secondary_limit_pct\n"
    )
    rows = (
        "case_01,campaign_01,Which ad?,2026-06-05,2026-06-07,100,"
        "cost_per_outcome,order,,,return_rate,<=,10\n"
        "case_02,campaign_01,Which ad?,2026-06-05,2026-06-07,100,"
        "cost_per_outcome,order,,,return_rate,<=,10\n"
    )
    (root / "marketing_requests.csv").write_text(header + rows, encoding="utf-8")

    _create_minimal_sqlite(
        root / "case_scopes.sqlite",
        """
        CREATE TABLE case_scopes (
            scope_id TEXT, case_id TEXT, country TEXT, region TEXT, audience TEXT,
            platform TEXT, channel TEXT, device TEXT, os TEXT, language TEXT,
            age_band TEXT, eligible INTEGER, max_spend_usd REAL
        );
        INSERT INTO case_scopes VALUES
            ('scope_1','case_01','US','Boston','a','FB','feed','mobile','iOS','en','18+',1,50.0),
            ('scope_2','case_02','US','Seattle','a','FB','feed','mobile','iOS','en','18+',1,50.0);
        """,
    )
    _create_minimal_sqlite(
        root / "ads.sqlite",
        """
        CREATE TABLE ads (
            ad_id TEXT, campaign_id TEXT, ad_copy TEXT, cta TEXT,
            media_path TEXT, ad_source TEXT, brand TEXT
        );
        INSERT INTO ads VALUES
            ('ad_1','campaign_01','hello','Buy','media/brand/img.jpg','campaign','TestBrand');
        """,
    )
    _create_minimal_sqlite(
        root / "delivery_report.sqlite",
        """
        CREATE TABLE delivery_report (
            delivery_id TEXT, scope_id TEXT, delivery_date TEXT,
            impressions INTEGER, clicks INTEGER, interactions INTEGER,
            video_starts INTEGER, spend_usd REAL, ad_id TEXT
        );
        INSERT INTO delivery_report VALUES
            ('del_1','scope_1','2026-06-01',1000,20,25,NULL,40.0,'ad_1'),
            ('del_2','scope_2','2026-06-01',1000,20,25,NULL,40.0,'ad_1');
        """,
    )
    _create_minimal_sqlite(
        root / "outcome_reports.sqlite",
        """
        CREATE TABLE outcome_reports (
            report_id TEXT, delivery_id TEXT, event TEXT, stage TEXT,
            count INTEGER, reported_on TEXT, settles_on TEXT, measurement_definition TEXT
        );
        INSERT INTO outcome_reports VALUES
            ('or_1','del_1','order','outcome',5,'2026-06-04',NULL,NULL),
            ('or_2','del_2','order','outcome',0,'2026-06-04',NULL,NULL);
        """,
    )
    _create_minimal_sqlite(
        root / "secondary_reports.sqlite",
        """
        CREATE TABLE secondary_reports (
            report_id TEXT, delivery_id TEXT, metric TEXT, numerator INTEGER,
            denominator INTEGER, window_days INTEGER, reported_on TEXT, settles_on TEXT
        );
        INSERT INTO secondary_reports VALUES
            ('sr_1','del_1','return_rate',NULL,20,7,'2026-06-05','2026-06-08');
        """,
    )
    _create_minimal_sqlite(
        root / "ad_limits.sqlite",
        """
        CREATE TABLE ad_limits (
            limit_id TEXT, scope_id TEXT, ad_id TEXT, max_spend_usd REAL,
            remaining_capacity INTEGER, effective_on TEXT, reported_on TEXT, reason TEXT
        );
        """,
    )
    _create_minimal_sqlite(
        root / "ab_tests.sqlite",
        """
        CREATE TABLE ab_tests (
            comparison_id TEXT, arm_id TEXT, delivery_id TEXT,
            assignment_method TEXT, changed_element TEXT, held_fixed TEXT, reported_on TEXT
        );
        """,
    )
    _create_minimal_sqlite(
        root / "video_segment_metrics.sqlite",
        """
        CREATE TABLE video_segment_metrics (
            segment_report_id TEXT, delivery_id TEXT, segment_start_ms INTEGER,
            segment_end_ms INTEGER, playbacks_at_start INTEGER, playbacks_at_end INTEGER,
            cta_clicks INTEGER, reported_on TEXT
        );
        """,
    )


class RepositoryOfficialDatasetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.repo = SqliteCampaignRepository(DATASET_DIR)
        cls.scored = {r.case_id: r for r in cls.repo.load_requests(DATASET_DIR / "marketing_requests.csv")}
        cls.samples = {
            r.case_id: r for r in cls.repo.load_requests(DATASET_DIR / "sample_marketing_requests.csv")
        }

    @classmethod
    def tearDownClass(cls) -> None:
        cls.repo.close()

    def test_audit_counts_and_sqlite_immutability(self) -> None:
        report = audit_dataset(DATASET_DIR)
        self.assertTrue(report["immutability"]["hashes_unchanged"])
        self.assertEqual(report["inventory"]["total_files"], 131)
        self.assertEqual(report["inventory"]["missing_documented_items"], [])
        self.assertEqual(report["inventory"]["extra_top_level_items"], [])
        self.assertEqual(report["inventory"]["empty_files"], [])
        self.assertEqual(report["csv"]["scored_count"], 500)
        self.assertEqual(report["csv"]["sample_count"], 37)
        self.assertEqual(report["csv"]["scored_sample_overlap"], 0)
        self.assertTrue(report["csv"]["output_template_header_matches"])
        self.assertEqual(report["campaign_briefs"]["file_count"], 30)
        self.assertEqual(report["campaign_briefs"]["distinct_mapped_campaigns"], 30)
        self.assertEqual(report["media"]["file_count"], 88)
        self.assertEqual(report["media"]["broken_catalog_references"], [])

    def test_cli_audit_data_succeeds_without_credentials(self) -> None:
        env = os.environ.copy()
        for var in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
            env.pop(var, None)
        proc = subprocess.run(
            [sys.executable, "-B", str(CODE_DIR / "main.py"), "--audit-data"],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["immutability"]["hashes_unchanged"])
        self.assertEqual(payload["csv"]["scored_count"], 500)

    def test_sample_case_01_packet_and_pending_vs_zero_preservation(self) -> None:
        packet = self.repo.build_evidence_packet(self.samples["case_01"])
        self.assertEqual(packet.brief.campaign_id, "campaign_03")
        self.assertEqual(len(packet.ab_tests), 1)
        self.assertEqual(packet.ab_tests[0].comparison_id, "ab-test_01")
        self.assertEqual(len(packet.ab_tests[0].arms), 2)
        sr_by_id = {r.report_id: r for r in packet.secondary_reports}
        # Pending report numerator must remain None; post-cutoff report must still load as raw evidence
        self.assertIsNone(sr_by_id["secondary-report_04"].numerator)
        self.assertEqual(sr_by_id["secondary-report_05"].numerator, 0)
        self.assertTrue(len(packet.video_segment_metrics) > 0)

    def test_hard_cases_incentive_peer_multidelivery_and_zero_vs_null(self) -> None:
        # case_59: incentive request with blank outcome_value_usd and 3 ad_limits rows
        req59 = self.scored["case_59"]
        self.assertEqual(req59.objective, ObjectiveType.NET_VALUE)
        self.assertIsNone(req59.outcome_value_usd)
        self.assertEqual(req59.incentive_cost_usd, Decimal("0.55"))
        pkt59 = self.repo.build_evidence_packet(req59)
        self.assertEqual(len(pkt59.ad_limits), 3)
        self.assertIn("ad-limit_738", pkt59.provenance_index)

        # case_68: peer ad & delivery linkage (delivery_1977)
        pkt68 = self.repo.build_evidence_packet(self.scored["case_68"])
        self.assertIn("delivery_1977", {d.delivery_id for d in pkt68.peer_deliveries})
        self.assertTrue(all(s.case_id is None for s in pkt68.peer_scopes))

        # case_412: duplicate (scope_id, ad_id) deliveries + multi-delivery A/B arm
        pkt412 = self.repo.build_evidence_packet(self.scored["case_412"])
        self.assertEqual(len(pkt412.duplicate_delivery_scope_ads), 1)
        dup = pkt412.duplicate_delivery_scope_ads[0]
        self.assertEqual((dup.scope_id, dup.ad_id), ("scope_135", "ad_146"))
        self.assertEqual(dup.delivery_ids, ("delivery_536", "delivery_537"))
        arm_map_412 = {a.arm_id: a for a in pkt412.ab_tests[0].arms}
        self.assertEqual(arm_map_412["arm_02"].delivery_ids, ("delivery_536", "delivery_537"))

        # case_219: non-poolable multi-delivery A/B arm (delivery_540, delivery_541)
        pkt219 = self.repo.build_evidence_packet(self.scored["case_219"])
        arm_map_219 = {a.arm_id: a for a in pkt219.ab_tests[0].arms}
        self.assertEqual(arm_map_219["arm_02"].delivery_ids, ("delivery_540", "delivery_541"))

        # case_161: scope with 0 deliveries
        pkt161 = self.repo.build_evidence_packet(self.scored["case_161"])
        self.assertIn("scope_210", {s.scope_id for s in pkt161.scopes})

        # Carousel media newline split & path validity
        all_ads = {a.ad_id: a for a in pkt59.campaign_ads}
        self.assertEqual(len(all_ads["ad_104"].media_refs), 3)
        self.assertTrue(all(ref.valid_under_media_root and ref.exists for ref in all_ads["ad_104"].media_refs))

        # delivery_1010 has outcome-report_2082 count=None and outcome-report_2083 count=0
        case_for_1010 = next(
            r for r in self.scored.values()
            if any(d.delivery_id == "delivery_1010" for d in self.repo.get_deliveries(r))
        )
        or_1010 = {
            r.report_id: r
            for r in self.repo.get_outcome_reports(case_for_1010, ["delivery_1010"])
        }
        self.assertIsNone(or_1010["outcome-report_2082"].count)
        self.assertEqual(or_1010["outcome-report_2083"].count, 0)

    def test_no_cross_case_leakage_across_all_537_requests(self) -> None:
        for req in tuple(self.scored.values()) + tuple(self.samples.values()):
            pkt = self.repo.build_evidence_packet(req)
            scope_ids = {s.scope_id for s in pkt.scopes}
            self.assertTrue(all(s.case_id == req.case_id for s in pkt.scopes))
            self.assertTrue(all(d.case_id == req.case_id and d.scope_id in scope_ids for d in pkt.deliveries))
            self.assertTrue(all(lim.scope_id in scope_ids for lim in pkt.ad_limits))
            deliv_ids = {d.delivery_id for d in pkt.deliveries}
            for grp in pkt.ab_tests:
                for arm in grp.arms:
                    self.assertTrue(set(arm.delivery_ids).issubset(deliv_ids))

    def test_sqlite_connections_are_read_only(self) -> None:
        conn = self.repo._connect_ro("ads.sqlite")
        try:
            with self.assertRaises(sqlite3.OperationalError):
                conn.execute("CREATE TABLE hack (x TEXT)")
        finally:
            conn.close()


class RepositorySyntheticFailureAndSecurityTests(unittest.TestCase):
    def test_cross_case_and_sql_injection_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ds = Path(tmp)
            _create_synthetic_dataset(ds)
            with SqliteCampaignRepository(ds) as repo:
                reqs = {r.case_id: r for r in repo.load_requests(ds / "marketing_requests.csv")}

                # Requesting case_02's delivery under case_01 context must fail
                with self.assertRaises(CrossCaseAccessError):
                    repo.get_outcome_reports(reqs["case_01"], ["del_2"])

                # Injection strings in delivery_id or case_id must be rejected before SQL execution
                with self.assertRaises(DataIntegrityError):
                    repo.get_outcome_reports(reqs["case_01"], ["del_1' OR '1'='1"])

    def test_duplicate_case_id_bad_date_bad_decimal_and_empty_csv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ds = Path(tmp)
            _create_synthetic_dataset(ds)
            with SqliteCampaignRepository(ds) as repo:
                dup_csv = ds / "dup.csv"
                base = (ds / "marketing_requests.csv").read_text(encoding="utf-8").splitlines()
                dup_csv.write_text("\n".join([base[0], base[1], base[1]]) + "\n", encoding="utf-8")
                with self.assertRaises(DataIntegrityError):
                    repo.load_requests(dup_csv)

                bad_date = ds / "bad_date.csv"
                bad_date.write_text(base[0] + "\n" + base[1].replace("2026-06-05", "2026-02-30") + "\n", encoding="utf-8")
                with self.assertRaises(DataIntegrityError):
                    repo.load_requests(bad_date)

                bad_num = ds / "bad_num.csv"
                bad_num.write_text(base[0] + "\n" + base[1].replace(",100,", ",NaN,") + "\n", encoding="utf-8")
                with self.assertRaises(DataIntegrityError):
                    repo.load_requests(bad_num)

                empty_csv = ds / "empty.csv"
                empty_csv.write_text(base[0] + "\n", encoding="utf-8")
                with self.assertRaises(DataIntegrityError):
                    repo.load_requests(empty_csv)

    def test_missing_table_or_column_detected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ds = Path(tmp)
            _create_synthetic_dataset(ds)
            _create_minimal_sqlite(ds / "ab_tests.sqlite", "CREATE TABLE wrong_table (x TEXT);")
            with self.assertRaises(DataIntegrityError):
                SqliteCampaignRepository(ds)

        with tempfile.TemporaryDirectory() as tmp:
            ds = Path(tmp)
            _create_synthetic_dataset(ds)
            _create_minimal_sqlite(
                ds / "ab_tests.sqlite",
                "CREATE TABLE ab_tests (comparison_id TEXT, arm_id TEXT);",
            )
            with self.assertRaises(DataIntegrityError):
                SqliteCampaignRepository(ds)

    def test_path_traversal_and_symlink_escape_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ds = Path(tmp)
            _create_synthetic_dataset(ds)
            outside = ds / "secret.txt"
            outside.write_text("do-not-read", encoding="utf-8")

            for bad_path in (
                "../../secret.txt",
                "media/../secret.txt",
                "/etc/passwd",
                "C:\\secret.txt",
                "https://example.com/a.jpg",
                "",
            ):
                with self.assertRaises(PathSecurityError):
                    resolve_safe_media_path(ds, bad_path)

            # Symlink test (skip only if OS privileges deny symlink creation)
            sym = ds / "media" / "brand" / "escape.jpg"
            try:
                os.symlink(outside, sym)
            except OSError:
                self.skipTest("OS privilege does not allow symlink creation in test temp dir")
            with self.assertRaises(PathSecurityError):
                resolve_safe_media_path(ds, "media/brand/escape.jpg")

    def test_hostile_ad_media_path_marked_invalid_safely(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ds = Path(tmp)
            _create_synthetic_dataset(ds)
            _create_minimal_sqlite(
                ds / "ads.sqlite",
                """
                CREATE TABLE ads (
                    ad_id TEXT, campaign_id TEXT, ad_copy TEXT, cta TEXT,
                    media_path TEXT, ad_source TEXT, brand TEXT
                );
                INSERT INTO ads VALUES
                    ('ad_1','campaign_01','hello','Buy','media/../../secret.txt','campaign','TestBrand');
                """,
            )
            with SqliteCampaignRepository(ds) as repo:
                reqs = repo.load_requests(ds / "marketing_requests.csv")
                camp_ads, _ = repo.get_campaign_ads(reqs[0])
                ref = camp_ads[0].media_refs[0]
                self.assertFalse(ref.valid_under_media_root)
                self.assertIsNone(ref.resolved_path)
                self.assertFalse(ref.exists)


if __name__ == "__main__":
    unittest.main()
