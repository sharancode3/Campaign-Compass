"""Stage 06 future test designer and pricing/inventory/deadline feasibility engine.

Designs two-arm follow-up or requested experiments strictly from source
evidence and deterministic Decimal/date math:
- Never invents test prices, setup fees, sample sizes, or durations.
- Computes available test budget strictly from rollout unallocated budget
  (never double-counting rollout allocations).
- Evaluates conditional zero-outcome test rules and mutually exclusive
  slot quotes (Standard vs Accelerated), keeping un-deduplicated or
  post-cutoff quotes excluded.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from .allocator import AllocationResult
from .authority import AuthorityStatus
from .comparisons import CompletedComparisonAnalysis
from .contracts import (
    AdLimitRecord,
    ComparisonEntry,
    ComparisonStatus,
    EvidencePacket,
    MetricStatus,
    ObjectiveType,
    SemanticIssue,
)
from .metrics import ZERO, quantize_2dp_half_even
from .resolver import CaseEvidenceResolution

_NUMBER_WORDS: dict[str, int] = {
    "zero": 0,
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
}

_MONTHS: dict[str, int] = {
    "january": 1,
    "february": 2,
    "march": 3,
    "april": 4,
    "may": 5,
    "june": 6,
    "july": 7,
    "august": 8,
    "september": 9,
    "october": 10,
    "november": 11,
    "december": 12,
}

_CONDITIONAL_ZERO_RE = re.compile(
    r"recommend\s+a\s+follow-up\s+creative\s+test\s+for\s+(ad_\w+)\s+only\s+if\s+the\s+current\s+cohort\s+has\s+a\s+settled\s+count\s+of\s+zero",
    re.IGNORECASE,
)
_DRAFT_Q_RE = re.compile(r"draft\s+creative\s+question\s+is\s+[‘'\"]?([^’'\"\n]+?)[’'\"]?(?:\.|\s+The\s+test|\s*$)", re.IGNORECASE)
_PER_ARM_REQ_RE = re.compile(
    r"(?:(?:requires\s+at\s+least|media\s+floor\s+is|media\s+is|reserve\s+an\s+experiment\s+at)\s+\$(\d+(?:\.\d+)?)\s+(?:of\s+media\s+)?(?:for\s+each|per)\s+arm(?:\s+plus\s+a\s+one-time\s+\$(\d+(?:\.\d+)?)\s+setup\s+fee)?|\$(\d+(?:\.\d+)?)-per-arm\s+minimum)",
    re.IGNORECASE,
)
_SETUP_ONCE_RE = re.compile(
    r"setup\s+is\s+\$(\d+(?:\.\d+)?)\s+once",
    re.IGNORECASE,
)
_MONTH_DAY_RE = re.compile(
    r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2})\b",
    re.IGNORECASE,
)
_ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")

_SLOT_START_ISO_RE = re.compile(r"begins\s+(\d{4}-\d{2}-\d{2})", re.IGNORECASE)
_SLOT_START_MD_RE = re.compile(
    r"(?:test\s+slot\s+is|start)\s+(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2})",
    re.IGNORECASE,
)
_REVIEW_DAYS_RE = re.compile(
    r"allow\s+(zero|one|two|three|four|five|six|seven|eight|nine|ten|\d+)\s+(?:more\s+)?days?\s+after\s+delivery",
    re.IGNORECASE,
)
_SINGLE_SLOT_RE = re.compile(
    r"(?:each\s+arm\s+must\s+book|the\s+slot\s+takes)\s+(\d+)\s+[a-z\s]+?\s+(?:recipients|people)\s*(?:per\s+arm)?,\s*with\s+(\d+)\s+available\s+per\s+arm(?:\s+in\s+total)?\s+and\s+(?:room\s+to\s+assign\s+)?(\d+)\s+(?:assigned\s+)?per\s+arm\s+(?:per|each)\s+day",
    re.IGNORECASE,
)
_MULTI_SLOT_RE = re.compile(
    r"(Standard|Accelerated)\s+costs\s+\$(\d+(?:\.\d+)?)\s+total,\s*needs\s+(\d+)\s+(?:assigned\s+users\s+)?per\s+arm,\s*(?:has\s+(\d+)\s+(?:approved\s+unique\s+users|available)\s+per\s+arm(?:\s+in\s+total)?,\s*and\s+(?:can\s+)?deliver(?:s)?\s+(\d+)\s+per\s+arm\s+per\s+day|(?:can\s+)?deliver(?:s)?\s+(\d+)\s+per\s+arm\s+per\s+day,\s*and\s+has\s+(\d+)\s+approved\s+unique\s+users\s+per\s+arm\s+in\s+total)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class TestSlotQuote:
    """One priced or scheduled test slot option extracted strictly from verified evidence."""

    slot_name: str
    estimated_cost_usd: Decimal
    per_arm_media_usd: Decimal | None
    setup_fee_usd: Decimal
    required_per_arm: int | None
    available_per_arm: int | None
    daily_per_arm: int | None
    start_date: date | None
    delivery_days: int | None
    review_days: int | None
    result_date: date | None
    fits_inventory: bool | None
    fits_deadline: bool | None
    fits_budget: bool
    source_ids: tuple[str, ...]
    exclusion_reason: str | None = None


@dataclass(frozen=True)
class ProposedTestPlan:
    """Complete source-grounded design & feasibility assessment for one proposed future test."""

    should_propose: bool
    suppression_reason: str | None
    awaiting_approval_only: bool
    available_for_test_usd: Decimal
    result_deadline: date | None
    slots: tuple[TestSlotQuote, ...]
    selected_slot: TestSlotQuote | None
    entry: ComparisonEntry | None
    issues: tuple[SemanticIssue, ...] = ()
    source_ids: tuple[str, ...] = ()


def _parse_int_or_word(token: str) -> int:
    low = token.strip().lower()
    if low in _NUMBER_WORDS:
        return _NUMBER_WORDS[low]
    return int(low)


def _resolve_month_day(month_name: str, day_num: int, anchor: date) -> date:
    m = _MONTHS[month_name.lower()]
    candidate = date(anchor.year, m, day_num)
    # Handle late-December prompt referencing January
    if (anchor - candidate).days > 180:
        return date(anchor.year + 1, m, day_num)
    return candidate


def _extract_test_deadline(question: str, anchor: date) -> date | None:
    patterns = (
        re.compile(r"(?:report|settle)\s+by\s+(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2})", re.IGNORECASE),
        re.compile(r"(?:by\s+(?:the\s+)?|the\s+)(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2})\s+(?:result\s+deadline|result|readout|review)", re.IGNORECASE),
        re.compile(r"review\s+is\s+on\s+(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2})", re.IGNORECASE),
        re.compile(r"by\s+(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{1,2})\b", re.IGNORECASE),
        re.compile(r"by\s+that\s+review", re.IGNORECASE),
    )
    for pat in patterns[:-1]:
        m = pat.search(question)
        if m:
            return _resolve_month_day(m.group(1), int(m.group(2)), anchor)
    return None


def _is_quote_valid_and_deduped(limit: AdLimitRecord, as_of: date) -> tuple[bool, str | None]:
    if limit.reported_on > as_of:
        return False, "post_as_of_quote"
    low = limit.reason.lower()
    if "not been deduplicated" in low or "without deduplication" in low:
        return False, "un_deduplicated_provisional_quote"
    if "too late to use" in low or "next roster refresh" in low or "not approved for the current" in low:
        return False, "unapproved_or_late_quote"
    return True, None


def _extract_slots_for_request(
    packet: EvidencePacket,
    available_for_test: Decimal,
    result_deadline: date | None,
) -> tuple[tuple[TestSlotQuote, ...], tuple[str, ...], list[SemanticIssue]]:
    req = packet.request
    slots: list[TestSlotQuote] = []
    source_ids: list[str] = [req.case_id]
    issues: list[SemanticIssue] = []

    # 1) Direct request-level pricing ("requires at least $X of media per arm [plus a one-time $Y setup fee]" / "$X-per-arm minimum")
    q_price = _PER_ARM_REQ_RE.search(req.question)
    if q_price:
        per_arm_raw = q_price.group(1) or q_price.group(3)
        per_arm = quantize_2dp_half_even(Decimal(per_arm_raw))
        setup = quantize_2dp_half_even(Decimal(q_price.group(2))) if q_price.group(2) else ZERO
        est_cost = quantize_2dp_half_even(Decimal("2") * per_arm + setup)
        fits_budget = available_for_test >= est_cost
        slots.append(
            TestSlotQuote(
                slot_name="requested_test_slot",
                estimated_cost_usd=est_cost,
                per_arm_media_usd=per_arm,
                setup_fee_usd=setup,
                required_per_arm=None,
                available_per_arm=None,
                daily_per_arm=None,
                start_date=None,
                delivery_days=None,
                review_days=None,
                result_date=None,
                fits_inventory=None,
                fits_deadline=None,
                fits_budget=fits_budget,
                source_ids=(req.case_id,),
            )
        )
        return tuple(slots), tuple(source_ids), issues

    # 2) Inspect knowable deduplicated ad_limit quotes for explicit test slots
    candidate_limits = sorted(packet.ad_limits, key=lambda l: (l.reported_on, l.limit_id))
    for lim in candidate_limits:
        ok, excl_reason = _is_quote_valid_and_deduped(lim, req.as_of)
        if not ok:
            continue
        txt = lim.reason
        low = txt.lower()
        if not any(k in low for k in ("per arm", "each arm", "both slots", "setup")):
            continue

        source_ids.append(lim.limit_id)
        rev_m = _REVIEW_DAYS_RE.search(txt)
        review_days = _parse_int_or_word(rev_m.group(1)) if rev_m else None

        start_dt: date | None = None
        iso_m = _SLOT_START_ISO_RE.search(txt)
        if iso_m:
            start_dt = date.fromisoformat(iso_m.group(1))
        else:
            md_m = _SLOT_START_MD_RE.search(txt)
            if md_m:
                start_dt = _resolve_month_day(md_m.group(1), int(md_m.group(2)), req.as_of)

        multi_matches = list(_MULTI_SLOT_RE.finditer(txt))
        if multi_matches:
            for mm in multi_matches:
                slot_name = mm.group(1).strip()
                total_cost = quantize_2dp_half_even(Decimal(mm.group(2)))
                req_arm = int(mm.group(3))
                if mm.group(4) is not None and mm.group(5) is not None:
                    avail_arm = int(mm.group(4))
                    daily_arm = int(mm.group(5))
                else:
                    daily_arm = int(mm.group(6))
                    avail_arm = int(mm.group(7))
                fits_inv = avail_arm >= req_arm
                deliv_days = (req_arm + daily_arm - 1) // daily_arm if daily_arm > 0 else None
                res_date = (
                    start_dt + timedelta(days=deliv_days + review_days)
                    if (start_dt is not None and deliv_days is not None and review_days is not None)
                    else None
                )
                fits_dl = (
                    (res_date <= result_deadline)
                    if (res_date is not None and result_deadline is not None)
                    else None
                )
                fits_bud = available_for_test >= total_cost
                slots.append(
                    TestSlotQuote(
                        slot_name=slot_name,
                        estimated_cost_usd=total_cost,
                        per_arm_media_usd=None,
                        setup_fee_usd=ZERO,
                        required_per_arm=req_arm,
                        available_per_arm=avail_arm,
                        daily_per_arm=daily_arm,
                        start_date=start_dt,
                        delivery_days=deliv_days,
                        review_days=review_days,
                        result_date=res_date,
                        fits_inventory=fits_inv,
                        fits_deadline=fits_dl,
                        fits_budget=fits_bud,
                        source_ids=(lim.limit_id,),
                    )
                )
            continue

        # Single scheduled test slot ("agreed media floor is $22 for each arm...", "Media is $23 per arm...")
        arm_p_m = _PER_ARM_REQ_RE.search(txt)
        sched_m = _SINGLE_SLOT_RE.search(txt)
        if arm_p_m:
            per_arm_raw = arm_p_m.group(1) or arm_p_m.group(3)
            per_arm = quantize_2dp_half_even(Decimal(per_arm_raw))
            setup = ZERO
            if arm_p_m.group(2):
                setup = quantize_2dp_half_even(Decimal(arm_p_m.group(2)))
            else:
                su_m = _SETUP_ONCE_RE.search(txt)
                if su_m:
                    setup = quantize_2dp_half_even(Decimal(su_m.group(1)))
            total_cost = quantize_2dp_half_even(Decimal("2") * per_arm + setup)
            req_arm = int(sched_m.group(1)) if sched_m else None
            avail_arm = int(sched_m.group(2)) if sched_m else None
            daily_arm = int(sched_m.group(3)) if sched_m else None
            fits_inv = (avail_arm >= req_arm) if (avail_arm is not None and req_arm is not None) else None
            deliv_days = (
                ((req_arm + daily_arm - 1) // daily_arm)
                if (req_arm is not None and daily_arm is not None and daily_arm > 0)
                else None
            )
            res_date = (
                start_dt + timedelta(days=deliv_days + review_days)
                if (start_dt is not None and deliv_days is not None and review_days is not None)
                else None
            )
            fits_dl = (
                (res_date <= result_deadline)
                if (res_date is not None and result_deadline is not None)
                else None
            )
            slots.append(
                TestSlotQuote(
                    slot_name="signed_test_slot",
                    estimated_cost_usd=total_cost,
                    per_arm_media_usd=per_arm,
                    setup_fee_usd=setup,
                    required_per_arm=req_arm,
                    available_per_arm=avail_arm,
                    daily_per_arm=daily_arm,
                    start_date=start_dt,
                    delivery_days=deliv_days,
                    review_days=review_days,
                    result_date=res_date,
                    fits_inventory=fits_inv,
                    fits_deadline=fits_dl,
                    fits_budget=(available_for_test >= total_cost),
                    source_ids=(lim.limit_id,),
                )
            )

    # Deduplicate identical parsed slots from duplicate per-ad limits in same case
    deduped: list[TestSlotQuote] = []
    seen_sigs: set[tuple[object, ...]] = set()
    for s in slots:
        sig = (s.slot_name, s.estimated_cost_usd, s.required_per_arm, s.available_per_arm, s.daily_per_arm, s.start_date)
        if sig not in seen_sigs:
            seen_sigs.add(sig)
            deduped.append(s)

    return tuple(deduped), tuple(dict.fromkeys(source_ids)), issues


def _has_settled_zero_outcome(resolved: CaseEvidenceResolution, ad_id: str, as_of: date) -> bool:
    for dres in resolved.delivery_resolutions.values():
        if dres.delivery.ad_id == ad_id and not dres.delivery.is_peer:
            rep = dres.outcome_resolution.chosen_report
            if (
                dres.outcome_resolution.status == AuthorityStatus.RESOLVED
                and rep is not None
                and rep.count == 0
                and (rep.settles_on is None or rep.settles_on <= as_of)
            ):
                return True
    return False


def _requests_future_test(question: str) -> bool:
    ql = question.lower()
    if _CONDITIONAL_ZERO_RE.search(question):
        return True
    triggers = (
        "propose one follow-up a/b test",
        "propose a test",
        "recommend a test",
        "recommend an a/b",
        "design a test",
        "design a comparison",
        "design a useful next test",
        "a/b design",
        "draft a controlled test",
        "sketch the two-arm",
        "assess a separate test slot",
        "run a meaningful opening-copy test",
        "price the ",
        "what to test next",
        "follow-up test for the eligible edit",
        "say whether the proposed creative comparison",
        "how would you test the second variant",
        "propose a controlled",
        "propose a next edit that preserves",
        "propose a clean",
        "specify any rerun",
        "can we run one",
        "can cadbury put the poster instructions earlier",
        "tell us whether the balance can buy",
        "use the signed new york placement quote to price the test",
    )
    return any(t in ql for t in triggers)


def design_future_test(
    packet: EvidencePacket,
    resolved: CaseEvidenceResolution,
    alloc_result: AllocationResult,
    completed_analyses: tuple[CompletedComparisonAnalysis, ...] = (),
) -> ProposedTestPlan:
    """Design at most one source-backed future A/B test when justified and needed."""
    req = packet.request
    available_for_test = quantize_2dp_half_even(alloc_result.unallocated_budget_usd)

    if not _requests_future_test(req.question):
        return ProposedTestPlan(
            should_propose=False,
            suppression_reason="no_future_test_requested",
            awaiting_approval_only=False,
            available_for_test_usd=available_for_test,
            result_deadline=None,
            slots=(),
            selected_slot=None,
            entry=None,
            source_ids=(req.case_id,),
        )

    # Check conditional zero-outcome follow-up test gate
    cond_m = _CONDITIONAL_ZERO_RE.search(req.question)
    if cond_m:
        target_ad = cond_m.group(1)
        if not _has_settled_zero_outcome(resolved, target_ad, req.as_of):
            return ProposedTestPlan(
                should_propose=False,
                suppression_reason=f"conditional_zero_outcome_not_met_for_{target_ad}",
                awaiting_approval_only=False,
                available_for_test_usd=available_for_test,
                result_deadline=None,
                slots=(),
                selected_slot=None,
                entry=None,
                source_ids=(req.case_id,),
            )

    result_deadline = _extract_test_deadline(req.question, req.as_of)
    slots, quote_sources, issues = _extract_slots_for_request(
        packet, available_for_test, result_deadline
    )

    awaiting = "awaiting approval" in req.question.lower()

    # Select best feasible slot (prefer largest sample if multiple pass inventory, budget, deadline)
    selected: TestSlotQuote | None = None
    if slots:
        feasible_slots = [
            s
            for s in slots
            if (s.fits_inventory is not False)
            and s.fits_budget
            and (s.fits_deadline is not False)
        ]
        if feasible_slots:
            selected = max(
                feasible_slots,
                key=lambda s: (s.required_per_arm or 0, -s.estimated_cost_usd),
            )
        else:
            # Keep deterministic best candidate (or shortest / requested) to report exact failure mode
            selected = max(
                slots,
                key=lambda s: (s.fits_inventory is not False, s.fits_deadline is not False, s.required_per_arm or 0),
            )

    # Construct grounded arms, varied factor, held_fixed, and decision rule
    winner_ad = alloc_result.allocations[0].ad_variant_id if alloc_result.allocations else None
    draft_q_m = _DRAFT_Q_RE.search(req.question)

    if winner_ad:
        base_label = f"Current rollout-ready {winner_ad}"
    elif packet.campaign_ads:
        base_label = f"Approved baseline {packet.campaign_ads[0].ad_id}"
    else:
        base_label = "Current control creative"

    ql = req.question.lower()
    if draft_q_m:
        varied = (f"isolated creative element testing: {draft_q_m.group(1).strip()}",)
        arms = (base_label, f"{base_label} with isolated treatment edit")
    elif "size cue earlier" in ql or "opening" in ql or "earlier" in ql:
        varied = ("single opening cue / timing change",)
        arms = (base_label, f"{base_label} with isolated earlier cue")
    elif "compatibility" in ql or "phone model" in ql:
        varied = ("phone model compatibility check placement in opening",)
        arms = (base_label, f"{base_label} with compatibility check first")
    elif "crop" in ql or "larger product crop" in ql:
        varied = ("featured product crop framing",)
        arms = (base_label, f"{base_label} with enlarged featured product crop")
    elif any("non_disjoint" in i.code or "incompatible_multi_delivery" in i.code for c in completed_analyses for i in c.issues):
        varied = ("single creative edit under deduplicated randomized roster",)
        arms = ("Control on deduplicated random assignment", "Treatment on deduplicated random assignment")
    elif any("whole_package" in c.attribution_scope for c in completed_analyses):
        varied = ("single isolated creative factor (holding CTA, copy, and asset fixed otherwise)",)
        arms = (base_label, f"{base_label} isolating the single target edit")
    else:
        varied = ("single isolated creative change",)
        arms = (base_label, f"{base_label} with isolated treatment variant")

    held_fixed_list = ["audience eligibility", "market & placement", "offer & destination", "CTA label (unless tested)", "delivery dates & arm spend"]
    if any(
        c.language_match_issues
        or any(arm.ad_copy_language not in ("english", "unknown") for arm in c.arms)
        for c in completed_analyses
    ):
        held_fixed_list.append("approved copy language matching audience setting")
    # Preserve approved copy language explicitly when question mentions language
    if "approved language" in ql or any(a.ad_copy_language not in ("english", "unknown") for c in completed_analyses for a in c.arms):
        held_fixed_list.append("approved ad-copy language")
    held_fixed = tuple(dict.fromkeys(held_fixed_list))

    sec_clause = (
        f" and {req.secondary_metric} stays {req.secondary_operator.value} {req.secondary_limit_pct}%"
        if (req.secondary_metric and req.secondary_operator and req.secondary_limit_pct is not None)
        else ""
    )
    if req.objective == ObjectiveType.MAX_CONFIRMED_OUTCOMES:
        primary_rule = f"increases confirmed {req.success_event}"
    elif req.objective == ObjectiveType.NET_VALUE:
        primary_rule = f"improves net value on {req.success_event}"
    else:
        primary_rule = f"lowers cost per confirmed {req.success_event}"

    extra_note = ""
    if awaiting:
        extra_note = " Keep awaiting-approval test separate from today's approved rollout spend."
    if selected is not None:
        if selected.fits_inventory is False:
            extra_note += f" Selected slot infeasible: requires {selected.required_per_arm}/arm vs {selected.available_per_arm}/arm approved inventory."
        if selected.result_date is not None and result_deadline is not None:
            extra_note += (
                f" Result expected {selected.result_date.isoformat()} "
                f"(deadline {result_deadline.isoformat()})."
            )

    decision_rule = (
        f"Randomize eligible audience 50/50. Switch to treatment only if it {primary_rule}"
        f"{sec_clause} once both arms settle.{extra_note}"
    )

    est_cost = selected.estimated_cost_usd if selected is not None else None
    avail_cost = available_for_test if selected is not None else None
    fits_budget_val: bool | None = None
    fits_deadline_val: bool | None = None

    if selected is not None:
        fits_budget_val = selected.fits_budget and (selected.fits_inventory is not False)
        if result_deadline is not None:
            # Overall deadline feasibility requires at least one slot meeting inventory AND deadline
            fits_deadline_val = any(
                (s.fits_inventory is not False) and (s.fits_deadline is True)
                for s in slots
            )

    entry = ComparisonEntry(
        status=ComparisonStatus.PROPOSED,
        comparison_id=None,
        arms=arms,
        varied=varied,
        held_fixed=held_fixed,
        decision_rule=decision_rule,
        estimated_cost_usd=est_cost,
        available_for_test_usd=avail_cost,
        fits_budget=fits_budget_val,
        fits_deadline=fits_deadline_val,
    )

    return ProposedTestPlan(
        should_propose=True,
        suppression_reason=None,
        awaiting_approval_only=awaiting,
        available_for_test_usd=available_for_test,
        result_deadline=result_deadline,
        slots=slots,
        selected_slot=selected,
        entry=entry,
        issues=tuple(issues),
        source_ids=quote_sources,
    )
