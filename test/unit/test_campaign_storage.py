"""Unit tests for per-campaign folder storage, image downloading, and resource resolution."""

from __future__ import annotations

import base64
import copy
import json
import sys
from pathlib import Path
from typing import Any

import pytest

SRC_DIR = str(Path(__file__).resolve().parents[2] / "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

import main as flask_main  # noqa: E402
from campaign_generator import CampaignGenerator  # noqa: E402
from campaign_storage import (  # noqa: E402
    delete_campaign_storage,
    ensure_campaign_folder,
    extract_campaign_id_from_path,
    get_campaign_images_dir,
    get_campaign_json_path,
    is_valid_campaign_id,
    iter_saved_campaigns,
    localize_campaign_images,
    migrate_campaigns_to_folders,
    resolve_campaign_image_path,
    resolve_campaign_path,
    resolve_images_for_pdf,
    resolve_seed_image_for_ai_edit,
)

# Valid 1x1 PNG bytes for realistic image download / PDF embedding tests
TINY_PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII="
)


class _StubImageResponse:
    """Minimal requests.Response stub for deterministic offline image download tests."""

    def __init__(self, content: bytes, content_type: str = "image/png", status_code: int = 200) -> None:
        self.content = content
        self.headers = {"Content-Type": content_type}
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


def test_localize_downloads_remote_images_saves_data_uris_and_is_idempotent(tmp_path: Path) -> None:
    campaign_id = "campaign_folder_01"
    ensure_campaign_folder(tmp_path, campaign_id)

    b64_png = base64.b64encode(TINY_PNG_BYTES).decode("ascii")
    campaign_dict: dict[str, Any] = {
        "startingPointImage": {"url": "https://cdn.example.com/start.webp", "prompt": "Start"},
        "mapImagePrompt": {"url": "https://cdn.example.com/map.png", "prompt": "Map"},
        "mainCharacters": [{"name": "Mira", "image": {"url": "https://cdn.example.com/npc.jpg", "prompt": "NPC"}}],
        "monsters": [{"name": "Goblin", "image": {"url": "https://cdn.example.com/start.webp", "prompt": "Reuse"}}],
        "rewardsList": [{"name": "Crown", "image": {"url": "https://cdn.example.com/reward.png", "prompt": "Reward"}}],
        "generatedMagicItems": [{"name": "Wand", "image": {"url": "https://cdn.example.com/wand.png", "prompt": "Wand"}}],
        "playerCharacters": [{"name": "Elara", "image": {"url": "https://cdn.example.com/pc.png", "prompt": "PC"}}],
        "mainPlotSteps": [
            {
                "title": "Step 1",
                "description": "Enter",
                "media": [
                    {
                        "kind": "map",
                        "title": "Uploaded Battlemap",
                        "url": f"data:image/png;base64,{b64_png}",
                        "description": "Uploaded",
                    }
                ],
            }
        ],
    }

    fetched_urls: list[str] = []

    def fake_get(url: str, timeout: float, headers: dict[str, str]) -> _StubImageResponse:
        fetched_urls.append(url)
        ctype = "image/webp" if url.endswith(".webp") else ("image/jpeg" if url.endswith(".jpg") else "image/png")
        return _StubImageResponse(TINY_PNG_BYTES + url.encode("utf-8"), content_type=ctype)

    localize_campaign_images(
        campaign_dict,
        campaigns_dir=tmp_path,
        campaign_id=campaign_id,
        download_remote=True,
        http_get=fake_get,
    )

    # Identical URL (start.webp reused on monster) downloaded only once -> 6 distinct remote URLs
    assert len(fetched_urls) == 6
    images_dir = get_campaign_images_dir(tmp_path, campaign_id)
    saved_files = list(images_dir.iterdir())
    assert len(saved_files) == 7  # 6 downloaded + 1 uploaded data URI

    # All URLs rewritten to local `/campaigns/<id>/images/<file>` routes
    assert campaign_dict["startingPointImage"]["url"].startswith(f"/campaigns/{campaign_id}/images/starting_point_")
    assert campaign_dict["startingPointImage"]["url"].endswith(".webp")
    assert campaign_dict["monsters"][0]["image"]["url"] == campaign_dict["startingPointImage"]["url"]
    assert campaign_dict["mainCharacters"][0]["image"]["url"].endswith(".jpg")
    uploaded_url = campaign_dict["mainPlotSteps"][0]["media"][0]["url"]
    assert uploaded_url.startswith(f"/campaigns/{campaign_id}/images/plot_step_0_media_0_")
    assert uploaded_url.endswith(".png")

    # Second pass is completely idempotent (0 additional downloads)
    localize_campaign_images(
        campaign_dict,
        campaigns_dir=tmp_path,
        campaign_id=campaign_id,
        download_remote=True,
        http_get=fake_get,
    )
    assert len(fetched_urls) == 6


