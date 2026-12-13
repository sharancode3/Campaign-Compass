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
        env["CAMPAIGN_COMPASS_DISABLE_DOTENV"] = "1"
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
        env["CAMPAIGN_COMPASS_DISABLE_DOTENV"] = "1"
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
            cfg = load_config(repo_root=REPO_ROOT, load_dotenv=False)
            with self.assertRaises(CredentialsMissingError):
                cfg.require_credentials()
        finally:
            if old is not None:
                os.environ["OPENAI_API_KEY"] = old

    def test_dotenv_autoload_placeholder_skip_shell_precedence_and_provider_enforcement(self) -> None:
        saved = {
            k: os.environ.pop(k, None)
            for k in (
                "OPENAI_API_KEY",
                "OPENAI_BASE_URL",
                "CAMPAIGN_COMPASS_PROVIDER",
                "CAMPAIGN_COMPASS_MODEL",
                "CAMPAIGN_COMPASS_DISABLE_DOTENV",
            )
        }
        try:
            with tempfile.TemporaryDirectory() as tmp:
                tmp_root = Path(tmp)
                (tmp_root / ".env").write_text(
                    'CAMPAIGN_COMPASS_PROVIDER=openai\n'
                    'CAMPAIGN_COMPASS_MODEL="gpt-4o-mini"\n'
                    'OPENAI_API_KEY=replace-with-your-openai-api-key\n',
                    encoding="utf-8",
                )
                cfg = load_config(repo_root=tmp_root)
                self.assertEqual(cfg.model_name, "gpt-4o-mini")
                self.assertFalse(cfg.has_credentials())  # placeholder skipped

                # Add real-shaped key in .env and verify shell precedence
                fake_dot_key = "sk-" + "dotenvtestkey1234567890"
                fake_shell_key = "sk-" + "shelloverridekey1234567"
                (tmp_root / ".env").write_text(
                    f"CAMPAIGN_COMPASS_PROVIDER=openai\nCAMPAIGN_COMPASS_MODEL=gpt-4o-mini\nOPENAI_API_KEY='{fake_dot_key}'\n",
                    encoding="utf-8",
                )
                cfg2 = load_config(repo_root=tmp_root)
                self.assertTrue(cfg2.has_credentials())
                self.assertEqual(os.environ.get("OPENAI_API_KEY"), fake_dot_key)

                # Shell takes priority over .env
                os.environ["OPENAI_API_KEY"] = fake_shell_key
                load_config(repo_root=tmp_root)
                self.assertEqual(os.environ.get("OPENAI_API_KEY"), fake_shell_key)

                # Unimplemented provider fails closed
                os.environ["CAMPAIGN_COMPASS_PROVIDER"] = "anthropic"
                cfg_bad_prov = load_config(repo_root=tmp_root, load_dotenv=False)
                with self.assertRaises(CredentialsMissingError):
                    cfg_bad_prov.require_credentials()

                # Local Ollama OpenAI-compatible base_url autoloaded from .env
                (tmp_root / ".env").write_text(
                    "CAMPAIGN_COMPASS_PROVIDER=openai\n"
                    "CAMPAIGN_COMPASS_MODEL=gemma3:4b\n"
                    "OPENAI_API_KEY=ollama\n"
                    "OPENAI_BASE_URL=http://localhost:11434/v1\n",
                    encoding="utf-8",
                )
                for k in ("OPENAI_API_KEY", "CAMPAIGN_COMPASS_PROVIDER", "CAMPAIGN_COMPASS_MODEL", "OPENAI_BASE_URL"):
                    os.environ.pop(k, None)
                cfg_ollama = load_config(repo_root=tmp_root)
                self.assertEqual(cfg_ollama.base_url, "http://localhost:11434/v1")
                self.assertTrue(cfg_ollama.is_local_openai_compatible_endpoint())
                self.assertEqual(cfg_ollama.effective_transport_provider_label(), "ollama_openai_compatible")
                os.environ.pop("OPENAI_BASE_URL", None)
        finally:
            for k, v in saved.items():
                os.environ.pop(k, None)
                if v is not None:
                    os.environ[k] = v

    def test_check_model_fails_closed_without_credentials(self) -> None:
        env = os.environ.copy()
        env["CAMPAIGN_COMPASS_DISABLE_DOTENV"] = "1"
        env.pop("OPENAI_API_KEY", None)
        proc = subprocess.run(
            [sys.executable, "-B", str(CODE_DIR / "main.py"), "--check-model"],
            cwd=str(REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("Model check failed", proc.stderr)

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
