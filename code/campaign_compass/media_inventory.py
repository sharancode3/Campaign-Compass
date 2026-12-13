"""Stage 07 read-only media inventory, path/metadata validation, and bounded frame extraction.

All dataset assets are opened strictly read-only. Never infers content from
filenames, never allows path escapes/symlinks outside dataset/media, validates
timestamps strictly against actual container durations, and places temporary
extracted frames only inside an explicit non-dataset working directory with
targeted cleanup.
"""

from __future__ import annotations

import hashlib
import os
import re
from contextlib import contextmanager
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Iterator, Literal

from .contracts import EvidencePacket
from .repository import (
    IMAGE_EXTENSIONS,
    VIDEO_EXTENSIONS,
    PathSecurityError,
    SqliteCampaignRepository,
    resolve_safe_media_path,
)

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None  # type: ignore[assignment]

try:
    import av  # type: ignore[import-untyped]
except ImportError:  # pragma: no cover
    av = None  # type: ignore[assignment]

try:
    import cv2  # type: ignore[import-untyped]
except ImportError:  # pragma: no cover
    cv2 = None  # type: ignore[assignment]

SUPPORTED_MEDIA_EXTENSIONS = frozenset(IMAGE_EXTENSIONS | VIDEO_EXTENSIONS)
_SCHEME_PREFIX_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
_TS_TOKEN_RE = re.compile(r"(?P<mm>\d{2}):(?P<ss>\d{2})(?:\.(?P<frac>\d+))?")


@dataclass(frozen=True)
class MediaTechnicalMetadata:
    """Verified read-only technical metadata inspected directly from file bytes."""

    relative_path: str
    resolved_path: Path | None
    media_type: Literal["image", "video", "unknown"]
    exists: bool
    valid: bool
    ad_ids: tuple[str, ...]
    byte_size: int | None = None
    sha256: str | None = None
    container_format: str | None = None
    width: int | None = None
    height: int | None = None
    duration_ms: int | None = None
    fps: float | None = None
    frame_count: int | None = None
    error: str | None = None


@dataclass(frozen=True)
class MediaCatalogInventory:
    """Complete read-only dataset/media inventory compared against ads.sqlite."""

    media_root: Path
    assets_by_rel_path: dict[str, MediaTechnicalMetadata]
    catalog_paths_missing_on_disk: tuple[str, ...]
    disk_paths_unreferenced_in_catalog: tuple[str, ...]
    corrupt_or_invalid_assets: tuple[str, ...]
    pillow_available: bool
    pyav_available: bool
    cv2_available: bool


@dataclass(frozen=True)
class ExtractedVideoFrame:
    """One extracted video frame stored cleanly outside dataset/ with original timing."""

    ad_id: str
    relative_path: str
    frame_path: Path
    timestamp_ms: int
    timestamp_label: str
    duration_ms: int
    frame_index: int | None = None


