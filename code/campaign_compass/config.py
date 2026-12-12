"""Configuration and fail-closed credential validation for Campaign Compass."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

SUPPORTED_PROVIDERS: dict[str, tuple[str, ...]] = {
    "openai": ("OPENAI_API_KEY",),
    "anthropic": ("ANTHROPIC_API_KEY",),
    "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "google": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    "openrouter": ("OPENROUTER_API_KEY",),
}

REQUIRED_DATASET_FILES: tuple[str, ...] = (
    "marketing_requests.csv",
    "sample_marketing_requests.csv",
    "sample_output.csv",
    "output.csv",
    "output_json.md",
    "ads.sqlite",
    "case_scopes.sqlite",
    "delivery_report.sqlite",
    "outcome_reports.sqlite",
    "secondary_reports.sqlite",
    "ad_limits.sqlite",
    "ab_tests.sqlite",
    "video_segment_metrics.sqlite",
)

REQUIRED_DATASET_DIRS: tuple[str, ...] = (
    "campaign_briefs",
    "media",
)


class ConfigurationError(RuntimeError):
    """Raised when configuration or required paths are invalid."""


class CredentialsMissingError(ConfigurationError):
    """Raised when a model-backed run lacks required provider credentials."""


@dataclass(frozen=True)
class AppConfig:
    """Resolved runtime paths and non-secret model configuration."""

    repo_root: Path
    dataset_dir: Path
    input_csv: Path
    output_csv: Path
    config_file: Path | None
    provider: str
    model_name: str

    def provider_env_vars(self) -> tuple[str, ...]:
        """Return environment variable names recognized for the active provider."""
        return SUPPORTED_PROVIDERS.get(self.provider.lower(), ())

    def has_credentials(self) -> bool:
        """Return True iff at least one recognized credential env var is non-empty."""
        for env_name in self.provider_env_vars():
            if os.environ.get(env_name, "").strip():
                return True
        return False

    def require_credentials(self) -> None:
        """Fail closed if model credentials or model name are missing."""
        env_names = self.provider_env_vars()
        if not env_names:
            supported = ", ".join(sorted(SUPPORTED_PROVIDERS))
            raise CredentialsMissingError(
                f"Unsupported provider {self.provider!r}. Supported providers: {supported}."
            )
        if not self.model_name.strip():
            raise CredentialsMissingError(
                "Model name is empty. Set CAMPAIGN_COMPASS_MODEL or provide --config."
            )
        if not self.has_credentials():
            names = " or ".join(env_names)
            raise CredentialsMissingError(
                f"Missing credentials for provider {self.provider!r}: set {names} in the environment."
            )

    def validate_dataset_layout(self) -> list[str]:
        """Verify required dataset inputs exist without mutating any files."""
        missing: list[str] = []
        if not self.dataset_dir.is_dir():
            return [f"Missing dataset directory: {self.dataset_dir}"]
        for rel in REQUIRED_DATASET_FILES:
            if not (self.dataset_dir / rel).is_file():
                missing.append(f"Missing dataset file: {rel}")
        for rel in REQUIRED_DATASET_DIRS:
            if not (self.dataset_dir / rel).is_dir():
                missing.append(f"Missing dataset directory: {rel}")
        if not self.input_csv.is_file():
            missing.append(f"Missing input CSV: {self.input_csv}")
        return missing

    def redacted_summary(self) -> dict[str, object]:
        """Return a safe, secret-free diagnostic snapshot for CLI --info/--validate-config."""
        return {
            "repo_root": str(self.repo_root),
            "dataset_dir": str(self.dataset_dir),
            "input_csv": str(self.input_csv),
            "output_csv": str(self.output_csv),
            "config_file": str(self.config_file) if self.config_file else None,
            "provider": self.provider,
            "model_name": self.model_name or None,
            "credentials_configured": self.has_credentials(),
            "recognized_env_vars": list(self.provider_env_vars()),
        }


def default_repo_root() -> Path:
    """Resolve the solution root from checkout (`code/`) or standalone extracted ZIP."""
    p2 = Path(__file__).resolve().parents[2]
    if (p2 / "dataset").is_dir():
        return p2
    p1 = Path(__file__).resolve().parents[1]
    if (p1 / "dataset").is_dir():
        return p1
    cwd = Path.cwd().resolve()
    if (cwd / "dataset").is_dir():
        return cwd
    return p2


def _load_json_config(config_path: Path) -> dict[str, str]:
    if not config_path.is_file():
        raise ConfigurationError(f"Config file not found: {config_path}")
    try:
        raw = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigurationError(f"Failed to parse JSON config {config_path}: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigurationError(f"Config file {config_path} must contain a JSON object.")
    forbidden = [k for k in raw if "key" in k.lower() or "secret" in k.lower() or "token" in k.lower()]
    if forbidden:
        raise ConfigurationError(
            f"Config file must not store secrets ({', '.join(forbidden)}); use environment variables."
        )
    return {str(k): str(v) for k, v in raw.items() if v is not None}


def _resolve_config_path(raw_path: str, base_dir: Path) -> Path:
    candidate = Path(raw_path)
    if candidate.is_absolute():
        return candidate.resolve()
    return (base_dir / candidate).resolve()


def load_config(
    *,
    repo_root: Path | None = None,
    dataset_dir: Path | None = None,
    input_csv: Path | None = None,
    output_csv: Path | None = None,
    config_file: Path | None = None,
) -> AppConfig:
    """Build AppConfig from defaults, optional non-secret JSON config, and env vars."""
    root = (repo_root or default_repo_root()).resolve()
    file_values = _load_json_config(config_file.resolve()) if config_file else {}

    resolved_dataset = (
        dataset_dir.resolve()
        if dataset_dir
        else (_resolve_config_path(file_values["dataset_dir"], root) if "dataset_dir" in file_values else (root / "dataset").resolve())
    )
    resolved_input = (
        input_csv.resolve()
        if input_csv
        else (_resolve_config_path(file_values["input_csv"], root) if "input_csv" in file_values else (resolved_dataset / "marketing_requests.csv").resolve())
    )
    resolved_output = (
        output_csv.resolve()
        if output_csv
        else (_resolve_config_path(file_values["output_csv"], root) if "output_csv" in file_values else (root / "output.csv").resolve())
    )

    provider = os.environ.get("CAMPAIGN_COMPASS_PROVIDER", file_values.get("provider", "openai")).strip()
    model_name = os.environ.get("CAMPAIGN_COMPASS_MODEL", file_values.get("model_name", "")).strip()

    return AppConfig(
        repo_root=root,
        dataset_dir=resolved_dataset,
        input_csv=resolved_input,
        output_csv=resolved_output,
        config_file=config_file.resolve() if config_file else None,
        provider=provider,
        model_name=model_name,
    )
