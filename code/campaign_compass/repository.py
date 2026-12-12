"""Read-only, allowlisted, case-bound CSV/SQLite/brief/media repository."""

from __future__ import annotations

import csv
import re
import sqlite3
from collections import defaultdict
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path, PurePosixPath
from typing import Any, Literal, Sequence

from .contracts import (
    AbTestArmRecord,
    AbTestGroup,
    AbTestRowRecord,
    AdLimitRecord,
    AdRecord,
    CampaignBriefRecord,
    CaseScopeRecord,
    DeliveryRecord,
    DuplicateScopeAdDeliveries,
    EvidencePacket,
    MarketingRequest,
    MediaReference,
    ObjectiveType,
    OutcomeReportRecord,
    Provenance,
    SecondaryOperator,
    SecondaryReportRecord,
    VideoSegmentMetricRecord,
)

ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]+$")
ISO_DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
BRIEF_CAMPAIGN_ID_PATTERN = re.compile(r"\*\*Campaign ID\*\*\s*`([^`]+)`")

REQUEST_CSV_COLUMNS: tuple[str, ...] = (
    "case_id",
    "campaign_id",
    "question",
    "as_of",
    "decision_deadline",
    "budget_usd",
    "objective",
    "success_event",
    "outcome_value_usd",
    "incentive_cost_usd",
    "secondary_metric",
    "secondary_operator",
    "secondary_limit_pct",
)

ALLOWED_SQLITE_SCHEMAS: dict[str, tuple[str, tuple[str, ...]]] = {
    "case_scopes.sqlite": (
        "case_scopes",
        (
            "scope_id",
            "case_id",
            "country",
            "region",
            "audience",
            "platform",
            "channel",
            "device",
            "os",
            "language",
            "age_band",
            "eligible",
            "max_spend_usd",
        ),
    ),
    "ads.sqlite": (
        "ads",
        ("ad_id", "campaign_id", "ad_copy", "cta", "media_path", "ad_source", "brand"),
    ),
    "delivery_report.sqlite": (
        "delivery_report",
        (
            "delivery_id",
            "scope_id",
            "delivery_date",
            "impressions",
            "clicks",
            "interactions",
            "video_starts",
            "spend_usd",
            "ad_id",
        ),
    ),
    "outcome_reports.sqlite": (
        "outcome_reports",
        (
            "report_id",
            "delivery_id",
            "event",
            "stage",
            "count",
            "reported_on",
            "settles_on",
            "measurement_definition",
        ),
    ),
    "secondary_reports.sqlite": (
        "secondary_reports",
        (
            "report_id",
            "delivery_id",
            "metric",
            "numerator",
            "denominator",
            "window_days",
            "reported_on",
            "settles_on",
        ),
    ),
    "ad_limits.sqlite": (
        "ad_limits",
        (
            "limit_id",
            "scope_id",
            "ad_id",
            "max_spend_usd",
            "remaining_capacity",
            "effective_on",
            "reported_on",
            "reason",
        ),
    ),
    "ab_tests.sqlite": (
        "ab_tests",
        (
            "comparison_id",
            "arm_id",
            "delivery_id",
            "assignment_method",
            "changed_element",
            "held_fixed",
            "reported_on",
        ),
    ),
    "video_segment_metrics.sqlite": (
        "video_segment_metrics",
        (
            "segment_report_id",
            "delivery_id",
            "segment_start_ms",
            "segment_end_ms",
            "playbacks_at_start",
            "playbacks_at_end",
            "cta_clicks",
            "reported_on",
        ),
    ),
}

IMAGE_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".webp", ".gif"})
VIDEO_EXTENSIONS = frozenset({".mp4", ".mov", ".webm", ".mkv"})


class RepositoryError(RuntimeError):
    """Base error for typed dataset retrieval."""


class DataIntegrityError(RepositoryError):
    """Raised when input files, schemas, IDs, dates, or numeric fields fail validation."""


class CrossCaseAccessError(RepositoryError):
    """Raised when a query or retrieved row crosses case or allowed campaign/peer boundaries."""


class PathSecurityError(RepositoryError):
    """Raised when a media path violates canonicalization or escapes the media directory."""


def validate_identifier(value: object, field_name: str) -> str:
    """Validate an identifier contains only [A-Za-z0-9_-]."""
    if not isinstance(value, str) or not value or not ID_PATTERN.match(value):
        raise DataIntegrityError(f"Invalid identifier for {field_name}: {value!r}")
    return value


def parse_iso_date(value: object, field_name: str) -> date:
    """Strictly parse YYYY-MM-DD dates without loose coercion."""
    if not isinstance(value, str) or not ISO_DATE_PATTERN.match(value):
        raise DataIntegrityError(f"Malformed ISO date for {field_name}: {value!r}")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise DataIntegrityError(f"Invalid calendar date for {field_name}: {value!r}") from exc


def parse_optional_iso_date(value: object, field_name: str) -> date | None:
    if value is None or value == "":
        return None
    return parse_iso_date(value, field_name)


def parse_decimal(value: object, field_name: str) -> Decimal:
    """Strictly parse finite Decimal values."""
    if value is None or value == "" or isinstance(value, bool):
        raise DataIntegrityError(f"Missing or invalid numeric value for {field_name}: {value!r}")
    try:
        dec = Decimal(str(value).strip())
    except (InvalidOperation, ValueError) as exc:
        raise DataIntegrityError(f"Invalid decimal for {field_name}: {value!r}") from exc
    if not dec.is_finite():
        raise DataIntegrityError(f"Non-finite decimal for {field_name}: {value!r}")
    return dec


def parse_optional_decimal(value: object, field_name: str) -> Decimal | None:
    if value is None or (isinstance(value, str) and value.strip() == ""):
        return None
    return parse_decimal(value, field_name)


