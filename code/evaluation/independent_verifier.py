"""Structurally independent Stage 09 evaluator reading raw CSV and read-only SQLite.

Does NOT import campaign_compass allocator, decision, comparisons, or test_designer
calculation logic. Recomputes structural integrity, provenance, as_of cutoffs,
authorities, primary/secondary metrics, caps, incentive net value, knapsack/block
rules, A/B pooling/causal discipline, test feasibility, media timestamp bounds,
and stratified semantic coverage directly from source tables.
"""

from __future__ import annotations

import csv
import json
import re
import sqlite3
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation, ROUND_FLOOR, ROUND_HALF_EVEN
from pathlib import Path
from typing import Any, Literal

try:
    import av  # type: ignore[import-untyped]
except ImportError:  # pragma: no cover
    av = None  # type: ignore[assignment]

EXPECTED_COLUMNS: tuple[str, ...] = (
    "case_id",
    "allocations_json",
    "unallocated_budget_usd",
    "decision_metrics_json",
    "creative_recommendations_json",
    "comparisons_json",
    "evidence_refs_json",
    "rationale",
)
EXPECTED_HEADER = ",".join(EXPECTED_COLUMNS)

VALID_METRIC_STATUSES = frozenset({"confirmed", "pending", "unavailable", "partial_window", "projected"})
VALID_OPERATORS = frozenset({"<=", "<", ">=", ">", "="})

QUANT_2DP = Decimal("0.01")
ZERO = Decimal("0")
HUNDRED = Decimal("100")

_INLINE_ID_RE = re.compile(
    r"\b(?:case|ad|scope|delivery|outcome-report|secondary-report|ad-limit|ab-test|video-segment)_(?=[^_\s]*\d)[A-Za-z0-9_-]+\b"
)
_DOLLAR_RE = re.compile(r"\$(\d+(?:\.\d+)?)")
_MEDIA_PATH_RE = re.compile(r"media/[A-Za-z0-9_./-]+")
_TS_TOKEN_RE = re.compile(r"\b(\d{2}):(\d{2})(?:\.(\d+))?\b")
_DELIV_IN_TXT_RE = re.compile(r"\bdelivery_\w+\b")
_SHARED_CAP_COVERS_RE = re.compile(r"the\s+shared\s+cap\s+covers\s+(ad_\w+)\s+and\s+(ad_\w+)\s+together\.", re.IGNORECASE)
_SHARED_CAP_VAL_RE = re.compile(
    r"the\s+shared\s+cap\s+published\s+and\s+effective\s+on\s+(\d{4}-\d{2}-\d{2})\s+(?:is|was)\s+\$(\d+(?:\.\d+)?)\.",
    re.IGNORECASE,
)
_CONTRIB_RE = re.compile(r"contribution\s+is\s+\$(\d+(?:\.\d+)?)\s+per\s+qualifying\s+order", re.IGNORECASE)
_POSITIVE_POOLED_RE = re.compile(r"(?<!not\s)\bpooled\b", re.IGNORECASE)
_SIGNED_WORD_RE = re.compile(r"\bsigned\b", re.IGNORECASE)

_CAUSAL_CLAIM_PATS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?<!not\s)\b(?:caused\s+by|proves\s+that|causal\s+lift|solely\s+due\s+to)\b", re.IGNORECASE),
    re.compile(r"(?<!not\s)(?<!cannot\s)\bisolated\s+the\s+effect\s+of\b", re.IGNORECASE),
    re.compile(r"(?<!not\s)\bsingle\s+edit\s+(?:caused|drove|improved|produced)\b", re.IGNORECASE),
)

_NON_DISJOINT_AB_MARKERS: tuple[str, ...] = (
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
)


@dataclass(frozen=True)
class VerifierFinding:
    rule_id: str
    severity: Literal["error", "warning"]
    message: str
    source_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class CaseVerdict:
    case_id: str
    verdict: Literal["PASS", "FAIL", "WARN"]
    failed_rules: tuple[str, ...]
    warning_rules: tuple[str, ...]
    findings: tuple[VerifierFinding, ...]
    source_ids: tuple[str, ...]
    summary_reason: str
    strata_tags: tuple[str, ...] = ()
    trace_status: str | None = None


@dataclass(frozen=True)
class DatasetEvalSummary:
    output_csv: str
    input_csv: str
    total_cases: int
    pass_count: int
    fail_count: int
    warn_count: int
    structural_errors: tuple[str, ...]
    verdicts: tuple[CaseVerdict, ...]
    stratified_review_ids: dict[str, tuple[str, ...]]
    failure_category_counts: dict[str, int]


def _q2(d: Decimal) -> Decimal:
    return d.quantize(QUANT_2DP, rounding=ROUND_HALF_EVEN)


