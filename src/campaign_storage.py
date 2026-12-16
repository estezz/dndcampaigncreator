"""Per-campaign folder storage, local image downloading, and resource path resolution."""

from __future__ import annotations

import base64
import copy
import hashlib
import json
import logging
import mimetypes
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

import requests

logger = logging.getLogger(__name__)

SAFE_CAMPAIGN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
RESERVED_CAMPAIGN_IDS = frozenset({"users", "play_sessions"})
SAFE_IMAGE_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
LOCAL_IMAGE_URL_RE = re.compile(
    r"^/campaigns/(?P<campaign_id>[A-Za-z0-9_-]+)/images/(?P<filename>[A-Za-z0-9][A-Za-z0-9._-]*)$"
)
DATA_IMAGE_URI_RE = re.compile(
    r"^data:image/(?P<subtype>[a-zA-Z0-9.+-]+);base64,(?P<payload>.+)$",
    re.DOTALL,
)

CAMPAIGN_JSON_FILENAME = "campaign.json"
PLAY_SESSION_FILENAME = "play_session.json"
IMAGES_DIRNAME = "images"
DEFAULT_IMAGE_TIMEOUT_SECONDS = 15.0

CONTENT_TYPE_TO_EXT: dict[str, str] = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/svg+xml": ".svg",
    "image/avif": ".avif",
}

SUBTYPE_TO_EXT: dict[str, str] = {
    "png": ".png",
    "jpeg": ".jpg",
    "jpg": ".jpg",
    "webp": ".webp",
    "gif": ".gif",
    "svg+xml": ".svg",
    "avif": ".avif",
}

ALLOWED_IMAGE_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg", ".avif"})


def is_valid_campaign_id(campaign_id: Any) -> bool:
    """Return True when campaign_id is a safe, non-reserved, path-traversal-free identifier."""
    if not isinstance(campaign_id, str) or not SAFE_CAMPAIGN_ID_RE.match(campaign_id):
        return False
    return campaign_id.lower() not in RESERVED_CAMPAIGN_IDS


def extract_campaign_id_from_path(campaign_path: Path | str) -> str:
    """Extract the canonical campaign ID from either folder-based or legacy flat JSON paths."""
    path = Path(campaign_path)
    if path.name == CAMPAIGN_JSON_FILENAME:
        return path.parent.name
    return path.stem


def get_campaign_dir(campaigns_dir: Path | str, campaign_id: str) -> Path:
    """Return the resolved folder path for a campaign, validating campaign_id."""
    if not is_valid_campaign_id(campaign_id):
        raise ValueError(f"Invalid campaign ID: {campaign_id}")
    base = Path(campaigns_dir).resolve()
    candidate = (base / campaign_id).resolve()
    if candidate.parent != base:
        raise ValueError(f"Invalid campaign ID path: {campaign_id}")
    return candidate


def get_campaign_json_path(campaigns_dir: Path | str, campaign_id: str) -> Path:
    """Return `<campaigns_dir>/<campaign_id>/campaign.json`."""
    return get_campaign_dir(campaigns_dir, campaign_id) / CAMPAIGN_JSON_FILENAME


def get_campaign_images_dir(campaigns_dir: Path | str, campaign_id: str) -> Path:
    """Return `<campaigns_dir>/<campaign_id>/images`."""
    return get_campaign_dir(campaigns_dir, campaign_id) / IMAGES_DIRNAME


def get_campaign_play_session_path(campaigns_dir: Path | str, campaign_id: str) -> Path:
    """Return `<campaigns_dir>/<campaign_id>/play_session.json`."""
    return get_campaign_dir(campaigns_dir, campaign_id) / PLAY_SESSION_FILENAME


def ensure_campaign_folder(campaigns_dir: Path | str, campaign_id: str) -> Path:
    """Create `<campaigns_dir>/<campaign_id>/` and its `images/` directory if missing."""
    campaign_dir = get_campaign_dir(campaigns_dir, campaign_id)
    (campaign_dir / IMAGES_DIRNAME).mkdir(parents=True, exist_ok=True)
    return campaign_dir


def resolve_campaign_path(campaigns_dir: Path | str, campaign_id: str) -> Path | None:
    """Resolve a saved campaign ID to its JSON file, checking folder layout first then legacy flat file."""
    if not is_valid_campaign_id(campaign_id):
        return None
    base = Path(campaigns_dir).resolve()
    folder_json = (base / campaign_id / CAMPAIGN_JSON_FILENAME).resolve()
    if folder_json.parent.parent == base and folder_json.is_file():
        return folder_json

    legacy_json = (base / f"{campaign_id}.json").resolve()
    if legacy_json.parent == base and legacy_json.is_file():
        return legacy_json
    return None


