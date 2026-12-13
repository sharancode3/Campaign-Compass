"""Bounded model transport, retry/error handling, and observable telemetry."""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Any, Protocol

from .config import AppConfig, CredentialsMissingError, is_local_base_url
from .contracts import EvidencePacket, SemanticInterpretation, SemanticIssue
from .semantic_cache import SemanticExtractionCache
from .semantic_schemas import (
    SCHEMA_VERSION,
    CallTelemetry,
    CaseSemanticExtraction,
    SchemaValidationError,
    SemanticIssueCode,
    SemanticIssueRecord,
    parse_extraction_payload,
)
from .semantic_security import (
    PROMPT_VERSION,
    build_delimited_extraction_prompt,
    validate_extraction_against_packet,
)


class TransientProviderError(RuntimeError):
    """Retriable transport/rate-limit/schema-parse error."""


class FatalProviderError(RuntimeError):
    """Non-retriable provider configuration or authentication error."""


@dataclass(frozen=True)
class TransportResponse:
    raw_text: str
    input_tokens: int | None
    output_tokens: int | None
    latency_ms: float | None
    estimated_cost_usd: Decimal | None
    cost_status: str


class ModelTransport(Protocol):
    """Narrow interface for structured JSON model extraction calls."""

    @property
    def provider_name(self) -> str: ...

    @property
    def model_name(self) -> str: ...

    def extract_json(self, system_prompt: str, user_prompt: str) -> TransportResponse: ...


class UnconfiguredTransport:
    """Fail-closed transport used when no live API credentials are present."""

    def __init__(self, provider: str = "unconfigured", model_name: str = "unavailable") -> None:
        self._provider = provider
        self._model_name = model_name

    @property
    def provider_name(self) -> str:
        return self._provider

    @property
    def model_name(self) -> str:
        return self._model_name

    def extract_json(self, system_prompt: str, user_prompt: str) -> TransportResponse:
        raise CredentialsMissingError(
            f"No live credentials configured for provider={self._provider!r}, model={self._model_name!r}."
        )


_SECRET_REDACT_RE = re.compile(r"sk-[A-Za-z0-9\-_]{10,}")

# Standard non-cached token pricing (USD per 1,000,000 tokens) from published OpenAI docs.
OPENAI_PRICING_PER_1M: tuple[tuple[str, tuple[Decimal, Decimal]], ...] = (
    ("gpt-5-nano", (Decimal("0.05"), Decimal("0.40"))),
    ("gpt-5-mini", (Decimal("0.25"), Decimal("2.00"))),
    ("gpt-4o-mini", (Decimal("0.15"), Decimal("0.60"))),
    ("gpt-4o", (Decimal("2.50"), Decimal("10.00"))),
    ("gpt-4.1-mini", (Decimal("0.40"), Decimal("1.60"))),
    ("gpt-4.1", (Decimal("2.00"), Decimal("8.00"))),
)
_ONE_MILLION = Decimal("1000000")


def estimate_openai_cost_usd(
    model_name: str,
    input_tokens: int | None,
    output_tokens: int | None,
    *,
    base_url: str | None = None,
) -> tuple[Decimal | None, str]:
    """Compute estimated USD cost when token counts and endpoint pricing are known."""
    if is_local_base_url(base_url):
        return Decimal("0"), "local_endpoint_zero_cost"
    if input_tokens is None or output_tokens is None:
        return None, "token_counts_unavailable"
    low = model_name.strip().lower()
    for prefix, (in_rate, out_rate) in OPENAI_PRICING_PER_1M:
        if low == prefix or low.startswith(prefix + "-"):
            cost = (
                (Decimal(input_tokens) * in_rate) + (Decimal(output_tokens) * out_rate)
            ) / _ONE_MILLION
            return cost, "estimated_published_rates"
    return None, "pricing_table_not_configured"


def _supports_temperature_zero(model_name: str) -> bool:
    return not model_name.strip().lower().startswith(("gpt-5", "o1", "o3", "o4"))


def _strip_json_code_fence(raw_text: str) -> str:
    txt = raw_text.strip()
    if txt.startswith("```"):
        lines = txt.splitlines()
        if len(lines) >= 3 and lines[-1].strip() == "```":
            return "\n".join(lines[1:-1]).strip()
    return txt


