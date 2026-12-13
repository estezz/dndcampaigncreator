"""Unit tests for manually editing all 11 campaign sections."""

import copy
import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from jinja2 import Environment, FileSystemLoader, select_autoescape


RESOURCES_PATH = (Path(__file__).parent / ".." / "resources" / "campaign.json").resolve()
TEMPLATES_PATH = (Path(__file__).parent / ".." / ".." / "src" / "templates").resolve()

ALL_11_SECTIONS = [
    "setup",
    "start",
    "hooks",
    "mainplot",
    "twists",
    "regional_map",
    "npcs",
    "monsters",
    "rewards",
    "magicItems",
    "player_characters",
]


@pytest.fixture
def sample_campaign():
    """Load a fresh copy of the sample campaign JSON."""
    return json.loads(RESOURCES_PATH.read_text(encoding="utf-8"))


@pytest.fixture
def jinja_env():
    """Configure Jinja2 environment pointing at src/templates."""
    return Environment(
        loader=FileSystemLoader(TEMPLATES_PATH),
        autoescape=select_autoescape(["html", "js"]),
    )


def _mutate_section_data(section_id: str, data: dict) -> tuple[dict, str]:
    """Return a modified copy of section data and a unique marker string to assert in rendered HTML."""
    updated = copy.deepcopy(data)
    marker = f"MANUAL_EDIT_{section_id.upper()}"

    if section_id == "setup":
        updated["setting"] = f"Custom Setting {marker}"
        updated["setup"] = f"Updated setup text {marker}"
    elif section_id == "start":
        updated["startingPointImage"]["description"] = f"Updated gate view {marker}"
    elif section_id == "hooks":
        updated["plotHooks"][0]["title"] = f"Hook {marker}"
    elif section_id == "mainplot":
        updated["mainPlotSteps"][0]["title"] = f"Step {marker}"
        updated["mainPlotSteps"][0]["subsections"] = [
            {"title": f"Sub {marker}", "description": "Manual subsection detail."}
        ]
    elif section_id == "twists":
        updated["generatedPlotTwists"][0]["title"] = f"Twist {marker}"
    elif section_id == "regional_map":
        updated["mapImagePrompt"]["description"] = f"Updated map desc {marker}"
    elif section_id == "npcs":
        updated["mainCharacters"][0]["name"] = f"Lady {marker}"
        updated["mainCharacters"][0]["stats"]["HP"] = 42
    elif section_id == "monsters":
        updated["monsters"][0]["name"] = f"Beast {marker}"
        updated["monsters"][0]["stats"]["AC"] = 17
    elif section_id == "rewards":
        updated["rewardsList"][0]["name"] = f"Trophy {marker}"
    elif section_id == "magicItems":
        updated["generatedMagicItems"][0]["name"] = f"Relic {marker}"
    elif section_id == "player_characters":
        updated["playerCharacters"][0]["name"] = f"Hero {marker}"
        updated["playerCharacters"][0]["stats"]["Str"] = 18
        updated["playerCharacters"][0]["money"]["goldPieces"] = 999
    return updated, marker


class TestManualEditMarkupAndJS:
    """Verify #myModal includes Manual mode toggle and JS routes for all 11 sections."""

    def test_modal_and_javascript_include_manual_section_controls(
        self, jinja_env, sample_campaign
    ):
        modal_html = jinja_env.get_template("modal.html").render()
        assert 'data-section-edit-mode="ai"' in modal_html
        assert 'data-section-edit-mode="manual"' in modal_html
        assert 'id="manualSectionEditFields"' in modal_html
        assert 'id="manualFieldsContainer"' in modal_html
        assert 'id="manualRegenerateImages"' in modal_html

        js = jinja_env.get_template("campaign_javascript.js").render(sample_campaign)
        assert "/api/campaign/section/" in js
        assert 'fetch("/api/edit/campaign/manual"' in js
        for section_id in ALL_11_SECTIONS:
            assert f'"{section_id}"' in js