def resolve_campaign_image_path(
    campaigns_dir: Path | str,
    campaign_id: str,
    filename: str,
) -> Path | None:
    """Safely resolve `<campaigns_dir>/<campaign_id>/images/<filename>`, rejecting traversal."""
    if not is_valid_campaign_id(campaign_id):
        return None
    if not isinstance(filename, str) or not SAFE_IMAGE_FILENAME_RE.match(filename):
        return None
    if ".." in filename or "/" in filename or "\\" in filename:
        return None

    images_dir = get_campaign_images_dir(campaigns_dir, campaign_id).resolve()
    candidate = (images_dir / filename).resolve()
    if candidate.parent != images_dir or not candidate.is_file():
        return None
    return candidate


def iter_saved_campaigns(campaigns_dir: Path | str) -> list[tuple[str, Path]]:
    """Return `(campaign_id, json_path)` pairs for all folder-based and legacy saved campaigns."""
    base = Path(campaigns_dir).resolve()
    if not base.is_dir():
        return []

    found: dict[str, Path] = {}

    # 1. Preferred per-campaign folders: <campaigns_dir>/<campaign_id>/campaign.json
    for entry in base.iterdir():
        if entry.is_dir() and is_valid_campaign_id(entry.name):
            json_path = entry / CAMPAIGN_JSON_FILENAME
            if json_path.is_file():
                found[entry.name] = json_path

    # 2. Legacy flat files: <campaigns_dir>/<campaign_id>.json
    for item in base.glob("*.json"):
        if item.is_file() and is_valid_campaign_id(item.stem) and item.stem not in found:
            found[item.stem] = item

    return list(found.items())


def delete_campaign_storage(campaigns_dir: Path | str, campaign_id: str) -> bool:
    """Delete a campaign's entire folder (and any legacy flat/play-session files)."""
    if not is_valid_campaign_id(campaign_id):
        return False

    base = Path(campaigns_dir).resolve()
    removed = False

    folder = (base / campaign_id).resolve()
    if folder.parent == base and folder.is_dir():
        shutil.rmtree(folder)
        removed = True

    legacy_json = (base / f"{campaign_id}.json").resolve()
    if legacy_json.parent == base and legacy_json.is_file():
        legacy_json.unlink()
        removed = True

    legacy_play = (base / "play_sessions" / f"{campaign_id}.json").resolve()
    if legacy_play.is_file():
        legacy_play.unlink()

    return removed