def extract_json_object_text(raw_text: str) -> str:
    """Strip markdown code fences and recover outer JSON object bounds when wrapped in prose."""
    cleaned = _strip_json_code_fence(raw_text)
    if cleaned.startswith("{"):
        return cleaned
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        return cleaned[start : end + 1]
    return cleaned


def _sanitize_error_message(exc: Exception) -> str:
    return _SECRET_REDACT_RE.sub("[REDACTED_KEY]", str(exc))[:240]


def verify_openai_model_json_compatibility(config: AppConfig) -> dict[str, Any]:
    """Check live model retrieval and JSON response_format compatibility via a tiny 1-token ping."""
    config.require_credentials()
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    base_url = config.base_url or os.environ.get("OPENAI_BASE_URL", "").strip() or None
    try:
        import openai  # type: ignore[import-not-found]
    except ImportError as exc:
        raise FatalProviderError("openai package is not installed.") from exc

    client = openai.OpenAI(api_key=api_key, base_url=base_url, timeout=90.0)
    try:
        try:
            model_info = client.models.retrieve(config.model_name)
            retrieved_id = getattr(model_info, "id", config.model_name)
        except Exception:
            listed = [m.id for m in client.models.list().data]
            if config.model_name not in listed:
                raise FatalProviderError(
                    f"Model {config.model_name!r} not found at endpoint {base_url or 'api.openai.com'}; available={listed[:10]}"
                )
            retrieved_id = config.model_name
    except FatalProviderError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise FatalProviderError(
            f"Model lookup failed for {config.model_name!r} ({type(exc).__name__}): {_sanitize_error_message(exc)}"
        ) from exc

    t0 = time.perf_counter()
    kwargs: dict[str, Any] = {
        "model": config.model_name,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": "Return compact valid JSON object only."},
            {"role": "user", "content": 'Respond with {"ok": true}'},
        ],
    }
    if _supports_temperature_zero(config.model_name):
        kwargs["temperature"] = 0
    try:
        resp = client.chat.completions.create(**kwargs)
        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        content = _strip_json_code_fence(resp.choices[0].message.content or "{}")
        parsed = json.loads(content)
    except Exception as exc:  # noqa: BLE001
        raise FatalProviderError(
            f"JSON-mode probe failed for {config.model_name!r} ({type(exc).__name__}): {_sanitize_error_message(exc)}"
        ) from exc

    usage = getattr(resp, "usage", None)
    in_tok = getattr(usage, "prompt_tokens", None) if usage else None
    out_tok = getattr(usage, "completion_tokens", None) if usage else None
    est_cost, cost_status = estimate_openai_cost_usd(config.model_name, in_tok, out_tok, base_url=base_url)
    return {
        "provider": config.effective_transport_provider_label(),
        "configured_model": config.model_name,
        "base_url": base_url,
        "retrieved_model_id": retrieved_id,
        "json_mode_verified": isinstance(parsed, dict),
        "probe_response": parsed if isinstance(parsed, dict) else None,
        "latency_ms": latency_ms,
        "input_tokens": in_tok,
        "output_tokens": out_tok,
        "estimated_cost_usd": str(est_cost) if est_cost is not None else None,
        "cost_status": cost_status,
    }


