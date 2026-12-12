"""Read-only dataset inventory, integrity check, and hash-verified schema audit."""

from __future__ import annotations

import csv
import hashlib
import sqlite3
from collections import Counter
from pathlib import Path

from .repository import (
    ALLOWED_SQLITE_SCHEMAS,
    IMAGE_EXTENSIONS,
    VIDEO_EXTENSIONS,
    SqliteCampaignRepository,
)
from .writer import OUTPUT_CSV_COLUMNS

DOCUMENTED_TOP_LEVEL_ITEMS: frozenset[str] = frozenset(
    {
        "marketing_requests.csv",
        "sample_marketing_requests.csv",
        "sample_output.csv",
        "output.csv",
        "output_json.md",
        "campaign_briefs",
        "case_scopes.sqlite",
        "ad_limits.sqlite",
        "ads.sqlite",
        "media",
        "delivery_report.sqlite",
        "outcome_reports.sqlite",
        "secondary_reports.sqlite",
        "ab_tests.sqlite",
        "video_segment_metrics.sqlite",
    }
)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _sqlite_hashes(dataset_dir: Path) -> dict[str, str]:
    return {
        db_name: _sha256_file(dataset_dir / db_name)
        for db_name in sorted(ALLOWED_SQLITE_SCHEMAS)
        if (dataset_dir / db_name).is_file()
    }


def audit_dataset(dataset_dir: Path) -> dict[str, object]:
    """Run a strictly read-only audit of dataset files, schemas, CSVs, and immutability."""
    resolved = dataset_dir.resolve()
    hashes_before = _sqlite_hashes(resolved)

    actual_top = {p.name for p in resolved.iterdir()} if resolved.is_dir() else set()
    missing_top = sorted(DOCUMENTED_TOP_LEVEL_ITEMS - actual_top)
    extra_top = sorted(actual_top - DOCUMENTED_TOP_LEVEL_ITEMS)
    all_files = sorted(p for p in resolved.rglob("*") if p.is_file())
    empty_files = sorted(
        p.relative_to(resolved).as_posix() for p in all_files if p.stat().st_size == 0
    )

    with SqliteCampaignRepository(resolved, validate_schemas=True) as repo:
        scored = repo.load_requests(resolved / "marketing_requests.csv")
        samples = repo.load_requests(resolved / "sample_marketing_requests.csv")
        scored_ids = {r.case_id for r in scored}
        sample_ids = {r.case_id for r in samples}

        with (resolved / "sample_output.csv").open("r", encoding="utf-8", errors="strict", newline="") as f:
            sample_out_rows = list(csv.DictReader(f))
        with (resolved / "output.csv").open("r", encoding="utf-8", errors="strict", newline="") as f:
            template_reader = csv.reader(f)
            template_header = next(template_reader, [])
            template_rows = list(template_reader)

        brief_files = sorted((resolved / "campaign_briefs").glob("*.md"))
        brief_ids = {repo.get_brief(r).campaign_id for r in scored + samples}

    media_root = resolved / "media"
    media_files = sorted(p for p in media_root.rglob("*") if p.is_file())
    media_ext_counts = dict(sorted(Counter(p.suffix.lower() for p in media_files).items()))
    unsupported_media_files = [
        p.relative_to(resolved).as_posix()
        for p in media_files
        if p.suffix.lower() not in (IMAGE_EXTENSIONS | VIDEO_EXTENSIONS)
    ]

    sqlite_tables: dict[str, object] = {}
    referenced_media_paths: set[str] = set()
    broken_media_refs: list[dict[str, str]] = []

    for db_name, (table_name, expected_cols) in sorted(ALLOWED_SQLITE_SCHEMAS.items()):
        db_path = resolved / db_name
        conn = sqlite3.connect(f"{db_path.as_uri()}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON")
        try:
            row_count = conn.execute(f'SELECT COUNT(*) FROM "{table_name}"').fetchone()[0]
            null_counts: dict[str, int] = {}
            for col in expected_cols:
                n = conn.execute(
                    f'SELECT COUNT(*) FROM "{table_name}" WHERE "{col}" IS NULL'
                ).fetchone()[0]
                if n:
                    null_counts[col] = int(n)
            sqlite_tables[db_name] = {
                "table": table_name,
                "columns": list(expected_cols),
                "row_count": int(row_count),
                "null_counts": null_counts,
            }
            if db_name == "ads.sqlite":
                for r in conn.execute("SELECT ad_id, media_path FROM ads").fetchall():
                    mp = r["media_path"]
                    if not mp:
                        continue
                    for part in str(mp).splitlines():
                        part = part.strip()
                        if not part:
                            continue
                        referenced_media_paths.add(part)
                        if not (resolved / part).is_file():
                            broken_media_refs.append({"ad_id": str(r["ad_id"]), "path": part})
        finally:
            conn.close()

    actual_media_rel = {p.relative_to(resolved).as_posix() for p in media_files}
    unreferenced_media = sorted(actual_media_rel - referenced_media_paths)

    hashes_after = _sqlite_hashes(resolved)

    return {
        "dataset_dir": str(resolved),
        "inventory": {
            "total_files": len(all_files),
            "missing_documented_items": missing_top,
            "extra_top_level_items": extra_top,
            "empty_files": empty_files,
        },
        "csv": {
            "scored_count": len(scored),
            "sample_count": len(samples),
            "scored_sample_overlap": len(scored_ids & sample_ids),
            "sample_output_count": len(sample_out_rows),
            "output_template_header_matches": tuple(template_header) == OUTPUT_CSV_COLUMNS,
            "output_template_data_rows": len(template_rows),
        },
        "campaign_briefs": {
            "file_count": len(brief_files),
            "distinct_mapped_campaigns": len(brief_ids),
        },
        "sqlite_tables": sqlite_tables,
        "media": {
            "file_count": len(media_files),
            "total_bytes": sum(p.stat().st_size for p in media_files),
            "extensions": media_ext_counts,
            "unsupported_files": unsupported_media_files,
            "catalog_referenced_unique_paths": len(referenced_media_paths),
            "broken_catalog_references": broken_media_refs,
            "unreferenced_media_files": unreferenced_media,
        },
        "immutability": {
            "hashes_unchanged": hashes_before == hashes_after,
            "sqlite_sha256": hashes_after,
        },
    }