def parse_optional_int(value: object, field_name: str) -> int | None:
    if value is None or (isinstance(value, str) and value.strip() == ""):
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        raise DataIntegrityError(f"Expected integer for {field_name}: {value!r}")
    return value


def parse_required_int(value: object, field_name: str) -> int:
    parsed = parse_optional_int(value, field_name)
    if parsed is None:
        raise DataIntegrityError(f"Missing required integer for {field_name}")
    return parsed


def resolve_safe_media_path(dataset_dir: Path, raw_path: str) -> Path:
    """Resolve raw_path strictly beneath dataset_dir/media, blocking traversal and symlinks."""
    if not isinstance(raw_path, str) or not raw_path.strip():
        raise PathSecurityError("Empty media path")
    cleaned = raw_path.strip()
    if "\x00" in cleaned or "://" in cleaned or ":" in cleaned or "\\" in cleaned:
        raise PathSecurityError(f"Unsafe scheme, drive, or separator in media path: {cleaned!r}")
    if cleaned.startswith("/"):
        raise PathSecurityError(f"Absolute media path rejected: {cleaned!r}")

    posix = PurePosixPath(cleaned)
    if posix.is_absolute() or any(part in ("..", "") for part in posix.parts):
        raise PathSecurityError(f"Path traversal rejected in media path: {cleaned!r}")

    media_root = (dataset_dir / "media").resolve()
    candidate = (dataset_dir / posix.as_posix()).resolve(strict=False)
    try:
        candidate.relative_to(media_root)
    except ValueError as exc:
        raise PathSecurityError(
            f"Resolved media path escapes media root: {cleaned!r} -> {candidate}"
        ) from exc
    return candidate


def _infer_media_type(rel_path: str) -> Literal["image", "video", "unknown"]:
    ext = Path(rel_path).suffix.lower()
    if ext in IMAGE_EXTENSIONS:
        return "image"
    if ext in VIDEO_EXTENSIONS:
        return "video"
    return "unknown"


def _row_to_dict(row: sqlite3.Row) -> dict[str, object]:
    return {k: row[k] for k in row.keys()}


