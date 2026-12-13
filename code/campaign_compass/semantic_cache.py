"""Deterministic, content-addressed cache for validated semantic extractions.

Keys bind source_content_hash, model_id, prompt_version, and schema_version.
Rejects caching credentials, unvalidated payloads, or hidden chain-of-thought.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict
from datetime import date
from decimal import Decimal
from enum import Enum
from pathlib import Path
from typing import Any

from .semantic_schemas import (
    SCHEMA_VERSION,
    CaseSemanticExtraction,
    SemanticIssueCode,
    parse_extraction_payload,
)

SECRET_LOOKALIKE_PATTERN = re.compile(
    r"(sk-[A-Za-z0-9]{20,}|AIza[0-9A-Za-z\-_]{30,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})"
)
FORBIDDEN_CACHE_KEYS = frozenset({"chain_of_thought", "reasoning_content", "api_key", "secret"})


def make_cache_key(
    *,
    source_content_hash: str,
    model_id: str,
    prompt_version: str,
    schema_version: str = SCHEMA_VERSION,
) -> str:
    """Compute immutable cache key across all invalidation dimensions."""
    material = "|".join([source_content_hash, model_id, prompt_version, schema_version])
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _json_encode_default(obj: Any) -> Any:
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, Decimal):
        return str(obj)
    if isinstance(obj, date):
        return obj.isoformat()
    raise TypeError(f"Unsupported type for semantic cache serialization: {type(obj).__name__}")


def extraction_to_cache_dict(extraction: CaseSemanticExtraction) -> dict[str, Any]:
    """Serialize validated semantic payload (excluding runtime telemetry)."""
    payload: dict[str, Any] = {
        "case_id": extraction.case_id,
        "schema_version": extraction.schema_version,
        "prompt_version": extraction.prompt_version,
        "source_content_hash": extraction.source_content_hash,
        "prose_patterns": list(extraction.prose_patterns),
        "extraction_payload": {
            "case_id": extraction.case_id,
            "schema_version": extraction.schema_version,
            "request_directive": asdict(extraction.request_directive)
            if extraction.request_directive is not None
            else None,
            "report_authorities": [asdict(x) for x in extraction.report_authorities],
            "ad_limit_terms": [asdict(x) for x in extraction.ad_limit_terms],
            "signed_contributions": [asdict(x) for x in extraction.signed_contributions],
            "secondary_metric_language": asdict(extraction.secondary_metric_language)
            if extraction.secondary_metric_language is not None
            else None,
            "test_economics": [asdict(x) for x in extraction.test_economics],
            "ab_designs": [asdict(x) for x in extraction.ab_designs],
            "issues": [asdict(x) for x in extraction.issues],
        },
    }
    encoded = json.dumps(payload, default=_json_encode_default, sort_keys=True, ensure_ascii=False)
    if SECRET_LOOKALIKE_PATTERN.search(encoded):
        raise ValueError("Refusing to cache payload containing credential-like pattern.")
    for bad_key in FORBIDDEN_CACHE_KEYS:
        if f'"{bad_key}"' in encoded.lower():
            raise ValueError(f"Refusing to cache forbidden key {bad_key!r}.")
    return json.loads(encoded)


class SemanticExtractionCache:
    """File-backed deterministic cache for validated semantic interpretations."""

    def __init__(self, cache_dir: Path | None = None) -> None:
        self._cache_dir = cache_dir.resolve() if cache_dir else None
        self._memory: dict[str, dict[str, Any]] = {}

    def _path_for(self, key: str) -> Path | None:
        if self._cache_dir is None:
            return None
        return self._cache_dir / f"{key}.json"

    def get(
        self,
        *,
        source_content_hash: str,
        model_id: str,
        prompt_version: str,
        schema_version: str = SCHEMA_VERSION,
    ) -> CaseSemanticExtraction | None:
        key = make_cache_key(
            source_content_hash=source_content_hash,
            model_id=model_id,
            prompt_version=prompt_version,
            schema_version=schema_version,
        )
        raw = self._memory.get(key)
        if raw is None:
            disk_path = self._path_for(key)
            if disk_path is not None and disk_path.is_file():
                try:
                    raw = json.loads(disk_path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError, ValueError):
                    return None
                if not isinstance(raw, dict):
                    return None
                self._memory[key] = raw
        if raw is None:
            return None

        # Explicit version/hash check against stale or poisoned cache entries
        if (
            raw.get("source_content_hash") != source_content_hash
            or raw.get("prompt_version") != prompt_version
            or raw.get("schema_version") != schema_version
        ):
            return None

        inner = raw.get("extraction_payload")
        if not isinstance(inner, dict):
            return None
        try:
            return parse_extraction_payload(
                inner,
                expected_case_id=str(raw["case_id"]),
                prompt_version=prompt_version,
                source_content_hash=source_content_hash,
                prose_patterns=tuple(raw.get("prose_patterns", [])),
            )
        except Exception:
            return None

    def put(
        self,
        extraction: CaseSemanticExtraction,
        *,
        model_id: str,
    ) -> str | None:
        if any(iss.code == SemanticIssueCode.UNPARSEABLE for iss in extraction.issues):
            return None
        key = make_cache_key(
            source_content_hash=extraction.source_content_hash,
            model_id=model_id,
            prompt_version=extraction.prompt_version,
            schema_version=extraction.schema_version,
        )
        safe_dict = extraction_to_cache_dict(extraction)
        self._memory[key] = safe_dict
        disk_path = self._path_for(key)
        if disk_path is not None:
            disk_path.parent.mkdir(parents=True, exist_ok=True)
            disk_path.write_text(
                json.dumps(safe_dict, ensure_ascii=False, sort_keys=True) + "\n",
                encoding="utf-8",
            )
        return key
