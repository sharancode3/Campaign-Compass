"""Stage 01 foundation tests (no network, no dataset mutation)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CODE_DIR = REPO_ROOT / "code"
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from campaign_compass.config import ConfigurationError, CredentialsMissingError, load_config
from campaign_compass.writer import OUTPUT_CSV_HEADER


class FoundationTests(unittest.TestCase):
    def test_output_header_matches_starter_template(self) -> None:
        template = REPO_ROOT / "dataset" / "output.csv"
        header = template.read_text(encoding="utf-8").splitlines()[0].strip()
        self.assertEqual(OUTPUT_CSV_HEADER, header)

    def test_cli_help_and_validate_config_without_credentials(self) -> None:
        env = os.environ.copy()
        for var in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENROUTER_API_KEY"):
            env.pop(var, None)

        help_proc = subprocess.run(
            [sys.executable, "-B", str(CODE_DIR / "main.py"), "--help"],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(help_proc.returncode, 0, help_proc.stderr)
        self.assertIn("campaign-compass", help_proc.stdout)

        val_proc = subprocess.run(
            [sys.executable, "-B", str(CODE_DIR / "main.py"), "--validate-config"],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(val_proc.returncode, 0, val_proc.stderr)
        payload = json.loads(val_proc.stdout)
        self.assertTrue(payload["dataset_valid"])
        self.assertTrue(payload["output_template_matches"])
        self.assertFalse(payload["config"]["credentials_configured"])

    def test_cli_run_fails_closed_without_credentials_and_writes_no_output(self) -> None:
        env = os.environ.copy()
        for var in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENROUTER_API_KEY"):
            env.pop(var, None)

        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "output.csv"
            proc = subprocess.run(
                [sys.executable, "-B", str(CODE_DIR / "main.py"), "--output", str(out_path)],
                cwd=str(REPO_ROOT),
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("Fail-closed", proc.stderr)
            self.assertFalse(out_path.exists())

    def test_json_config_rejects_embedded_secrets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "bad.json"
            cfg_path.write_text(json.dumps({"api_key": "secret"}), encoding="utf-8")
            with self.assertRaises(ConfigurationError):
                load_config(config_file=cfg_path)

    def test_require_credentials_fails_closed(self) -> None:
        old = os.environ.pop("OPENAI_API_KEY", None)
        try:
            cfg = load_config(repo_root=REPO_ROOT)
            with self.assertRaises(CredentialsMissingError):
                cfg.require_credentials()
        finally:
            if old is not None:
                os.environ["OPENAI_API_KEY"] = old

    def test_example_json_config_loads_and_validates(self) -> None:
        cfg_path = CODE_DIR / "config.example.json"
        val_proc = subprocess.run(
            [sys.executable, "-B", str(CODE_DIR / "main.py"), "--config", str(cfg_path), "--validate-config"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(val_proc.returncode, 0, val_proc.stderr)
        payload = json.loads(val_proc.stdout)
        self.assertTrue(payload["dataset_valid"])
        self.assertEqual(payload["config"]["provider"], "openai")

    def test_evaluator_cli_help_and_info(self) -> None:
        for flag in ("--help", "--info"):
            proc = subprocess.run(
                [sys.executable, "-B", str(CODE_DIR / "evaluation" / "main.py"), flag],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