def _ro_conn(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    return conn


def _strict_json_loads(raw: str) -> Any:
    def _reject_const(token: str) -> Any:
        raise ValueError(f"Invalid non-finite JSON constant: {token!r}")

    return json.loads(raw, parse_constant=_reject_const)


def _eval_sec_op(obs_pct: Decimal, op: str, limit_pct: Decimal) -> bool:
    if op == "<=":
        return obs_pct <= limit_pct
    if op == "<":
        return obs_pct < limit_pct
    if op == ">=":
        return obs_pct >= limit_pct
    if op == ">":
        return obs_pct > limit_pct
    if op == "=":
        return obs_pct == limit_pct
    raise ValueError(f"Unsupported operator: {op!r}")


def _classify_outcome_rank(defn: str | None, count: int | None) -> tuple[int, bool, bool]:
    """Independent outcome report rank matching specification precedence.

    Returns (tier_rank, explicit_controls, is_partial_or_open).
    """
    d = (defn or "").strip().lower()
    if not d:
        return (3, False, False)
    if "placeholder" in d:
        return (0, False, False)
    if "qualification review still open" in d or count is None:
        return (2, False, True)
    if "partial" in d or "incomplete" in d:
        return (1, False, True)
    if "operational dashboard" in d or ("dashboard" in d and not _SIGNED_WORD_RE.search(d)):
        return (1, False, False)
    if _SIGNED_WORD_RE.search(d):
        replaces = "replacing" in d or "supersedes" in d or "controls" in d
        return (5, replaces, False)
    if "final attributed outcome" in d or "final unique qualifying outcomes" in d:
        return (5, "reconciliation" in d, False)
    if any(w in d for w in ("provisional", "preliminary", "unsigned", "working draft", "temporary")):
        return (2, False, False)
    return (3, False, False)


def _classify_limit_state(reason: str) -> Literal["approved", "unknown", "provisional", "unapproved"]:
    r = reason.lower()
    if "next-cycle" in r or "not approved for the current booking" in r or "next booking proposal" in r:
        return "unapproved"
    if "superseded by" in r or "earlier provisional" in r:
        return "provisional"
    if any(w in r for w in ("provisional", "preliminary", "unsigned", "working draft", "temporary")):
        return "provisional"
    if _SIGNED_WORD_RE.search(r) or any(
        t in r
        for t in (
            "updated operations approval",
            "current approved",
            "placement approval for this variant",
            "approved local backup",
            "next release",
            "next allocation window",
            "clearance",
            "is cleared",
            "paid unit accepts",
            "direct-booking flight",
            "reserved destination requires",
            "follow-up only",
        )
    ):
        return "approved"
    return "unknown"


def _resolve_raw_outcome_for_deliv(
    reports: list[sqlite3.Row],
    *,
    event: str,
    as_of: date,
) -> tuple[Literal["confirmed", "pending", "unavailable", "partial_window"], int | None, str | None, str]:
    knowable = [
        r for r in reports
        if r["event"] == event and r["stage"] == "outcome" and date.fromisoformat(r["reported_on"]) <= as_of
    ]
    if not knowable:
        return "unavailable", None, None, "no_knowable_report"

    classified = [(r, *_classify_outcome_rank(r["measurement_definition"], r["count"])) for r in knowable]
    non_ph = [x for x in classified if x[1] > 0]
    if not non_ph:
        return "unavailable", None, None, "only_placeholders"

    settled = [x for x in non_ph if x[0]["count"] is not None]
    if not settled:
        pend = sorted(non_ph, key=lambda x: (x[0]["reported_on"], x[0]["report_id"]))[-1][0]
        return "pending", None, pend["report_id"], "pending_open_review"

    max_tier = max(x[1] for x in settled)
    top = [x for x in settled if x[1] == max_tier]
    if len(top) == 1:
        win, _, _, is_partial = top[0]
    else:
        expl = [x for x in top if x[2]]
        if len(expl) == 1:
            win, _, _, is_partial = expl[0]
        else:
            counts = {x[0]["count"] for x in top}
            top_sorted = sorted(top, key=lambda x: (x[0]["reported_on"], x[0]["report_id"]))
            newest = top_sorted[-1]
            prev = top_sorted[-2]
            if len(counts) == 1 or (
                newest[1] == 5 and newest[0]["reported_on"] > prev[0]["reported_on"] and (newest[2] or len(expl) == len(top))
            ):
                win, _, _, is_partial = newest
            else:
                return "unavailable", None, None, "ambiguous_authority_conflict"

    settles_on = date.fromisoformat(win["settles_on"]) if win["settles_on"] else None
    if settles_on is not None and settles_on > as_of:
        return "pending", None, win["report_id"], "not_yet_settled_at_as_of"
    if is_partial:
        return "partial_window", int(win["count"]), win["report_id"], "partial_window"
    return "confirmed", int(win["count"]), win["report_id"], "resolved"


def _resolve_raw_ad_limit(
    limits: list[sqlite3.Row],
    *,
    as_of: date,
    deadline: date,
) -> tuple[Literal["resolved", "none", "unapproved", "ambiguous"], sqlite3.Row | None]:
    knowable = [l for l in limits if date.fromisoformat(l["reported_on"]) <= as_of]
    if not knowable:
        return "none", None

    # Exclude unapproved future / explicitly rejected rows first
    applicable: list[tuple[sqlite3.Row, int]] = []
    tier_map = {"approved": 4, "unknown": 2, "provisional": 1}
    for l in knowable:
        st = _classify_limit_state(l["reason"])
        if st == "unapproved":
            continue
        eff = date.fromisoformat(l["effective_on"])
        low = l["reason"].lower()
        sched_future = ("next release" in low or "next allocation window" in low) and eff > deadline
        if eff > deadline or sched_future:
            # Check strictly against booking window (default decision_deadline anchor)
            # Note: Next allocation window with eff > decision_deadline doesn't govern today's booking unless explicitly in window
            if "next release" in low or "next allocation window" in low or eff > deadline:
                # Preserve future-effective schedule distinction matching Stage 04 temporal rule
                if "next" in low or "after the current booking" in low:
                    continue
        applicable.append((l, tier_map[st]))

    if not applicable:
        return "unapproved", None

    max_rank = max(r for _, r in applicable)
    top = sorted([l for l, r in applicable if r == max_rank], key=lambda l: (l["effective_on"], l["reported_on"], l["limit_id"]))
    if len(top) == 1:
        return "resolved", top[0]
    distinct = {(l["max_spend_usd"], l["remaining_capacity"]) for l in top}
    if len(distinct) == 1 or any("supersede" in l["reason"].lower() or "replacing" in l["reason"].lower() for l in top):
        return "resolved", top[-1]
    return "ambiguous", None


_CAUSAL_NEGATIONS: tuple[str, ...] = (
    "do not attribute",
    "cannot establish causal",
    "does not establish causal",
    "unable to establish causal",
    "not establish causal",
    "not attribute",
    "cannot isolate",
    "does not isolate",
    "no single",
    "not causal",
    "descriptive association only",
    "not a causal",
    "cannot prove causal",
    "does not prove causal",
    "no causal lift",
    "causal lift cannot",
    "cannot claim causal",
    "cannot infer causal",
    "does not claim causal",
    "does not demonstrate causal",
    "cannot demonstrate causal",
    "without establishing causal",
)


def _has_unnegated_causal_claim(text: str) -> bool:
    for sentence in re.split(r"[.!?\n]+", text):
        low = sentence.lower()
        if any(neg in low for neg in _CAUSAL_NEGATIONS):
            continue
        if any(pat.search(sentence) for pat in _CAUSAL_CLAIM_PATS):
            return True
    return False


def _probe_video_durations(media_root: Path) -> dict[str, int]:
    durations: dict[str, int] = {}
    if av is None or not media_root.is_dir():
        return durations
    for p in sorted(media_root.rglob("*.mp4")):
        rel = f"media/{p.relative_to(media_root).as_posix()}"
        try:
            with av.open(str(p)) as c:
                dur = int(round(float(c.duration) / 1000.0)) if c.duration else 0
                durations[rel] = dur
        except Exception:
            durations[rel] = 0
    return durations


def _classify_strata(
    req_row: dict[str, str],
    out_rows: list[sqlite3.Row],
    lim_rows: list[sqlite3.Row],
    ab_rows: list[sqlite3.Row],
    vsm_rows: list[sqlite3.Row],
    sec_rows: list[sqlite3.Row],
    allocs: list[Any],
) -> tuple[str, ...]:
    tags: list[str] = []
    q = req_row["question"].lower()
    as_of = date.fromisoformat(req_row["as_of"])
    dl = date.fromisoformat(req_row["decision_deadline"])

    defs = " ".join((r["measurement_definition"] or "").lower() for r in out_rows)
    if ("signed" in defs and "dashboard" in defs) or "placeholder" in defs:
        tags.append("signed_vs_dashboard")
    if req_row["objective"] == "net_value" and req_row["incentive_cost_usd"]:
        tags.append("incentive_economics")
    if any(date.fromisoformat(l["effective_on"]) > dl for l in lim_rows):
        tags.append("future_effective_limits")
    by_deliv = Counter(r["delivery_id"] for r in out_rows if date.fromisoformat(r["reported_on"]) <= as_of)
    if any(c > 1 for c in by_deliv.values()):
        tags.append("repeated_outcome_snapshots")
    if req_row["secondary_operator"] in (">=", ">", "=", "<") or any(r["window_days"] != 7 for r in sec_rows):
        tags.append("unique_secondary_metrics")
    if any(r["count"] is None or r["count"] == 0 or "partial" in (r["measurement_definition"] or "").lower() for r in out_rows):
        tags.append("pending_zero_or_partial")
    if re.search(r"\b(?:delivery|outcome-report|ad-limit|ab-test)_\d+\b", q):
        tags.append("named_reference_directive")
    arm_deliv_cnt = Counter((r["comparison_id"], r["arm_id"]) for r in ab_rows)
    if any(v > 1 for v in arm_deliv_cnt.values()):
        tags.append("ab_multi_delivery_pooling")
    if any("per arm" in l["reason"].lower() or "setup" in l["reason"].lower() for l in lim_rows) or "per arm" in q:
        tags.append("test_cost_and_deadline")
    if "language" in " ".join(r["changed_element"].lower() + " " + r["assignment_method"].lower() for r in ab_rows):
        tags.append("language_and_market_eligibility")
    if vsm_rows or any(w in q for w in ("crop", "storefront", "artwork", "image", "video", "thumbnail")):
        tags.append("creative_and_media_claims")
    if not allocs or Decimal(str(req_row["budget_usd"])) > sum((Decimal(str(a["allocation_usd"])) for a in allocs), start=ZERO):
        tags.append("unallocated_or_partial_budget")
    return tuple(tags)


def evaluate_output_csv(
    *,
    dataset_dir: Path,
    input_csv: Path,
    output_csv: Path,
    trace_jsonl: Path | None = None,
) -> DatasetEvalSummary:
    """Independently verify output_csv against raw dataset inputs without calling solution allocators."""
    structural_errors: list[str] = []

    with input_csv.open("r", encoding="utf-8", errors="strict", newline="") as fh:
        req_rows = list(csv.DictReader(fh))
    req_by_id = {r["case_id"]: r for r in req_rows}
    expected_ids = [r["case_id"] for r in req_rows]

    if not output_csv.is_file():
        return DatasetEvalSummary(
            output_csv=str(output_csv),
            input_csv=str(input_csv),
            total_cases=len(expected_ids),
            pass_count=0,
            fail_count=len(expected_ids),
            warn_count=0,
            structural_errors=(f"Missing output CSV: {output_csv}",),
            verdicts=(),
            stratified_review_ids={},
            failure_category_counts={"STRUCT_MISSING_FILE": 1},
        )

    raw_bytes = output_csv.read_bytes()
    if b"\r\n" in raw_bytes:
        structural_errors.append("STRUCT_LF: output CSV contains CRLF instead of LF.")
    try:
        raw_bytes.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        structural_errors.append(f"STRUCT_UTF8: invalid UTF-8: {exc}")

    with output_csv.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        if tuple(reader.fieldnames or ()) != EXPECTED_COLUMNS:
            structural_errors.append(f"STRUCT_HEADER: got {reader.fieldnames!r}, expected {EXPECTED_COLUMNS!r}")
        out_rows = list(reader)

    actual_ids = [r.get("case_id", "") for r in out_rows]
    if len(actual_ids) != len(expected_ids) or actual_ids != expected_ids:
        dups = [k for k, c in Counter(actual_ids).items() if c > 1]
        missing = sorted(set(expected_ids) - set(actual_ids))
        extra = sorted(set(actual_ids) - set(expected_ids))
        structural_errors.append(
            f"STRUCT_COVERAGE: count={len(actual_ids)} expected={len(expected_ids)} missing={missing[:5]} extra={extra[:5]} dups={dups[:5]}"
        )

    out_by_id = {r["case_id"]: r for r in out_rows if r.get("case_id")}

    # Load optional sanitized JSONL trace statuses by case_id
    trace_status_by_id: dict[str, str] = {}
    if trace_jsonl and trace_jsonl.is_file():
        for ln in trace_jsonl.read_text(encoding="utf-8").splitlines():
            if ln.strip():
                obj = json.loads(ln)
                if "case_id" in obj:
                    trace_status_by_id[obj["case_id"]] = f"{obj.get('final_state')} (fallback={obj.get('fallback_applied')})"

    # Open read-only SQLite DBs directly and preload indexed maps
    media_root = (dataset_dir / "media").resolve()
    video_durations = _probe_video_durations(media_root)

    ads_conn = _ro_conn(dataset_dir / "ads.sqlite")
    sc_conn = _ro_conn(dataset_dir / "case_scopes.sqlite")
    del_conn = _ro_conn(dataset_dir / "delivery_report.sqlite")
    or_conn = _ro_conn(dataset_dir / "outcome_reports.sqlite")
    sr_conn = _ro_conn(dataset_dir / "secondary_reports.sqlite")
    al_conn = _ro_conn(dataset_dir / "ad_limits.sqlite")
    ab_conn = _ro_conn(dataset_dir / "ab_tests.sqlite")
    vsm_conn = _ro_conn(dataset_dir / "video_segment_metrics.sqlite")

    try:
        ads_all = {r["ad_id"]: r for r in ads_conn.execute("SELECT * FROM ads").fetchall()}
        ads_by_camp: dict[str, list[sqlite3.Row]] = defaultdict(list)
        for r in ads_all.values():
            ads_by_camp[r["campaign_id"]].append(r)

        scopes_by_case: dict[str, dict[str, sqlite3.Row]] = defaultdict(dict)
        peer_scopes: dict[str, sqlite3.Row] = {}
        for r in sc_conn.execute("SELECT * FROM case_scopes").fetchall():
            if r["case_id"] is None:
                peer_scopes[r["scope_id"]] = r
            else:
                scopes_by_case[r["case_id"]][r["scope_id"]] = r

        del_by_scope: dict[str, list[sqlite3.Row]] = defaultdict(list)
        for r in del_conn.execute("SELECT * FROM delivery_report").fetchall():
            del_by_scope[r["scope_id"]].append(r)

        out_by_deliv: dict[str, list[sqlite3.Row]] = defaultdict(list)
        for r in or_conn.execute("SELECT * FROM outcome_reports").fetchall():
            out_by_deliv[r["delivery_id"]].append(r)

        sec_by_deliv: dict[str, list[sqlite3.Row]] = defaultdict(list)
        for r in sr_conn.execute("SELECT * FROM secondary_reports").fetchall():
            sec_by_deliv[r["delivery_id"]].append(r)

        lim_by_pair: dict[tuple[str, str], list[sqlite3.Row]] = defaultdict(list)
        for r in al_conn.execute("SELECT * FROM ad_limits").fetchall():
            lim_by_pair[(r["scope_id"], r["ad_id"])].append(r)

        ab_by_deliv: dict[str, list[sqlite3.Row]] = defaultdict(list)
        ab_by_id: dict[str, list[sqlite3.Row]] = defaultdict(list)
        for r in ab_conn.execute("SELECT * FROM ab_tests").fetchall():
            ab_by_deliv[r["delivery_id"]].append(r)
            ab_by_id[r["comparison_id"]].append(r)

        vsm_by_deliv: dict[str, list[sqlite3.Row]] = defaultdict(list)
        for r in vsm_conn.execute("SELECT * FROM video_segment_metrics").fetchall():
            vsm_by_deliv[r["delivery_id"]].append(r)
    finally:
        for c in (ads_conn, sc_conn, del_conn, or_conn, sr_conn, al_conn, ab_conn, vsm_conn):
            c.close()

    verdicts: list[CaseVerdict] = []
    strata_map: dict[str, list[str]] = defaultdict(list)
    fail_cat_counts: Counter[str] = Counter()
    for se in structural_errors:
        fail_cat_counts[se.split(":")[0]] += 1

    for req in req_rows:
        cid = req["case_id"]
        camp_id = req["campaign_id"]
        as_of = date.fromisoformat(req["as_of"])
        dl = date.fromisoformat(req["decision_deadline"])
        budget = Decimal(req["budget_usd"])
        findings: list[VerifierFinding] = []

        if cid not in out_by_id:
            findings.append(VerifierFinding("STRUCT_MISSING_ROW", "error", f"No row emitted for {cid}", (cid,)))
            verdicts.append(
                CaseVerdict(cid, "FAIL", ("STRUCT_MISSING_ROW",), (), tuple(findings), (cid,), "Missing output row")
            )
            fail_cat_counts["STRUCT_MISSING_ROW"] += 1
            continue

        row = out_by_id[cid]
        parsed_cols: dict[str, Any] = {}
        for col in (
            "allocations_json",
            "decision_metrics_json",
            "creative_recommendations_json",
            "comparisons_json",
            "evidence_refs_json",
        ):
            try:
                val = _strict_json_loads(row[col])
                if not isinstance(val, list):
                    findings.append(VerifierFinding("STRUCT_NOT_ARRAY", "error", f"{col} must be JSON list", (cid,)))
                    parsed_cols[col] = []
                else:
                    parsed_cols[col] = val
            except Exception as exc:
                findings.append(VerifierFinding("STRUCT_MALFORMED_JSON", "error", f"{col} invalid JSON: {exc}", (cid,)))
                parsed_cols[col] = []

        try:
            unalloc = Decimal(str(row["unallocated_budget_usd"]))
            if not unalloc.is_finite():
                raise InvalidOperation("non-finite")
        except Exception:
            findings.append(VerifierFinding("STRUCT_BAD_UNALLOCATED", "error", f"Bad unallocated value {row['unallocated_budget_usd']!r}", (cid,)))
            unalloc = ZERO

        # Gather exact case SQLite packet universe cleanly
        case_scopes = scopes_by_case.get(cid, {})
        case_delivs = [d for sid in case_scopes for d in del_by_scope.get(sid, [])]
        case_deliv_ids = {d["delivery_id"] for d in case_delivs}
        case_ads = ads_by_camp.get(camp_id, [])
        case_ad_ids = {a["ad_id"] for a in case_ads}
        camp_ad_ids = {a["ad_id"] for a in case_ads if a["ad_source"] == "campaign"}
        peer_delivs = [
            d
            for ps_id in peer_scopes
            for d in del_by_scope.get(ps_id, [])
            if d["ad_id"] in ads_all and ads_all[d["ad_id"]]["campaign_id"] == camp_id
        ]
        all_deliv_ids = case_deliv_ids | {d["delivery_id"] for d in peer_delivs}
        case_out_rows = [r for did in all_deliv_ids for r in out_by_deliv.get(did, [])]
        case_sec_rows = [r for did in all_deliv_ids for r in sec_by_deliv.get(did, [])]
        case_lim_rows = [
            l for sid in case_scopes for aid in camp_ad_ids for l in lim_by_pair.get((sid, aid), [])
        ]
        case_ab_ids = {r["comparison_id"] for did in case_deliv_ids for r in ab_by_deliv.get(did, [])}
        case_ab_rows = [r for aid in sorted(case_ab_ids) for r in ab_by_id.get(aid, [])]
        case_vsm_rows = [r for did in all_deliv_ids for r in vsm_by_deliv.get(did, [])]

        allowed_ids = (
            {cid, camp_id}
            | set(case_scopes.keys())
            | set(peer_scopes.keys())
            | case_ad_ids
            | all_deliv_ids
            | {r["report_id"] for r in case_out_rows}
            | {r["report_id"] for r in case_sec_rows}
            | {l["limit_id"] for l in case_lim_rows}
            | case_ab_ids
            | {r["segment_report_id"] for r in case_vsm_rows}
        )
        # Map reported_on per record ID for cutoff checks
        reported_on_map: dict[str, date] = {}
        for r in case_out_rows:
            reported_on_map[r["report_id"]] = date.fromisoformat(r["reported_on"])
        for r in case_sec_rows:
            reported_on_map[r["report_id"]] = date.fromisoformat(r["reported_on"])
        for l in case_lim_rows:
            reported_on_map[l["limit_id"]] = date.fromisoformat(l["reported_on"])
        for r in case_ab_rows:
            reported_on_map[r["comparison_id"]] = date.fromisoformat(r["reported_on"])
        for r in case_vsm_rows:
            reported_on_map[r["segment_report_id"]] = date.fromisoformat(r["reported_on"])

        # Independent Evidence Refs & Cutoff check
        for ref in parsed_cols["evidence_refs_json"]:
            sid = ref.get("source_id") if isinstance(ref, dict) else None
            if not sid or sid not in allowed_ids:
                findings.append(
                    VerifierFinding("EVID_SOURCE_ID_EXISTS", "error", f"Unknown or cross-case evidence_ref {sid!r}", (cid,))
                )
            elif sid in reported_on_map and reported_on_map[sid] > as_of:
                findings.append(
                    VerifierFinding("EVID_AS_OF_CUTOFF", "error", f"evidence_ref {sid} reported {reported_on_map[sid]} > as_of {as_of}", (sid,))
                )

        # Independent Allocations, Caps, Shared Caps, Budget & Eligibility verification
        allocs = parsed_cols["allocations_json"]
        alloc_sum = ZERO
        scope_spend: dict[str, Decimal] = defaultdict(lambda: ZERO)
        pair_spend: dict[tuple[str, str], Decimal] = defaultdict(lambda: ZERO)
        ad_spend: dict[str, Decimal] = defaultdict(lambda: ZERO)

        for a in allocs:
            if not isinstance(a, dict):
                findings.append(VerifierFinding("STRUCT_BAD_ALLOC_OBJ", "error", "Allocation item is not an object", (cid,)))
                continue
            aid = a.get("ad_variant_id")
            sc_id = (a.get("scope") or {}).get("scope_id") if isinstance(a.get("scope"), dict) else None
            try:
                amt = Decimal(str(a.get("allocation_usd")))
                if not amt.is_finite() or amt <= ZERO:
                    raise ValueError("non-positive")
            except Exception:
                findings.append(VerifierFinding("ARITH_BAD_ALLOC_AMOUNT", "error", f"Invalid allocation_usd {a.get('allocation_usd')!r}", (cid,)))
                continue
            alloc_sum += amt
            if aid not in camp_ad_ids:
                findings.append(VerifierFinding("ARITH_INELIGIBLE_AD", "error", f"Ad {aid!r} not in campaign client ads", (cid,)))
            sc_row = case_scopes.get(sc_id) if sc_id else None
            if sc_row is None or not sc_row["eligible"]:
                findings.append(VerifierFinding("ARITH_INELIGIBLE_SCOPE", "error", f"Scope {sc_id!r} missing or ineligible", (cid,)))
            else:
                scope_spend[sc_id] += amt
                if sc_row["max_spend_usd"] is not None and scope_spend[sc_id] > Decimal(str(sc_row["max_spend_usd"])):
                    findings.append(VerifierFinding("ARITH_SCOPE_CAP_EXCEEDED", "error", f"Scope {sc_id} cap exceeded", (sc_id,)))
            if aid and sc_id:
                pair_spend[(sc_id, aid)] += amt
                ad_spend[aid] += amt
                l_stat, l_row = _resolve_raw_ad_limit(lim_by_pair.get((sc_id, aid), []), as_of=as_of, deadline=dl)
                if l_stat in ("ambiguous", "unapproved"):
                    findings.append(VerifierFinding("EVID_UNAPPROVED_LIMIT", "error", f"Unapproved or ambiguous limit funded on ({sc_id}, {aid})", (sc_id,)))
                if l_row is not None:
                    if l_row["max_spend_usd"] is not None and pair_spend[(sc_id, aid)] > Decimal(str(l_row["max_spend_usd"])):
                        findings.append(VerifierFinding("ARITH_AD_CAP_EXCEEDED", "error", f"Ad cap exceeded on ({sc_id}, {aid})", (l_row["limit_id"],)))
                    if l_row["remaining_capacity"] is not None and int(l_row["remaining_capacity"]) <= 0:
                        findings.append(VerifierFinding("ARITH_ZERO_REMAINING_CAP", "error", f"Zero remaining_capacity funded on ({sc_id}, {aid})", (l_row["limit_id"],)))

        if _q2(alloc_sum + unalloc) != _q2(budget) or unalloc < ZERO:
            findings.append(
                VerifierFinding("ARITH_BUDGET_RECON", "error", f"alloc({alloc_sum}) + unalloc({unalloc}) != budget({budget})", (cid,))
            )

        # Shared cap prose check
        cov_m = _SHARED_CAP_COVERS_RE.search(req["question"])
        if cov_m:
            covered = {cov_m.group(1), cov_m.group(2)}
            terms = [(date.fromisoformat(m.group(1)), Decimal(m.group(2))) for m in _SHARED_CAP_VAL_RE.finditer(req["question"]) if date.fromisoformat(m.group(1)) <= as_of]
            if terms:
                latest_cap = sorted(terms, key=lambda x: x[0])[-1][1]
                tot_cov = sum((ad_spend[a] for a in covered), start=ZERO)
                if tot_cov > latest_cap:
                    findings.append(
                        VerifierFinding("ARITH_SHARED_CAP_EXCEEDED", "error", f"Shared cap {latest_cap} exceeded by spend {tot_cov}", (cid,))
                    )

        # Indivisible fixed block exclusivity & exact quote check
        if "no partial blocks" in req["question"].lower() or "book at most one complete block" in req["question"].lower():
            if len(allocs) > 1:
                findings.append(VerifierFinding("ARITH_INDIVISIBLE_MULTIPLE", "error", "Indivisible block mode funded >1 allocation", (cid,)))
            elif len(allocs) == 1:
                a0 = allocs[0]
                _, l_row = _resolve_raw_ad_limit(lim_by_pair.get((a0["scope"]["scope_id"], a0["ad_variant_id"]), []), as_of=as_of, deadline=dl)
                if l_row is None or l_row["max_spend_usd"] is None or _q2(Decimal(str(a0["allocation_usd"]))) != _q2(Decimal(str(l_row["max_spend_usd"]))):
                    findings.append(VerifierFinding("ARITH_INDIVISIBLE_PARTIAL", "error", "Indivisible block funded partial/non-quote amount", (cid,)))

        # Full-budget signed incentive checks (independent whole-outcome floor & > 0 gate)
        is_inc_alt = (
            req["objective"] == "net_value"
            and not req["outcome_value_usd"]
            and bool(req["incentive_cost_usd"])
            and "full-budget alternatives" in req["question"].lower()
        )
        if is_inc_alt:
            if len(allocs) > 1:
                findings.append(VerifierFinding("ARITH_INCENTIVE_EXCLUSIVITY", "error", "Full-budget incentive mode funded >1 option", (cid,)))
            elif len(allocs) == 1:
                a0 = allocs[0]
                aid = a0["ad_variant_id"]
                sc_id = a0["scope"]["scope_id"]
                res_usd = Decimal(str(a0["allocation_usd"]))
                _, l_row = _resolve_raw_ad_limit(lim_by_pair.get((sc_id, aid), []), as_of=as_of, deadline=dl)
                cm = _CONTRIB_RE.search(l_row["reason"]) if l_row else None
                if l_row is None or not cm:
                    findings.append(VerifierFinding("ARITH_INCENTIVE_MISSING_TERM", "error", "Missing signed contribution term", (cid,)))
                else:
                    contrib = Decimal(cm.group(1))
                    inc = Decimal(req["incentive_cost_usd"])
                    matching_delivs = [d for d in case_delivs if d["scope_id"] == sc_id and d["ad_id"] == aid]
                    tot_hist_spend = sum((Decimal(str(d["spend_usd"])) for d in matching_delivs), start=ZERO)
                    tot_hist_out = 0
                    all_ok = bool(matching_delivs)
                    for d in matching_delivs:
                        st, cnt, _, _ = _resolve_raw_outcome_for_deliv(out_by_deliv.get(d["delivery_id"], []), event=req["success_event"], as_of=as_of)
                        if st != "confirmed" or cnt is None:
                            all_ok = False
                        else:
                            tot_hist_out += cnt
                    if not all_ok or tot_hist_spend <= ZERO:
                        findings.append(VerifierFinding("ARITH_INCENTIVE_UNCONFIRMED", "error", "Funded incentive option lacks confirmed outcomes", (cid,)))
                    else:
                        proj = int(((res_usd * Decimal(tot_hist_out)) / tot_hist_spend).to_integral_value(rounding=ROUND_FLOOR))
                        net_val = Decimal(proj) * (contrib - inc) - res_usd
                        if net_val <= ZERO:
                            findings.append(
                                VerifierFinding("ARITH_INCENTIVE_NON_POSITIVE", "error", f"Funded incentive net_value={net_val} <= 0", (cid, l_row["limit_id"]))
                            )

        # Decision Metrics independent recomputation & secondary check on funded ads
        dm_list = parsed_cols["decision_metrics_json"]
        dm_by_pair: dict[tuple[str, str], dict[str, Any]] = {}
        for dm in dm_list:
            if not isinstance(dm, dict):
                findings.append(VerifierFinding("STRUCT_BAD_DM", "error", "decision_metrics item not object", (cid,)))
                continue
            p = dm.get("primary") or {}
            if p.get("status") not in VALID_METRIC_STATUSES:
                findings.append(VerifierFinding("STRUCT_BAD_STATUS", "error", f"Invalid primary status {p.get('status')!r}", (cid,)))
            if p.get("status") in ("pending", "unavailable") and p.get("value") is not None:
                findings.append(VerifierFinding("STRUCT_PENDING_NOT_NULL", "error", "Pending/unavailable metric must have null value", (cid,)))
            s = dm.get("secondary")
            if isinstance(s, dict):
                if s.get("status") not in VALID_METRIC_STATUSES:
                    findings.append(VerifierFinding("STRUCT_BAD_SEC_STATUS", "error", f"Invalid secondary status {s.get('status')!r}", (cid,)))
                if s.get("status") in ("pending", "unavailable") and s.get("value") is not None:
                    findings.append(VerifierFinding("STRUCT_PENDING_NOT_NULL", "error", "Pending/unavailable secondary metric must have null value", (cid,)))
                if s.get("operator") not in VALID_OPERATORS:
                    findings.append(VerifierFinding("STRUCT_BAD_OPERATOR", "error", f"Invalid secondary operator {s.get('operator')!r}", (cid,)))
            aid = dm.get("ad_variant_id")
            sc_id = (dm.get("scope") or {}).get("scope_id") if isinstance(dm.get("scope"), dict) else None
            if aid and sc_id:
                dm_by_pair[(aid, sc_id)] = dm
                is_knapsack = "offers three fixed booking options" in req["question"].lower()
                if not is_knapsack:
                    dm_delivs = [d for d in (case_delivs + peer_delivs) if d["scope_id"] == sc_id and d["ad_id"] == aid]
                    if dm_delivs and p.get("status") == "confirmed" and p.get("value") is not None:
                        p_spend = ZERO
                        p_out = 0
                        p_all_conf = True
                        for d in dm_delivs:
                            st, cnt, _, _ = _resolve_raw_outcome_for_deliv(
                                out_by_deliv.get(d["delivery_id"], []), event=req["success_event"], as_of=as_of
                            )
                            if st != "confirmed" or cnt is None:
                                p_all_conf = False
                                break
                            p_spend += Decimal(str(d["spend_usd"]))
                            p_out += cnt
                        if p_all_conf:
                            p_val = Decimal(str(p["value"]))
                            if req["objective"] == "cost_per_outcome" and p_out > 0 and p.get("name") == "cost_per_outcome":
                                exp_p = _q2(p_spend / Decimal(p_out))
                                if abs(p_val - exp_p) > Decimal("0.02"):
                                    findings.append(
                                        VerifierFinding("ARITH_PRIMARY_MISMATCH", "error", f"({aid}, {sc_id}) primary={p_val} != recomputed {exp_p}", (cid,))
                                    )
                            elif req["objective"] == "max_confirmed_outcomes" and p.get("name") in (
                                "confirmed_outcomes",
                                "max_confirmed_outcomes",
                                req["success_event"],
                            ):
                                if p_val != Decimal(p_out):
                                    findings.append(
                                        VerifierFinding("ARITH_PRIMARY_MISMATCH", "error", f"({aid}, {sc_id}) primary={p_val} != recomputed {p_out}", (cid,))
                                    )
                    if (
                        dm_delivs
                        and isinstance(s, dict)
                        and s.get("status") == "confirmed"
                        and s.get("value") is not None
                        and req["secondary_metric"]
                    ):
                        s_num, s_den, s_conf = 0, 0, True
                        for d in dm_delivs:
                            srs = [
                                sr for sr in sec_by_deliv.get(d["delivery_id"], [])
                                if sr["metric"] == req["secondary_metric"] and date.fromisoformat(sr["reported_on"]) <= as_of
                            ]
                            settled_srs = [sr for sr in sorted(srs, key=lambda x: (x["reported_on"], x["report_id"])) if sr["numerator"] is not None]
                            if not settled_srs:
                                s_conf = False
                                break
                            chosen_sr = settled_srs[-1]
                            so = date.fromisoformat(chosen_sr["settles_on"]) if chosen_sr["settles_on"] else None
                            if (so is not None and so > as_of) or int(chosen_sr["denominator"]) <= 0:
                                s_conf = False
                                break
                            s_num += int(chosen_sr["numerator"])
                            s_den += int(chosen_sr["denominator"])
                        if s_conf and s_den > 0:
                            exp_s = _q2((Decimal(s_num) * HUNDRED) / Decimal(s_den))
                            if abs(Decimal(str(s["value"])) - exp_s) > Decimal("0.05"):
                                findings.append(
                                    VerifierFinding("ARITH_SECONDARY_MISMATCH", "error", f"({aid}, {sc_id}) secondary={s['value']} != recomputed {exp_s}", (cid,))
                                )

        # Verify no funded option fails secondary constraint or lacks confirmed primary
        for a in allocs:
            aid = a.get("ad_variant_id")
            sc_id = (a.get("scope") or {}).get("scope_id") if isinstance(a.get("scope"), dict) else None
            if not aid or not sc_id:
                continue
            # Check knapsack skip (projected metrics from text options have no raw delivery rows with matching spend)
            is_knapsack = "offers three fixed booking options" in req["question"].lower()
            matching_d = [d for d in case_delivs if d["scope_id"] == sc_id and d["ad_id"] == aid]
            if matching_d and not is_knapsack:
                all_conf = True
                for d in matching_d:
                    st, cnt, _, _ = _resolve_raw_outcome_for_deliv(out_by_deliv.get(d["delivery_id"], []), event=req["success_event"], as_of=as_of)
                    if st != "confirmed" or not cnt or cnt <= 0:
                        all_conf = False
                if not all_conf:
                    findings.append(VerifierFinding("ARITH_FUNDED_UNCONFIRMED", "error", f"Funded ({aid}, {sc_id}) lacks confirmed >0 outcomes", (cid,)))

                if req["secondary_metric"] and req["secondary_operator"] and req["secondary_limit_pct"]:
                    lim_pct = Decimal(req["secondary_limit_pct"])
                    op = req["secondary_operator"]
                    s_num, s_den = 0, 0
                    s_ok = True
                    for d in matching_d:
                        srs = [
                            sr for sr in sec_by_deliv.get(d["delivery_id"], [])
                            if sr["metric"] == req["secondary_metric"] and date.fromisoformat(sr["reported_on"]) <= as_of
                        ]
                        settled_srs = [sr for sr in sorted(srs, key=lambda x: (x["reported_on"], x["report_id"])) if sr["numerator"] is not None]
                        if not settled_srs:
                            s_ok = False
                            break
                        chosen_sr = settled_srs[-1]
                        so = date.fromisoformat(chosen_sr["settles_on"]) if chosen_sr["settles_on"] else None
                        if (so is not None and so > as_of) or int(chosen_sr["denominator"]) <= 0:
                            s_ok = False
                            break
                        s_num += int(chosen_sr["numerator"])
                        s_den += int(chosen_sr["denominator"])
                    if not s_ok or not _eval_sec_op((Decimal(s_num) * HUNDRED) / Decimal(s_den), op, lim_pct):
                        findings.append(
                            VerifierFinding("ARITH_SECONDARY_LIMIT_VIOLATED", "error", f"Funded ({aid}, {sc_id}) violates secondary limit", (cid,))
                        )

        # Comparisons checks (2-arm, pooling, causal wording, test double-counting/feasibility)
        cmps = parsed_cols["comparisons_json"]
        for c in cmps:
            if not isinstance(c, dict):
                findings.append(VerifierFinding("CMP_BAD_OBJ", "error", "Comparison item is not an object", (cid,)))
                continue
            arms = c.get("arms")
            if not isinstance(arms, list) or len(arms) != 2:
                findings.append(VerifierFinding("CMP_TWO_ARMS", "error", f"Comparison requires 2 arms, got {arms!r}", (cid,)))
            c_status = c.get("status")
            if c_status == "analyzed":
                cmp_id = c.get("comparison_id")
                ab_rows = ab_by_id.get(cmp_id or "", [])
                if not cmp_id or not ab_rows or date.fromisoformat(ab_rows[0]["reported_on"]) > as_of:
                    findings.append(VerifierFinding("CMP_INVALID_ID", "error", f"Analyzed {cmp_id!r} missing or > as_of", (cid,)))
                else:
                    finding_txt = str(c.get("finding") or "")
                    low_f = finding_txt.lower()
                    expected_arms = {r["arm_id"] for r in ab_rows}
                    declared_arms = {str(x) for x in arms} if isinstance(arms, list) else set()
                    for missing_arm in sorted(expected_arms - declared_arms):
                        findings.append(VerifierFinding("CMP_MISSING_ARM", "error", f"{cmp_id} omits {missing_arm}", (cmp_id,)))
                    if not finding_txt.strip():
                        findings.append(VerifierFinding("CMP_EMPTY_FINDING", "error", f"{cmp_id} has empty finding", (cmp_id,)))
                    # Pooling discipline check
                    assign_txt = " ".join(r["assignment_method"].lower() for r in ab_rows)
                    if any(m in assign_txt for m in _NON_DISJOINT_AB_MARKERS):
                        if _POSITIVE_POOLED_RE.search(finding_txt) and "not pooled" not in low_f and "cannot be validly pooled" not in low_f:
                            findings.append(VerifierFinding("CMP_UNSUPPORTED_POOLING", "error", f"{cmp_id} falsely pooled non-disjoint arm", (cmp_id,)))
                    # Multi-factor causal discipline check directly on ads.sqlite + changed_element
                    by_arm_ads: dict[str, set[str]] = defaultdict(set)
                    for r in ab_rows:
                        d_rows = [d for d in case_delivs if d["delivery_id"] == r["delivery_id"]]
                        if d_rows:
                            by_arm_ads[r["arm_id"]].add(d_rows[0]["ad_id"])
                    arm_ids_sorted = sorted(by_arm_ads)
                    if len(arm_ids_sorted) == 2 and by_arm_ads[arm_ids_sorted[0]] and by_arm_ads[arm_ids_sorted[1]]:
                        ad1 = ads_all.get(next(iter(by_arm_ads[arm_ids_sorted[0]])))
                        ad2 = ads_all.get(next(iter(by_arm_ads[arm_ids_sorted[1]])))
                        if ad1 and ad2:
                            diffs = sum([
                                (ad1["cta"] or "") != (ad2["cta"] or ""),
                                (ad1["media_path"] or "") != (ad2["media_path"] or ""),
                                (ad1["ad_copy"] or "") != (ad2["ad_copy"] or ""),
                            ])
                            if diffs > 1 and _has_unnegated_causal_claim(finding_txt):
                                findings.append(
                                    VerifierFinding("CMP_CAUSAL_OVERCLAIM", "error", f"{cmp_id} changed >1 factor yet makes causal claim", (cmp_id,))
                                )
            elif c_status == "proposed":
                est = c.get("estimated_cost_usd")
                avail = c.get("available_for_test_usd")
                if avail is not None:
                    try:
                        av_d = Decimal(str(avail))
                        if _q2(av_d) > _q2(budget - alloc_sum):
                            findings.append(VerifierFinding("CMP_DOUBLE_COUNT_BUDGET", "error", f"available_for_test {av_d} > budget - rollout", (cid,)))
                    except Exception:
                        findings.append(VerifierFinding("CMP_BAD_AVAIL", "error", f"Bad available_for_test_usd {avail!r}", (cid,)))
                if c.get("fits_budget") is True and est is not None:
                    try:
                        est_d = Decimal(str(est))
                        if _q2(alloc_sum + est_d) > _q2(budget):
                            findings.append(VerifierFinding("CMP_FALSE_BUDGET_FIT", "error", f"rollout({alloc_sum})+test({est_d}) > budget({budget})", (cid,)))
                    except Exception:
                        findings.append(VerifierFinding("CMP_BAD_EST", "error", f"Bad estimated_cost_usd {est!r}", (cid,)))

        # Creative Recommendations media path + video timestamp bounds checks
        for idx_cr, cr in enumerate(parsed_cols["creative_recommendations_json"]):
            if not isinstance(cr, dict):
                findings.append(VerifierFinding("CRE_BAD_OBJ", "error", f"creative[{idx_cr}] not object", (cid,)))
                continue
            cr_ad = cr.get("ad_variant_id")
            if cr_ad is not None and cr_ad not in case_ad_ids:
                findings.append(VerifierFinding("CRE_BAD_AD", "error", f"creative cites unknown ad {cr_ad!r}", (cid,)))
                continue
            ref = str(cr.get("reference") or "")
            for mp in _MEDIA_PATH_RE.findall(ref):
                resolved_p = (dataset_dir / mp).resolve()
                try:
                    resolved_p.relative_to(media_root)
                except ValueError:
                    findings.append(VerifierFinding("CRE_PATH_ESCAPE", "error", f"Media path escapes media/: {mp!r}", (cid,)))
                    continue
                if not resolved_p.is_file():
                    findings.append(VerifierFinding("CRE_MISSING_MEDIA", "error", f"Missing media asset {mp!r}", (cid,)))
                if cr_ad is not None:
                    ad_mps = [x.strip() for x in (ads_all[cr_ad]["media_path"] or "").splitlines() if x.strip()]
                    if mp not in ad_mps:
                        findings.append(VerifierFinding("CRE_MISMATCHED_AD_MEDIA", "error", f"{mp} does not belong to {cr_ad}", (cr_ad,)))
            for mm, ss, frac in _TS_TOKEN_RE.findall(ref):
                sec = int(ss)
                if sec >= 60:
                    findings.append(VerifierFinding("CRE_BAD_TS", "error", f"Invalid timestamp {mm}:{ss}", (cid,)))
                    continue
                ms = (int(mm) * 60 + sec) * 1000 + (int((frac + "000")[:3]) if frac else 0)
                if cr_ad and cr_ad in ads_all:
                    v_paths = [x.strip() for x in (ads_all[cr_ad]["media_path"] or "").splitlines() if x.strip().endswith(".mp4")]
                    if v_paths and v_paths[0] in video_durations and ms > video_durations[v_paths[0]]:
                        findings.append(
                            VerifierFinding("CRE_TS_OOB", "error", f"Timestamp {ms}ms > duration {video_durations[v_paths[0]]}ms", (cr_ad,))
                        )

        # Narrative check (source IDs in rationale)
        rationale = str(row.get("rationale") or "").strip()
        if not rationale:
            findings.append(VerifierFinding("NAR_EMPTY", "error", "Empty rationale", (cid,)))
        else:
            for inline_id in _INLINE_ID_RE.findall(rationale):
                if inline_id not in allowed_ids:
                    findings.append(VerifierFinding("NAR_UNKNOWN_ID", "error", f"Rationale mentions unknown/out-of-case ID {inline_id!r}", (cid,)))

        # Strata tagging for Stage 09 semantic review
        s_tags = _classify_strata(req, case_out_rows, case_lim_rows, case_ab_rows, case_vsm_rows, case_sec_rows, allocs)
        for t in s_tags:
            strata_map[t].append(cid)

        err_rules = tuple(dict.fromkeys(f.rule_id for f in findings if f.severity == "error"))
        warn_rules = tuple(dict.fromkeys(f.rule_id for f in findings if f.severity == "warning"))
        for er in err_rules:
            fail_cat_counts[er] += 1

        if err_rules:
            verdict: Literal["PASS", "FAIL", "WARN"] = "FAIL"
            reason = "; ".join(f.message for f in findings if f.severity == "error")[:220]
        elif warn_rules:
            verdict = "WARN"
            reason = "; ".join(f.message for f in findings if f.severity == "warning")[:220]
        else:
            verdict = "PASS"
            reason = (
                f"Verified {len(allocs)} allocation(s) totaling ${alloc_sum}, unallocated ${unalloc}, "
                f"{len(dm_list)} metrics, {len(cmps)} comparisons, {len(parsed_cols['creative_recommendations_json'])} creatives."
            )

        verdicts.append(
            CaseVerdict(
                case_id=cid,
                verdict=verdict,
                failed_rules=err_rules,
                warning_rules=warn_rules,
                findings=tuple(findings),
                source_ids=tuple(sorted(allowed_ids))[:12],
                summary_reason=reason,
                strata_tags=s_tags,
                trace_status=trace_status_by_id.get(cid),
            )
        )

    pass_cnt = sum(1 for v in verdicts if v.verdict == "PASS")
    fail_cnt = sum(1 for v in verdicts if v.verdict == "FAIL")
    warn_cnt = sum(1 for v in verdicts if v.verdict == "WARN")
    stratified = {k: tuple(sorted(v)[:16]) for k, v in sorted(strata_map.items())}

    return DatasetEvalSummary(
        output_csv=str(output_csv),
        input_csv=str(input_csv),
        total_cases=len(req_rows),
        pass_count=pass_cnt,
        fail_count=fail_cnt,
        warn_count=warn_cnt,
        structural_errors=tuple(structural_errors),
        verdicts=tuple(verdicts),
        stratified_review_ids=stratified,
        failure_category_counts=dict(sorted(fail_cat_counts.items())),
    )
