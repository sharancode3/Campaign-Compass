"""Bounded model transport, retry/error handling, and observable telemetry."""

from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import Protocol

from .config import AppConfig, CredentialsMissingError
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


class OpenAIJsonTransport:
    """Optional live OpenAI JSON transport; reads OPENAI_API_KEY strictly from env at call time."""

    def __init__(self, config: AppConfig) -> None:
        self._config = config

    @property
    def provider_name(self) -> str:
        return self._config.provider

    @property
    def model_name(self) -> str:
        return self._config.model_name or "unavailable"

    def extract_json(self, system_prompt: str, user_prompt: str) -> TransportResponse:
        self._config.require_credentials()
        api_key = os.environ.get("OPENAI_API_KEY", "").strip()
        if not api_key:
            raise CredentialsMissingError("OPENAI_API_KEY is not set.")
        try:
            import openai  # type: ignore[import-not-found]
        except ImportError as exc:
            raise FatalProviderError("openai package is not installed.") from exc

        client = openai.OpenAI(api_key=api_key)
        t0 = time.perf_counter()
        try:
            resp = client.chat.completions.create(
                model=self._config.model_name,
                temperature=0,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            )
        except Exception as exc:  # noqa: BLE001 - map transient vs fatal SDK errors cleanly
            status = getattr(exc, "status_code", None)
            if status in (401, 403, 404):
                raise FatalProviderError(f"Non-retriable API error ({status}): {type(exc).__name__}") from exc
            raise TransientProviderError(f"Transient API error: {type(exc).__name__}") from exc

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        usage = getattr(resp, "usage", None)
        in_tok = getattr(usage, "prompt_tokens", None) if usage else None
        out_tok = getattr(usage, "completion_tokens", None) if usage else None
        content = resp.choices[0].message.content or ""
        return TransportResponse(
            raw_text=content,
            input_tokens=in_tok,
            output_tokens=out_tok,
            latency_ms=latency_ms,
            estimated_cost_usd=None,
            cost_status="pricing_table_not_configured",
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
                resp = self._transport.extract_json(sys_prompt, user_prompt)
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

                raw_obj = json.loads(resp.raw_text)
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