def test_serve_campaign_image_route_and_traversal_protection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FLASK_DEBUG", "1")
    prev_dir = flask_main.app.config.get("CAMPAIGNS_DIR")
    flask_main.app.config["CAMPAIGNS_DIR"] = str(tmp_path)

    campaign_id = "campaign_img_serve"
    images_dir = get_campaign_images_dir(tmp_path, campaign_id)
    images_dir.mkdir(parents=True, exist_ok=True)
    img_file = images_dir / "starting_point_abc123.png"
    img_file.write_bytes(TINY_PNG_BYTES)
    (tmp_path / "secret.txt").write_text("do not serve", encoding="utf-8")

    try:
        with flask_main.app.test_client() as client:
            ok = client.get(f"/campaigns/{campaign_id}/images/starting_point_abc123.png")
            assert ok.status_code == 200
            assert ok.data == TINY_PNG_BYTES

            missing = client.get(f"/campaigns/{campaign_id}/images/nope.png")
            assert missing.status_code == 404

            # Path traversal rejected
            assert resolve_campaign_image_path(tmp_path, campaign_id, "../secret.txt") is None
            assert resolve_campaign_image_path(tmp_path, "../evil", "starting_point_abc123.png") is None
    finally:
        flask_main.app.config["CAMPAIGNS_DIR"] = prev_dir


def test_resolve_images_for_pdf_and_seed_image_for_ai_edit(tmp_path: Path) -> None:
    campaign_id = "campaign_local_refs"
    images_dir = get_campaign_images_dir(tmp_path, campaign_id)
    images_dir.mkdir(parents=True, exist_ok=True)
    img_file = images_dir / "pc_0_deadbeef01.png"
    img_file.write_bytes(TINY_PNG_BYTES)
    local_url = f"/campaigns/{campaign_id}/images/pc_0_deadbeef01.png"

    sample = {
        "playerCharacters": [{"name": "Aric", "image": {"url": local_url, "prompt": "Paladin"}}],
    }

    # PDF resolver rewrites local route to file:// URI without mutating original
    pdf_copy = resolve_images_for_pdf(sample, tmp_path)
    assert pdf_copy["playerCharacters"][0]["image"]["url"] == img_file.as_uri()
    assert sample["playerCharacters"][0]["image"]["url"] == local_url

    # Seed image resolver converts local route into base64 data URI for AI image editing
    seed_uri = resolve_seed_image_for_ai_edit(local_url, tmp_path)
    assert seed_uri is not None
    assert seed_uri.startswith("data:image/png;base64,")
    encoded_part = seed_uri.split(",", 1)[1]
    assert base64.b64decode(encoded_part) == TINY_PNG_BYTES


