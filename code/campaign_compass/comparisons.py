"""Stage 06 completed two-arm comparison repository and faithful analyzer.

Directly inspects source ab_tests rows, constituent deliveries, Stage 04
authority-resolved outcome and secondary metrics, ad catalog creative metadata,
and scope language/eligibility. Never fabricates third arms, never pools
unproven/non-disjoint multi-delivery arms, and never credits single-element
causation when assignment is unrandomized or multiple factors changed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Literal

from .authority import AuthorityStatus
from .contracts import (
    AbTestGroup,
    AdRecord,
    CaseScopeRecord,
    ComparisonEntry,
    ComparisonStatus,
    EvidencePacket,
    EvidenceRef,
    MetricStatus,
    ObjectiveType,
    SemanticIssue,
)
from .metrics import (
    HUNDRED,
    ZERO,
    PoolingInputItem,
    compute_cost_per_outcome,
    evaluate_secondary_operator,
    pool_compatible_outcomes,
    quantize_2dp_half_even,
)
from .repository import SqliteCampaignRepository
from .resolver import CaseEvidenceResolution, DeliveryEvidenceResolution

_NON_DISJOINT_MARKERS: tuple[str, ...] = (
    "repeat shoppers",
    "household overlap",
    "cannot clear household overlap",
    "no cross-list",
    "reconcile within each delivery only",
    "unlinked roster",
    "never used the first-install assignment roster",
    "automatic audience expansion",
    "do not share the first-install eligibility",
    "not share the first-install",
    "responded to the opt-in reminder",
    "without deduplication",
    "not been deduplicated",
)

_OBSERVATIONAL_MARKERS: tuple[str, ...] = (
    "observational",
    "non-random",
    "not random",
    "convenience sample",
    "self-select",
    "organic traffic",
)

_RANDOMIZED_MARKERS: tuple[str, ...] = (
    "at random",
    "randomized",
    "before randomization",
    "preassigned on the same roster",
    "mutually exclusive arms",
)

_PREF_LANG_RE = re.compile(r"preferred language:\s*([A-Za-z]+)", re.IGNORECASE)
_PAREN_LANG_RE = re.compile(r"\(([A-Za-z]+)\s+preferred\)", re.IGNORECASE)
_PRIMARY_LANG_CHANGE_RE = re.compile(
    r"primary\s+ad\s+copy\s+language\s+from\s+([A-Za-z]+)\s+to\s+([A-Za-z]+)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class DeliveryMetricSummary:
    """Per-delivery metric slice used inside an analyzed comparison arm."""

    delivery_id: str
    ad_id: str
    scope_id: str
    delivery_date: date
    spend_usd: Decimal
    outcomes: int | None
    primary_value: Decimal | int | None
    primary_unit: str
    primary_status: MetricStatus
    sec_name: str | None
    sec_num: int | None
    sec_den: int | None
    sec_pct: Decimal | None
    sec_status: MetricStatus | None
    sec_meets_limit: bool | None
    measurement_definition: str | None
    source_ids: tuple[str, ...]


@dataclass(frozen=True)
class CompletedArmAnalysis:
    """Verified analysis of one arm in a completed comparison."""

    arm_id: str
    delivery_ids: tuple[str, ...]
    ad_ids: tuple[str, ...]
    scope_ids: tuple[str, ...]
    pooling_status: Literal["single_delivery", "pooled", "unpooled_pending", "unpooled_incompatible"]
    pooling_reason: str
    constituents: tuple[DeliveryMetricSummary, ...]
    spend_usd: Decimal | None
    outcomes: int | None
    primary_value: Decimal | int | None
    primary_unit: str
    primary_status: MetricStatus
    sec_name: str | None
    sec_num: int | None
    sec_den: int | None
    sec_pct: Decimal | None
    sec_status: MetricStatus | None
    sec_meets_limit: bool | None
    ad_copy_language: str
    scope_languages: tuple[str, ...]
    ctas: tuple[str, ...]
    media_paths: tuple[str, ...]
    ad_copies: tuple[str, ...]
    source_ids: tuple[str, ...]


@dataclass(frozen=True)
class CompletedComparisonAnalysis:
    """Full source-grounded interpretation of one completed two-arm comparison."""

    comparison_id: str
    reported_on: date
    arms: tuple[CompletedArmAnalysis, ...]
    varied: tuple[str, ...]
    held_fixed: tuple[str, ...]
    is_two_arm: bool
    is_randomized: bool
    assignment_summary: str
    pooling_compatible: bool
    is_single_factor_isolated: bool
    attribution_scope: Literal["single_factor_isolated", "whole_package_or_confounded", "observational_non_causal", "inconclusive_pending_or_unpooled"]
    language_match_issues: tuple[str, ...]
    market_comparability_issues: tuple[str, ...]
    issues: tuple[SemanticIssue, ...]
    source_ids: tuple[str, ...]
    entry: ComparisonEntry


def detect_text_language(text: str | None) -> str:
    """Detect script/language deterministically from ad_copy without guessing."""
    if not text or not text.strip():
        return "unknown"
    for ch in text:
        cp = ord(ch)
        if 0x0900 <= cp <= 0x097F:
            return "marathi"
        if 0x0C00 <= cp <= 0x0C7F:
            return "telugu"
        if 0x0980 <= cp <= 0x09FF:
            return "bengali"
        if 0x0B80 <= cp <= 0x0BFF:
            return "tamil"
    lowered = text.lower()
    if any(ch in lowered for ch in "áéíóúñ¿¡") or any(
        tok in lowered.split() for tok in ("prueba", "elige", "compra", "enlaza", "primera", "pago", "comparte")
    ):
        return "spanish"
    return "english"


def _lang_code_matches_name(scope_lang: str | None, text_lang: str) -> bool:
    if not scope_lang:
        return True
    prefix = scope_lang.split("-")[0].lower()
    code_map = {
        "en": "english",
        "mr": "marathi",
        "te": "telugu",
        "es": "spanish",
        "bn": "bengali",
        "ta": "tamil",
    }
    expected = code_map.get(prefix, prefix)
    return expected == text_lang or text_lang == "unknown"


def audit_ab_test_catalog(repo: SqliteCampaignRepository) -> dict[str, object]:
    """Read-only verification of all comparison IDs, arm counts, and multi-delivery arms."""
    all_reqs = list(repo.load_requests()) + list(
        repo.load_requests(repo.dataset_dir / "sample_marketing_requests.csv")
    )
    by_cmp: dict[str, AbTestGroup] = {}
    for req in all_reqs:
        pkt = repo.build_evidence_packet(req)
        for grp in pkt.ab_tests:
            by_cmp[grp.comparison_id] = grp
    non_two = [cid for cid, grp in by_cmp.items() if len(grp.arms) != 2]
    multi_arms = [
        (cid, arm.arm_id, len(arm.delivery_ids))
        for cid, grp in sorted(by_cmp.items())
        for arm in grp.arms
        if len(arm.delivery_ids) > 1
    ]
    return {
        "total_comparisons": len(by_cmp),
        "non_two_arm_comparisons": non_two,
        "multi_delivery_arm_count": len(multi_arms),
        "multi_delivery_arms": multi_arms,
    }


def _build_arm_analysis(
    packet: EvidencePacket,
    resolved: CaseEvidenceResolution,
    grp: AbTestGroup,
    arm_idx: int,
) -> CompletedArmAnalysis:
    arm = grp.arms[arm_idx]
    req = packet.request
    ad_by_id: dict[str, AdRecord] = {
        a.ad_id: a for a in (*packet.campaign_ads, *packet.peer_ads)
    }
    scope_by_id: dict[str, CaseScopeRecord] = {
        sc.scope_id: sc for sc in (*packet.scopes, *packet.peer_scopes)
    }

    deliv_res_map: dict[str, DeliveryEvidenceResolution] = resolved.delivery_resolutions
    constituents: list[DeliveryMetricSummary] = []
    pool_items: list[PoolingInputItem] = []
    source_ids: list[str] = [grp.comparison_id]

    for did in sorted(arm.delivery_ids):
        dres = deliv_res_map.get(did)
        if dres is None:
            continue
        deliv = dres.delivery
        rep = dres.outcome_resolution.chosen_report
        outcomes_val = (
            rep.count
            if (rep is not None and dres.outcome_resolution.status in (AuthorityStatus.RESOLVED, AuthorityStatus.PARTIAL_WINDOW))
            else None
        )
        pm = dres.primary_metric
        sm = dres.secondary_metric
        sec_num = int(sm.inputs["numerator"]) if (sm and sm.inputs.get("numerator") is not None) else None
        sec_den = int(sm.inputs["denominator"]) if (sm and sm.inputs.get("denominator") is not None and int(sm.inputs["denominator"]) > 0) else None
        sec_pct = sm.value if (sm and isinstance(sm.value, Decimal)) else None
        constituents.append(
            DeliveryMetricSummary(
                delivery_id=did,
                ad_id=deliv.ad_id,
                scope_id=deliv.scope_id,
                delivery_date=deliv.delivery_date,
                spend_usd=deliv.spend_usd,
                outcomes=outcomes_val,
                primary_value=pm.value,
                primary_unit=pm.unit,
                primary_status=pm.status,
                sec_name=sm.name if sm else None,
                sec_num=sec_num,
                sec_den=sec_den,
                sec_pct=sec_pct,
                sec_status=sm.status if sm else None,
                sec_meets_limit=sm.meets_limit if sm else None,
                measurement_definition=rep.measurement_definition if rep else None,
                source_ids=dres.chosen_source_ids,
            )
        )
        source_ids.extend(dres.chosen_source_ids)

    ad_ids = tuple(dict.fromkeys(c.ad_id for c in constituents))
    scope_ids = tuple(dict.fromkeys(c.scope_id for c in constituents))
    ctas = tuple(dict.fromkeys(ad_by_id[aid].cta or "" for aid in ad_ids if aid in ad_by_id))
    media_paths = tuple(
        dict.fromkeys(p for aid in ad_ids if aid in ad_by_id for p in ad_by_id[aid].media_paths)
    )
    ad_copies = tuple(dict.fromkeys(ad_by_id[aid].ad_copy or "" for aid in ad_ids if aid in ad_by_id))
    scope_langs = tuple(
        dict.fromkeys(scope_by_id[sid].language or "" for sid in scope_ids if sid in scope_by_id and scope_by_id[sid].language)
    )
    copy_lang = detect_text_language(ad_copies[0] if ad_copies else None)

    assign_text = " ".join(r.assignment_method for r in arm.rows).lower()
    fixed_text = " ".join(r.held_fixed for r in arm.rows).lower()

    if len(constituents) <= 1:
        c0 = constituents[0] if constituents else None
        return CompletedArmAnalysis(
            arm_id=arm.arm_id,
            delivery_ids=arm.delivery_ids,
            ad_ids=ad_ids,
            scope_ids=scope_ids,
            pooling_status="single_delivery",
            pooling_reason="single_delivery_arm",
            constituents=tuple(constituents),
            spend_usd=c0.spend_usd if c0 else None,
            outcomes=c0.outcomes if c0 else None,
            primary_value=c0.primary_value if c0 else None,
            primary_unit=c0.primary_unit if c0 else "USD",
            primary_status=c0.primary_status if c0 else MetricStatus.UNAVAILABLE,
            sec_name=c0.sec_name if c0 else None,
            sec_num=c0.sec_num if c0 else None,
            sec_den=c0.sec_den if c0 else None,
            sec_pct=c0.sec_pct if c0 else None,
            sec_status=c0.sec_status if c0 else None,
            sec_meets_limit=c0.sec_meets_limit if c0 else None,
            ad_copy_language=copy_lang,
            scope_languages=scope_langs,
            ctas=ctas,
            media_paths=media_paths,
            ad_copies=ad_copies,
            source_ids=tuple(dict.fromkeys(source_ids)),
        )

    # Multi-delivery arm pooling audit (Procedure 4)
    incompat_reasons: list[str] = []
    for marker in _NON_DISJOINT_MARKERS:
        if marker in assign_text:
            incompat_reasons.append(f"non_disjoint_or_contaminated_roster:{marker}")
    if len(set(scope_ids)) > 1:
        incompat_reasons.append("multiple_scopes_across_arm_deliveries")
    if len(set(ad_ids)) > 1:
        incompat_reasons.append("multiple_ads_within_single_arm")
    if len({c.delivery_date for c in constituents}) > 1:
        incompat_reasons.append("different_delivery_dates_across_arm")

    disjoint_proven = (
        not incompat_reasons
        and (
            "mutually exclusive" in fixed_text
            or "disjoint subjects" in assign_text
            or "passed deduplication" in assign_text
            or ("randomized share" in assign_text and "assigned treatment has multiple deliveries" in assign_text)
        )
    )
    if not incompat_reasons and not disjoint_proven:
        incompat_reasons.append("disjointness_not_established_in_assignment_audit")

    # Build PoolingInputItem list to validate definitions, units, windows, and denominators
    sec_windows = set()
    sec_names = set()
    for c in constituents:
        dres = deliv_res_map[c.delivery_id]
        win_label = (
            f"{dres.outcome_resolution.measurement_window[0]}..{dres.outcome_resolution.measurement_window[1]}"
            if dres.outcome_resolution.measurement_window
            else f"date:{c.delivery_date.isoformat()}"
        )
        pool_items.append(
            PoolingInputItem(
                delivery=dres.delivery,
                outcomes=c.outcomes,
                outcome_status=c.primary_status,
                event_name=req.success_event,
                unit="outcomes",
                window_label=win_label,
                population_label=f"{c.scope_id}:{c.ad_id}",
                disjoint_roster_confirmed=disjoint_proven and not incompat_reasons,
                source_ids=c.source_ids,
            )
        )
        if dres.secondary_metric is not None:
            sec_names.add(dres.secondary_metric.name)
            if dres.secondary_metric.window_days is not None:
                sec_windows.add(dres.secondary_metric.window_days)

    if len(sec_windows) > 1 or len(sec_names) > 1:
        incompat_reasons.append("incompatible_secondary_windows_or_metrics")

    if incompat_reasons:
        return CompletedArmAnalysis(
            arm_id=arm.arm_id,
            delivery_ids=arm.delivery_ids,
            ad_ids=ad_ids,
            scope_ids=scope_ids,
            pooling_status="unpooled_incompatible",
            pooling_reason="; ".join(dict.fromkeys(incompat_reasons)),
            constituents=tuple(constituents),
            spend_usd=None,
            outcomes=None,
            primary_value=None,
            primary_unit=constituents[0].primary_unit,
            primary_status=MetricStatus.UNAVAILABLE,
            sec_name=req.secondary_metric,
            sec_num=None,
            sec_den=None,
            sec_pct=None,
            sec_status=MetricStatus.UNAVAILABLE if req.secondary_metric else None,
            sec_meets_limit=None,
            ad_copy_language=copy_lang,
            scope_languages=scope_langs,
            ctas=ctas,
            media_paths=media_paths,
            ad_copies=ad_copies,
            source_ids=tuple(dict.fromkeys(source_ids)),
        )

    pooled_out = pool_compatible_outcomes(pool_items)
    total_spend = sum((c.spend_usd for c in constituents), start=ZERO)

    # Secondary pooling (even if primary is pending, compatible secondary counts can still pool if confirmed)
    sec_num_sum: int | None = None
    sec_den_sum: int | None = None
    sec_pct_val: Decimal | None = None
    sec_status_val: MetricStatus | None = None
    sec_meets_val: bool | None = None
    if req.secondary_metric and req.secondary_operator and req.secondary_limit_pct is not None:
        if all(c.sec_status == MetricStatus.CONFIRMED and c.sec_num is not None and c.sec_den is not None for c in constituents):
            sec_num_sum = sum(int(c.sec_num) for c in constituents if c.sec_num is not None)
            sec_den_sum = sum(int(c.sec_den) for c in constituents if c.sec_den is not None)
            if sec_den_sum > 0:
                exact_pct = (Decimal(sec_num_sum) * HUNDRED) / Decimal(sec_den_sum)
                sec_pct_val = quantize_2dp_half_even(exact_pct)
                sec_status_val = MetricStatus.CONFIRMED
                sec_meets_val = evaluate_secondary_operator(
                    exact_pct, req.secondary_operator, req.secondary_limit_pct
                )
            else:
                sec_status_val = MetricStatus.UNAVAILABLE
        elif any(c.sec_status == MetricStatus.PENDING for c in constituents):
            sec_status_val = MetricStatus.PENDING
        else:
            sec_status_val = MetricStatus.UNAVAILABLE

    if pooled_out.status != MetricStatus.CONFIRMED:
        return CompletedArmAnalysis(
            arm_id=arm.arm_id,
            delivery_ids=arm.delivery_ids,
            ad_ids=ad_ids,
            scope_ids=scope_ids,
            pooling_status="unpooled_pending" if pooled_out.status == MetricStatus.PENDING else "unpooled_incompatible",
            pooling_reason=pooled_out.note or "constituent_outcomes_not_confirmed",
            constituents=tuple(constituents),
            spend_usd=total_spend,
            outcomes=None,
            primary_value=None,
            primary_unit=constituents[0].primary_unit,
            primary_status=pooled_out.status,
            sec_name=req.secondary_metric,
            sec_num=sec_num_sum,
            sec_den=sec_den_sum,
            sec_pct=sec_pct_val,
            sec_status=sec_status_val,
            sec_meets_limit=sec_meets_val,
            ad_copy_language=copy_lang,
            scope_languages=scope_langs,
            ctas=ctas,
            media_paths=media_paths,
            ad_copies=ad_copies,
            source_ids=tuple(dict.fromkeys(source_ids)),
        )

    total_outcomes = int(pooled_out.inputs["outcomes"])  # type: ignore[arg-type]
    if req.objective == ObjectiveType.MAX_CONFIRMED_OUTCOMES:
        p_val: Decimal | int | None = total_outcomes
        p_unit = "outcomes"
        p_status = MetricStatus.CONFIRMED
    else:
        cpo = compute_cost_per_outcome(
            spend_usd=total_spend,
            outcomes=total_outcomes,
            outcome_status=MetricStatus.CONFIRMED,
            authority_status=AuthorityStatus.RESOLVED,
            source_ids=tuple(dict.fromkeys(source_ids)),
        )
        p_val = cpo.value
        p_unit = cpo.unit
        p_status = cpo.status

    return CompletedArmAnalysis(
        arm_id=arm.arm_id,
        delivery_ids=arm.delivery_ids,
        ad_ids=ad_ids,
        scope_ids=scope_ids,
        pooling_status="pooled",
        pooling_reason="disjoint_compatible_arm_deliveries_pooled",
        constituents=tuple(constituents),
        spend_usd=total_spend,
        outcomes=total_outcomes,
        primary_value=p_val,
        primary_unit=p_unit,
        primary_status=p_status,
        sec_name=req.secondary_metric,
        sec_num=sec_num_sum,
        sec_den=sec_den_sum,
        sec_pct=sec_pct_val,
        sec_status=sec_status_val,
        sec_meets_limit=sec_meets_val,
        ad_copy_language=copy_lang,
        scope_languages=scope_langs,
        ctas=ctas,
        media_paths=media_paths,
        ad_copies=ad_copies,
        source_ids=tuple(dict.fromkeys(source_ids)),
    )


def _extract_varied_and_held_fixed(
    arm1: CompletedArmAnalysis,
    arm2: CompletedArmAnalysis,
    grp: AbTestGroup,
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    varied: list[str] = []
    held_fixed: list[str] = []

    raw_changed = " ".join(r.changed_element for arm in grp.arms for r in arm.rows)
    low_chg = raw_changed.lower()

    if "video attached" in low_chg:
        varied.append("video attached versus text only")
    if "different languages" in low_chg or "ad copy language" in low_chg:
        lang_m = _PRIMARY_LANG_CHANGE_RE.search(raw_changed)
        if lang_m:
            varied.append(f"ad-copy language ({lang_m.group(1)} to {lang_m.group(2)})")
        elif arm1.ad_copy_language != arm2.ad_copy_language:
            varied.append(f"ad-copy language ({arm1.ad_copy_language} vs {arm2.ad_copy_language})")
        else:
            varied.append("ad-copy language")
    elif arm1.ad_copy_language != arm2.ad_copy_language:
        varied.append(f"ad-copy language ({arm1.ad_copy_language} vs {arm2.ad_copy_language})")

    if "added an opening line" in low_chg or "caption adds" in low_chg or (
        arm1.ad_copies != arm2.ad_copies and arm1.ad_copy_language == arm2.ad_copy_language
    ):
        varied.append("ad copy opening / caption")

    if "flavor" in low_chg and "composition" in low_chg:
        varied.extend(["flavor", "composition"])
    if "pdf edition" in low_chg and "destination" in low_chg:
        varied.extend(["advertised PDF edition", "destination"])
    elif "destination" in low_chg and "different" in low_chg:
        varied.append("destination")

    # Cross-check actual catalog metadata so hidden CTA or media changes are never missed!
    if arm1.ctas != arm2.ctas or "cta" in low_chg and ("changed" in low_chg or "difference" in low_chg):
        varied.append(f"CTA label ({'/'.join(arm1.ctas)} vs {'/'.join(arm2.ctas)})")
    if arm1.media_paths != arm2.media_paths:
        varied.append("creative media asset")
    if "presentation" in low_chg and not varied:
        varied.append("creative presentation")
    if not varied:
        varied.append("creative variant")

    # Held-fixed summary verified against observed arm fields
    raw_fixed = " ".join(r.held_fixed for arm in grp.arms for r in arm.rows).lower()
    if arm1.scope_ids == arm2.scope_ids or "same market" in raw_fixed or "audience" in raw_fixed:
        held_fixed.append("audience & market placement")
    if "offer" in raw_fixed:
        held_fixed.append("offer")
    if "destination" in raw_fixed and not any("destination" in v for v in varied):
        held_fixed.append("destination")
    if arm1.ctas == arm2.ctas and not any("CTA" in v for v in varied):
        held_fixed.append("CTA label")
    if arm1.media_paths == arm2.media_paths and not any("media" in v for v in varied):
        held_fixed.append("media asset")
    if "delivery date" in raw_fixed or "delivery dates" in raw_fixed:
        held_fixed.append("delivery dates")
    if "spend" in raw_fixed:
        held_fixed.append("total arm spend")

    return tuple(dict.fromkeys(varied)), tuple(dict.fromkeys(held_fixed))


def _format_arm_summary(arm: CompletedArmAnalysis, obj: ObjectiveType) -> str:
    prefix = arm.arm_id
    if arm.pooling_status == "unpooled_incompatible":
        parts = [
            f"{c.delivery_id}(${c.spend_usd}, out={c.outcomes}, val={c.primary_value} [{c.primary_status.value}], "
            f"sec={c.sec_num}/{c.sec_den}={c.sec_pct}%)"
            for c in arm.constituents
        ]
        return f"{prefix} NOT pooled ({arm.pooling_reason}): " + "; ".join(parts)

    if arm.pooling_status == "unpooled_pending":
        sec_str = (
            f"{arm.sec_num}/{arm.sec_den} ({arm.sec_pct}%, meets_limit={arm.sec_meets_limit})"
            if arm.sec_status == MetricStatus.CONFIRMED
            else f"{arm.sec_status.value if arm.sec_status else 'none'}"
        )
        return (
            f"{prefix} [{','.join(arm.delivery_ids)}] spend ${arm.spend_usd}: "
            f"primary={arm.primary_status.value} (pending review), secondary={sec_str}"
        )

    sec_str = ""
    if arm.sec_name:
        if arm.sec_status == MetricStatus.CONFIRMED:
            sec_str = f", {arm.sec_name} {arm.sec_num}/{arm.sec_den}={arm.sec_pct}% (meets_limit={arm.sec_meets_limit})"
        else:
            sec_str = f", {arm.sec_name}={arm.sec_status.value if arm.sec_status else 'unavailable'}"

    if arm.pooling_status == "pooled":
        pool_tag = f" [pooled {','.join(arm.delivery_ids)}]"
    else:
        pool_tag = f" [{','.join(arm.delivery_ids)}]"

    unit_lbl = "outcomes" if obj == ObjectiveType.MAX_CONFIRMED_OUTCOMES else "USD/outcome"
    return (
        f"{prefix}{pool_tag}: spend ${arm.spend_usd}, outcomes={arm.outcomes}, "
        f"primary={arm.primary_value} {unit_lbl} ({arm.primary_status.value}){sec_str}"
    )


def analyze_completed_comparisons(
    packet: EvidencePacket,
    resolved: CaseEvidenceResolution,
) -> tuple[CompletedComparisonAnalysis, ...]:
    """Analyze all cutoff-valid two-arm comparisons linked to a request."""
    analyses: list[CompletedComparisonAnalysis] = []
    req = packet.request
    scope_by_id = {sc.scope_id: sc for sc in (*packet.scopes, *packet.peer_scopes)}

    for grp in sorted(packet.ab_tests, key=lambda g: g.comparison_id):
        if grp.reported_on > req.as_of:
            continue

        issues: list[SemanticIssue] = []
        is_two_arm = len(grp.arms) == 2
        if not is_two_arm:
            issues.append(
                SemanticIssue(
                    code="non_two_arm_comparison",
                    message=f"{grp.comparison_id} has {len(grp.arms)} arms instead of 2",
                    source_ids=(grp.comparison_id,),
                )
            )
            continue

        arm1 = _build_arm_analysis(packet, resolved, grp, 0)
        arm2 = _build_arm_analysis(packet, resolved, grp, 1)

        assign_all = " ".join(r.assignment_method for arm in grp.arms for r in arm.rows)
        assign_low = assign_all.lower()
        has_obs = any(m in assign_low for m in _OBSERVATIONAL_MARKERS)
        has_rand = any(m in assign_low for m in _RANDOMIZED_MARKERS)
        is_randomized = bool(has_rand and not has_obs)
        if not is_randomized:
            issues.append(
                SemanticIssue(
                    code="non_randomized_or_unproven_assignment",
                    message="Assignment is observational or lacks documented random allocation; do not infer causal lift.",
                    source_ids=(grp.comparison_id,),
                )
            )

        varied, held_fixed = _extract_varied_and_held_fixed(arm1, arm2, grp)
        pooling_ok = (
            arm1.pooling_status != "unpooled_incompatible"
            and arm2.pooling_status != "unpooled_incompatible"
        )
        settled_ok = (
            arm1.primary_status == MetricStatus.CONFIRMED
            and arm2.primary_status == MetricStatus.CONFIRMED
        )
        if not pooling_ok:
            issues.append(
                SemanticIssue(
                    code="incompatible_multi_delivery_pooling",
                    message="Multi-delivery arm failed disjointness/compatibility check and was kept unpooled.",
                    source_ids=(grp.comparison_id,),
                )
            )

        # Language & market checks (Procedure 8)
        lang_issues: list[str] = []
        pref_langs = {
            m.group(1).lower()
            for m in _PREF_LANG_RE.finditer(assign_all)
        } | {
            m.group(1).lower()
            for m in _PAREN_LANG_RE.finditer(assign_all)
        }
        for arm in (arm1, arm2):
            for sl in arm.scope_languages:
                if not _lang_code_matches_name(sl, arm.ad_copy_language):
                    lang_issues.append(
                        f"{arm.arm_id}: scope language {sl!r} differs from copy language {arm.ad_copy_language!r}"
                    )
            if pref_langs and arm.ad_copy_language != "unknown" and arm.ad_copy_language not in pref_langs:
                lang_issues.append(
                    f"{arm.arm_id}: audience preferred language {sorted(pref_langs)} differs from copy {arm.ad_copy_language!r}"
                )

        mkt_issues: list[str] = []
        if arm1.scope_ids != arm2.scope_ids:
            mkt_issues.append(f"Arms ran on different scopes ({arm1.scope_ids} vs {arm2.scope_ids}).")
        for sc_id in (*arm1.scope_ids, *arm2.scope_ids):
            sc = scope_by_id.get(sc_id)
            if sc is not None and not sc.eligible:
                mkt_issues.append(f"Scope {sc_id} ({sc.region}) is ineligible for rollout.")

        if not is_randomized:
            attr_scope = "observational_non_causal"
            single_isolated = False
        elif not pooling_ok or not settled_ok:
            attr_scope = "inconclusive_pending_or_unpooled"
            single_isolated = False
        elif len(varied) > 1 or len(mkt_issues) > 0:
            attr_scope = "whole_package_or_confounded"
            single_isolated = False
        else:
            attr_scope = "single_factor_isolated"
            single_isolated = True

        arm1_str = _format_arm_summary(arm1, req.objective)
        arm2_str = _format_arm_summary(arm2, req.objective)
        if attr_scope == "observational_non_causal":
            caveat = "Observational / non-randomized assignment: descriptive association only; cannot establish causal lift."
        elif attr_scope == "inconclusive_pending_or_unpooled":
            caveat = "Comparison is inconclusive at cutoff because results are pending or constituent deliveries cannot be validly pooled."
        elif attr_scope == "whole_package_or_confounded":
            caveat = (
                f"Multiple factors changed ({', '.join(varied)}); compare the full ad packages only "
                "and do not attribute lift to any single element."
            )
        else:
            caveat = f"Randomized two-arm comparison isolating {varied[0]} with other factors held fixed."

        finding = f"{arm1_str} | {arm2_str}. {caveat}"
        all_sources = tuple(dict.fromkeys([grp.comparison_id, *arm1.source_ids, *arm2.source_ids]))
        entry = ComparisonEntry(
            status=ComparisonStatus.ANALYZED,
            comparison_id=grp.comparison_id,
            arms=(arm1.arm_id, arm2.arm_id),
            varied=varied,
            held_fixed=held_fixed,
            finding=finding,
        )
        analyses.append(
            CompletedComparisonAnalysis(
                comparison_id=grp.comparison_id,
                reported_on=grp.reported_on,
                arms=(arm1, arm2),
                varied=varied,
                held_fixed=held_fixed,
                is_two_arm=True,
                is_randomized=is_randomized,
                assignment_summary=assign_all,
                pooling_compatible=pooling_ok,
                is_single_factor_isolated=single_isolated,
                attribution_scope=attr_scope,
                language_match_issues=tuple(dict.fromkeys(lang_issues)),
                market_comparability_issues=tuple(dict.fromkeys(mkt_issues)),
                issues=tuple(issues),
                source_ids=all_sources,
                entry=entry,
            )
        )

    return tuple(analyses)