class SqliteCampaignRepository:
    """Strictly read-only, allowlisted, case-bound repository over official starter inputs."""

    def __init__(self, dataset_dir: Path, *, validate_schemas: bool = True) -> None:
        self._dataset_dir = dataset_dir.resolve()
        if not self._dataset_dir.is_dir():
            raise DataIntegrityError(f"Dataset directory does not exist: {self._dataset_dir}")
        self._brief_index: dict[str, Path] | None = None
        self._connections: dict[str, sqlite3.Connection] = {}
        if validate_schemas:
            self.validate_all_schemas()

    def __enter__(self) -> SqliteCampaignRepository:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        self.close()

    def close(self) -> None:
        """Close any pooled read-only SQLite connections."""
        for conn in self._connections.values():
            conn.close()
        self._connections.clear()

    @property
    def dataset_dir(self) -> Path:
        return self._dataset_dir

    def _connect_ro(self, db_filename: str) -> sqlite3.Connection:
        if db_filename not in ALLOWED_SQLITE_SCHEMAS:
            raise DataIntegrityError(f"Database file is not allowlisted: {db_filename!r}")
        db_path = (self._dataset_dir / db_filename).resolve()
        if not db_path.is_file():
            raise DataIntegrityError(f"Missing SQLite database: {db_path}")
        uri = f"{db_path.as_uri()}?mode=ro"
        conn = sqlite3.connect(uri, uri=True)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON")
        return conn

    def _conn(self, db_filename: str) -> sqlite3.Connection:
        conn = self._connections.get(db_filename)
        if conn is None:
            conn = self._connect_ro(db_filename)
            self._connections[db_filename] = conn
        return conn

    def validate_all_schemas(self) -> None:
        """Verify every allowlisted SQLite table and column exists before queries run."""
        for db_filename, (table_name, expected_cols) in ALLOWED_SQLITE_SCHEMAS.items():
            conn = self._conn(db_filename)
            tables = {
                row["name"]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            if table_name not in tables:
                raise DataIntegrityError(
                    f"Expected table {table_name!r} missing in {db_filename}"
                )
            actual_cols = tuple(
                row["name"]
                for row in conn.execute(f'PRAGMA table_info("{table_name}")').fetchall()
            )
            missing_cols = [col for col in expected_cols if col not in actual_cols]
            if missing_cols:
                raise DataIntegrityError(
                    f"Missing columns {missing_cols} in {db_filename}.{table_name}"
                )

    def _ensure_brief_index(self) -> dict[str, Path]:
        if self._brief_index is not None:
            return self._brief_index
        briefs_dir = self._dataset_dir / "campaign_briefs"
        if not briefs_dir.is_dir():
            raise DataIntegrityError(f"Missing campaign_briefs directory: {briefs_dir}")
        index: dict[str, Path] = {}
        for md_path in sorted(briefs_dir.glob("*.md")):
            text = md_path.read_text(encoding="utf-8", errors="strict")
            match = BRIEF_CAMPAIGN_ID_PATTERN.search(text)
            if not match:
                raise DataIntegrityError(f"Brief missing Campaign ID marker: {md_path.name}")
            cid = validate_identifier(match.group(1), "campaign_id")
            if cid in index:
                raise DataIntegrityError(
                    f"Duplicate brief for {cid}: {index[cid].name} and {md_path.name}"
                )
            index[cid] = md_path
        self._brief_index = index
        return index

    def load_requests(self, csv_path: Path | None = None) -> tuple[MarketingRequest, ...]:
        """Load and validate CSV requests strictly without silent null/date coercion."""
        target = (csv_path or (self._dataset_dir / "marketing_requests.csv")).resolve()
        if not target.is_file():
            raise DataIntegrityError(f"Requests CSV not found: {target}")

        with target.open("r", encoding="utf-8", errors="strict", newline="") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames is None:
                raise DataIntegrityError(f"Empty CSV or missing header: {target}")
            if tuple(reader.fieldnames) != REQUEST_CSV_COLUMNS:
                raise DataIntegrityError(
                    f"Unexpected CSV header in {target.name}: {reader.fieldnames!r}"
                )

            seen_cases: set[str] = set()
            requests: list[MarketingRequest] = []
            for row_idx, row in enumerate(reader, start=2):
                if None in row or any(v is None for v in row.values()):
                    raise DataIntegrityError(f"Malformed column count in {target.name} line {row_idx}")
                case_id = validate_identifier(row["case_id"], "case_id")
                if case_id in seen_cases:
                    raise DataIntegrityError(f"Duplicate case_id {case_id!r} in {target.name}")
                seen_cases.add(case_id)

                campaign_id = validate_identifier(row["campaign_id"], "campaign_id")
                question = row["question"].strip()
                if not question:
                    raise DataIntegrityError(f"Blank question for {case_id} in {target.name}")

                as_of = parse_iso_date(row["as_of"], "as_of")
                decision_deadline = parse_iso_date(row["decision_deadline"], "decision_deadline")
                budget_usd = parse_decimal(row["budget_usd"], "budget_usd")
                try:
                    objective = ObjectiveType(row["objective"])
                except ValueError as exc:
                    raise DataIntegrityError(
                        f"Unknown objective {row['objective']!r} for {case_id}"
                    ) from exc

                success_event = row["success_event"].strip()
                if not success_event:
                    raise DataIntegrityError(f"Blank success_event for {case_id}")

                outcome_value = parse_optional_decimal(row["outcome_value_usd"], "outcome_value_usd")
                incentive_cost = parse_optional_decimal(row["incentive_cost_usd"], "incentive_cost_usd")
                sec_metric = row["secondary_metric"].strip() or None
                sec_op_raw = row["secondary_operator"].strip()
                sec_op: SecondaryOperator | None = None
                if sec_op_raw:
                    try:
                        sec_op = SecondaryOperator(sec_op_raw)
                    except ValueError as exc:
                        raise DataIntegrityError(
                            f"Unknown secondary_operator {sec_op_raw!r} for {case_id}"
                        ) from exc
                sec_limit = parse_optional_decimal(row["secondary_limit_pct"], "secondary_limit_pct")

                prov = Provenance(
                    case_id=case_id,
                    source_type="request",
                    source_id=case_id,
                    source_location=target.name,
                    parent_ids={"campaign_id": campaign_id},
                    reported_on=as_of,
                )
                requests.append(
                    MarketingRequest(
                        case_id=case_id,
                        campaign_id=campaign_id,
                        question=question,
                        as_of=as_of,
                        decision_deadline=decision_deadline,
                        budget_usd=budget_usd,
                        objective=objective,
                        success_event=success_event,
                        outcome_value_usd=outcome_value,
                        incentive_cost_usd=incentive_cost,
                        secondary_metric=sec_metric,
                        secondary_operator=sec_op,
                        secondary_limit_pct=sec_limit,
                        provenance=prov,
                        raw=dict(row),
                    )
                )

        if not requests:
            raise DataIntegrityError(f"Requests CSV contains zero data rows: {target}")
        return tuple(requests)

    def get_brief(self, request: MarketingRequest) -> CampaignBriefRecord:
        campaign_id = validate_identifier(request.campaign_id, "campaign_id")
        index = self._ensure_brief_index()
        md_path = index.get(campaign_id)
        if md_path is None:
            raise DataIntegrityError(f"No campaign brief found for {campaign_id}")
        text = md_path.read_text(encoding="utf-8", errors="strict")
        first_line = next((ln.lstrip("# ").strip() for ln in text.splitlines() if ln.strip()), md_path.stem)
        return CampaignBriefRecord(
            campaign_id=campaign_id,
            file_name=md_path.name,
            title=first_line,
            markdown_text=text,
            provenance=Provenance(
                case_id=request.case_id,
                source_type="campaign_brief",
                source_id=campaign_id,
                source_location=f"campaign_briefs/{md_path.name}",
                parent_ids={"case_id": request.case_id},
            ),
        )

    def _build_scope_record(
        self, row: sqlite3.Row, *, expected_case_id: str | None
    ) -> CaseScopeRecord:
        raw = _row_to_dict(row)
        scope_id = validate_identifier(row["scope_id"], "scope_id")
        row_case_id = row["case_id"]
        if row_case_id is not None:
            row_case_id = validate_identifier(row_case_id, "case_scopes.case_id")
        if expected_case_id is None:
            if row_case_id is not None:
                raise CrossCaseAccessError(
                    f"Peer scope {scope_id} unexpectedly carries case_id={row_case_id!r}"
                )
        elif row_case_id != expected_case_id:
            raise CrossCaseAccessError(
                f"Scope {scope_id} belongs to {row_case_id!r}, expected {expected_case_id!r}"
            )

        elig_raw = row["eligible"]
        eligible: bool | None
        if elig_raw is None:
            eligible = None
        elif elig_raw in (0, 1):
            eligible = bool(elig_raw)
        else:
            raise DataIntegrityError(f"Unexpected eligible flag {elig_raw!r} on {scope_id}")

        return CaseScopeRecord(
            scope_id=scope_id,
            case_id=row_case_id,
            country=str(row["country"]),
            region=str(row["region"]),
            audience=str(row["audience"]),
            platform=str(row["platform"]),
            channel=str(row["channel"]),
            device=str(row["device"]),
            os=str(row["os"]),
            language=str(row["language"]) if row["language"] is not None else None,
            age_band=str(row["age_band"]),
            eligible=eligible,
            max_spend_usd=parse_optional_decimal(row["max_spend_usd"], "case_scopes.max_spend_usd"),
            provenance=Provenance(
                case_id=expected_case_id,
                source_type="case_scope" if expected_case_id is not None else "peer_scope",
                source_id=scope_id,
                source_location="case_scopes.sqlite:case_scopes",
                parent_ids={"case_id": expected_case_id} if expected_case_id else {},
            ),
            raw=raw,
        )

    def get_case_scopes(self, request: MarketingRequest) -> tuple[CaseScopeRecord, ...]:
        case_id = validate_identifier(request.case_id, "case_id")
        rows = self._conn("case_scopes.sqlite").execute(
            "SELECT scope_id, case_id, country, region, audience, platform, channel, "
            "device, os, language, age_band, eligible, max_spend_usd "
            "FROM case_scopes WHERE case_id = ? ORDER BY scope_id",
            (case_id,),
        ).fetchall()
        return tuple(self._build_scope_record(r, expected_case_id=case_id) for r in rows)

    def _build_media_refs(self, ad_id: str, media_path_raw: object, case_id: str) -> tuple[tuple[str, ...], tuple[MediaReference, ...]]:
        if media_path_raw is None:
            return (), ()
        parts = tuple(p.strip() for p in str(media_path_raw).splitlines() if p.strip())
        refs: list[MediaReference] = []
        for idx, rel in enumerate(parts):
            mtype = _infer_media_type(rel)
            try:
                resolved = resolve_safe_media_path(self._dataset_dir, rel)
                exists = resolved.is_file()
                refs.append(
                    MediaReference(
                        ad_id=ad_id,
                        raw_path=rel,
                        relative_path=rel,
                        resolved_path=resolved,
                        media_type=mtype,
                        exists=exists,
                        valid_under_media_root=True,
                        error=None if exists else f"Missing media file: {rel}",
                        provenance=Provenance(
                            case_id=case_id,
                            source_type="media",
                            source_id=f"{ad_id}:media:{idx}",
                            source_location=rel,
                            parent_ids={"ad_id": ad_id},
                        ),
                    )
                )
            except PathSecurityError as exc:
                refs.append(
                    MediaReference(
                        ad_id=ad_id,
                        raw_path=rel,
                        relative_path=rel,
                        resolved_path=None,
                        media_type=mtype,
                        exists=False,
                        valid_under_media_root=False,
                        error=str(exc),
                        provenance=Provenance(
                            case_id=case_id,
                            source_type="media",
                            source_id=f"{ad_id}:media:{idx}",
                            source_location=rel,
                            parent_ids={"ad_id": ad_id},
                        ),
                    )
                )
        return parts, tuple(refs)

    def get_campaign_ads(
        self, request: MarketingRequest
    ) -> tuple[tuple[AdRecord, ...], tuple[AdRecord, ...]]:
        campaign_id = validate_identifier(request.campaign_id, "campaign_id")
        case_id = validate_identifier(request.case_id, "case_id")
        rows = self._conn("ads.sqlite").execute(
            "SELECT ad_id, campaign_id, ad_copy, cta, media_path, ad_source, brand "
            "FROM ads WHERE campaign_id = ? ORDER BY ad_id",
            (campaign_id,),
        ).fetchall()

        campaign_ads: list[AdRecord] = []
        peer_ads: list[AdRecord] = []
        for row in rows:
            raw = _row_to_dict(row)
            ad_id = validate_identifier(row["ad_id"], "ad_id")
            row_camp = validate_identifier(row["campaign_id"], "ads.campaign_id")
            if row_camp != campaign_id:
                raise CrossCaseAccessError(
                    f"Ad {ad_id} belongs to {row_camp!r}, expected {campaign_id!r}"
                )
            src = row["ad_source"]
            if src not in ("campaign", "peer"):
                raise DataIntegrityError(f"Unknown ad_source {src!r} for {ad_id}")
            media_paths, media_refs = self._build_media_refs(ad_id, row["media_path"], case_id)
            record = AdRecord(
                ad_id=ad_id,
                campaign_id=row_camp,
                ad_source=src,
                brand=str(row["brand"]),
                ad_copy=str(row["ad_copy"]) if row["ad_copy"] is not None else None,
                cta=str(row["cta"]) if row["cta"] is not None else None,
                media_paths=media_paths,
                media_refs=media_refs,
                provenance=Provenance(
                    case_id=case_id,
                    source_type="ad" if src == "campaign" else "peer_ad",
                    source_id=ad_id,
                    source_location="ads.sqlite:ads",
                    parent_ids={"campaign_id": campaign_id},
                ),
                raw=raw,
            )
            if src == "campaign":
                campaign_ads.append(record)
            else:
                peer_ads.append(record)
        return tuple(campaign_ads), tuple(peer_ads)

    def _query_deliveries_by_scopes(
        self,
        scope_ids: Sequence[str],
        *,
        expected_case_id: str | None,
        allowed_ad_ids: set[str],
        is_peer: bool,
    ) -> tuple[DeliveryRecord, ...]:
        if not scope_ids:
            return ()
        clean_sids = [validate_identifier(sid, "scope_id") for sid in scope_ids]
        placeholders = ",".join("?" for _ in clean_sids)
        rows = self._conn("delivery_report.sqlite").execute(
            "SELECT delivery_id, scope_id, delivery_date, impressions, clicks, "
            "interactions, video_starts, spend_usd, ad_id "
            f"FROM delivery_report WHERE scope_id IN ({placeholders}) "
            "ORDER BY delivery_id",
            clean_sids,
        ).fetchall()

        allowed_scope_set = set(clean_sids)
        deliveries: list[DeliveryRecord] = []
        for row in rows:
            raw = _row_to_dict(row)
            delivery_id = validate_identifier(row["delivery_id"], "delivery_id")
            scope_id = validate_identifier(row["scope_id"], "scope_id")
            ad_id = validate_identifier(row["ad_id"], "ad_id")
            if scope_id not in allowed_scope_set:
                raise CrossCaseAccessError(
                    f"Delivery {delivery_id} scope {scope_id} outside requested scopes"
                )
            if ad_id not in allowed_ad_ids:
                raise CrossCaseAccessError(
                    f"Delivery {delivery_id} ad {ad_id} outside allowed campaign/peer ad set"
                )
            ddate = parse_iso_date(row["delivery_date"], "delivery_date")
            deliveries.append(
                DeliveryRecord(
                    delivery_id=delivery_id,
                    scope_id=scope_id,
                    ad_id=ad_id,
                    case_id=expected_case_id,
                    delivery_date=ddate,
                    impressions=parse_required_int(row["impressions"], "impressions"),
                    clicks=parse_required_int(row["clicks"], "clicks"),
                    interactions=parse_required_int(row["interactions"], "interactions"),
                    video_starts=parse_optional_int(row["video_starts"], "video_starts"),
                    spend_usd=parse_decimal(row["spend_usd"], "spend_usd"),
                    is_peer=is_peer,
                    provenance=Provenance(
                        case_id=expected_case_id,
                        source_type="delivery" if not is_peer else "peer_delivery",
                        source_id=delivery_id,
                        source_location="delivery_report.sqlite:delivery_report",
                        parent_ids={"scope_id": scope_id, "ad_id": ad_id},
                        delivery_date=ddate,
                    ),
                    raw=raw,
                )
            )
        return tuple(deliveries)

    def get_deliveries(
        self,
        request: MarketingRequest,
        *,
        _scopes: tuple[CaseScopeRecord, ...] | None = None,
        _campaign_ads: tuple[AdRecord, ...] | None = None,
    ) -> tuple[DeliveryRecord, ...]:
        scopes = _scopes if _scopes is not None else self.get_case_scopes(request)
        if _campaign_ads is None:
            campaign_ads, _ = self.get_campaign_ads(request)
        else:
            campaign_ads = _campaign_ads
        allowed_ad_ids = {ad.ad_id for ad in campaign_ads}
        return self._query_deliveries_by_scopes(
            [s.scope_id for s in scopes],
            expected_case_id=request.case_id,
            allowed_ad_ids=allowed_ad_ids,
            is_peer=False,
        )

    def get_peer_context(
        self,
        request: MarketingRequest,
        *,
        _peer_ads: tuple[AdRecord, ...] | None = None,
    ) -> tuple[tuple[CaseScopeRecord, ...], tuple[DeliveryRecord, ...]]:
        if _peer_ads is None:
            _, peer_ads = self.get_campaign_ads(request)
        else:
            peer_ads = _peer_ads
        if not peer_ads:
            return (), ()
        peer_ad_ids = [ad.ad_id for ad in peer_ads]
        placeholders = ",".join("?" for _ in peer_ad_ids)

        deliv_rows = self._conn("delivery_report.sqlite").execute(
            "SELECT delivery_id, scope_id, delivery_date, impressions, clicks, "
            "interactions, video_starts, spend_usd, ad_id "
            f"FROM delivery_report WHERE ad_id IN ({placeholders}) ORDER BY delivery_id",
            peer_ad_ids,
        ).fetchall()

        peer_scope_ids = sorted({validate_identifier(r["scope_id"], "scope_id") for r in deliv_rows})
        if not peer_scope_ids:
            return (), ()

        s_placeholders = ",".join("?" for _ in peer_scope_ids)
        scope_rows = self._conn("case_scopes.sqlite").execute(
            "SELECT scope_id, case_id, country, region, audience, platform, channel, "
            "device, os, language, age_band, eligible, max_spend_usd "
            f"FROM case_scopes WHERE scope_id IN ({s_placeholders}) ORDER BY scope_id",
            peer_scope_ids,
        ).fetchall()

        peer_scopes = tuple(self._build_scope_record(r, expected_case_id=None) for r in scope_rows)
        peer_deliveries = self._query_deliveries_by_scopes(
            peer_scope_ids,
            expected_case_id=None,
            allowed_ad_ids=set(peer_ad_ids),
            is_peer=True,
        )
        return peer_scopes, peer_deliveries

    def _authorized_delivery_ids(self, request: MarketingRequest) -> tuple[set[str], set[str]]:
        client_delivs = self.get_deliveries(request)
        _, peer_delivs = self.get_peer_context(request)
        client_ids = {d.delivery_id for d in client_delivs}
        peer_ids = {d.delivery_id for d in peer_delivs}
        return client_ids, peer_ids

    def _validate_requested_deliveries(
        self,
        request: MarketingRequest,
        delivery_ids: Sequence[str],
        *,
        allow_peer: bool = True,
        prevalidated_allowed: set[str] | None = None,
    ) -> list[str]:
        if not delivery_ids:
            return []
        clean_ids = [validate_identifier(did, "delivery_id") for did in delivery_ids]
        if prevalidated_allowed is not None:
            allowed = prevalidated_allowed
        else:
            client_ids, peer_ids = self._authorized_delivery_ids(request)
            allowed = client_ids | peer_ids if allow_peer else client_ids
        unauthorized = [did for did in clean_ids if did not in allowed]
        if unauthorized:
            raise CrossCaseAccessError(
                f"Requested delivery_id(s) {unauthorized} do not belong to {request.case_id} ({request.campaign_id})"
            )
        return clean_ids

    def get_outcome_reports(
        self,
        request: MarketingRequest,
        delivery_ids: Sequence[str],
        *,
        _allowed_delivery_ids: set[str] | None = None,
    ) -> tuple[OutcomeReportRecord, ...]:
        clean_ids = self._validate_requested_deliveries(
            request, delivery_ids, allow_peer=True, prevalidated_allowed=_allowed_delivery_ids
        )
        if not clean_ids:
            return ()
        placeholders = ",".join("?" for _ in clean_ids)
        rows = self._conn("outcome_reports.sqlite").execute(
            "SELECT report_id, delivery_id, event, stage, count, reported_on, "
            "settles_on, measurement_definition "
            f"FROM outcome_reports WHERE delivery_id IN ({placeholders}) ORDER BY report_id",
            clean_ids,
        ).fetchall()

        allowed_set = set(clean_ids)
        records: list[OutcomeReportRecord] = []
        for row in rows:
            raw = _row_to_dict(row)
            report_id = validate_identifier(row["report_id"], "report_id")
            delivery_id = validate_identifier(row["delivery_id"], "delivery_id")
            if delivery_id not in allowed_set:
                raise CrossCaseAccessError(f"Outcome report {report_id} leaked delivery {delivery_id}")
            rep_on = parse_iso_date(row["reported_on"], "outcome_reports.reported_on")
            settles_on = parse_optional_iso_date(row["settles_on"], "outcome_reports.settles_on")
            records.append(
                OutcomeReportRecord(
                    report_id=report_id,
                    delivery_id=delivery_id,
                    event=str(row["event"]),
                    stage=str(row["stage"]),
                    count=parse_optional_int(row["count"], "outcome_reports.count"),
                    reported_on=rep_on,
                    settles_on=settles_on,
                    measurement_definition=(
                        str(row["measurement_definition"])
                        if row["measurement_definition"] is not None
                        else None
                    ),
                    provenance=Provenance(
                        case_id=request.case_id,
                        source_type="outcome_report",
                        source_id=report_id,
                        source_location="outcome_reports.sqlite:outcome_reports",
                        parent_ids={"delivery_id": delivery_id},
                        reported_on=rep_on,
                        settles_on=settles_on,
                    ),
                    raw=raw,
                )
            )
        return tuple(records)

    def get_secondary_reports(
        self,
        request: MarketingRequest,
        delivery_ids: Sequence[str],
        *,
        _allowed_delivery_ids: set[str] | None = None,
    ) -> tuple[SecondaryReportRecord, ...]:
        clean_ids = self._validate_requested_deliveries(
            request, delivery_ids, allow_peer=True, prevalidated_allowed=_allowed_delivery_ids
        )
        if not clean_ids:
            return ()
        placeholders = ",".join("?" for _ in clean_ids)
        rows = self._conn("secondary_reports.sqlite").execute(
            "SELECT report_id, delivery_id, metric, numerator, denominator, "
            "window_days, reported_on, settles_on "
            f"FROM secondary_reports WHERE delivery_id IN ({placeholders}) ORDER BY report_id",
            clean_ids,
        ).fetchall()

        allowed_set = set(clean_ids)
        records: list[SecondaryReportRecord] = []
        for row in rows:
            raw = _row_to_dict(row)
            report_id = validate_identifier(row["report_id"], "report_id")
            delivery_id = validate_identifier(row["delivery_id"], "delivery_id")
            if delivery_id not in allowed_set:
                raise CrossCaseAccessError(f"Secondary report {report_id} leaked delivery {delivery_id}")
            rep_on = parse_iso_date(row["reported_on"], "secondary_reports.reported_on")
            settles_on = parse_optional_iso_date(row["settles_on"], "secondary_reports.settles_on")
            records.append(
                SecondaryReportRecord(
                    report_id=report_id,
                    delivery_id=delivery_id,
                    metric=str(row["metric"]),
                    numerator=parse_optional_int(row["numerator"], "secondary_reports.numerator"),
                    denominator=parse_required_int(row["denominator"], "secondary_reports.denominator"),
                    window_days=parse_required_int(row["window_days"], "secondary_reports.window_days"),
                    reported_on=rep_on,
                    settles_on=settles_on,
                    provenance=Provenance(
                        case_id=request.case_id,
                        source_type="secondary_report",
                        source_id=report_id,
                        source_location="secondary_reports.sqlite:secondary_reports",
                        parent_ids={"delivery_id": delivery_id},
                        reported_on=rep_on,
                        settles_on=settles_on,
                    ),
                    raw=raw,
                )
            )
        return tuple(records)

    def get_ad_limits(
        self,
        request: MarketingRequest,
        *,
        _scopes: tuple[CaseScopeRecord, ...] | None = None,
        _campaign_ads: tuple[AdRecord, ...] | None = None,
    ) -> tuple[AdLimitRecord, ...]:
        scopes = _scopes if _scopes is not None else self.get_case_scopes(request)
        if not scopes:
            return ()
        if _campaign_ads is None:
            campaign_ads, _ = self.get_campaign_ads(request)
        else:
            campaign_ads = _campaign_ads
        allowed_ad_ids = {ad.ad_id for ad in campaign_ads}
        scope_ids = [s.scope_id for s in scopes]
        placeholders = ",".join("?" for _ in scope_ids)
        rows = self._conn("ad_limits.sqlite").execute(
            "SELECT limit_id, scope_id, ad_id, max_spend_usd, remaining_capacity, "
            "effective_on, reported_on, reason "
            f"FROM ad_limits WHERE scope_id IN ({placeholders}) ORDER BY limit_id",
            scope_ids,
        ).fetchall()

        allowed_scope_set = set(scope_ids)
        limits: list[AdLimitRecord] = []
        for row in rows:
            raw = _row_to_dict(row)
            limit_id = validate_identifier(row["limit_id"], "limit_id")
            scope_id = validate_identifier(row["scope_id"], "scope_id")
            ad_id = validate_identifier(row["ad_id"], "ad_id")
            if scope_id not in allowed_scope_set or ad_id not in allowed_ad_ids:
                raise CrossCaseAccessError(
                    f"Ad limit {limit_id} ({scope_id}, {ad_id}) outside {request.case_id}"
                )
            eff_on = parse_iso_date(row["effective_on"], "ad_limits.effective_on")
            rep_on = parse_iso_date(row["reported_on"], "ad_limits.reported_on")
            limits.append(
                AdLimitRecord(
                    limit_id=limit_id,
                    scope_id=scope_id,
                    ad_id=ad_id,
                    max_spend_usd=parse_optional_decimal(row["max_spend_usd"], "ad_limits.max_spend_usd"),
                    remaining_capacity=parse_optional_int(
                        row["remaining_capacity"], "ad_limits.remaining_capacity"
                    ),
                    effective_on=eff_on,
                    reported_on=rep_on,
                    reason=str(row["reason"]),
                    provenance=Provenance(
                        case_id=request.case_id,
                        source_type="ad_limit",
                        source_id=limit_id,
                        source_location="ad_limits.sqlite:ad_limits",
                        parent_ids={"scope_id": scope_id, "ad_id": ad_id},
                        reported_on=rep_on,
                        effective_on=eff_on,
                    ),
                    raw=raw,
                )
            )
        return tuple(limits)

    def get_ab_tests(
        self,
        request: MarketingRequest,
        *,
        _client_deliveries: tuple[DeliveryRecord, ...] | None = None,
    ) -> tuple[AbTestGroup, ...]:
        client_delivs = (
            _client_deliveries if _client_deliveries is not None else self.get_deliveries(request)
        )
        if not client_delivs:
            return ()
        client_delivery_ids = [d.delivery_id for d in client_delivs]
        client_deliv_set = set(client_delivery_ids)
        placeholders = ",".join("?" for _ in client_delivery_ids)

        conn = self._conn("ab_tests.sqlite")
        comp_rows = conn.execute(
            f"SELECT DISTINCT comparison_id FROM ab_tests WHERE delivery_id IN ({placeholders}) ORDER BY comparison_id",
            client_delivery_ids,
        ).fetchall()
        comp_ids = [validate_identifier(r["comparison_id"], "comparison_id") for r in comp_rows]
        if not comp_ids:
            return ()
        c_placeholders = ",".join("?" for _ in comp_ids)
        all_rows = conn.execute(
            "SELECT comparison_id, arm_id, delivery_id, assignment_method, "
            "changed_element, held_fixed, reported_on "
            f"FROM ab_tests WHERE comparison_id IN ({c_placeholders}) "
            "ORDER BY comparison_id, arm_id, delivery_id",
            comp_ids,
        ).fetchall()

        grouped: dict[str, dict[str, list[AbTestRowRecord]]] = defaultdict(lambda: defaultdict(list))
        for row in all_rows:
            raw = _row_to_dict(row)
            comp_id = validate_identifier(row["comparison_id"], "comparison_id")
            arm_id = validate_identifier(row["arm_id"], "arm_id")
            did = validate_identifier(row["delivery_id"], "delivery_id")
            if did not in client_deliv_set:
                raise CrossCaseAccessError(
                    f"Comparison {comp_id} references delivery {did} outside {request.case_id}"
                )
            rep_on = parse_iso_date(row["reported_on"], "ab_tests.reported_on")
            grouped[comp_id][arm_id].append(
                AbTestRowRecord(
                    comparison_id=comp_id,
                    arm_id=arm_id,
                    delivery_id=did,
                    assignment_method=str(row["assignment_method"]),
                    changed_element=str(row["changed_element"]),
                    held_fixed=str(row["held_fixed"]),
                    reported_on=rep_on,
                    provenance=Provenance(
                        case_id=request.case_id,
                        source_type="ab_test_row",
                        source_id=f"{comp_id}:{arm_id}:{did}",
                        source_location="ab_tests.sqlite:ab_tests",
                        parent_ids={"comparison_id": comp_id, "arm_id": arm_id, "delivery_id": did},
                        reported_on=rep_on,
                    ),
                    raw=raw,
                )
            )

        groups: list[AbTestGroup] = []
        for comp_id in sorted(grouped):
            arm_records: list[AbTestArmRecord] = []
            comp_reported_dates: set[date] = set()
            for arm_id in sorted(grouped[comp_id]):
                arm_rows = tuple(grouped[comp_id][arm_id])
                arm_dids = tuple(r.delivery_id for r in arm_rows)
                comp_reported_dates.update(r.reported_on for r in arm_rows)
                arm_records.append(
                    AbTestArmRecord(
                        comparison_id=comp_id,
                        arm_id=arm_id,
                        delivery_ids=arm_dids,
                        rows=arm_rows,
                        provenance=Provenance(
                            case_id=request.case_id,
                            source_type="ab_test_arm",
                            source_id=f"{comp_id}:{arm_id}",
                            source_location="ab_tests.sqlite:ab_tests",
                            parent_ids={"comparison_id": comp_id},
                            reported_on=max(r.reported_on for r in arm_rows),
                        ),
                    )
                )
            comp_rep_on = max(comp_reported_dates)
            groups.append(
                AbTestGroup(
                    comparison_id=comp_id,
                    arms=tuple(arm_records),
                    reported_on=comp_rep_on,
                    provenance=Provenance(
                        case_id=request.case_id,
                        source_type="ab_test",
                        source_id=comp_id,
                        source_location="ab_tests.sqlite:ab_tests",
                        parent_ids={"case_id": request.case_id},
                        reported_on=comp_rep_on,
                    ),
                )
            )
        return tuple(groups)

    def get_video_segment_metrics(
        self,
        request: MarketingRequest,
        delivery_ids: Sequence[str],
        *,
        _allowed_delivery_ids: set[str] | None = None,
    ) -> tuple[VideoSegmentMetricRecord, ...]:
        clean_ids = self._validate_requested_deliveries(
            request, delivery_ids, allow_peer=True, prevalidated_allowed=_allowed_delivery_ids
        )
        if not clean_ids:
            return ()
        placeholders = ",".join("?" for _ in clean_ids)
        rows = self._conn("video_segment_metrics.sqlite").execute(
            "SELECT segment_report_id, delivery_id, segment_start_ms, segment_end_ms, "
            "playbacks_at_start, playbacks_at_end, cta_clicks, reported_on "
            f"FROM video_segment_metrics WHERE delivery_id IN ({placeholders}) "
            "ORDER BY segment_report_id",
            clean_ids,
        ).fetchall()

        allowed_set = set(clean_ids)
        records: list[VideoSegmentMetricRecord] = []
        for row in rows:
            raw = _row_to_dict(row)
            seg_id = validate_identifier(row["segment_report_id"], "segment_report_id")
            did = validate_identifier(row["delivery_id"], "delivery_id")
            if did not in allowed_set:
                raise CrossCaseAccessError(f"Video segment {seg_id} leaked delivery {did}")
            rep_on = parse_iso_date(row["reported_on"], "video_segment_metrics.reported_on")
            records.append(
                VideoSegmentMetricRecord(
                    segment_report_id=seg_id,
                    delivery_id=did,
                    segment_start_ms=parse_required_int(row["segment_start_ms"], "segment_start_ms"),
                    segment_end_ms=parse_required_int(row["segment_end_ms"], "segment_end_ms"),
                    playbacks_at_start=parse_required_int(
                        row["playbacks_at_start"], "playbacks_at_start"
                    ),
                    playbacks_at_end=parse_required_int(row["playbacks_at_end"], "playbacks_at_end"),
                    cta_clicks=parse_required_int(row["cta_clicks"], "cta_clicks"),
                    reported_on=rep_on,
                    provenance=Provenance(
                        case_id=request.case_id,
                        source_type="video_segment_metric",
                        source_id=seg_id,
                        source_location="video_segment_metrics.sqlite:video_segment_metrics",
                        parent_ids={"delivery_id": did},
                        reported_on=rep_on,
                    ),
                    raw=raw,
                )
            )
        return tuple(records)

    def build_evidence_packet(self, request: MarketingRequest) -> EvidencePacket:
        """Build complete read-only, case-scoped EvidencePacket preserving provenance & duplicates."""
        brief = self.get_brief(request)
        scopes = self.get_case_scopes(request)
        campaign_ads, peer_ads = self.get_campaign_ads(request)
        deliveries = self.get_deliveries(request, _scopes=scopes, _campaign_ads=campaign_ads)
        peer_scopes, peer_deliveries = self.get_peer_context(request, _peer_ads=peer_ads)

        all_delivery_ids = [d.delivery_id for d in deliveries] + [d.delivery_id for d in peer_deliveries]
        allowed_set = set(all_delivery_ids)
        outcome_reports = self.get_outcome_reports(
            request, all_delivery_ids, _allowed_delivery_ids=allowed_set
        )
        secondary_reports = self.get_secondary_reports(
            request, all_delivery_ids, _allowed_delivery_ids=allowed_set
        )
        ad_limits = self.get_ad_limits(request, _scopes=scopes, _campaign_ads=campaign_ads)
        ab_tests = self.get_ab_tests(request, _client_deliveries=deliveries)
        video_segments = self.get_video_segment_metrics(
            request, all_delivery_ids, _allowed_delivery_ids=allowed_set
        )

        by_scope_ad: dict[tuple[str, str], list[str]] = defaultdict(list)
        for deliv in deliveries:
            by_scope_ad[(deliv.scope_id, deliv.ad_id)].append(deliv.delivery_id)
        duplicates = tuple(
            DuplicateScopeAdDeliveries(scope_id=sid, ad_id=aid, delivery_ids=tuple(dids))
            for (sid, aid), dids in sorted(by_scope_ad.items())
            if len(dids) > 1
        )

        prov_index: dict[str, Provenance] = {}
        if request.provenance is not None:
            prov_index[request.case_id] = request.provenance
        prov_index[brief.campaign_id] = brief.provenance
        for item_group in (
            scopes,
            peer_scopes,
            campaign_ads,
            peer_ads,
            deliveries,
            peer_deliveries,
            outcome_reports,
            secondary_reports,
            ad_limits,
            ab_tests,
            video_segments,
        ):
            for item in item_group:
                prov_index[item.provenance.source_id] = item.provenance

        return EvidencePacket(
            request=request,
            brief=brief,
            scopes=scopes,
            peer_scopes=peer_scopes,
            campaign_ads=campaign_ads,
            peer_ads=peer_ads,
            deliveries=deliveries,
            peer_deliveries=peer_deliveries,
            outcome_reports=outcome_reports,
            secondary_reports=secondary_reports,
            ad_limits=ad_limits,
            ab_tests=ab_tests,
            video_segment_metrics=video_segments,
            duplicate_delivery_scope_ads=duplicates,
            provenance_index=prov_index,
            retrieved_at=datetime.now(timezone.utc),
        )