def _iter_campaign_image_entries(campaign_dict: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """Yield `(slug_prefix, image_dict)` for every image container in a campaign JSON."""
    entries: list[tuple[str, dict[str, Any]]] = []
    if not isinstance(campaign_dict, dict):
        return entries

    if isinstance(campaign_dict.get("startingPointImage"), dict):
        entries.append(("starting_point", campaign_dict["startingPointImage"]))

    if isinstance(campaign_dict.get("mapImagePrompt"), dict):
        entries.append(("regional_map", campaign_dict["mapImagePrompt"]))

    list_specs = (
        ("mainCharacters", "npc"),
        ("monsters", "monster"),
        ("rewardsList", "reward"),
        ("generatedMagicItems", "magic_item"),
        ("playerCharacters", "pc"),
    )
    for field_name, prefix in list_specs:
        items = campaign_dict.get(field_name)
        if isinstance(items, list):
            for idx, item in enumerate(items):
                if isinstance(item, dict) and isinstance(item.get("image"), dict):
                    entries.append((f"{prefix}_{idx}", item["image"]))

    steps = campaign_dict.get("mainPlotSteps")
    if isinstance(steps, list):
        for s_idx, step in enumerate(steps):
            if isinstance(step, dict) and isinstance(step.get("media"), list):
                for m_idx, media_item in enumerate(step["media"]):
                    if isinstance(media_item, dict):
                        entries.append((f"plot_step_{s_idx}_media_{m_idx}", media_item))

    return entries


def _infer_image_extension(url: str, content_type: str | None = None) -> str:
    """Infer a safe image file extension from HTTP Content-Type or URL path."""
    if isinstance(content_type, str) and content_type.strip():
        mime = content_type.split(";", 1)[0].strip().lower()
        if mime in CONTENT_TYPE_TO_EXT:
            return CONTENT_TYPE_TO_EXT[mime]

    parsed = urlparse(url)
    suffix = Path(parsed.path).suffix.lower()
    if suffix in ALLOWED_IMAGE_EXTENSIONS:
        return ".jpg" if suffix == ".jpeg" else suffix
    return ".png"


def _write_image_bytes(images_dir: Path, prefix: str, data: bytes, ext: str) -> str:
    """Persist binary image bytes inside images_dir and return the saved filename."""
    images_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha256(data).hexdigest()[:10]
    safe_prefix = re.sub(r"[^a-zA-Z0-9_-]+", "_", prefix).strip("_") or "image"
    filename = f"{safe_prefix}_{digest}{ext}"
    file_path = images_dir / filename
    if not file_path.exists():
        file_path.write_bytes(data)
    return filename


def localize_campaign_images(
    campaign_dict: dict[str, Any],
    campaigns_dir: Path | str,
    campaign_id: str,
    download_remote: bool | None = None,
    http_get: Callable[..., Any] | None = None,
    timeout: float = DEFAULT_IMAGE_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Download remote generated images & persist data-URI uploads into `<campaign_id>/images/`.

    Rewrites localized image `url` values in-place to `/campaigns/<campaign_id>/images/<filename>`.
    Already-localized URLs are left untouched. Network errors are logged and skipped gracefully.
    """
    if not isinstance(campaign_dict, dict) or not is_valid_campaign_id(campaign_id):
        return campaign_dict

    if download_remote is None:
        download_remote = (
            os.environ.get("FLASK_DEBUG", "0") != "1"
            and "pytest" not in sys.modules
            and "PYTEST_CURRENT_TEST" not in os.environ
        )

    images_dir = get_campaign_images_dir(campaigns_dir, campaign_id)
    images_dir.mkdir(parents=True, exist_ok=True)
    getter = http_get or requests.get
    downloaded_url_map: dict[str, str] = {}

    for prefix, img_dict in _iter_campaign_image_entries(campaign_dict):
        raw_url = str(img_dict.get("url") or "").strip()
        if not raw_url:
            continue

        # Already stored in this campaign's local images folder
        local_match = LOCAL_IMAGE_URL_RE.match(raw_url)
        if local_match and local_match.group("campaign_id") == campaign_id:
            if resolve_campaign_image_path(campaigns_dir, campaign_id, local_match.group("filename")):
                continue

        # Reuse already-downloaded file if identical source URL appears multiple times
        if raw_url in downloaded_url_map:
            img_dict["url"] = downloaded_url_map[raw_url]
            continue

        # Case 1: Inline base64 data:image/... URI (e.g., uploaded map/image)
        data_match = DATA_IMAGE_URI_RE.match(raw_url)
        if data_match:
            subtype = data_match.group("subtype").lower()
            ext = SUBTYPE_TO_EXT.get(subtype, ".png")
            try:
                raw_bytes = base64.b64decode(data_match.group("payload"), validate=False)
                if raw_bytes:
                    filename = _write_image_bytes(images_dir, prefix, raw_bytes, ext)
                    local_url = f"/campaigns/{campaign_id}/images/{filename}"
                    img_dict["url"] = local_url
                    downloaded_url_map[raw_url] = local_url
            except (ValueError, OSError) as exc:
                logger.warning("Could not save data-URI image for %s/%s: %s", campaign_id, prefix, exc)
            continue

        # Case 2: Remote HTTP/HTTPS generated image URL
        if raw_url.startswith(("http://", "https://")) and download_remote:
            try:
                resp = getter(
                    raw_url,
                    timeout=timeout,
                    headers={"User-Agent": "DnDCampaignCreator/1.0"},
                )
                resp.raise_for_status()
                content = resp.content
                if not content:
                    continue
                content_type = resp.headers.get("Content-Type") if hasattr(resp, "headers") else None
                ext = _infer_image_extension(raw_url, content_type)
                filename = _write_image_bytes(images_dir, prefix, content, ext)
                local_url = f"/campaigns/{campaign_id}/images/{filename}"
                img_dict["url"] = local_url
                downloaded_url_map[raw_url] = local_url
            except Exception as exc:  # noqa: BLE001 - never fail campaign save if CDN is unreachable
                logger.warning("Could not download image %s for %s: %s", raw_url, campaign_id, exc)

    return campaign_dict


def localize_single_image_url(
    raw_url: str,
    campaigns_dir: Path | str,
    campaign_id: str,
    prefix: str = "scene",
    download_remote: bool | None = None,
    http_get: Callable[..., Any] | None = None,
    timeout: float = DEFAULT_IMAGE_TIMEOUT_SECONDS,
) -> str:
    """Download a remote image URL or decode a data URI into `<campaign_id>/images/`.

    Returns `/campaigns/<campaign_id>/images/<filename>` on success, or the original URL
    unchanged if downloading is disabled or fails.
    """
    cleaned = str(raw_url or "").strip()
    if not cleaned or not is_valid_campaign_id(campaign_id):
        return cleaned

    local_match = LOCAL_IMAGE_URL_RE.match(cleaned)
    if local_match and local_match.group("campaign_id") == campaign_id:
        if resolve_campaign_image_path(campaigns_dir, campaign_id, local_match.group("filename")):
            return cleaned

    if download_remote is None:
        download_remote = (
            os.environ.get("FLASK_DEBUG", "0") != "1"
            and "pytest" not in sys.modules
            and "PYTEST_CURRENT_TEST" not in os.environ
        )

    images_dir = get_campaign_images_dir(campaigns_dir, campaign_id)

    data_match = DATA_IMAGE_URI_RE.match(cleaned)
    if data_match:
        subtype = data_match.group("subtype").lower()
        ext = SUBTYPE_TO_EXT.get(subtype, ".png")
        try:
            raw_bytes = base64.b64decode(data_match.group("payload"), validate=False)
            if raw_bytes:
                filename = _write_image_bytes(images_dir, prefix, raw_bytes, ext)
                return f"/campaigns/{campaign_id}/images/{filename}"
        except (ValueError, OSError) as exc:
            logger.warning("Could not save data-URI image for %s/%s: %s", campaign_id, prefix, exc)
        return cleaned

    if cleaned.startswith(("http://", "https://")) and download_remote:
        getter = http_get or requests.get
        try:
            resp = getter(
                cleaned,
                timeout=timeout,
                headers={"User-Agent": "DnDCampaignCreator/1.0"},
            )
            resp.raise_for_status()
            content = resp.content
            if content:
                content_type = resp.headers.get("Content-Type") if hasattr(resp, "headers") else None
                ext = _infer_image_extension(cleaned, content_type)
                filename = _write_image_bytes(images_dir, prefix, content, ext)
                return f"/campaigns/{campaign_id}/images/{filename}"
        except Exception as exc:  # noqa: BLE001 - never fail turn if image CDN is unreachable
            logger.warning("Could not download image %s for %s: %s", cleaned, campaign_id, exc)

    return cleaned


def resolve_images_for_pdf(
    campaign_dict: dict[str, Any],
    campaigns_dir: Path | str,
) -> dict[str, Any]:
    """Return a copy of campaign_dict with local `/campaigns/<id>/images/<file>` rewritten to `file://` URIs."""
    resolved = copy.deepcopy(campaign_dict)
    for _prefix, img_dict in _iter_campaign_image_entries(resolved):
        raw_url = str(img_dict.get("url") or "").strip()
        match = LOCAL_IMAGE_URL_RE.match(raw_url)
        if not match:
            continue
        local_file = resolve_campaign_image_path(
            campaigns_dir,
            match.group("campaign_id"),
            match.group("filename"),
        )
        if local_file is not None:
            img_dict["url"] = local_file.as_uri()
    return resolved


def resolve_seed_image_for_ai_edit(
    image_url: str | None,
    campaigns_dir: Path | str | None,
) -> str | None:
    """Convert a local `/campaigns/<id>/images/<file>` URL into a base64 data URI for AI image editors."""
    if not image_url or not isinstance(image_url, str):
        return image_url
    cleaned = image_url.strip()
    if not cleaned or campaigns_dir is None:
        return cleaned or None

    match = LOCAL_IMAGE_URL_RE.match(cleaned)
    if not match:
        return cleaned

    local_file = resolve_campaign_image_path(
        campaigns_dir,
        match.group("campaign_id"),
        match.group("filename"),
    )
    if local_file is None:
        return cleaned

    try:
        raw_bytes = local_file.read_bytes()
        mime_type, _ = mimetypes.guess_type(local_file.name)
        mime = mime_type or "image/png"
        encoded = base64.b64encode(raw_bytes).decode("ascii")
        return f"data:{mime};base64,{encoded}"
    except OSError as exc:
        logger.warning("Could not read local seed image %s: %s", local_file, exc)
        return cleaned


def migrate_campaigns_to_folders(
    legacy_logs_dir: Path | str,
    campaigns_dir: Path | str,
    download_remote_images: bool | None = None,
    http_get: Callable[..., Any] | None = None,
) -> list[str]:
    """Migrate flat `campaign_*.json` files (from logs/ or saved_campaigns/) into per-campaign folders.

    Also moves matching legacy `play_sessions/<campaign_id>.json` into `<campaign_id>/play_session.json`
    and optionally downloads all remote images into `<campaign_id>/images/`.
    """
    logs_path = Path(legacy_logs_dir)
    saved_path = Path(campaigns_dir)
    saved_path.mkdir(parents=True, exist_ok=True)
    migrated_ids: list[str] = []

    # Step 1: Move any legacy campaign_*.json out of logs/ into saved_campaigns/<id>/campaign.json
    if logs_path.is_dir():
        for item in list(logs_path.iterdir()):
            if item.is_file() and item.name.startswith("campaign_") and item.suffix == ".json":
                campaign_id = item.stem
                if not is_valid_campaign_id(campaign_id):
                    continue
                target_json = get_campaign_json_path(saved_path, campaign_id)
                if target_json.exists():
                    continue
                try:
                    ensure_campaign_folder(saved_path, campaign_id)
                    shutil.move(str(item), str(target_json))
                    migrated_ids.append(campaign_id)
                    logger.debug("Migrated logs campaign %s -> %s", item, target_json)
                except OSError as exc:
                    logger.error("Error migrating %s: %s", item, exc)

    # Step 2: Move any flat saved_campaigns/<campaign_id>.json into saved_campaigns/<campaign_id>/campaign.json
    for item in list(saved_path.glob("*.json")):
        if not item.is_file() or not is_valid_campaign_id(item.stem):
            continue
        campaign_id = item.stem
        target_json = get_campaign_json_path(saved_path, campaign_id)
        if target_json.exists():
            continue
        try:
            ensure_campaign_folder(saved_path, campaign_id)
            shutil.move(str(item), str(target_json))
            migrated_ids.append(campaign_id)
            logger.debug("Migrated flat campaign %s -> %s", item, target_json)
        except OSError as exc:
            logger.error("Error migrating flat campaign %s: %s", item, exc)

    # Step 3: Move any legacy saved_campaigns/play_sessions/<campaign_id>.json into <campaign_id>/play_session.json
    legacy_play_dir = saved_path / "play_sessions"
    if legacy_play_dir.is_dir():
        for p_item in list(legacy_play_dir.glob("*.json")):
            if not p_item.is_file() or not is_valid_campaign_id(p_item.stem):
                continue
            campaign_id = p_item.stem
            campaign_folder = get_campaign_dir(saved_path, campaign_id)
            if campaign_folder.is_dir():
                target_play = get_campaign_play_session_path(saved_path, campaign_id)
                if not target_play.exists():
                    try:
                        shutil.move(str(p_item), str(target_play))
                        logger.debug("Migrated play session %s -> %s", p_item, target_play)
                    except OSError as exc:
                        logger.error("Error migrating play session %s: %s", p_item, exc)
        # Clean up legacy play_sessions directory if completely empty
        try:
            if legacy_play_dir.is_dir() and not any(legacy_play_dir.iterdir()):
                legacy_play_dir.rmdir()
        except OSError:
            pass

    # Step 4: Localize images inside every campaign folder when requested / live
    if download_remote_images is None:
        download_remote_images = (
            os.environ.get("FLASK_DEBUG", "0") != "1"
            and "pytest" not in sys.modules
            and "PYTEST_CURRENT_TEST" not in os.environ
        )

    for campaign_id, json_path in iter_saved_campaigns(saved_path):
        if json_path.name != CAMPAIGN_JSON_FILENAME:
            continue
        try:
            data = json.loads(json_path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                continue
            before = json.dumps(data, sort_keys=True)
            localize_campaign_images(
                data,
                campaigns_dir=saved_path,
                campaign_id=campaign_id,
                download_remote=download_remote_images,
                http_get=http_get,
            )
            after = json.dumps(data, sort_keys=True)
            if after != before:
                json_path.write_text(json.dumps(data, indent=4), encoding="utf-8")
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Skipping image localization for %s: %s", json_path, exc)

    return migrated_ids