def test_migrate_campaigns_to_folders_moves_json_play_session_and_downloads_images(tmp_path: Path) -> None:
    logs_dir = tmp_path / "logs"
    saved_dir = tmp_path / "saved_campaigns"
    play_dir = saved_dir / "play_sessions"
    logs_dir.mkdir(parents=True)
    play_dir.mkdir(parents=True)

    camp_data = {
        "title": "Legacy Vault",
        "startingPointImage": {"url": "https://cdn.example.com/vault.png", "prompt": "Vault"},
    }
    (saved_dir / "campaign_flat_1.json").write_text(json.dumps(camp_data), encoding="utf-8")
    (play_dir / "campaign_flat_1.json").write_text(json.dumps({"turn": 2}), encoding="utf-8")
    (logs_dir / "campaign_log_2.json").write_text(json.dumps({"title": "From Logs"}), encoding="utf-8")

    def fake_get(url: str, timeout: float, headers: dict[str, str]) -> _StubImageResponse:
        return _StubImageResponse(TINY_PNG_BYTES, content_type="image/png")

    migrated = migrate_campaigns_to_folders(
        legacy_logs_dir=logs_dir,
        campaigns_dir=saved_dir,
        download_remote_images=True,
        http_get=fake_get,
    )

    assert "campaign_flat_1" in migrated
    assert "campaign_log_2" in migrated
    assert not (saved_dir / "campaign_flat_1.json").exists()
    assert not (logs_dir / "campaign_log_2.json").exists()

    # Both campaigns now live in their own folders with campaign.json, play_session.json, and images/
    migrated_json = get_campaign_json_path(saved_dir, "campaign_flat_1")
    assert migrated_json.is_file()
    assert (saved_dir / "campaign_flat_1" / "play_session.json").is_file()
    assert not play_dir.exists()  # Empty legacy play_sessions dir cleaned up

    loaded = json.loads(migrated_json.read_text(encoding="utf-8"))
    local_img_url = loaded["startingPointImage"]["url"]
    assert local_img_url.startswith("/campaigns/campaign_flat_1/images/starting_point_")
    assert extract_campaign_id_from_path(migrated_json) == "campaign_flat_1"

    # Deleting removes entire folder and all resources inside
    assert delete_campaign_storage(saved_dir, "campaign_flat_1") is True
    assert not (saved_dir / "campaign_flat_1").exists()


def test_pdf_export_embeds_local_campaign_images(tmp_path: Path) -> None:
    resources_path = (Path(__file__).parent / ".." / "resources" / "campaign.json").resolve()
    campaign_dict = copy.deepcopy(json.loads(resources_path.read_text(encoding="utf-8")))

    campaign_id = "campaign_pdf_local"
    images_dir = get_campaign_images_dir(tmp_path, campaign_id)
    images_dir.mkdir(parents=True, exist_ok=True)
    (images_dir / "start_1234567890.png").write_bytes(TINY_PNG_BYTES)
    campaign_dict["startingPointImage"]["url"] = f"/campaigns/{campaign_id}/images/start_1234567890.png"

    pdf_bytes = CampaignGenerator.render_campaign_pdf(
        campaign_dict,
        fetch_remote_images=False,
        campaigns_dir=tmp_path,
    )
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) > 1000


def test_internal_metadata_and_reserved_names_are_never_treated_as_campaigns(tmp_path: Path) -> None:
    """`_users.json` and reserved dirs (`users`, `play_sessions`) must never be migrated or listed."""
    for bad_id in ("_users", "_meta", "-bad", "users", "USERS", "play_sessions", "../evil"):
        assert is_valid_campaign_id(bad_id) is False
    assert is_valid_campaign_id("campaign_abc-123") is True

    logs_dir = tmp_path / "logs"
    saved_dir = tmp_path / "saved_campaigns"
    logs_dir.mkdir()
    saved_dir.mkdir()

    users_db = saved_dir / "_users.json"
    users_payload = {"version": 1, "users": {"alice": {"displayName": "Alice"}}}
    users_db.write_text(json.dumps(users_payload), encoding="utf-8")

    # Even if a bogus `_users/campaign.json` already exists, storage must ignore it
    bogus_dir = saved_dir / "_users"
    bogus_dir.mkdir()
    (bogus_dir / "campaign.json").write_text(json.dumps(users_payload), encoding="utf-8")

    (saved_dir / "campaign_real.json").write_text(
        json.dumps({"title": "Real Campaign"}), encoding="utf-8"
    )

    migrated = migrate_campaigns_to_folders(
        legacy_logs_dir=logs_dir,
        campaigns_dir=saved_dir,
        download_remote_images=False,
    )

    assert migrated == ["campaign_real"]
    assert users_db.is_file()
    assert json.loads(users_db.read_text(encoding="utf-8")) == users_payload
    assert resolve_campaign_path(saved_dir, "_users") is None
    listed_ids = [cid for cid, _path in iter_saved_campaigns(saved_dir)]
    assert listed_ids == ["campaign_real"]
