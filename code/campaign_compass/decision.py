"""Stage 05 typed DecisionSpec and general semantic structure builder.

Translates a validated EvidencePacket, CaseEvidenceResolution, and optional
Stage 03 CaseSemanticExtraction into an explicit DecisionSpec without any
case-ID, row-order, or brand hardcoding. Pure logic only; no I/O or CSV output.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation
from enum import Enum

from .authority import AuthorityStatus
from .contracts import (
    AdLimitRecord,
    EvidencePacket,
    ObjectiveType,
    SecondaryOperator,
    SemanticIssue,
)
from .metrics import ZERO
from .resolver import CaseEvidenceResolution
from .semantic_schemas import ApprovalState, CaseSemanticExtraction


class AllocationMode(str, Enum):
    """Explicit allocation branch selected from objective and request semantics."""

    STANDARD_RANK_FILL = "standard_rank_fill"
    INDIVISIBLE_BLOCK_MAX_OUTCOMES = "indivisible_block_max_outcomes"
    FIXED_BUNDLE_KNAPSACK = "fixed_bundle_knapsack"
    INCENTIVE_FULL_BUDGET_ALTERNATIVES = "incentive_full_budget_alternatives"
    PROSE_SIGNED_NET_VALUE = "prose_signed_net_value"


@dataclass(frozen=True)
class ProseSignedTerm:
    """Per-ad signed contribution term extracted from request or ad_limit prose."""

    ad_id: str
    contribution_usd: Decimal
    published_on: date | None
    effective_on: date | None
    source_id: str
    quote: str


@dataclass(frozen=True)
class BundleAllocationLeg:
    """One market/ad spend leg inside a discrete non-proratable fixed option."""

    scope_id: str
    market_name: str
    ad_id: str
    spend_usd: Decimal
    projected_outcomes: int
    secondary_numerator: int
    secondary_denominator: int


@dataclass(frozen=True)
class FixedBundleOption:
    """Discrete fixed booking option (standalone or multi-market bundle) for knapsack selection."""

    option_id: str
    label: str
    legs: tuple[BundleAllocationLeg, ...]
    total_spend_usd: Decimal
    total_projected_outcomes: int
    total_secondary_numerator: int
    total_secondary_denominator: int
    mutually_exclusive_with: tuple[str, ...] = ()
    source_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class SharedCapRule:
    """Published/effective shared cap across a specific set of ad_ids."""

    ad_ids: tuple[str, ...]
    cap_usd: Decimal
    effective_on: date
    source_id: str


@dataclass(frozen=True)
class DecisionSpec:
    """Explicit validated decision specification gating downstream allocation."""

    case_id: str
    campaign_id: str
    as_of: date
    decision_deadline: date
    budget_usd: Decimal
    objective: ObjectiveType
    success_event: str
    allocation_mode: AllocationMode
    secondary_metric: str | None = None
    secondary_operator: SecondaryOperator | None = None
    secondary_limit_pct: Decimal | None = None
    outcome_value_usd: Decimal | None = None
    incentive_cost_usd: Decimal | None = None
    min_confirmed_outcomes: int | None = None
    every_market_secondary_limit_pct: Decimal | None = None
    requires_indivisible_block: bool = False
    requires_full_budget_single_alternative: bool = False
    shared_caps: tuple[SharedCapRule, ...] = ()
    ad_contribution_terms: dict[tuple[str, str], ProseSignedTerm] = field(default_factory=dict)
    prose_signed_terms: dict[str, ProseSignedTerm] = field(default_factory=dict)
    fixed_bundle_options: tuple[FixedBundleOption, ...] = ()
    issues: tuple[SemanticIssue, ...] = ()
    evidence_source_ids: tuple[str, ...] = ()


_MIN_CONFIRMED_RE = re.compile(
    r"require\s+at\s+least\s+(\d+)\s+confirmed\s+outcomes",
    re.IGNORECASE,
)
_EVERY_MARKET_CAP_RE = re.compile(
    r"also\s+a\s+(\d+(?:\.\d+)?)%\s+[a-z0-9\s_-]*cap\s+in\s+every\s+funded\s+market",
    re.IGNORECASE,
)
_SIGNED_DATE_RE = re.compile(
    r"signed\s+contribution\s+terms?\s+published\s+and\s+effective\s+on\s+(\d{4}-\d{2}-\d{2})\s+are\s+([^.]+)\.",
    re.IGNORECASE,
)
_PER_AD_TERM_RE = re.compile(
    r"\$(\d+(?:\.\d+)?)\s*(?:per\s+qualifying\s+unit\s+)?for\s+(ad_\w+)",
    re.IGNORECASE,
)
_LIMIT_CONTRIBUTION_RE = re.compile(
    r"contribution\s+is\s+\$(\d+(?:\.\d+)?)\s+per\s+qualifying\s+order",
    re.IGNORECASE,
)
_KNAPSACK_HEADER_RE = re.compile(
    r"offers\s+(?:three|\d+)\s+fixed\s+booking\s+options",
    re.IGNORECASE,
)
_KNAPSACK_SINGLE_OPT_RE = re.compile(
    r"([A-Za-z][A-Za-z0-9\s-]+?):\s*spend\s+\$(\d+(?:\.\d+)?)\s+on\s+(ad_\w+)\s+in\s+([A-Za-z0-9\s-]+?)\s+for\s+(\d+)\s+qualifying\s+orders?\s+from\s+(\d+)\s+[A-Za-z]+\s+with\s+(\d+)\s+expected\s+[A-Za-z]+",
    re.IGNORECASE,
)
_KNAPSACK_BUNDLE_RE = re.compile(
    r"([A-Za-z][A-Za-z0-9\s-]+?bundle):\s*spend\s+\$(\d+(?:\.\d+)?)\s+on\s+([A-Za-z0-9\s-]+?)\s+(ad_\w+)\s+for\s+(\d+)\s+qualifying\s+orders?\s+and\s+\$(\d+(?:\.\d+)?)\s+on\s+([A-Za-z0-9\s-]+?)\s+(ad_\w+)\s+for\s+(\d+)\.\s*The\s+bundle\s+projects\s+(\d+)\s+[A-Za-z]+\s+from\s+(\d+)\s+([A-Za-z0-9\s-]+?)\s+[A-Za-z]+\s+and\s+(\d+)\s+from\s+(\d+)\s+([A-Za-z0-9\s-]+?)\s+[A-Za-z]+\.",
    re.IGNORECASE,
)
_SHARED_CAP_COVERS_RE = re.compile(
    r"the\s+shared\s+cap\s+covers\s+(ad_\w+)\s+and\s+(ad_\w+)\s+together\.",
    re.IGNORECASE,
)
_SHARED_CAP_VAL_RE = re.compile(
    r"the\s+shared\s+cap\s+published\s+and\s+effective\s+on\s+(\d{4}-\d{2}-\d{2})\s+(?:is|was)\s+\$(\d+(?:\.\d+)?)\.",
    re.IGNORECASE,
)


def _parse_shared_caps(
    question: str,
    *,
    case_id: str,
    as_of: date,
) -> tuple[tuple[SharedCapRule, ...], list[SemanticIssue]]:
    issues: list[SemanticIssue] = []
    cov = _SHARED_CAP_COVERS_RE.search(question)
    if not cov:
        return (), issues
    ad_ids = tuple(sorted({cov.group(1), cov.group(2)}))
    valid_terms: list[tuple[date, Decimal]] = []
    for m in _SHARED_CAP_VAL_RE.finditer(question):
        try:
            d = date.fromisoformat(m.group(1))
        except ValueError:
            issues.append(
                SemanticIssue(
                    code="invalid_shared_cap_date",
                    message=f"Could not parse shared cap date {m.group(1)!r}",
                    source_ids=(case_id,),
                )
            )
            return (), issues
        if d <= as_of:
            valid_terms.append((d, _safe_decimal(m.group(2), f"{case_id}.shared_cap")))
    if not valid_terms:
        issues.append(
            SemanticIssue(
                code="missing_or_post_cutoff_shared_cap",
                message="Shared cap declared but no approved in-cutoff term found",
                source_ids=(case_id,),
            )
        )
        return (), issues
    latest_date = max(d for d, _ in valid_terms)
    latest_vals = {amt for d, amt in valid_terms if d == latest_date}
    if len(latest_vals) > 1:
        issues.append(
            SemanticIssue(
                code="ambiguous_shared_cap",
                message=f"Conflicting shared caps on {latest_date.isoformat()}",
                source_ids=(case_id,),
            )
        )
        return (), issues
    cap_usd = next(iter(latest_vals))
    return (SharedCapRule(ad_ids=ad_ids, cap_usd=cap_usd, effective_on=latest_date, source_id=case_id),), issues


def _safe_decimal(raw: str | Decimal | int, label: str) -> Decimal:
    try:
        d = raw if isinstance(raw, Decimal) else Decimal(str(raw))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError(f"Invalid decimal for {label}: {raw!r}") from exc
    if not d.is_finite():
        raise ValueError(f"Non-finite decimal for {label}: {raw!r}")
    return d


def _parse_limit_contribution_term(limit: AdLimitRecord) -> ProseSignedTerm | None:
    m = _LIMIT_CONTRIBUTION_RE.search(limit.reason)
    if not m:
        return None
    contrib = _safe_decimal(m.group(1), f"{limit.limit_id}.contribution_usd")
    return ProseSignedTerm(
        ad_id=limit.ad_id,
        contribution_usd=contrib,
        published_on=limit.reported_on,
        effective_on=limit.effective_on,
        source_id=limit.limit_id,
        quote=m.group(0),
    )


def _parse_prose_signed_terms(
    question: str,
    *,
    case_id: str,
    as_of: date,
) -> tuple[dict[str, ProseSignedTerm], list[SemanticIssue]]:
    issues: list[SemanticIssue] = []
    m = _SIGNED_DATE_RE.search(question)
    if not m:
        return {}, issues
    try:
        term_date = date.fromisoformat(m.group(1))
    except ValueError:
        issues.append(
            SemanticIssue(
                code="invalid_prose_signed_term_date",
                message=f"Could not parse signed term date {m.group(1)!r}",
                source_ids=(case_id,),
            )
        )
        return {}, issues

    if term_date > as_of:
        issues.append(
            SemanticIssue(
                code="post_cutoff_prose_signed_term",
                message=f"Signed terms published/effective {term_date.isoformat()} exceed as_of {as_of.isoformat()}",
                source_ids=(case_id,),
            )
        )
        return {}, issues

    terms: dict[str, ProseSignedTerm] = {}
    clause = m.group(2)
    for item in _PER_AD_TERM_RE.finditer(clause):
        val = _safe_decimal(item.group(1), f"{case_id}.{item.group(2)}")
        ad_id = item.group(2)
        terms[ad_id] = ProseSignedTerm(
            ad_id=ad_id,
            contribution_usd=val,
            published_on=term_date,
            effective_on=term_date,
            source_id=case_id,
            quote=m.group(0),
        )
    if not terms:
        issues.append(
            SemanticIssue(
                code="unparseable_prose_signed_terms",
                message="Signed contribution clause found without per-ad currency amounts",
                source_ids=(case_id,),
            )
        )
    return terms, issues


def _resolve_scope_id_for_market(
    packet: EvidencePacket,
    market_name: str,
) -> str | None:
    target = market_name.strip().lower()
    matches = [
        sc.scope_id
        for sc in packet.scopes
        if sc.eligible and (sc.region.strip().lower() == target or sc.country.strip().lower() == target)
    ]
    if len(matches) == 1:
        return matches[0]
    fallback = [
        sc.scope_id
        for sc in packet.scopes
        if sc.region.strip().lower() == target or sc.country.strip().lower() == target
    ]
    return fallback[0] if len(fallback) == 1 else None


def _parse_fixed_bundle_options(
    packet: EvidencePacket,
) -> tuple[tuple[FixedBundleOption, ...], list[SemanticIssue]]:
    question = packet.request.question
    issues: list[SemanticIssue] = []
    if not _KNAPSACK_HEADER_RE.search(question):
        return (), issues

    standalone: list[FixedBundleOption] = []
    for idx, sm in enumerate(_KNAPSACK_SINGLE_OPT_RE.finditer(question), start=1):
        label = sm.group(1).strip()
        spend = _safe_decimal(sm.group(2), f"{label}.spend")
        ad_id = sm.group(3).strip()
        market = sm.group(4).strip()
        orders = int(sm.group(5))
        denom = int(sm.group(6))
        num = int(sm.group(7))
        scope_id = _resolve_scope_id_for_market(packet, market)
        if scope_id is None:
            issues.append(
                SemanticIssue(
                    code="knapsack_unknown_market_scope",
                    message=f"Could not resolve unique scope_id for market {market!r} in option {label!r}",
                    source_ids=(packet.request.case_id,),
                )
            )
            return (), issues
        leg = BundleAllocationLeg(
            scope_id=scope_id,
            market_name=market,
            ad_id=ad_id,
            spend_usd=spend,
            projected_outcomes=orders,
            secondary_numerator=num,
            secondary_denominator=denom,
        )
        standalone.append(
            FixedBundleOption(
                option_id=f"standalone_{idx}",
                label=label,
                legs=(leg,),
                total_spend_usd=spend,
                total_projected_outcomes=orders,
                total_secondary_numerator=num,
                total_secondary_denominator=denom,
                source_ids=(packet.request.case_id,),
            )
        )

    bundle_match = _KNAPSACK_BUNDLE_RE.search(question)
    bundles: list[FixedBundleOption] = []
    overlaps_standalone = "bundle overlaps both standalone buys" in question.lower()
    standalone_ids = tuple(opt.option_id for opt in standalone)
    if bundle_match:
        label = bundle_match.group(1).strip()
        spend1 = _safe_decimal(bundle_match.group(2), f"{label}.spend1")
        mkt1 = bundle_match.group(3).strip()
        ad1 = bundle_match.group(4).strip()
        ord1 = int(bundle_match.group(5))
        spend2 = _safe_decimal(bundle_match.group(6), f"{label}.spend2")
        mkt2 = bundle_match.group(7).strip()
        ad2 = bundle_match.group(8).strip()
        ord2 = int(bundle_match.group(9))
        num_a = int(bundle_match.group(10))
        den_a = int(bundle_match.group(11))
        mkt_a = bundle_match.group(12).strip()
        num_b = int(bundle_match.group(13))
        den_b = int(bundle_match.group(14))
        mkt_b = bundle_match.group(15).strip()

        sec_by_mkt = {
            mkt_a.lower(): (num_a, den_a),
            mkt_b.lower(): (num_b, den_b),
        }
        sc1 = _resolve_scope_id_for_market(packet, mkt1)
        sc2 = _resolve_scope_id_for_market(packet, mkt2)
        if sc1 is None or sc2 is None or mkt1.lower() not in sec_by_mkt or mkt2.lower() not in sec_by_mkt:
            issues.append(
                SemanticIssue(
                    code="knapsack_bundle_parse_mismatch",
                    message=f"Could not map bundle legs {mkt1!r}/{mkt2!r} to scopes and secondary counts",
                    source_ids=(packet.request.case_id,),
                )
            )
            return (), issues
        n1, d1 = sec_by_mkt[mkt1.lower()]
        n2, d2 = sec_by_mkt[mkt2.lower()]
        leg1 = BundleAllocationLeg(sc1, mkt1, ad1, spend1, ord1, n1, d1)
        leg2 = BundleAllocationLeg(sc2, mkt2, ad2, spend2, ord2, n2, d2)
        bundle_opt = FixedBundleOption(
            option_id="bundle_1",
            label=label,
            legs=(leg1, leg2),
            total_spend_usd=spend1 + spend2,
            total_projected_outcomes=ord1 + ord2,
            total_secondary_numerator=n1 + n2,
            total_secondary_denominator=d1 + d2,
            mutually_exclusive_with=standalone_ids if overlaps_standalone else (),
            source_ids=(packet.request.case_id,),
        )
        bundles.append(bundle_opt)

    if overlaps_standalone and bundles:
        b_id = bundles[0].option_id
        standalone = [
            FixedBundleOption(
                option_id=o.option_id,
                label=o.label,
                legs=o.legs,
                total_spend_usd=o.total_spend_usd,
                total_projected_outcomes=o.total_projected_outcomes,
                total_secondary_numerator=o.total_secondary_numerator,
                total_secondary_denominator=o.total_secondary_denominator,
                mutually_exclusive_with=(b_id,),
                source_ids=o.source_ids,
            )
            for o in standalone
        ]

    all_opts = tuple(standalone + bundles)
    if not all_opts:
        issues.append(
            SemanticIssue(
                code="knapsack_no_options_parsed",
                message="Request mentions fixed booking options but none matched parser",
                source_ids=(packet.request.case_id,),
            )
        )
    return all_opts, issues


def build_decision_spec(
    packet: EvidencePacket,
    resolved: CaseEvidenceResolution,
    *,
    extraction: CaseSemanticExtraction | None = None,
) -> DecisionSpec:
    """Construct an explicit DecisionSpec from structured fields and semantic evidence."""
    req = packet.request
    issues: list[SemanticIssue] = []
    source_ids: list[str] = [req.case_id]

    if not req.budget_usd.is_finite() or req.budget_usd < ZERO:
        issues.append(
            SemanticIssue(
                code="invalid_budget",
                message=f"Budget must be finite and non-negative, got {req.budget_usd!r}",
                source_ids=(req.case_id,),
            )
        )
    if req.decision_deadline < req.as_of:
        issues.append(
            SemanticIssue(
                code="deadline_before_as_of",
                message=f"decision_deadline {req.decision_deadline} < as_of {req.as_of}",
                source_ids=(req.case_id,),
            )
        )
    if not req.success_event.strip():
        issues.append(
            SemanticIssue(
                code="missing_success_event",
                message="Request success_event must not be blank",
                source_ids=(req.case_id,),
            )
        )

    q_lower = req.question.lower()

    min_conf_match = _MIN_CONFIRMED_RE.search(req.question)
    min_confirmed_outcomes = int(min_conf_match.group(1)) if min_conf_match else None

    every_mkt_match = _EVERY_MARKET_CAP_RE.search(req.question)
    every_market_limit_pct = (
        _safe_decimal(every_mkt_match.group(1), "every_market_secondary_limit_pct")
        if every_mkt_match
        else None
    )

    requires_indivisible = "no partial blocks" in q_lower or "book at most one complete block" in q_lower
    requires_full_budget = (
        "full-budget alternatives" in q_lower
        and ("use at most one" in q_lower or "leave the budget unallocated" in q_lower)
    )

    # Extract approved per-(scope, ad) contribution terms from resolved limits or validated extraction
    ad_contribution_terms: dict[tuple[str, str], ProseSignedTerm] = {}
    if extraction is not None:
        for ct in extraction.signed_contributions:
            if ct.currency.upper() == "USD" and ct.approval_state == ApprovalState.APPROVED_CURRENT:
                if ct.reported_on and ct.reported_on > req.as_of:
                    continue
                for scope_key, lim_res in resolved.limit_resolutions.items():
                    if (
                        scope_key[1] == ct.ad_id
                        and lim_res.chosen_limit
                        and lim_res.chosen_limit.limit_id == ct.source_id
                        and lim_res.approval_state == ApprovalState.APPROVED_CURRENT
                    ):
                        ad_contribution_terms[scope_key] = ProseSignedTerm(
                            ad_id=ct.ad_id,
                            contribution_usd=ct.amount_per_outcome,
                            published_on=ct.reported_on or lim_res.chosen_limit.reported_on,
                            effective_on=ct.effective_on or lim_res.chosen_limit.effective_on,
                            source_id=ct.source_id,
                            quote=ct.citation.quote,
                        )
                        source_ids.append(ct.source_id)

    for key, lim_res in resolved.limit_resolutions.items():
        if key in ad_contribution_terms:
            continue
        if lim_res.status == AuthorityStatus.RESOLVED and lim_res.chosen_limit is not None:
            parsed = _parse_limit_contribution_term(lim_res.chosen_limit)
            if parsed is not None:
                if lim_res.approval_state in (
                    ApprovalState.NOT_APPROVED_FUTURE,
                    ApprovalState.REJECTED,
                    ApprovalState.SUPERSEDED,
                ):
                    continue
                ad_contribution_terms[key] = parsed
                source_ids.append(parsed.source_id)

    prose_terms, prose_issues = _parse_prose_signed_terms(
        req.question,
        case_id=req.case_id,
        as_of=req.as_of,
    )
    issues.extend(prose_issues)

    bundle_options, bundle_issues = _parse_fixed_bundle_options(packet)
    issues.extend(bundle_issues)

    shared_caps, shared_issues = _parse_shared_caps(
        req.question,
        case_id=req.case_id,
        as_of=req.as_of,
    )
    issues.extend(shared_issues)

    # Determine allocation mode strictly from semantic structure
    if bundle_options:
        mode = AllocationMode.FIXED_BUNDLE_KNAPSACK
    elif req.objective == ObjectiveType.MAX_CONFIRMED_OUTCOMES and requires_indivisible:
        mode = AllocationMode.INDIVISIBLE_BLOCK_MAX_OUTCOMES
    elif req.objective == ObjectiveType.NET_VALUE:
        if requires_full_budget or (
            req.outcome_value_usd is None and req.incentive_cost_usd is not None
        ):
            mode = AllocationMode.INCENTIVE_FULL_BUDGET_ALTERNATIVES
            if req.incentive_cost_usd is None:
                issues.append(
                    SemanticIssue(
                        code="missing_incentive_cost_usd",
                        message="Full-budget incentive branch requires incentive_cost_usd on request",
                        source_ids=(req.case_id,),
                    )
                )
        elif req.outcome_value_usd is None:
            mode = AllocationMode.PROSE_SIGNED_NET_VALUE
            if not prose_terms and not any(i.code.endswith("prose_signed_term") or i.code == "post_cutoff_prose_signed_term" for i in issues):
                issues.append(
                    SemanticIssue(
                        code="missing_outcome_value_or_signed_terms",
                        message="net_value request has null outcome_value_usd and no extractable signed contribution terms",
                        source_ids=(req.case_id,),
                    )
                )
        else:
            mode = AllocationMode.STANDARD_RANK_FILL
    else:
        mode = AllocationMode.STANDARD_RANK_FILL

    return DecisionSpec(
        case_id=req.case_id,
        campaign_id=req.campaign_id,
        as_of=req.as_of,
        decision_deadline=req.decision_deadline,
        budget_usd=req.budget_usd,
        objective=req.objective,
        success_event=req.success_event,
        allocation_mode=mode,
        secondary_metric=req.secondary_metric,
        secondary_operator=req.secondary_operator,
        secondary_limit_pct=req.secondary_limit_pct,
        outcome_value_usd=req.outcome_value_usd,
        incentive_cost_usd=req.incentive_cost_usd,
        min_confirmed_outcomes=min_confirmed_outcomes,
        every_market_secondary_limit_pct=every_market_limit_pct,
        requires_indivisible_block=requires_indivisible,
        requires_full_budget_single_alternative=requires_full_budget,
        shared_caps=shared_caps,
        ad_contribution_terms=ad_contribution_terms,
        prose_signed_terms=prose_terms,
        fixed_bundle_options=bundle_options,
        issues=tuple(issues),
        evidence_source_ids=tuple(dict.fromkeys(source_ids)),
    )