def compute_file_sha256(path: Path) -> str:
    """Compute SHA-256 hex digest reading strictly read-only in chunks."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(65536):
            h.update(chunk)
    return h.hexdigest()


def ms_to_timestamp_str(ms: int) -> str:
    """Format integer milliseconds into MM:SS or MM:SS.d preserving original time base."""
    if ms < 0:
        raise ValueError(f"Negative milliseconds not allowed: {ms}")
    total_sec, rem_ms = divmod(ms, 1000)
    minutes, seconds = divmod(total_sec, 60)
    if rem_ms == 0:
        return f"{minutes:02d}:{seconds:02d}"
    dec = Decimal(ms) / Decimal("1000")
    sec_dec = dec - Decimal(minutes * 60)
    sec_str = f"{sec_dec:.3f}".rstrip("0").rstrip(".")
    whole, _, frac = sec_str.partition(".")
    if len(whole) == 1:
        whole = f"0{whole}"
    return f"{minutes:02d}:{whole}.{frac}" if frac else f"{minutes:02d}:{whole}"


def parse_timestamp_str_to_ms(token: str) -> int:
    """Parse MM:SS or MM:SS.d timestamp token strictly to integer milliseconds."""
    m = _TS_TOKEN_RE.fullmatch(token.strip())
    if not m:
        raise ValueError(f"Invalid MM:SS timestamp token: {token!r}")
    minutes = int(m.group("mm"))
    seconds = int(m.group("ss"))
    if seconds >= 60:
        raise ValueError(f"Seconds out of range in timestamp: {token!r}")
    frac = m.group("frac") or ""
    ms_part = int((frac + "000")[:3]) if frac else 0
    return ((minutes * 60) + seconds) * 1000 + ms_part


def validate_allowlisted_media_path(
    *,
    dataset_dir: Path,
    raw_path: str,
    ad_id: str | None = None,
    allowed_ad_media: dict[str, tuple[str, ...]] | None = None,
) -> tuple[Path, str]:
    """Normalize and validate media path strictly inside dataset/media without symlinks escaping root."""
    cleaned = raw_path.strip()
    if not cleaned:
        raise PathSecurityError("Empty media path.")
    if "\\" in cleaned or "\x00" in cleaned:
        raise PathSecurityError(f"Disallowed characters in media path: {raw_path!r}")
    if _SCHEME_PREFIX_RE.match(cleaned) or cleaned.startswith("/"):
        raise PathSecurityError(f"Absolute or URI-scheme path rejected: {raw_path!r}")
    resolved_path = resolve_safe_media_path(dataset_dir, cleaned)
    media_root = (dataset_dir / "media").resolve()
    norm_rel = f"media/{resolved_path.relative_to(media_root).as_posix()}"
    if not resolved_path.is_file():
        raise PathSecurityError(f"Media file does not exist: {norm_rel}")
    if resolved_path.suffix.lower() not in SUPPORTED_MEDIA_EXTENSIONS:
        raise PathSecurityError(f"Unsupported media extension: {resolved_path.suffix!r}")
    if allowed_ad_media is not None and ad_id is not None:
        if ad_id not in allowed_ad_media or norm_rel not in allowed_ad_media[ad_id]:
            raise PathSecurityError(
                f"Media path {norm_rel!r} is not allowlisted for ad_id={ad_id!r}."
            )
    return resolved_path, norm_rel


def inspect_single_media_file(
    dataset_dir: Path,
    raw_path: str,
    ad_ids: tuple[str, ...] = (),
) -> MediaTechnicalMetadata:
    """Inspect technical headers/dimensions/duration of one validated media file read-only."""
    media_root = (dataset_dir / "media").resolve()
    try:
        resolved_path = resolve_safe_media_path(dataset_dir, raw_path)
        norm_rel = f"media/{resolved_path.relative_to(media_root).as_posix()}"
    except PathSecurityError as exc:
        return MediaTechnicalMetadata(
            relative_path=raw_path,
            resolved_path=None,
            media_type="unknown",
            exists=False,
            valid=False,
            ad_ids=ad_ids,
            error=str(exc),
        )

    if not resolved_path.is_file():
        return MediaTechnicalMetadata(
            relative_path=norm_rel,
            resolved_path=resolved_path,
            media_type="unknown",
            exists=False,
            valid=False,
            ad_ids=ad_ids,
            error=f"missing_file:{norm_rel}",
        )

    # Reject symlinks whose target escapes media_root even on platforms where resolve handles links differently
    if resolved_path.is_symlink():
        try:
            resolved_path.resolve(strict=True).relative_to(media_root)
        except (OSError, ValueError) as exc:
            return MediaTechnicalMetadata(
                relative_path=norm_rel,
                resolved_path=resolved_path,
                media_type="unknown",
                exists=True,
                valid=False,
                ad_ids=ad_ids,
                error=f"symlink_escape_rejected:{exc}",
            )

    ext = resolved_path.suffix.lower()
    if ext not in SUPPORTED_MEDIA_EXTENSIONS:
        return MediaTechnicalMetadata(
            relative_path=norm_rel,
            resolved_path=resolved_path,
            media_type="unknown",
            exists=True,
            valid=False,
            ad_ids=ad_ids,
            byte_size=resolved_path.stat().st_size,
            error=f"unsupported_extension:{ext}",
        )

    byte_size = resolved_path.stat().st_size
    sha = compute_file_sha256(resolved_path)

    if ext in IMAGE_EXTENSIONS:
        if Image is None:
            return MediaTechnicalMetadata(
                relative_path=norm_rel,
                resolved_path=resolved_path,
                media_type="image",
                exists=True,
                valid=False,
                ad_ids=ad_ids,
                byte_size=byte_size,
                sha256=sha,
                error="pillow_unavailable",
            )
        try:
            with Image.open(resolved_path) as im:
                im.verify()
            with Image.open(resolved_path) as im2:
                w, h = im2.size
                fmt = im2.format
            if w <= 0 or h <= 0:
                raise ValueError(f"Non-positive dimensions: {w}x{h}")
            return MediaTechnicalMetadata(
                relative_path=norm_rel,
                resolved_path=resolved_path,
                media_type="image",
                exists=True,
                valid=True,
                ad_ids=ad_ids,
                byte_size=byte_size,
                sha256=sha,
                container_format=fmt,
                width=w,
                height=h,
            )
        except Exception as exc:
            return MediaTechnicalMetadata(
                relative_path=norm_rel,
                resolved_path=resolved_path,
                media_type="image",
                exists=True,
                valid=False,
                ad_ids=ad_ids,
                byte_size=byte_size,
                sha256=sha,
                error=f"corrupt_or_unreadable_image:{exc}",
            )

    # Video metadata inspection (PyAV primary, OpenCV fallback)
    if av is not None:
        try:
            with av.open(str(resolved_path)) as container:
                video_streams = [s for s in container.streams if s.type == "video"]
                if not video_streams:
                    raise ValueError("no_video_stream")
                vs = video_streams[0]
                dur_ms = int(round(float(container.duration) / 1000.0)) if container.duration else 0
                if dur_ms <= 0 and vs.duration and vs.time_base:
                    dur_ms = int(round(float(vs.duration * vs.time_base) * 1000.0))
                if dur_ms <= 0:
                    raise ValueError("zero_or_missing_duration")
                fps = float(vs.average_rate) if vs.average_rate else 0.0
                return MediaTechnicalMetadata(
                    relative_path=norm_rel,
                    resolved_path=resolved_path,
                    media_type="video",
                    exists=True,
                    valid=True,
                    ad_ids=ad_ids,
                    byte_size=byte_size,
                    sha256=sha,
                    container_format=container.format.name if container.format else None,
                    width=int(vs.width),
                    height=int(vs.height),
                    duration_ms=dur_ms,
                    fps=round(fps, 3) if fps > 0 else None,
                    frame_count=int(vs.frames) if vs.frames else None,
                )
        except Exception as exc:
            return MediaTechnicalMetadata(
                relative_path=norm_rel,
                resolved_path=resolved_path,
                media_type="video",
                exists=True,
                valid=False,
                ad_ids=ad_ids,
                byte_size=byte_size,
                sha256=sha,
                error=f"corrupt_or_zero_duration_video:{exc}",
            )

    if cv2 is not None:  # pragma: no cover
        cap = cv2.VideoCapture(str(resolved_path))
        try:
            if not cap.isOpened():
                raise ValueError("cv2_open_failed")
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
            frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
            h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
            dur_ms = int(round((frames / fps) * 1000.0)) if (fps > 0 and frames > 0) else 0
            if dur_ms <= 0:
                raise ValueError("zero_or_missing_duration")
            return MediaTechnicalMetadata(
                relative_path=norm_rel,
                resolved_path=resolved_path,
                media_type="video",
                exists=True,
                valid=True,
                ad_ids=ad_ids,
                byte_size=byte_size,
                sha256=sha,
                container_format="video",
                width=w,
                height=h,
                duration_ms=dur_ms,
                fps=round(fps, 3),
                frame_count=frames,
            )
        except Exception as exc:
            return MediaTechnicalMetadata(
                relative_path=norm_rel,
                resolved_path=resolved_path,
                media_type="video",
                exists=True,
                valid=False,
                ad_ids=ad_ids,
                byte_size=byte_size,
                sha256=sha,
                error=f"corrupt_or_zero_duration_video:{exc}",
            )
        finally:
            cap.release()

    return MediaTechnicalMetadata(
        relative_path=norm_rel,
        resolved_path=resolved_path,
        media_type="video",
        exists=True,
        valid=False,
        ad_ids=ad_ids,
        byte_size=byte_size,
        sha256=sha,
        error="video_codec_library_unavailable",
    )


def build_media_catalog_inventory(
    repo: SqliteCampaignRepository,
) -> MediaCatalogInventory:
    """Create a full read-only inventory of dataset/media vs ads.sqlite references."""
    dataset_dir = repo.dataset_dir
    media_root = (dataset_dir / "media").resolve()

    ad_conn = repo._conn("ads.sqlite")  # noqa: SLF001 - trusted internal read-only connection
    catalog_refs: dict[str, list[str]] = {}
    for row in ad_conn.execute("SELECT ad_id, media_path FROM ads").fetchall():
        aid = str(row["ad_id"])
        raw_mp = str(row["media_path"] or "")
        for part in (line.strip() for line in raw_mp.splitlines() if line.strip()):
            catalog_refs.setdefault(part, []).append(aid)

    disk_rels: set[str] = set()
    if media_root.is_dir():
        for p in sorted(media_root.rglob("*")):
            if p.is_file():
                rel = f"media/{p.relative_to(media_root).as_posix()}"
                disk_rels.add(rel)

    all_paths = sorted(set(catalog_refs.keys()) | disk_rels)
    assets: dict[str, MediaTechnicalMetadata] = {}
    corrupt: list[str] = []
    for rel in all_paths:
        ad_ids = tuple(sorted(set(catalog_refs.get(rel, ()))))
        meta = inspect_single_media_file(dataset_dir, rel, ad_ids=ad_ids)
        assets[rel] = meta
        if not meta.valid:
            corrupt.append(rel)

    missing_on_disk = tuple(sorted(set(catalog_refs.keys()) - disk_rels))
    unreferenced_on_disk = tuple(sorted(disk_rels - set(catalog_refs.keys())))

    return MediaCatalogInventory(
        media_root=media_root,
        assets_by_rel_path=assets,
        catalog_paths_missing_on_disk=missing_on_disk,
        disk_paths_unreferenced_in_catalog=unreferenced_on_disk,
        corrupt_or_invalid_assets=tuple(sorted(corrupt)),
        pillow_available=Image is not None,
        pyav_available=av is not None,
        cv2_available=cv2 is not None,
    )


def validate_video_window(
    meta: MediaTechnicalMetadata,
    start_ms: int,
    end_ms: int,
) -> tuple[bool, str | None]:
    """Validate that [start_ms, end_ms] lies strictly inside an inspected video duration."""
    if not meta.valid or meta.media_type != "video" or meta.duration_ms is None or meta.duration_ms <= 0:
        return False, f"invalid_or_zero_duration_video:{meta.error or meta.relative_path}"
    if start_ms < 0:
        return False, f"negative_start_ms:{start_ms}"
    if end_ms <= start_ms:
        return False, f"non_positive_window:{start_ms}..{end_ms}"
    if end_ms > meta.duration_ms:
        return False, f"timestamp_out_of_range:{end_ms}_gt_duration_{meta.duration_ms}"
    return True, None


def _assert_work_dir_outside_dataset(dataset_dir: Path, work_dir: Path) -> None:
    ds_res = dataset_dir.resolve()
    wd_res = work_dir.resolve()
    try:
        wd_res.relative_to(ds_res)
    except ValueError:
        return
    raise PathSecurityError(
        f"Temporary frame extraction work_dir {wd_res} must not reside inside dataset {ds_res}."
    )


@contextmanager
def extracted_video_frames_context(
    *,
    dataset_dir: Path,
    meta: MediaTechnicalMetadata,
    ad_id: str,
    target_timestamps_ms: tuple[int, ...],
    work_dir: Path,
) -> Iterator[tuple[ExtractedVideoFrame, ...]]:
    """Safely extract justified still frames into work_dir and remove only task-created files on exit."""
    _assert_work_dir_outside_dataset(dataset_dir, work_dir)
    if not meta.valid or meta.media_type != "video" or meta.resolved_path is None or meta.duration_ms is None:
        raise PathSecurityError(f"Cannot extract frames from invalid video asset: {meta.relative_path}")

    for ts in target_timestamps_ms:
        if ts < 0 or ts > meta.duration_ms:
            raise ValueError(
                f"Requested timestamp {ts}ms out of range [0, {meta.duration_ms}] for {meta.relative_path}"
            )

    work_dir.mkdir(parents=True, exist_ok=True)
    created: list[ExtractedVideoFrame] = []

    try:
        if av is not None and Image is not None:
            with av.open(str(meta.resolved_path)) as container:
                for idx, ts_ms in enumerate(target_timestamps_ms):
                    # Clamp seek right inside last millisecond so exact-endpoint frames decode reliably
                    seek_ms = min(ts_ms, max(0, meta.duration_ms - 1))
                    container.seek(int(seek_ms * 1000), any_frame=False, backward=True)
                    decoded = None
                    for frame in container.decode(video=0):
                        frame_ts_ms = int(round((frame.pts * float(frame.time_base)) * 1000.0)) if (frame.pts is not None and frame.time_base) else seek_ms
                        decoded = frame
                        if frame_ts_ms >= seek_ms - 50:
                            break
                    if decoded is not None:
                        img = decoded.to_image()
                        safe_stem = Path(meta.relative_path).stem
                        out_file = work_dir / f"{ad_id}_{safe_stem}_t{ts_ms}_{idx}.jpg"
                        img.save(out_file, format="JPEG", quality=85)
                        created.append(
                            ExtractedVideoFrame(
                                ad_id=ad_id,
                                relative_path=meta.relative_path,
                                frame_path=out_file,
                                timestamp_ms=ts_ms,
                                timestamp_label=ms_to_timestamp_str(ts_ms),
                                duration_ms=meta.duration_ms,
                                frame_index=idx,
                            )
                        )
        elif cv2 is not None:  # pragma: no cover
            cap = cv2.VideoCapture(str(meta.resolved_path))
            try:
                for idx, ts_ms in enumerate(target_timestamps_ms):
                    seek_ms = min(ts_ms, max(0, meta.duration_ms - 1))
                    cap.set(cv2.CAP_PROP_POS_MSEC, float(seek_ms))
                    ok, frame = cap.read()
                    if ok and frame is not None:
                        safe_stem = Path(meta.relative_path).stem
                        out_file = work_dir / f"{ad_id}_{safe_stem}_t{ts_ms}_{idx}.jpg"
                        cv2.imwrite(str(out_file), frame)
                        created.append(
                            ExtractedVideoFrame(
                                ad_id=ad_id,
                                relative_path=meta.relative_path,
                                frame_path=out_file,
                                timestamp_ms=ts_ms,
                                timestamp_label=ms_to_timestamp_str(ts_ms),
                                duration_ms=meta.duration_ms,
                                frame_index=idx,
                            )
                        )
            finally:
                cap.release()
        yield tuple(created)
    finally:
        for item in created:
            try:
                if item.frame_path.is_file():
                    os.unlink(item.frame_path)
            except OSError:
                pass