class OpenAIJsonTransport:
    """Optional live OpenAI-compatible JSON transport (supports OpenAI API and local Ollama base_url)."""

    def __init__(self, config: AppConfig) -> None:
        self._config = config

    @property
    def provider_name(self) -> str:
        return self._config.effective_transport_provider_label()

    @property
    def model_name(self) -> str:
        return self._config.model_name or "unavailable"

    def extract_json(self, system_prompt: str, user_prompt: str) -> TransportResponse:
        self._config.require_credentials()
        api_key = os.environ.get("OPENAI_API_KEY", "").strip()
        if not api_key:
            raise CredentialsMissingError("OPENAI_API_KEY is not set.")
        base_url = self._config.base_url or os.environ.get("OPENAI_BASE_URL", "").strip() or None
        try:
            import openai  # type: ignore[import-not-found]
        except ImportError as exc:
            raise FatalProviderError("openai package is not installed.") from exc

        is_local = is_local_base_url(base_url)
        client = openai.OpenAI(
            api_key=api_key,
            base_url=base_url,
            timeout=90.0,
            max_retries=0 if is_local else 2,
        )
        t0 = time.perf_counter()
        kwargs: dict[str, Any] = {
            "model": self._config.model_name,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if _supports_temperature_zero(self._config.model_name):
            kwargs["temperature"] = 0
            kwargs["max_tokens"] = 1400
        elif is_local:
            kwargs["max_tokens"] = 1400
        try:
            resp = client.chat.completions.create(**kwargs)
        except Exception as exc:  # noqa: BLE001 - map transient vs fatal SDK errors cleanly
            status = getattr(exc, "status_code", None)
            if status in (400, 401, 403, 404):
                raise FatalProviderError(
                    f"Non-retriable API error ({status}): {type(exc).__name__}: {_sanitize_error_message(exc)}"
                ) from exc
            raise TransientProviderError(
                f"Transient API error: {type(exc).__name__}: {_sanitize_error_message(exc)}"
            ) from exc

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        usage = getattr(resp, "usage", None)
        in_tok = getattr(usage, "prompt_tokens", None) if usage else None
        out_tok = getattr(usage, "completion_tokens", None) if usage else None
        content = extract_json_object_text(resp.choices[0].message.content or "")
        est_cost, cost_status = estimate_openai_cost_usd(
            self._config.model_name, in_tok, out_tok, base_url=base_url
        )
        return TransportResponse(
            raw_text=content,
            input_tokens=in_tok,
            output_tokens=out_tok,
            latency_ms=latency_ms,
            estimated_cost_usd=est_cost,
            cost_status=cost_status,
        )


def _collect_cited_source_ids(extraction: CaseSemanticExtraction) -> tuple[str, ...]:
    ids: list[str] = []
    if extraction.request_directive is not None:
        ids.append(extraction.request_directive.citation.source_id)
    for ra in extraction.report_authorities:
        ids.append(ra.citation.source_id)
    for lt in extraction.ad_limit_terms:
        ids.append(lt.citation.source_id)
    for sc in extraction.signed_contributions:
        ids.append(sc.citation.source_id)
    if extraction.secondary_metric_language is not None:
        ids.append(extraction.secondary_metric_language.citation.source_id)
    for te in extraction.test_economics:
        ids.append(te.citation.source_id)
    for ab in extraction.ab_designs:
        ids.append(ab.citation.source_id)
    return tuple(dict.fromkeys(ids))


class BoundedSemanticExtractor:
    """Bounded, cached, post-validated semantic extraction satisfying SemanticInterpreter."""

    def __init__(
        self,
        transport: ModelTransport,
        *,
        cache: SemanticExtractionCache | None = None,
        max_retries: int = 2,
    ) -> None:
        if max_retries < 0 or max_retries > 5:
            raise ValueError("max_retries must be bounded between 0 and 5.")
        self._transport = transport
        self._cache = cache or SemanticExtractionCache()
        self._max_retries = max_retries

    def extract(
        self,
        packet: EvidencePacket,
        *,
        extra_untrusted_texts: dict[str, str] | None = None,
    ) -> CaseSemanticExtraction:
        """Run bounded semantic extraction + strict schema & evidence post-validation."""
        sys_prompt, user_prompt, source_hash, patterns = build_delimited_extraction_prompt(packet)
        model_id = f"{self._transport.provider_name}:{self._transport.model_name}"

        cached = self._cache.get(
            source_content_hash=source_hash,
            model_id=model_id,
            prompt_version=PROMPT_VERSION,
            schema_version=SCHEMA_VERSION,
        )
        if cached is not None:
            revalidated = validate_extraction_against_packet(
                cached, packet, extra_untrusted_texts=extra_untrusted_texts
            )
            telemetry = CallTelemetry(
                provider=self._transport.provider_name,
                model_name=self._transport.model_name,
                prompt_version=PROMPT_VERSION,
                schema_version=SCHEMA_VERSION,
                source_ids=_collect_cited_source_ids(revalidated),
                latency_ms=0.0,
                retry_count=0,
                input_tokens=0,
                output_tokens=0,
                total_tokens=0,
                estimated_cost_usd=Decimal("0"),
                cost_status="cache_hit",
                cache_hit=True,
            )
            return replace(revalidated, telemetry=telemetry)

        attempts = 0
        last_error: str | None = None
        total_in_tok = 0
        total_out_tok = 0
        has_token_counts = False
        total_latency_ms = 0.0
        cost_acc = Decimal("0")
        has_cost = False
        last_cost_status = "unavailable"

        while attempts <= self._max_retries:
            try:
                cur_sys, cur_user = (
                    build_delimited_extraction_prompt(packet, repair_error=last_error)[:2]
                    if attempts > 0 and last_error
                    else (sys_prompt, user_prompt)
                )
                resp = self._transport.extract_json(cur_sys, cur_user)
                if resp.latency_ms is not None:
                    total_latency_ms += resp.latency_ms
                if resp.input_tokens is not None and resp.output_tokens is not None:
                    has_token_counts = True
                    total_in_tok += resp.input_tokens
                    total_out_tok += resp.output_tokens
                if resp.estimated_cost_usd is not None:
                    has_cost = True
                    cost_acc += resp.estimated_cost_usd
                last_cost_status = resp.cost_status

                raw_obj = json.loads(extract_json_object_text(resp.raw_text))
                parsed = parse_extraction_payload(
                    raw_obj,
                    expected_case_id=packet.request.case_id,
                    prompt_version=PROMPT_VERSION,
                    source_content_hash=source_hash,
                    prose_patterns=patterns,
                )
                validated = validate_extraction_against_packet(
                    parsed, packet, extra_untrusted_texts=extra_untrusted_texts
                )
                self._cache.put(validated, model_id=model_id)
                telemetry = CallTelemetry(
                    provider=self._transport.provider_name,
                    model_name=self._transport.model_name,
                    prompt_version=PROMPT_VERSION,
                    schema_version=SCHEMA_VERSION,
                    source_ids=_collect_cited_source_ids(validated),
                    latency_ms=round(total_latency_ms, 2) if total_latency_ms else resp.latency_ms,
                    retry_count=attempts,
                    input_tokens=total_in_tok if has_token_counts else None,
                    output_tokens=total_out_tok if has_token_counts else None,
                    total_tokens=(total_in_tok + total_out_tok) if has_token_counts else None,
                    estimated_cost_usd=cost_acc if has_cost else None,
                    cost_status=last_cost_status,
                    cache_hit=False,
                )
                return replace(validated, telemetry=telemetry)
            except (CredentialsMissingError, FatalProviderError):
                raise
            except (TransientProviderError, json.JSONDecodeError, SchemaValidationError) as exc:
                last_error = f"{type(exc).__name__}: {exc}"
                attempts += 1

        fallback = CaseSemanticExtraction(
            case_id=packet.request.case_id,
            schema_version=SCHEMA_VERSION,
            prompt_version=PROMPT_VERSION,
            source_content_hash=source_hash,
            prose_patterns=patterns,
            issues=(
                SemanticIssueRecord(
                    code=SemanticIssueCode.UNPARSEABLE,
                    message=f"Bounded extraction failed after {attempts} attempt(s): {last_error}",
                    source_ids=(packet.request.case_id,),
                ),
            ),
            telemetry=CallTelemetry(
                provider=self._transport.provider_name,
                model_name=self._transport.model_name,
                prompt_version=PROMPT_VERSION,
                schema_version=SCHEMA_VERSION,
                source_ids=(packet.request.case_id,),
                latency_ms=round(total_latency_ms, 2) if total_latency_ms else None,
                retry_count=attempts - 1,
                input_tokens=total_in_tok if has_token_counts else None,
                output_tokens=total_out_tok if has_token_counts else None,
                total_tokens=(total_in_tok + total_out_tok) if has_token_counts else None,
                estimated_cost_usd=cost_acc if has_cost else None,
                cost_status=last_cost_status,
                cache_hit=False,
            ),
        )
        return validate_extraction_against_packet(
            fallback, packet, extra_untrusted_texts=extra_untrusted_texts
        )

    def interpret(self, packet: EvidencePacket) -> SemanticInterpretation:
        """Adapt CaseSemanticExtraction to Stage 01 SemanticInterpreter port."""
        extracted = self.extract(packet)
        return SemanticInterpretation(
            case_id=extracted.case_id,
            schema_version=extracted.schema_version,
            issues=tuple(
                SemanticIssue(
                    code=iss.code.value,
                    message=iss.message,
                    source_ids=iss.source_ids,
                )
                for iss in extracted.issues
            ),
            extracted_fields={
                "extraction": extracted,
                "prose_patterns": extracted.prose_patterns,
                "telemetry": extracted.telemetry,
            },
        )
