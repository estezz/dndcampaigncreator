"""Unit tests for AI Image Editing across all campaign image targets."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from jinja2 import Environment, FileSystemLoader, select_autoescape


RESOURCES_PATH = (Path(__file__).parent / ".." / "resources" / "campaign.json").resolve()
TEMPLATES_PATH = (Path(__file__).parent / ".." / ".." / "src" / "templates").resolve()


@pytest.fixture
def sample_campaign() -> dict:
    """Load sample campaign JSON with a plot step media item added."""
    data = json.loads(RESOURCES_PATH.read_text(encoding="utf-8"))
    data["mainPlotSteps"][0]["media"] = [
        {
            "kind": "map",
            "title": "Courtyard Map",
            "url": "https://example.com/images/courtyard_map.jpg",
            "description": "Top-down map of the foggy manor courtyard.",
            "prompt": "Top-down D&D battle map of foggy manor courtyard",
        }
    ]
    return data


class TestImageEditingEngine:
    """Verify CampaignGenerator.edit_campaign_image across all 8 target types."""

    @pytest.mark.parametrize(
        "target_type,kwargs,expected_section",
        [
            ("startingPoint", {}, "start"),
            ("regionalMap", {}, "regional_map"),
            ("plotMedia", {"step_index": 0, "media_index": 0}, "mainplot"),
            ("npc", {"item_index": 0}, "npcs"),
            ("monster", {"item_index": 0}, "monsters"),
            ("reward", {"item_index": 0}, "rewards"),
            ("magicItem", {"item_index": 0}, "magicItems"),
            ("playerCharacter", {"item_index": 0}, "player_characters"),
        ],
    )
    def test_edit_campaign_image_updates_all_8_targets(
        self,
        monkeypatch,
        sample_campaign: dict,
        target_type: str,
        kwargs: dict,
        expected_section: str,
    ) -> None:
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from campaign_generator import CampaignGenerator

        gen = CampaignGenerator()
        result = gen.edit_campaign_image(
            campaign_json=sample_campaign,
            target_type=target_type,
            instruction="Add eerie blue moonlight and swirling mist",
            mode="edit",
            strength=0.6,
            **kwargs,
        )

        assert result["sectionId"] == expected_section
        assert f'id="{expected_section}"' in result["sectionHtml"]
        assert result["image"]["url"].startswith("https://picsum.photos/seed/")
        assert "eerie blue moonlight" in result["image"]["prompt"].lower()
        assert result["image"]["url"] in result["sectionHtml"]

    def test_edit_campaign_image_forwards_seed_url_and_strength_to_image_client(
        self, monkeypatch, sample_campaign: dict
    ) -> None:
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from campaign_generator import CampaignGenerator

        gen = CampaignGenerator()
        mock_img_client = MagicMock()
        mock_img_client.edit_image.return_value = "https://cdn.example.com/edited_monster.jpg"
        gen.image_client = mock_img_client

        original_url = sample_campaign["monsters"][0]["image"]["url"]
        result = gen.edit_campaign_image(
            campaign_json=sample_campaign,
            target_type="monster",
            item_index=0,
            instruction="Give it glowing crimson eyes",
            mode="edit",
            strength=0.75,
        )

        assert result["image"]["url"] == "https://cdn.example.com/edited_monster.jpg"
        assert result["previousUrl"] == original_url
        call_kwargs = mock_img_client.edit_image.call_args.kwargs
        assert call_kwargs["seed_image_url"] == original_url
        assert call_kwargs["mode"] == "edit"
        assert call_kwargs["strength"] == pytest.approx(0.75)
        assert call_kwargs["instruction"] == "Give it glowing crimson eyes"
        assert call_kwargs["aspect_ratio"] == "auto"

    def test_resolve_image_dimensions_handles_explicit_and_prompt_hints(self) -> None:
        from runware_image_client import resolve_image_dimensions

        assert resolve_image_dimensions("A tavern") == (1024, 1024)
        assert resolve_image_dimensions("An ultra-wide panoramic view three times as wide") == (1536, 512)
        assert resolve_image_dimensions("A wide landscape valley") == (1344, 768)
        assert resolve_image_dimensions("A vertical tall tower") == (768, 1344)
        assert resolve_image_dimensions("Anything", aspect_ratio="panoramic") == (1536, 512)
        assert resolve_image_dimensions("Anything", aspect_ratio="landscape") == (1344, 768)

    def test_edit_campaign_image_rejects_invalid_inputs(
        self, monkeypatch, sample_campaign: dict
    ) -> None:
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from campaign_generator import CampaignGenerator

        gen = CampaignGenerator()
        with pytest.raises(ValueError, match="describe how"):
            gen.edit_campaign_image(sample_campaign, "startingPoint", "   ")
        with pytest.raises(ValueError, match="Unsupported image edit mode"):
            gen.edit_campaign_image(sample_campaign, "startingPoint", "Make darker", mode="bad")
        with pytest.raises(ValueError, match="Unsupported image target type"):
            gen.edit_campaign_image(sample_campaign, "unknownTarget", "Make darker")
        with pytest.raises(ValueError, match="index out of range"):
            gen.edit_campaign_image(sample_campaign, "monster", "Make darker", item_index=99)


class TestImageEditingAPIAndMarkup:
    """Verify /api/campaign/image/edit endpoint and rendered UI controls."""

    def test_api_edit_image_persists_and_validates(
        self, monkeypatch, tmp_path, sample_campaign: dict
    ) -> None:
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from main import app

        app.testing = True
        camp_file = tmp_path / "campaign_img_edit.json"
        camp_file.write_text(json.dumps(sample_campaign), encoding="utf-8")

        with app.test_client() as client:
            # Missing session -> 404
            missing = client.post(
                "/api/campaign/image/edit",
                json={"targetType": "startingPoint", "instruction": "Add snowfall"},
            )
            assert missing.status_code == 404

            with client.session_transaction() as sess:
                sess["campaign.id"] = str(camp_file)

            # Invalid payloads -> 400
            assert client.post("/api/campaign/image/edit", json={}).status_code == 400
            assert (
                client.post(
                    "/api/campaign/image/edit",
                    json={"targetType": "startingPoint", "instruction": "   "},
                ).status_code
                == 400
            )
            assert (
                client.post(
                    "/api/campaign/image/edit",
                    json={"targetType": "npc", "itemIndex": 99, "instruction": "Add hood"},
                ).status_code
                == 400
            )

            # Valid edit on player character portrait
            resp = client.post(
                "/api/campaign/image/edit",
                json={
                    "targetType": "playerCharacter",
                    "itemIndex": 0,
                    "instruction": "Add a silver battle scar and glowing runes on his shield",
                    "mode": "edit",
                    "strength": 0.65,
                },
            )
            assert resp.status_code == 200
            data = resp.get_json()
            assert data["sectionId"] == "player_characters"
            assert data["image"]["url"].startswith("https://picsum.photos/seed/")
            assert data["image"]["url"] in data["sectionHtml"]

            persisted = json.loads(camp_file.read_text(encoding="utf-8"))
            assert persisted["playerCharacters"][0]["image"]["url"] == data["image"]["url"]
            assert "silver battle scar" in persisted["playerCharacters"][0]["image"]["prompt"].lower()

    def test_templates_and_js_include_edit_image_controls(self, sample_campaign: dict) -> None:
        env = Environment(
            loader=FileSystemLoader(TEMPLATES_PATH),
            autoescape=select_autoescape(["html", "js"]),
        )
        rendered = env.get_template("main_campaign_template.html").render(sample_campaign)
        for target in (
            "startingPoint",
            "regionalMap",
            "plotMedia",
            "npc",
            "monster",
            "reward",
            "magicItem",
            "playerCharacter",
        ):
            assert f'data-image-target="{target}"' in rendered

        assert 'id="editImageModal"' in rendered
        assert 'id="editImageInstruction"' in rendered
        assert 'id="editImageStrength"' in rendered
        assert 'id="editImageAspectRatio"' in rendered
        assert 'fetch("/api/campaign/image/edit"' in rendered
