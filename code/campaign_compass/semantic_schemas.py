"""Versioned, strict schemas for bounded semantic evidence interpretation.

Every non-null extracted object carries explicit SourceCitation provenance and
diagnostic confidence only (never used as an allocation gate). Unexpected keys
and malformed types are rejected explicitly.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from enum import Enum
from typing import Any

from .contracts import SecondaryOperator

SCHEMA_VERSION = "2026-12-12.v1"


class SchemaValidationError(ValueError):
    """Raised when model JSON fails strict schema or type validation."""


class AuthorityKind(str, Enum):
    SIGNED = "signed"
    FINAL = "final"
    PROVISIONAL = "provisional"
    DASHBOARD = "dashboard"
    PLACEHOLDER = "placeholder"
    CUMULATIVE = "cumulative"
    PARTIAL = "partial"
    UNKNOWN = "unknown"


class ApprovalState(str, Enum):
    APPROVED_CURRENT = "approved_current"
    PROVISIONAL = "provisional"
    NOT_APPROVED_FUTURE = "not_approved_future"
    SUPERSEDED = "superseded"
    REJECTED = "rejected"
    UNKNOWN = "unknown"


class IncentiveInteraction(str, Enum):
    BEFORE_INCENTIVE = "before_incentive"
    AFTER_INCENTIVE_AND_RETURNS = "after_incentive_and_returns"
    NONE = "none"
    UNKNOWN = "unknown"


class StructuredRelation(str, Enum):
    MATCHES = "matches"
    REFINES = "refines"
    CONFLICTS = "conflicts"
    UNKNOWN = "unknown"


class PoolingSupport(str, Enum):
    SUPPORTED = "supported"
    UNSUPPORTED = "unsupported"
    AMBIGUOUS = "ambiguous"
    NOT_APPLICABLE = "not_applicable"


class CausalSupport(str, Enum):
    EXPERIMENTAL_ISOLATED = "experimental_isolated"
    EXPERIMENTAL_WHOLE_AD = "experimental_whole_ad"
    OBSERVATIONAL_ASSOCIATION = "observational_association"
    CONFOUNDED_OR_INVALID = "confounded_or_invalid"
    UNKNOWN = "unknown"


class SemanticIssueCode(str, Enum):
    MISSING = "missing"
    CONTRADICTORY = "contradictory"
    LOW_CONFIDENCE = "low_confidence"
    UNPARSEABLE = "unparseable"
    UNSAFE_PATH = "unsafe_path"
    OUT_OF_CASE_ID = "out_of_case_id"
    UNSUPPORTED_SOURCE = "unsupported_source"
    POST_CUTOFF_CITATION = "post_cutoff_citation"
    PROMPT_INJECTION_DETECTED = "prompt_injection_detected"


@dataclass(frozen=True)
class SourceCitation:
    """Required provenance and diagnostic confidence for every non-null extracted object."""

    source_id: str
    quote: str
    confidence: float
    confidence_rationale: str


@dataclass(frozen=True)
class RequestDirectiveExtraction:
    named_ids: tuple[str, ...]
    reference_extract_ids: tuple[str, ...]
    required_markets: tuple[str, ...]
    required_languages: tuple[str, ...]
    required_channels: tuple[str, ...]
    alternatives_rule: str | None
    booking_period_note: str | None
    test_requested: bool
    minimum_confirmed_outcomes: int | None
    explicit_constraints: tuple[str, ...]
    citation: SourceCitation


@dataclass(frozen=True)
class ReportAuthorityExtraction:
    report_id: str
    authority_kind: AuthorityKind
    what_controls: str | None
    supersedes_or_replaces: str | None
    reported_on: date | None
    effective_on: date | None
    is_partial_or_open: bool | None
    citation: SourceCitation


@dataclass(frozen=True)
class AdLimitTermExtraction:
    limit_id: str
    ad_id: str | None
    scope_id: str | None
    amount_usd: Decimal | None
    unit: str | None
    cap_kind: str
    remaining_capacity: int | None
    approval_state: ApprovalState
    supersedes_limit_id: str | None
    effective_on: date | None
    effective_window_note: str | None
    booking_scope_note: str | None
    is_indivisible_block: bool
    creative_clearance_note: str | None
    citation: SourceCitation


@dataclass(frozen=True)
class SignedContributionExtraction:
    source_id: str
    ad_id: str
    currency: str
    amount_per_outcome: Decimal
    unit_basis: str
    approval_state: ApprovalState
    booking_applicability: str
    incentive_interaction: IncentiveInteraction
    reported_on: date | None
    effective_on: date | None
    citation: SourceCitation


@dataclass(frozen=True)
class SecondaryMetricLanguageExtraction:
    metric_identity: str
    synonyms: tuple[str, ...]
    operator: SecondaryOperator | None
    threshold_pct: Decimal | None
    window_days: int | None
    denominator_meaning: str | None
    unit: str | None
    relation_to_structured: StructuredRelation
    citation: SourceCitation


@dataclass(frozen=True)
class TestSlotOptionExtraction:
    slot_name: str
    total_cost_usd: Decimal | None
    per_arm_cost_usd: Decimal | None
    one_time_fee_usd: Decimal | None
    required_sample_per_arm: int | None
    available_users_per_arm: int | None
    delivery_rate_per_arm_per_day: int | None
    delivery_days: int | None
    reporting_delay_days: int | None
    start_date_note: str | None
    start_convention: str | None
    deadline_note: str | None
    mutually_exclusive: bool
    citation: SourceCitation


@dataclass(frozen=True)
class AbDesignExtraction:
    comparison_id: str
    arm_ids: tuple[str, ...]
    delivery_ids: tuple[str, ...]
    changed_factors: tuple[str, ...]
    held_fixed_factors: tuple[str, ...]
    assignment_summary: str
    audience_summary: str | None
    scope_summary: str | None
    period_summary: str | None
    overlap_detected: bool | None
    pooling_supported: PoolingSupport
    causal_support: CausalSupport
    citation: SourceCitation


@dataclass(frozen=True)
class SemanticIssueRecord:
    code: SemanticIssueCode
    message: str
    source_ids: tuple[str, ...] = ()
    field_path: str | None = None


@dataclass(frozen=True)
class CallTelemetry:
    provider: str
    model_name: str
    prompt_version: str
    schema_version: str
    source_ids: tuple[str, ...]
    latency_ms: float | None
    retry_count: int
    input_tokens: int | None
    output_tokens: int | None
    total_tokens: int | None
    estimated_cost_usd: Decimal | None
    cost_status: str
    cache_hit: bool = False


@dataclass(frozen=True)
class CaseSemanticExtraction:
    case_id: str
    schema_version: str
    prompt_version: str
    source_content_hash: str
    prose_patterns: tuple[str, ...]
    request_directive: RequestDirectiveExtraction | None = None
    report_authorities: tuple[ReportAuthorityExtraction, ...] = ()
    ad_limit_terms: tuple[AdLimitTermExtraction, ...] = ()
    signed_contributions: tuple[SignedContributionExtraction, ...] = ()
    secondary_metric_language: SecondaryMetricLanguageExtraction | None = None
    test_economics: tuple[TestSlotOptionExtraction, ...] = ()
    ab_designs: tuple[AbDesignExtraction, ...] = ()
    issues: tuple[SemanticIssueRecord, ...] = ()
    telemetry: CallTelemetry | None = None


def _reject_extra_keys(obj: dict[str, Any], allowed: set[str], context: str) -> None:
    extra = sorted(set(obj.keys()) - allowed)
    if extra:
        raise SchemaValidationError(f"Unexpected key(s) in {context}: {extra}")


def _require_dict(val: object, context: str) -> dict[str, Any]:
    if not isinstance(val, dict):
        raise SchemaValidationError(f"Expected object in {context}, got {type(val).__name__}")
    return val


def _require_str(val: object, context: str, *, allow_empty: bool = False) -> str:
    if not isinstance(val, str):
        raise SchemaValidationError(f"Expected string in {context}, got {type(val).__name__}")
    if not allow_empty and not val.strip():
        raise SchemaValidationError(f"Empty string in {context}")
    return val


def _optional_str(val: object, context: str) -> str | None:
    if val is None:
        return None
    return _require_str(val, context)


def _require_bool(val: object, context: str) -> bool:
    if not isinstance(val, bool):
        raise SchemaValidationError(f"Expected bool in {context}, got {type(val).__name__}")
    return val


def _optional_bool(val: object, context: str) -> bool | None:
    if val is None:
        return None
    return _require_bool(val, context)


def _optional_int(val: object, context: str) -> int | None:
    if val is None:
        return None
    if isinstance(val, bool) or not isinstance(val, int):
        raise SchemaValidationError(f"Expected int in {context}, got {val!r}")
    return val


def _optional_decimal(val: object, context: str) -> Decimal | None:
    if val is None:
        return None
    if isinstance(val, bool):
        raise SchemaValidationError(f"Boolean not allowed as decimal in {context}")
    try:
        dec = Decimal(str(val))
    except (InvalidOperation, ValueError) as exc:
        raise SchemaValidationError(f"Invalid decimal in {context}: {val!r}") from exc
    if not dec.is_finite():
        raise SchemaValidationError(f"Non-finite decimal in {context}: {val!r}")
    return dec


def _require_decimal(val: object, context: str) -> Decimal:
    dec = _optional_decimal(val, context)
    if dec is None:
        raise SchemaValidationError(f"Missing required decimal in {context}")
    return dec


def _optional_date(val: object, context: str) -> date | None:
    if val is None:
        return None
    s = _require_str(val, context)
    if len(s) != 10:
        raise SchemaValidationError(f"Expected YYYY-MM-DD in {context}, got {s!r}")
    try:
        return date.fromisoformat(s)
    except ValueError as exc:
        raise SchemaValidationError(f"Invalid date in {context}: {s!r}") from exc


def _str_tuple(val: object, context: str) -> tuple[str, ...]:
    if not isinstance(val, list):
        raise SchemaValidationError(f"Expected list in {context}, got {type(val).__name__}")
    return tuple(_require_str(item, f"{context}[]") for item in val)


def _parse_enum(enum_cls: type[Enum], val: object, context: str) -> Any:
    if not isinstance(val, str):
        raise SchemaValidationError(f"Expected string enum in {context}, got {type(val).__name__}")
    try:
        return enum_cls(val)
    except ValueError as exc:
        raise SchemaValidationError(f"Invalid {enum_cls.__name__} in {context}: {val!r}") from exc


def _parse_citation(raw: object, context: str) -> SourceCitation:
    obj = _require_dict(raw, context)
    _reject_extra_keys(
        obj, {"source_id", "quote", "confidence", "confidence_rationale"}, context
    )
    conf = obj.get("confidence")
    if isinstance(conf, bool) or not isinstance(conf, (int, float)) or not (0.0 <= float(conf) <= 1.0):
        raise SchemaValidationError(f"Confidence must be in [0, 1] in {context}: {conf!r}")
    return SourceCitation(
        source_id=_require_str(obj.get("source_id"), f"{context}.source_id"),
        quote=_require_str(obj.get("quote"), f"{context}.quote"),
        confidence=float(conf),
        confidence_rationale=_require_str(
            obj.get("confidence_rationale"), f"{context}.confidence_rationale"
        ),
    )


def parse_extraction_payload(
    raw: dict[str, Any],
    *,
    expected_case_id: str,
    prompt_version: str,
    source_content_hash: str,
    prose_patterns: tuple[str, ...],
) -> CaseSemanticExtraction:
    """Strictly parse and validate model extraction JSON, rejecting unknown keys."""
    obj = _require_dict(raw, "extraction_root")
    _reject_extra_keys(
        obj,
        {
            "case_id",
            "schema_version",
            "request_directive",
            "report_authorities",
            "ad_limit_terms",
            "signed_contributions",
            "secondary_metric_language",
            "test_economics",
            "ab_designs",
            "issues",
        },
        "extraction_root",
    )
    case_id = _require_str(obj.get("case_id"), "case_id")
    if case_id != expected_case_id:
        raise SchemaValidationError(
            f"Extraction case_id mismatch: got {case_id!r}, expected {expected_case_id!r}"
        )
    sv = _require_str(obj.get("schema_version"), "schema_version")
    if sv != SCHEMA_VERSION:
        raise SchemaValidationError(f"Unsupported schema_version {sv!r}, expected {SCHEMA_VERSION!r}")

    req_dir: RequestDirectiveExtraction | None = None
    if obj.get("request_directive") is not None:
        rd = _require_dict(obj["request_directive"], "request_directive")
        _reject_extra_keys(
            rd,
            {
                "named_ids",
                "reference_extract_ids",
                "required_markets",
                "required_languages",
                "required_channels",
                "alternatives_rule",
                "booking_period_note",
                "test_requested",
                "minimum_confirmed_outcomes",
                "explicit_constraints",
                "citation",
            },
            "request_directive",
        )
        req_dir = RequestDirectiveExtraction(
            named_ids=_str_tuple(rd.get("named_ids", []), "request_directive.named_ids"),
            reference_extract_ids=_str_tuple(
                rd.get("reference_extract_ids", []), "request_directive.reference_extract_ids"
            ),
            required_markets=_str_tuple(
                rd.get("required_markets", []), "request_directive.required_markets"
            ),
            required_languages=_str_tuple(
                rd.get("required_languages", []), "request_directive.required_languages"
            ),
            required_channels=_str_tuple(
                rd.get("required_channels", []), "request_directive.required_channels"
            ),
            alternatives_rule=_optional_str(
                rd.get("alternatives_rule"), "request_directive.alternatives_rule"
            ),
            booking_period_note=_optional_str(
                rd.get("booking_period_note"), "request_directive.booking_period_note"
            ),
            test_requested=_require_bool(rd.get("test_requested"), "request_directive.test_requested"),
            minimum_confirmed_outcomes=_optional_int(
                rd.get("minimum_confirmed_outcomes"), "request_directive.minimum_confirmed_outcomes"
            ),
            explicit_constraints=_str_tuple(
                rd.get("explicit_constraints", []), "request_directive.explicit_constraints"
            ),
            citation=_parse_citation(rd.get("citation"), "request_directive.citation"),
        )

    rep_auths: list[ReportAuthorityExtraction] = []
    for idx, item in enumerate(obj.get("report_authorities", [])):
        ra = _require_dict(item, f"report_authorities[{idx}]")
        _reject_extra_keys(
            ra,
            {
                "report_id",
                "authority_kind",
                "what_controls",
                "supersedes_or_replaces",
                "reported_on",
                "effective_on",
                "is_partial_or_open",
                "citation",
            },
            f"report_authorities[{idx}]",
        )
        rep_auths.append(
            ReportAuthorityExtraction(
                report_id=_require_str(ra.get("report_id"), f"report_authorities[{idx}].report_id"),
                authority_kind=_parse_enum(
                    AuthorityKind, ra.get("authority_kind"), f"report_authorities[{idx}].authority_kind"
                ),
                what_controls=_optional_str(ra.get("what_controls"), f"report_authorities[{idx}].what_controls"),
                supersedes_or_replaces=_optional_str(
                    ra.get("supersedes_or_replaces"), f"report_authorities[{idx}].supersedes_or_replaces"
                ),
                reported_on=_optional_date(ra.get("reported_on"), f"report_authorities[{idx}].reported_on"),
                effective_on=_optional_date(ra.get("effective_on"), f"report_authorities[{idx}].effective_on"),
                is_partial_or_open=_optional_bool(
                    ra.get("is_partial_or_open"), f"report_authorities[{idx}].is_partial_or_open"
                ),
                citation=_parse_citation(ra.get("citation"), f"report_authorities[{idx}].citation"),
            )
        )

    limit_terms: list[AdLimitTermExtraction] = []
    for idx, item in enumerate(obj.get("ad_limit_terms", [])):
        lt = _require_dict(item, f"ad_limit_terms[{idx}]")
        _reject_extra_keys(
            lt,
            {
                "limit_id",
                "ad_id",
                "scope_id",
                "amount_usd",
                "unit",
                "cap_kind",
                "remaining_capacity",
                "approval_state",
                "supersedes_limit_id",
                "effective_on",
                "effective_window_note",
                "booking_scope_note",
                "is_indivisible_block",
                "creative_clearance_note",
                "citation",
            },
            f"ad_limit_terms[{idx}]",
        )
        limit_terms.append(
            AdLimitTermExtraction(
                limit_id=_require_str(lt.get("limit_id"), f"ad_limit_terms[{idx}].limit_id"),
                ad_id=_optional_str(lt.get("ad_id"), f"ad_limit_terms[{idx}].ad_id"),
                scope_id=_optional_str(lt.get("scope_id"), f"ad_limit_terms[{idx}].scope_id"),
                amount_usd=_optional_decimal(lt.get("amount_usd"), f"ad_limit_terms[{idx}].amount_usd"),
                unit=_optional_str(lt.get("unit"), f"ad_limit_terms[{idx}].unit"),
                cap_kind=_require_str(lt.get("cap_kind"), f"ad_limit_terms[{idx}].cap_kind"),
                remaining_capacity=_optional_int(
                    lt.get("remaining_capacity"), f"ad_limit_terms[{idx}].remaining_capacity"
                ),
                approval_state=_parse_enum(
                    ApprovalState, lt.get("approval_state"), f"ad_limit_terms[{idx}].approval_state"
                ),
                supersedes_limit_id=_optional_str(
                    lt.get("supersedes_limit_id"), f"ad_limit_terms[{idx}].supersedes_limit_id"
                ),
                effective_on=_optional_date(lt.get("effective_on"), f"ad_limit_terms[{idx}].effective_on"),
                effective_window_note=_optional_str(
                    lt.get("effective_window_note"), f"ad_limit_terms[{idx}].effective_window_note"
                ),
                booking_scope_note=_optional_str(
                    lt.get("booking_scope_note"), f"ad_limit_terms[{idx}].booking_scope_note"
                ),
                is_indivisible_block=_require_bool(
                    lt.get("is_indivisible_block"), f"ad_limit_terms[{idx}].is_indivisible_block"
                ),
                creative_clearance_note=_optional_str(
                    lt.get("creative_clearance_note"), f"ad_limit_terms[{idx}].creative_clearance_note"
                ),
                citation=_parse_citation(lt.get("citation"), f"ad_limit_terms[{idx}].citation"),
            )
        )

    signed_contribs: list[SignedContributionExtraction] = []
    for idx, item in enumerate(obj.get("signed_contributions", [])):
        sc = _require_dict(item, f"signed_contributions[{idx}]")
        _reject_extra_keys(
            sc,
            {
                "source_id",
                "ad_id",
                "currency",
                "amount_per_outcome",
                "unit_basis",
                "approval_state",
                "booking_applicability",
                "incentive_interaction",
                "reported_on",
                "effective_on",
                "citation",
            },
            f"signed_contributions[{idx}]",
        )
        signed_contribs.append(
            SignedContributionExtraction(
                source_id=_require_str(sc.get("source_id"), f"signed_contributions[{idx}].source_id"),
                ad_id=_require_str(sc.get("ad_id"), f"signed_contributions[{idx}].ad_id"),
                currency=_require_str(sc.get("currency"), f"signed_contributions[{idx}].currency"),
                amount_per_outcome=_require_decimal(
                    sc.get("amount_per_outcome"), f"signed_contributions[{idx}].amount_per_outcome"
                ),
                unit_basis=_require_str(sc.get("unit_basis"), f"signed_contributions[{idx}].unit_basis"),
                approval_state=_parse_enum(
                    ApprovalState, sc.get("approval_state"), f"signed_contributions[{idx}].approval_state"
                ),
                booking_applicability=_require_str(
                    sc.get("booking_applicability"), f"signed_contributions[{idx}].booking_applicability"
                ),
                incentive_interaction=_parse_enum(
                    IncentiveInteraction,
                    sc.get("incentive_interaction"),
                    f"signed_contributions[{idx}].incentive_interaction",
                ),
                reported_on=_optional_date(sc.get("reported_on"), f"signed_contributions[{idx}].reported_on"),
                effective_on=_optional_date(sc.get("effective_on"), f"signed_contributions[{idx}].effective_on"),
                citation=_parse_citation(sc.get("citation"), f"signed_contributions[{idx}].citation"),
            )
        )

    sec_lang: SecondaryMetricLanguageExtraction | None = None
    if obj.get("secondary_metric_language") is not None:
        sm = _require_dict(obj["secondary_metric_language"], "secondary_metric_language")
        _reject_extra_keys(
            sm,
            {
                "metric_identity",
                "synonyms",
                "operator",
                "threshold_pct",
                "window_days",
                "denominator_meaning",
                "unit",
                "relation_to_structured",
                "citation",
            },
            "secondary_metric_language",
        )
        op_val = sm.get("operator")
        sec_lang = SecondaryMetricLanguageExtraction(
            metric_identity=_require_str(
                sm.get("metric_identity"), "secondary_metric_language.metric_identity"
            ),
            synonyms=_str_tuple(sm.get("synonyms", []), "secondary_metric_language.synonyms"),
            operator=_parse_enum(SecondaryOperator, op_val, "secondary_metric_language.operator")
            if op_val is not None
            else None,
            threshold_pct=_optional_decimal(
                sm.get("threshold_pct"), "secondary_metric_language.threshold_pct"
            ),
            window_days=_optional_int(sm.get("window_days"), "secondary_metric_language.window_days"),
            denominator_meaning=_optional_str(
                sm.get("denominator_meaning"), "secondary_metric_language.denominator_meaning"
            ),
            unit=_optional_str(sm.get("unit"), "secondary_metric_language.unit"),
            relation_to_structured=_parse_enum(
                StructuredRelation,
                sm.get("relation_to_structured"),
                "secondary_metric_language.relation_to_structured",
            ),
            citation=_parse_citation(sm.get("citation"), "secondary_metric_language.citation"),
        )

    test_opts: list[TestSlotOptionExtraction] = []
    for idx, item in enumerate(obj.get("test_economics", [])):
        te = _require_dict(item, f"test_economics[{idx}]")
        _reject_extra_keys(
            te,
            {
                "slot_name",
                "total_cost_usd",
                "per_arm_cost_usd",
                "one_time_fee_usd",
                "required_sample_per_arm",
                "available_users_per_arm",
                "delivery_rate_per_arm_per_day",
                "delivery_days",
                "reporting_delay_days",
                "start_date_note",
                "start_convention",
                "deadline_note",
                "mutually_exclusive",
                "citation",
            },
            f"test_economics[{idx}]",
        )
        test_opts.append(
            TestSlotOptionExtraction(
                slot_name=_require_str(te.get("slot_name"), f"test_economics[{idx}].slot_name"),
                total_cost_usd=_optional_decimal(
                    te.get("total_cost_usd"), f"test_economics[{idx}].total_cost_usd"
                ),
                per_arm_cost_usd=_optional_decimal(
                    te.get("per_arm_cost_usd"), f"test_economics[{idx}].per_arm_cost_usd"
                ),
                one_time_fee_usd=_optional_decimal(
                    te.get("one_time_fee_usd"), f"test_economics[{idx}].one_time_fee_usd"
                ),
                required_sample_per_arm=_optional_int(
                    te.get("required_sample_per_arm"), f"test_economics[{idx}].required_sample_per_arm"
                ),
                available_users_per_arm=_optional_int(
                    te.get("available_users_per_arm"), f"test_economics[{idx}].available_users_per_arm"
                ),
                delivery_rate_per_arm_per_day=_optional_int(
                    te.get("delivery_rate_per_arm_per_day"),
                    f"test_economics[{idx}].delivery_rate_per_arm_per_day",
                ),
                delivery_days=_optional_int(
                    te.get("delivery_days"), f"test_economics[{idx}].delivery_days"
                ),
                reporting_delay_days=_optional_int(
                    te.get("reporting_delay_days"), f"test_economics[{idx}].reporting_delay_days"
                ),
                start_date_note=_optional_str(
                    te.get("start_date_note"), f"test_economics[{idx}].start_date_note"
                ),
                start_convention=_optional_str(
                    te.get("start_convention"), f"test_economics[{idx}].start_convention"
                ),
                deadline_note=_optional_str(
                    te.get("deadline_note"), f"test_economics[{idx}].deadline_note"
                ),
                mutually_exclusive=_require_bool(
                    te.get("mutually_exclusive"), f"test_economics[{idx}].mutually_exclusive"
                ),
                citation=_parse_citation(te.get("citation"), f"test_economics[{idx}].citation"),
            )
        )

    ab_designs: list[AbDesignExtraction] = []
    for idx, item in enumerate(obj.get("ab_designs", [])):
        ab = _require_dict(item, f"ab_designs[{idx}]")
        _reject_extra_keys(
            ab,
            {
                "comparison_id",
                "arm_ids",
                "delivery_ids",
                "changed_factors",
                "held_fixed_factors",
                "assignment_summary",
                "audience_summary",
                "scope_summary",
                "period_summary",
                "overlap_detected",
                "pooling_supported",
                "causal_support",
                "citation",
            },
            f"ab_designs[{idx}]",
        )
        ab_designs.append(
            AbDesignExtraction(
                comparison_id=_require_str(
                    ab.get("comparison_id"), f"ab_designs[{idx}].comparison_id"
                ),
                arm_ids=_str_tuple(ab.get("arm_ids", []), f"ab_designs[{idx}].arm_ids"),
                delivery_ids=_str_tuple(ab.get("delivery_ids", []), f"ab_designs[{idx}].delivery_ids"),
                changed_factors=_str_tuple(
                    ab.get("changed_factors", []), f"ab_designs[{idx}].changed_factors"
                ),
                held_fixed_factors=_str_tuple(
                    ab.get("held_fixed_factors", []), f"ab_designs[{idx}].held_fixed_factors"
                ),
                assignment_summary=_require_str(
                    ab.get("assignment_summary"), f"ab_designs[{idx}].assignment_summary"
                ),
                audience_summary=_optional_str(
                    ab.get("audience_summary"), f"ab_designs[{idx}].audience_summary"
                ),
                scope_summary=_optional_str(
                    ab.get("scope_summary"), f"ab_designs[{idx}].scope_summary"
                ),
                period_summary=_optional_str(
                    ab.get("period_summary"), f"ab_designs[{idx}].period_summary"
                ),
                overlap_detected=_optional_bool(
                    ab.get("overlap_detected"), f"ab_designs[{idx}].overlap_detected"
                ),
                pooling_supported=_parse_enum(
                    PoolingSupport, ab.get("pooling_supported"), f"ab_designs[{idx}].pooling_supported"
                ),
                causal_support=_parse_enum(
                    CausalSupport, ab.get("causal_support"), f"ab_designs[{idx}].causal_support"
                ),
                citation=_parse_citation(ab.get("citation"), f"ab_designs[{idx}].citation"),
            )
        )

    issues: list[SemanticIssueRecord] = []
    for idx, item in enumerate(obj.get("issues", [])):
        iss = _require_dict(item, f"issues[{idx}]")
        _reject_extra_keys(iss, {"code", "message", "source_ids", "field_path"}, f"issues[{idx}]")
        issues.append(
            SemanticIssueRecord(
                code=_parse_enum(SemanticIssueCode, iss.get("code"), f"issues[{idx}].code"),
                message=_require_str(iss.get("message"), f"issues[{idx}].message"),
                source_ids=_str_tuple(iss.get("source_ids", []), f"issues[{idx}].source_ids"),
                field_path=_optional_str(iss.get("field_path"), f"issues[{idx}].field_path"),
            )
        )

    return CaseSemanticExtraction(
        case_id=case_id,
        schema_version=sv,
        prompt_version=prompt_version,
        source_content_hash=source_content_hash,
        prose_patterns=prose_patterns,
        request_directive=req_dir,
        report_authorities=tuple(rep_auths),
        ad_limit_terms=tuple(limit_terms),
        signed_contributions=tuple(signed_contribs),
        secondary_metric_language=sec_lang,
        test_economics=tuple(test_opts),
        ab_designs=tuple(ab_designs),
        issues=tuple(issues),
    )