class TestManualSectionEditLogic:
    """Unit tests for get_section_data, apply_manual_section_edit, and save_manual_section_edit."""

    @pytest.mark.parametrize("section_id", ALL_11_SECTIONS)
    def test_apply_manual_edit_works_for_all_11_sections_and_preserves_others(
        self, sample_campaign, section_id
    ):
        from campaign_generator import CampaignGenerator

        section_payload = CampaignGenerator.get_section_data(section_id, sample_campaign)
        assert section_payload["elementID"] == section_id

        mutated, marker = _mutate_section_data(section_id, section_payload["data"])
        # Inject an unrelated field to verify strict field scoping
        mutated["title"] = "MUST_BE_IGNORED"

        merged, rendered = CampaignGenerator.apply_manual_section_edit(
            element_id=section_id,
            section_data=mutated,
            campaign_json=sample_campaign,
        )

        assert f'<div id="{section_id}" class="section">' in rendered
        assert marker in rendered
        assert merged["title"] == sample_campaign["title"]

    def test_manual_edit_strips_script_tags_while_preserving_benign_html(self, sample_campaign):
        from campaign_generator import CampaignGenerator

        hooks_data = CampaignGenerator.get_section_data("hooks", sample_campaign)["data"]
        hooks_data["plotHooks"][0]["description"] = (
            "<p>A quiet tavern rumor.</p><script>alert('xss')</script>"
        )

        merged, rendered = CampaignGenerator.apply_manual_section_edit(
            "hooks", hooks_data, sample_campaign
        )

        assert "<script>" not in rendered
        assert "<p>A quiet tavern rumor.</p>" in merged["plotHooks"][0]["description"]
        assert "A quiet tavern rumor." in rendered

    def test_manual_edit_rejects_invalid_types_and_missing_fields(self, sample_campaign):
        from campaign_generator import CampaignGenerator

        with pytest.raises(ValueError, match="Unsupported section ID"):
            CampaignGenerator.apply_manual_section_edit("../bad", {}, sample_campaign)

        with pytest.raises(ValueError, match="Missing required section field"):
            CampaignGenerator.apply_manual_section_edit("setup", {"setting": "Only one"}, sample_campaign)

        bad_monster = CampaignGenerator.get_section_data("monsters", sample_campaign)["data"]
        bad_monster["monsters"][0]["stats"]["HP"] = "not-a-number"
        with pytest.raises(ValueError, match="Invalid value"):
            CampaignGenerator.apply_manual_section_edit("monsters", bad_monster, sample_campaign)

    def test_optional_image_regeneration_only_regenerates_changed_prompts(
        self, monkeypatch, sample_campaign
    ):
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from campaign_generator import CampaignGenerator

        gen = CampaignGenerator()
        gen.image_client = MagicMock()
        gen.image_client.generate_images.return_value = {
            "A volcanic fortress map": "https://cdn.example.com/volcano.jpg"
        }

        map_data = CampaignGenerator.get_section_data("regional_map", sample_campaign)["data"]
        map_data["mapImagePrompt"]["prompt"] = "A volcanic fortress map"

        rendered = gen.save_manual_section_edit(
            element_id="regional_map",
            section_data=map_data,
            campaign_json=sample_campaign,
            regenerate_images=True,
        )

        gen.image_client.generate_images.assert_called_once()
        assert gen.campaign.json["mapImagePrompt"]["url"] == "https://cdn.example.com/volcano.jpg"
        assert "https://cdn.example.com/volcano.jpg" in rendered


class TestManualSectionEditAPI:
    """Verify GET /api/campaign/section/<id> and POST /api/edit/campaign/manual endpoints."""

    @pytest.fixture
    def client(self, monkeypatch):
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from main import app

        app.testing = True
        with app.test_client() as test_client:
            yield test_client

    def test_get_and_post_validation_and_missing_session(self, client):
        assert client.get("/api/campaign/section/invalid_sec").status_code == 400
        assert client.get("/api/campaign/section/setup").status_code == 404
        assert client.post("/api/edit/campaign/manual", json={}).status_code == 400
        assert (
            client.post(
                "/api/edit/campaign/manual",
                json={"elementID": "setup", "data": "not-a-dict"},
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/api/edit/campaign/manual",
                json={"elementID": "setup", "data": {}},
            ).status_code
            == 404
        )

    @pytest.mark.parametrize("section_id", ALL_11_SECTIONS)
    def test_roundtrip_get_and_manual_save_persists_for_all_11_sections(
        self, client, tmp_path, sample_campaign, section_id
    ):
        session_file = tmp_path / f"campaign_manual_{section_id}.json"
        session_file.write_text(json.dumps(sample_campaign), encoding="utf-8")

        with client.session_transaction() as sess:
            sess["campaign.id"] = str(session_file)

        get_resp = client.get(f"/api/campaign/section/{section_id}")
        assert get_resp.status_code == 200
        section_data = get_resp.get_json()["data"]

        mutated, marker = _mutate_section_data(section_id, section_data)
        post_resp = client.post(
            "/api/edit/campaign/manual",
            json={
                "elementID": section_id,
                "data": mutated,
                "regenerateImages": False,
            },
        )
        assert post_resp.status_code == 200
        assert marker in post_resp.get_data(as_text=True)

        # Verify persisted to disk
        saved_text = session_file.read_text(encoding="utf-8")
        assert marker in saved_text
