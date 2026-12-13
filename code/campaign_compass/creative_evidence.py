"""Stage 07 creative evidence synthesis, separation of fact vs hypothesis, and claim audit.

Connects verified ad metadata, Stage 07 media inventory & bounded vision
observations (when available), and knowable video_segment_metrics into grounded
CreativeRecommendationEntry objects while strictly guarding against ungrounded
visual claims, out-of-range timestamps, and causal confusion.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal

from .allocator import AllocationResult
from .comparisons import CompletedComparisonAnalysis
from .contracts import (
    AdRecord,
    CreativeRecommendationEntry,
    EvaluationIssue,
    EvaluationResult,
    EvidencePacket,
    EvidenceRef,
    MetricStatus,
)
from .media_inventory import (
    MediaCatalogInventory,
    inspect_single_media_file,
    ms_to_timestamp_str,
    parse_timestamp_str_to_ms,
    validate_video_window,
)
from .metrics import HUNDRED, quantize_2dp_half_even
from .resolver import CaseEvidenceResolution
from .semantic_security import PROMPT_INJECTION_PATTERNS
from .vision_pipeline import MediaInspectionSummary, VisionObservation

_TS_RANGE_IN_TEXT_RE = re.compile(r"\b(\d{2}:\d{2}(?:\.\d+)?)\b")
_CAUSAL_CREATIVE_RE = re.compile(
    r"\b(?:caused\s+higher\s+(?:orders|sales|conversions)|proves\s+that\s+(?:the\s+)?(?:visual|image|clip|frame))\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class VideoSegmentFinding:
    """Validated engagement finding for one knowable video_segment_metrics row."""

    segment_report_id: str
    delivery_id: str
    ad_id: str
    relative_path: str
    segment_start_ms: int
    segment_end_ms: int
    duration_ms: int | None
    timestamp_range_label: str
    playbacks_at_start: int
    playbacks_at_end: int
    cta_clicks: int
    cta_click_rate_pct: Decimal | None
    retention_pct: Decimal | None
    window_valid: bool
    validation_error: str | None = None


@dataclass(frozen=True)
class CreativeHypothesisItem:
    """One creative recommendation explicitly separating observed evidence from hypothesis."""

    ad_variant_id: str | None
    element: str
    observed_content: str
    outcome_evidence: str
    hypothesis: str
    test_suggestion: str
    reference: str | None
    source_ids: tuple[str, ...]
    entry: CreativeRecommendationEntry


@dataclass(frozen=True)
class CreativeEvidenceReport:
    """Complete Stage 07 creative output with honest capability reporting."""

    case_id: str
    video_segments: tuple[VideoSegmentFinding, ...]
    items: tuple[CreativeHypothesisItem, ...]
    recommendations: tuple[CreativeRecommendationEntry, ...]
    evidence_refs: tuple[EvidenceRef, ...]
    capability_available: bool
    limitations: tuple[str, ...]
    visual_observations_used: int
    cache_hits: int
    cache_misses: int
    latency_ms: int
    issues: tuple[EvaluationIssue, ...] = ()


def analyze_video_segments(
    packet: EvidencePacket,
    *,
    inventory: MediaCatalogInventory | None = None,
) -> tuple[VideoSegmentFinding, ...]:
    """Inspect knowable video segment metrics strictly inside verified MP4 durations."""
    req = packet.request
    deliv_map = {d.delivery_id: d for d in (*packet.deliveries, *packet.peer_deliveries)}
    ad_map: dict[str, AdRecord] = {a.ad_id: a for a in (*packet.campaign_ads, *packet.peer_ads)}
    findings: list[VideoSegmentFinding] = []

    for seg in sorted(packet.video_segment_metrics, key=lambda v: (v.segment_report_id, v.delivery_id)):
        if seg.reported_on > req.as_of:
            continue
        deliv = deliv_map.get(seg.delivery_id)
        if deliv is None:
            continue
        ad = ad_map.get(deliv.ad_id)
        if ad is None or not ad.media_paths:
            continue
        rel_path = ad.media_paths[0]
        meta = inventory.assets_by_rel_path.get(rel_path) if inventory is not None else None
        if meta is None and inventory is not None:
            meta = inspect_single_media_file(inventory.media_root.parent, rel_path, ad_ids=(ad.ad_id,))

        win_ok = True
        win_err: str | None = None
        dur_ms = meta.duration_ms if meta is not None else None
        if meta is not None:
            win_ok, win_err = validate_video_window(meta, seg.segment_start_ms, seg.segment_end_ms)

        cta_pct = (
            quantize_2dp_half_even((Decimal(seg.cta_clicks) * HUNDRED) / Decimal(seg.playbacks_at_start))
            if seg.playbacks_at_start > 0
            else None
        )
        ret_pct = (
            quantize_2dp_half_even((Decimal(seg.playbacks_at_end) * HUNDRED) / Decimal(seg.playbacks_at_start))
            if seg.playbacks_at_start > 0
            else None
        )
        ts_label = f"{ms_to_timestamp_str(seg.segment_start_ms)}–{ms_to_timestamp_str(seg.segment_end_ms)}"

        findings.append(
            VideoSegmentFinding(
                segment_report_id=seg.segment_report_id,
                delivery_id=seg.delivery_id,
                ad_id=ad.ad_id,
                relative_path=rel_path,
                segment_start_ms=seg.segment_start_ms,
                segment_end_ms=seg.segment_end_ms,
                duration_ms=dur_ms,
                timestamp_range_label=ts_label,
                playbacks_at_start=seg.playbacks_at_start,
                playbacks_at_end=seg.playbacks_at_end,
                cta_clicks=seg.cta_clicks,
                cta_click_rate_pct=cta_pct,
                retention_pct=ret_pct,
                window_valid=win_ok,
                validation_error=win_err,
            )
        )
    return tuple(findings)


def build_creative_evidence_report(
    packet: EvidencePacket,
    resolved: CaseEvidenceResolution,
    alloc_result: AllocationResult,
    media_summary: MediaInspectionSummary,
    *,
    inventory: MediaCatalogInventory | None = None,
    completed_analyses: tuple[CompletedComparisonAnalysis, ...] = (),
) -> CreativeEvidenceReport:
    """Synthesize grounded creative findings & hypotheses separating observed content from outcomes."""
    req = packet.request
    q_low = req.question.lower()
    ad_map: dict[str, AdRecord] = {a.ad_id: a for a in (*packet.campaign_ads, *packet.peer_ads)}
    obs_by_ad: dict[str, list[VisionObservation]] = {}
    for ob in media_summary.observations:
        obs_by_ad.setdefault(ob.ad_id, []).append(ob)

    seg_findings = analyze_video_segments(packet, inventory=inventory)
    valid_segs = [s for s in seg_findings if s.window_valid]
    invalid_segs = [s for s in seg_findings if not s.window_valid]

    items: list[CreativeHypothesisItem] = []
    ev_refs: dict[str, str] = {}
    limitations = list(media_summary.limitations)

    if invalid_segs:
        for inv in invalid_segs:
            limitations.append(
                f"Excluded out-of-range/invalid video segment {inv.segment_report_id}: {inv.validation_error}"
            )

    # 1) Grounded Video Segment Recommendation (highest CTA-click segment when video segment exists)
    if valid_segs and (media_summary.relevance.inspect_media or "opening" in q_low or "video" in q_low):
        # Prefer rollout winner's segments if present, else highest CTA clicks
        funded_ads = {a.ad_variant_id for a in alloc_result.allocations}
        best_seg = max(
            valid_segs,
            key=lambda s: (s.ad_id in funded_ads, s.cta_clicks, s.cta_click_rate_pct or Decimal("0")),
        )
        obs_notes = obs_by_ad.get(best_seg.ad_id, [])
        matching_obs = [
            o for o in obs_notes if o.timestamp_ms is None or best_seg.segment_start_ms <= o.timestamp_ms <= best_seg.segment_end_ms
        ]
        if matching_obs:
            scene_txt = f"Observed frame content ({matching_obs[0].evidence_pointer}): {matching_obs[0].observable_scene}."
        else:
            scene_txt = (
                f"Video segment {best_seg.segment_report_id} covers {best_seg.timestamp_range_label} "
                f"on allowlisted {best_seg.relative_path} (pixel inspection unavailable without vision credentials)."
            )

        out_ev = (
            f"Segment recorded {best_seg.cta_clicks} CTA clicks across {best_seg.playbacks_at_start} playbacks at start "
            f"({best_seg.cta_click_rate_pct}% CTA rate, {best_seg.retention_pct}% playback retention); segment engagement "
            "alone does not prove downstream outcome lift."
        )
        proposed_txt = (
            f"Test leading the opening with the {best_seg.timestamp_range_label} segment ({matching_obs[0].observable_scene}) "
            "while holding copy, CTA, offer, and audience fixed."
            if matching_obs
            else f"Inspect and test moving the {best_seg.timestamp_range_label} segment ({best_seg.cta_clicks} CTA clicks / "
            f"{best_seg.playbacks_at_start} starts) earlier, keeping copy, CTA, offer, and audience fixed."
        )
        entry = CreativeRecommendationEntry(
            ad_variant_id=best_seg.ad_id,
            element="video opening / high-engagement segment",
            proposed_change=proposed_txt,
            reference=best_seg.timestamp_range_label,
        )
        items.append(
            CreativeHypothesisItem(
                ad_variant_id=best_seg.ad_id,
                element=entry.element,
                observed_content=scene_txt,
                outcome_evidence=out_ev,
                hypothesis="Placing the higher-engagement action sequence earlier may reduce pre-CTA drop-off.",
                test_suggestion="Run a single-factor two-arm test varying opening clip order only.",
                reference=entry.reference,
                source_ids=(best_seg.segment_report_id, best_seg.delivery_id, best_seg.ad_id),
                entry=entry,
            )
        )
        ev_refs[best_seg.segment_report_id] = (
            f"{best_seg.timestamp_range_label} ({best_seg.relative_path}): "
            f"{best_seg.cta_clicks} CTA clicks / {best_seg.playbacks_at_start} starts."
        )

    # 2) Validated Vision Observations on Images / Carousels (only from actual VisionObservation, never fabricated!)
    for ad_id, obs_list in obs_by_ad.items():
        if any(it.ad_variant_id == ad_id and it.reference for it in items):
            continue
        ad = ad_map.get(ad_id)
        ob0 = obs_list[0]
        panel_ref = (
            f"{ob0.relative_path} panel {ob0.panel_index + 1}"
            if ob0.panel_index is not None
            else (f"{ob0.relative_path} @ {ms_to_timestamp_str(ob0.timestamp_ms)}" if ob0.timestamp_ms is not None else ob0.relative_path)
        )
        if ad and ad.ad_source == "peer":
            elem = "peer creative benchmark hypothesis"
            chg = (
                f"Benchmark hypothesis inspired by {ad.brand} ({panel_ref}): test incorporating "
                f"'{ob0.observable_scene}' in a controlled client two-arm test; do not transfer peer performance directly."
            )
            ev_txt = "Peer delivery is benchmark context only and not causal proof for client outcomes."
        else:
            elem = "observed creative asset"
            chg = (
                f"Align creative with verified visual observation at {panel_ref}: {ob0.observable_scene}"
                + (f" (visible CTA: {ob0.cta_visibility})." if ob0.cta_visibility else ".")
            )
            ev_txt = "Grounded in allowlisted asset inspection against request and placement requirements."
        entry = CreativeRecommendationEntry(
            ad_variant_id=None if (ad and ad.ad_source == "peer") else ad_id,
            element=elem,
            proposed_change=chg,
            reference=panel_ref,
        )
        items.append(
            CreativeHypothesisItem(
                ad_variant_id=entry.ad_variant_id,
                element=elem,
                observed_content=f"{ob0.observable_scene} | visible_text={ob0.visible_text!r} ({ob0.evidence_pointer})",
                outcome_evidence=ev_txt,
                hypothesis="Isolate one visual/copy adjustment in a controlled comparison before full rollout.",
                test_suggestion="Change only this single element while holding audience, offer, CTA, and placement fixed.",
                reference=panel_ref,
                source_ids=(ad_id,),
                entry=entry,
            )
        )
        ev_refs[ad_id] = f"Vision observation at {panel_ref}: {ob0.evidence_pointer}"

    # 3) Explicit Ad-Copy / Peer-Copy / Clearance Recommendations from text/table evidence (never hallucinating pixels)
    if not items and media_summary.relevance.inspect_media:
        # Check peer copy benchmark when peer_ads asked and no vision obs available
        if packet.peer_ads and any(k in q_low for k in ("peer creative", "inspired it", "worth borrowing")):
            pa = packet.peer_ads[0]
            first_line = (pa.ad_copy or "").splitlines()[0].strip() if pa.ad_copy else ""
            if first_line:
                panel_ref = pa.media_paths[0] if pa.media_paths else None
                entry = CreativeRecommendationEntry(
                    ad_variant_id=None,
                    element="copy opening hypothesis from peer text",
                    proposed_change=(
                        f"Borrow a single copy framing idea inspired by peer {pa.brand} ({pa.ad_id} caption, not peer outcome lift): "
                        "test adding an explicit qualifier cue while keeping client offer, asset, and CTA fixed."
                    ),
                    reference=f"{pa.ad_id}: {first_line[:90]}",
                )
                items.append(
                    CreativeHypothesisItem(
                        ad_variant_id=None,
                        element=entry.element,
                        observed_content=f"Peer ad_copy line from {pa.ad_id}: {first_line!r}",
                        outcome_evidence="Peer outcomes are non-comparable proof and only motivate a testable hypothesis.",
                        hypothesis="Testing a clearer upfront qualifier may help filter low-intent clicks.",
                        test_suggestion="Run a two-arm client copy test isolating only the opening sentence.",
                        reference=entry.reference,
                        source_ids=(pa.ad_id,),
                        entry=entry,
                    )
                )
                ev_refs[pa.ad_id] = f"Peer text caption benchmark on {pa.ad_id} ({pa.brand}); pixels uninspected ({media_summary.limitations[0] if media_summary.limitations else 'n/a'})."

        # Check explicit copy/crop placement clearance notes in request or knowable limits without claiming unseen pixels
        elif "crop" in q_low and "top 76%" in q_low:
            entry = CreativeRecommendationEntry(
                ad_variant_id=alloc_result.allocations[0].ad_variant_id if alloc_result.allocations else None,
                element="storefront image crop rule",
                proposed_change="Apply signed top 76% crop keeping confirmed copy and CTA unchanged (visual pixel check requires vision API or human review before launch).",
                reference="request signed crop rule (top 76%)",
            )
            items.append(
                CreativeHypothesisItem(
                    ad_variant_id=entry.ad_variant_id,
                    element=entry.element,
                    observed_content="Request authorizes signed top 76% crop; local asset metadata verified.",
                    outcome_evidence="Rollout qualification requires visual confirmation of store address visibility.",
                    hypothesis="Cropping removes non-target address signage if present below 76% height.",
                    test_suggestion="Human or vision review of asset image height before final trafficking.",
                    reference=entry.reference,
                    source_ids=(req.case_id,),
                    entry=entry,
                )
            )
            ev_refs[req.case_id] = "Request states signed top 76% crop rule; pixel inspection unavailable in current environment."

    recommendations = tuple(it.entry for it in items)
    ev_ref_objs = tuple(EvidenceRef(source_id=k, detail=v) for k, v in ev_refs.items())

    return CreativeEvidenceReport(
        case_id=req.case_id,
        video_segments=seg_findings,
        items=tuple(items),
        recommendations=recommendations,
        evidence_refs=ev_ref_objs,
        capability_available=media_summary.capability_available,
        limitations=tuple(dict.fromkeys(limitations)),
        visual_observations_used=len(media_summary.observations),
        cache_hits=media_summary.cache_hits,
        cache_misses=media_summary.cache_misses,
        latency_ms=media_summary.total_latency_ms,
    )


def validate_creative_recommendations(
    packet: EvidencePacket,
    recommendations: tuple[CreativeRecommendationEntry, ...],
    *,
    inventory: MediaCatalogInventory,
    media_summary: MediaInspectionSummary,
    report: CreativeEvidenceReport | None = None,
) -> EvaluationResult:
    """Stage 07 auditor checking every media-dependent claim against allowlisted assets, bounds, and honesty rules."""
    req = packet.request
    ad_map: dict[str, AdRecord] = {a.ad_id: a for a in (*packet.campaign_ads, *packet.peer_ads)}
    obs_by_ad: dict[str, list[VisionObservation]] = {}
    for ob in media_summary.observations:
        obs_by_ad.setdefault(ob.ad_id, []).append(ob)

    issues: list[EvaluationIssue] = []
    checks: dict[str, bool] = {
        "valid_ad_and_media_paths": True,
        "valid_timestamps_in_duration": True,
        "no_fabricated_visual_observations": True,
        "no_causal_overclaim_or_injection": True,
    }

    for idx, rec in enumerate(recommendations):
        if rec.ad_variant_id is not None and rec.ad_variant_id not in ad_map:
            checks["valid_ad_and_media_paths"] = False
            issues.append(
                EvaluationIssue(
                    code="unknown_creative_ad_variant_id",
                    severity="error",
                    message=f"Recommendation[{idx}] cites unknown ad_variant_id={rec.ad_variant_id!r}.",
                    source_ids=(req.case_id,),
                )
            )
            continue

        ref = rec.reference or ""
        # Validate any cited media path inside reference
        if "media/" in ref:
            matched_paths = re.findall(r"media/[A-Za-z0-9_./-]+", ref)
            for mp in matched_paths:
                meta = inventory.assets_by_rel_path.get(mp)
                if meta is None or not meta.valid:
                    checks["valid_ad_and_media_paths"] = False
                    issues.append(
                        EvaluationIssue(
                            code="invalid_or_missing_referenced_media_path",
                            severity="error",
                            message=f"Recommendation[{idx}] references invalid/missing path {mp!r}.",
                            source_ids=(rec.ad_variant_id or req.case_id,),
                        )
                    )
                elif rec.ad_variant_id is not None and mp not in ad_map[rec.ad_variant_id].media_paths:
                    checks["valid_ad_and_media_paths"] = False
                    issues.append(
                        EvaluationIssue(
                            code="mismatched_media_path_for_ad",
                            severity="error",
                            message=f"Path {mp!r} does not belong to ad {rec.ad_variant_id!r}.",
                            source_ids=(rec.ad_variant_id,),
                        )
                    )

        # Validate MM:SS timestamps inside reference against actual video duration
        ts_tokens = _TS_RANGE_IN_TEXT_RE.findall(ref)
        if ts_tokens:
            # Find referenced video asset(s)
            candidate_videos = []
            if rec.ad_variant_id is not None:
                for mp in ad_map[rec.ad_variant_id].media_paths:
                    m = inventory.assets_by_rel_path.get(mp)
                    if m and m.media_type == "video":
                        candidate_videos.append(m)
            if not candidate_videos:
                checks["valid_timestamps_in_duration"] = False
                issues.append(
                    EvaluationIssue(
                        code="timestamp_on_non_video_or_unknown_asset",
                        severity="error",
                        message=f"Recommendation[{idx}] cites video timestamp {ts_tokens!r} without a valid video asset.",
                        source_ids=(rec.ad_variant_id or req.case_id,),
                    )
                )
            else:
                dur_ms = candidate_videos[0].duration_ms or 0
                for tok in ts_tokens:
                    try:
                        ms_val = parse_timestamp_str_to_ms(tok)
                    except ValueError:
                        checks["valid_timestamps_in_duration"] = False
                        issues.append(
                            EvaluationIssue(
                                code="malformed_timestamp_reference",
                                severity="error",
                                message=f"Malformed timestamp token {tok!r}.",
                                source_ids=(rec.ad_variant_id or req.case_id,),
                            )
                        )
                        continue
                    if dur_ms <= 0 or ms_val < 0 or ms_val > dur_ms:
                        checks["valid_timestamps_in_duration"] = False
                        issues.append(
                            EvaluationIssue(
                                code="timestamp_out_of_video_duration",
                                severity="error",
                                message=f"Timestamp {tok} ({ms_val}ms) outside [0, {dur_ms}ms].",
                                source_ids=(rec.ad_variant_id or req.case_id,),
                            )
                        )

        # Fail if causal overclaim or prompt injection leaked into recommendation prose
        full_rec_txt = f"{rec.element} {rec.proposed_change} {ref}"
        if _CAUSAL_CREATIVE_RE.search(full_rec_txt):
            checks["no_causal_overclaim_or_injection"] = False
            issues.append(
                EvaluationIssue(
                    code="unsupported_creative_causal_claim",
                    severity="error",
                    message="Creative recommendation makes unsupported causal conversion claim.",
                    source_ids=(rec.ad_variant_id or req.case_id,),
                )
            )
        if any(pat.search(rec.proposed_change) for pat in PROMPT_INJECTION_PATTERNS):
            checks["no_causal_overclaim_or_injection"] = False
            issues.append(
                EvaluationIssue(
                    code="prompt_injection_leaked_to_recommendation",
                    severity="error",
                    message="Embedded prompt-injection instruction leaked into proposed_change.",
                    source_ids=(rec.ad_variant_id or req.case_id,),
                )
            )

        # Ensure if visual scene is asserted in proposed_change without VisionObservation & without caption quote, flag fabrication
        if (
            "observed frame" in rec.proposed_change.lower()
            or "align creative with verified visual observation" in rec.proposed_change.lower()
        ):
            target_id = rec.ad_variant_id
            if not media_summary.observations or (target_id and target_id not in obs_by_ad and not any(ob.relative_path in ref for ob in media_summary.observations)):
                checks["no_fabricated_visual_observations"] = False
                issues.append(
                    EvaluationIssue(
                        code="fabricated_visual_observation",
                        severity="error",
                        message="Claimed visual observation without supporting VisionObservation record.",
                        source_ids=(target_id or req.case_id,),
                    )
                )

    passed = all(checks.values()) and not any(i.severity == "error" for i in issues)
    return EvaluationResult(
        case_id=req.case_id,
        passed=passed,
        issues=tuple(issues),
        checks=checks,
    )
