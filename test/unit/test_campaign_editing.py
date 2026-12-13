"""Unit tests for Interactive Campaign Editing (REQ-EDT-001 through REQ-EDT-004)."""

import copy
import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from jinja2 import Environment, FileSystemLoader, select_autoescape


RESOURCES_PATH = (Path(__file__).parent / ".." / "resources" / "campaign.json").resolve()
TEMPLATES_PATH = (Path(__file__).parent / ".." / ".." / "src" / "templates").resolve()

EXPECTED_SECTIONS = {
    "setup": ("setup.html", "1. Setup &amp; Background"),
    "start": ("starting_point.html", "2. Starting Point"),
    "hooks": ("plot_hooks.html", "3. Plot Hooks"),
    "mainplot": ("main_plot.html", "4. Main Plot Steps"),
    "twists": ("plot_twists.html", "5. Plot Twists"),
    "regional_map": ("regional_map.html", "6. Regional Map"),
    "npcs": ("npcs.html", "7. Main Characters"),
    "monsters": ("monsters.html", "8. Monsters"),
    "rewards": ("rewards.html", "9. Rewards"),
    "magicItems": ("magic_items.html", "10. Magic Items"),
    "player_characters": ("player_character_sheets.html", "11. Player Character Sheets"),
}


@pytest.fixture
def sample_campaign():
    """Load a fresh copy of the sample campaign JSON."""
    with open(RESOURCES_PATH, mode="r", encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture
def jinja_env():
    """Configure Jinja2 environment pointing at src/templates."""
    return Environment(
        loader=FileSystemLoader(TEMPLATES_PATH),
        autoescape=select_autoescape(["html", "js"]),
    )


class TestEditTemplatesAndMarkup:
    """REQ-EDT-001 & REQ-EDT-003: Dedicated edit buttons, modal markup, TOC, and JS behavior."""

    def test_all_11_sections_have_dedicated_edit_buttons_and_no_clickable_trap(
        self, jinja_env, sample_campaign
    ):
        template = jinja_env.get_template("main_campaign_template.html")
        rendered = template.render(sample_campaign)

        assert 'clickable="true"' not in rendered

        for section_id, (_, label) in EXPECTED_SECTIONS.items():
            assert f'<div id="{section_id}" class="section">' in rendered
            assert f'data-section-id="{section_id}"' in rendered
            assert f'data-section-label="{label}"' in rendered

    def test_toc_links_match_all_editable_sections(self, jinja_env, sample_campaign):
        template = jinja_env.get_template("main_campaign_template.html")
        rendered = template.render(sample_campaign)

        for section_id in EXPECTED_SECTIONS:
            assert f'href="#{section_id}"' in rendered

    def test_modal_template_has_accessible_controls_and_hidden_element_id(self, jinja_env):
        rendered = jinja_env.get_template("modal.html").render()

        assert 'id="modalSectionTitle"' in rendered
        assert 'type="hidden" id="elementID"' in rendered
        assert '<textarea id="prompt"' in rendered
        assert 'id="closeModal"' in rendered
        assert 'id="cancelEdit"' in rendered
        assert 'id="submitEdit"' in rendered
        assert 'id="editError"' in rendered
        assert 'id="editStatus"' in rendered

    def test_campaign_javascript_uses_delegation_outer_html_and_safe_error_handling(
        self, jinja_env, sample_campaign
    ):
        rendered_js = jinja_env.get_template("campaign_javascript.js").render(sample_campaign)

        assert 'closest(".edit-section-btn")' in rendered_js
        assert "targetElement.outerHTML = responseData" in rendered_js
        assert 'event.key === "Escape"' in rendered_js
        assert "event.target === modal" in rendered_js
        assert "output.innerHTML" not in rendered_js


class TestEditCampaignGenerator:
    """REQ-EDT-002 & REQ-EDT-003: Allowlist validation, scoped field merges, and section rendering."""

    @pytest.fixture
    def mock_generator(self, monkeypatch):
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from campaign_generator import CampaignGenerator

        gen = CampaignGenerator()
        gen.text_client = MagicMock()
        gen.image_client = MagicMock()
        return gen

    @pytest.mark.parametrize("bad_id", ["unknown", "../main", "setup.html", "", None])
    def test_rejects_unlisted_section_ids(self, mock_generator, sample_campaign, bad_id):
        with pytest.raises(ValueError, match="Unsupported section ID"):
            mock_generator.edit_campaign_text("change it", bad_id, sample_campaign)

        mock_generator.text_client.generate_text.assert_not_called()

    @pytest.mark.parametrize("section_id", list(EXPECTED_SECTIONS.keys()))
    def test_all_11_sections_resolve_and_render_cleanly(
        self, mock_generator, sample_campaign, section_id
    ):
        mock_generator.text_client.generate_text.return_value = json.dumps(sample_campaign)

        rendered = mock_generator.edit_campaign_text(
            "Refine this section", section_id, sample_campaign
        )

        assert f'<div id="{section_id}" class="section">' in rendered
        assert f'data-section-id="{section_id}"' in rendered

    def test_scoped_merge_preserves_unrelated_sections_and_parses_fenced_json(
        self, mock_generator, sample_campaign
    ):
        ai_response = copy.deepcopy(sample_campaign)
        ai_response["setting"] = "Sunlit High Fantasy"
        ai_response["setup"] = "The party meets at a lively harbor festival."
        # Simulate LLM accidentally mutating an unrelated section
        ai_response["title"] = "Accidental Title Change"
        ai_response["monsters"] = []

        mock_generator.text_client.generate_text.return_value = (
            f"```json\n{json.dumps(ai_response)}\n```"
        )

        rendered = mock_generator.edit_campaign_text(
            "Make the setting brighter", "setup", sample_campaign
        )

        assert "Sunlit High Fantasy" in rendered
        assert "lively harbor festival" in rendered
        assert mock_generator.campaign.json["setting"] == "Sunlit High Fantasy"
        assert mock_generator.campaign.json["title"] == sample_campaign["title"]
        assert mock_generator.campaign.json["monsters"] == sample_campaign["monsters"]


class TestEditImageHandling:
    """REQ-EDT-004: Preserve unchanged images and selectively regenerate changed/new image prompts."""

    @pytest.fixture
    def mock_generator(self, monkeypatch):
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from campaign_generator import CampaignGenerator

        gen = CampaignGenerator()
        gen.text_client = MagicMock()
        gen.image_client = MagicMock()
        return gen

    def test_unchanged_image_prompt_preserves_url_without_calling_image_client(
        self, mock_generator, sample_campaign
    ):
        original_url = sample_campaign["mainCharacters"][0]["image"]["url"]
        ai_response = copy.deepcopy(sample_campaign)
        ai_response["mainCharacters"][0]["goal"] = "Destroy the manor forever."
        # Even if the LLM blanks out or alters the URL while keeping the same prompt:
        ai_response["mainCharacters"][0]["image"]["url"] = ""

        mock_generator.text_client.generate_text.return_value = json.dumps(ai_response)

        rendered = mock_generator.edit_campaign_text(
            "Change Julianne's goal", "npcs", sample_campaign
        )

        mock_generator.image_client.generate_images.assert_not_called()
        assert mock_generator.campaign.json["mainCharacters"][0]["image"]["url"] == original_url
        assert original_url in rendered
        assert "Destroy the manor forever." in rendered

    def test_changed_and_new_image_prompts_regenerate_selectively(
        self, mock_generator, sample_campaign
    ):
        existing_npc_url = sample_campaign["mainCharacters"][0]["image"]["url"]
        new_prompt = "Portrait of a grizzled dwarf innkeeper with a lantern"
        new_url = "https://cdn.example.com/new_dwarf.jpg"

        ai_response = copy.deepcopy(sample_campaign)
        new_npc = copy.deepcopy(sample_campaign["mainCharacters"][0])
        new_npc["name"] = "Bram Stonebrew"
        new_npc["image"] = {
            "url": "",
            "description": "A grizzled dwarf innkeeper.",
            "prompt": new_prompt,
        }
        ai_response["mainCharacters"].append(new_npc)

        mock_generator.text_client.generate_text.return_value = json.dumps(ai_response)
        mock_generator.image_client.generate_images.return_value = {new_prompt: new_url}

        rendered = mock_generator.edit_campaign_text(
            "Add a dwarf innkeeper NPC", "npcs", sample_campaign
        )

        mock_generator.image_client.generate_images.assert_called_once()
        called_prompts = mock_generator.image_client.generate_images.call_args[0][0]
        assert len(called_prompts) == 1
        assert called_prompts[0]["prompt"] == new_prompt

        npcs = mock_generator.campaign.json["mainCharacters"]
        assert npcs[0]["image"]["url"] == existing_npc_url
        assert npcs[1]["image"]["url"] == new_url
        assert new_url in rendered

    def test_top_level_image_section_regenerates_when_prompt_changes(
        self, mock_generator, sample_campaign
    ):
        updated_prompt = "Volcanic island battle map with lava rivers, parchment style"
        updated_url = "https://cdn.example.com/volcano_map.jpg"

        ai_response = copy.deepcopy(sample_campaign)
        ai_response["mapImagePrompt"] = {
            "url": "",
            "description": "A volcanic island surrounded by boiling seas.",
            "prompt": updated_prompt,
        }

        mock_generator.text_client.generate_text.return_value = json.dumps(ai_response)
        mock_generator.image_client.generate_images.return_value = {
            updated_prompt: updated_url
        }

        rendered = mock_generator.edit_campaign_text(
            "Change the map to a volcanic island", "regional_map", sample_campaign
        )

        mock_generator.image_client.generate_images.assert_called_once()
        assert mock_generator.campaign.json["mapImagePrompt"]["url"] == updated_url
        assert updated_url in rendered
        assert "A volcanic island surrounded by boiling seas." in rendered

    def test_mock_image_client_handles_dict_prompts(self):
        from mock_image_client import MockImageClient

        client = MockImageClient()
        result = client.generate_images(
            [{"prompt": "A glowing sword", "context": "{}"}]
        )
        assert result == {"A glowing sword": "https://picsum.photos/200/300"}


class TestEditCampaignAPI:
    """REQ-EDT-002 & REQ-EDT-003: Flask /api/edit/campaign validation, session lookup, and persistence."""

    @pytest.fixture
    def client(self, monkeypatch):
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from main import app

        app.testing = True
        with app.test_client() as test_client:
            yield test_client

    def test_invalid_json_returns_400(self, client):
        response = client.post(
            "/api/edit/campaign", data="not json", content_type="application/json"
        )
        assert response.status_code == 400
        assert "error" in response.get_json()

    @pytest.mark.parametrize(
        "payload",
        [
            {"elementID": "../secret", "prompt": "Change it"},
            {"elementID": "not_a_section", "prompt": "Change it"},
            {"elementID": "setup", "prompt": "   "},
            {"elementID": "setup"},
            {"prompt": "Change it"},
        ],
    )
    def test_invalid_section_or_prompt_returns_400(self, client, payload):
        response = client.post("/api/edit/campaign", json=payload)
        assert response.status_code == 400
        assert "error" in response.get_json()

    def test_missing_session_returns_404(self, client):
        response = client.post(
            "/api/edit/campaign",
            json={"elementID": "setup", "prompt": "Make it spookier"},
        )
        assert response.status_code == 404
        assert "error" in response.get_json()

    def test_missing_session_file_returns_404(self, client, tmp_path):
        missing_file = str(tmp_path / "does_not_exist.json")
        with client.session_transaction() as sess:
            sess["campaign.id"] = missing_file

        response = client.post(
            "/api/edit/campaign",
            json={"elementID": "setup", "prompt": "Make it spookier"},
        )
        assert response.status_code == 404
        assert "error" in response.get_json()

    def test_valid_edit_persists_changes_across_multiple_edits(
        self, client, tmp_path, sample_campaign
    ):
        session_file = tmp_path / "campaign_test.json"
        session_file.write_text(json.dumps(sample_campaign), encoding="utf-8")

        with client.session_transaction() as sess:
            sess["campaign.id"] = str(session_file)

        first_ai = copy.deepcopy(sample_campaign)
        first_ai["atmosphere"] = "Stormy, electric, and full of distant thunder."

        with patch("campaign_generator.MockTextClient.generate_text") as mock_text:
            mock_text.return_value = json.dumps(first_ai)
            resp1 = client.post(
                "/api/edit/campaign",
                json={"elementID": "setup", "prompt": "Add a thunderstorm"},
            )

        assert resp1.status_code == 200
        assert "Stormy, electric, and full of distant thunder." in resp1.get_data(as_text=True)

        # Verify persisted to disk
        saved_after_first = json.loads(session_file.read_text(encoding="utf-8"))
        assert saved_after_first["atmosphere"] == "Stormy, electric, and full of distant thunder."

        # Second edit to a different section must preserve the first edit!
        second_ai = copy.deepcopy(saved_after_first)
        second_ai["plotHooks"][0]["title"] = "The Storm-Tossed Letter"

        with patch("campaign_generator.MockTextClient.generate_text") as mock_text:
            mock_text.return_value = json.dumps(second_ai)
            resp2 = client.post(
                "/api/edit/campaign",
                json={"elementID": "hooks", "prompt": "Tie the first hook to the storm"},
            )

        assert resp2.status_code == 200
        assert "The Storm-Tossed Letter" in resp2.get_data(as_text=True)

        saved_after_second = json.loads(session_file.read_text(encoding="utf-8"))
        assert saved_after_second["atmosphere"] == "Stormy, electric, and full of distant thunder."
        assert saved_after_second["plotHooks"][0]["title"] == "The Storm-Tossed Letter"


class TestMockEditSimulation:
    """REQ-EDT-005: Offline/debug mode MockTextClient visibly applies section edits."""

    def test_generation_prompt_still_returns_baseline_campaign_json(self):
        from mock_text_client import MockTextClient

        client = MockTextClient()
        result = json.loads(client.generate_text("Create a D&D module set in Forgotten Realms"))
        assert result["title"] == "The Curse of Blackwood Manor"

    @pytest.mark.parametrize("section_id", list(EXPECTED_SECTIONS.keys()))
    def test_mock_edit_visibly_updates_all_11_sections(
        self, monkeypatch, sample_campaign, section_id
    ):
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from campaign_generator import CampaignGenerator

        generator = CampaignGenerator()
        edit_marker = f"Unique edit request for {section_id}"

        rendered = generator.edit_campaign_text(edit_marker, section_id, sample_campaign)

        assert f'<div id="{section_id}" class="section">' in rendered
        assert edit_marker in rendered

    def test_mock_edit_preserves_images_unless_visual_change_requested(
        self, monkeypatch, sample_campaign
    ):
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from campaign_generator import CampaignGenerator

        generator = CampaignGenerator()
        original_url = sample_campaign["mainCharacters"][0]["image"]["url"]

        # Text-only edit preserves image URL
        generator.edit_campaign_text("Make her secretly a vampire", "npcs", sample_campaign)
        assert generator.campaign.json["mainCharacters"][0]["image"]["url"] == original_url

        # Visual/image edit triggers MockImageClient regeneration
        generator.edit_campaign_text(
            "Redraw portrait image with crimson cloak", "npcs", sample_campaign
        )
        assert (
            generator.campaign.json["mainCharacters"][0]["image"]["url"]
            == "https://picsum.photos/200/300"
        )

    def test_sequential_mock_edits_accumulate_via_api_and_session_lifetime_is_60m(
        self, monkeypatch, tmp_path, sample_campaign
    ):
        from datetime import timedelta

        monkeypatch.setenv("FLASK_DEBUG", "1")
        from main import app

        assert app.permanent_session_lifetime >= timedelta(minutes=60)

        app.testing = True
        session_file = tmp_path / "campaign_mock_seq.json"
        session_file.write_text(json.dumps(sample_campaign), encoding="utf-8")

        with app.test_client() as client:
            with client.session_transaction() as sess:
                sess["campaign.id"] = str(session_file)

            resp1 = client.post(
                "/api/edit/campaign",
                json={"elementID": "setup", "prompt": "Add a haunted lighthouse"},
            )
            assert resp1.status_code == 200
            assert "Add a haunted lighthouse" in resp1.get_data(as_text=True)

            resp2 = client.post(
                "/api/edit/campaign",
                json={"elementID": "hooks", "prompt": "Introduce a mysterious map peddler"},
            )
            assert resp2.status_code == 200
            assert "Introduce a mysterious map peddler" in resp2.get_data(as_text=True)

        persisted = json.loads(session_file.read_text(encoding="utf-8"))
        assert "Add a haunted lighthouse" in persisted["setup"]
        assert "Introduce a mysterious map peddler" in persisted["plotHooks"][0]["description"]

    def test_focus_returns_to_edited_section_after_save_and_cancel(
        self, jinja_env, sample_campaign
    ) -> None:
        rendered_js = jinja_env.get_template("campaign_javascript.js").render(sample_campaign)
        assert "function focusEditedTarget(" in rendered_js
        assert "function restoreLastModalTrigger(" in rendered_js
        assert "targetElement.scrollIntoView(" in rendered_js
        assert 'focusEditedTarget(document.getElementById(targetId), { block: "start" })' in rendered_js
        assert "focusEditedTarget(updatedSheet," in rendered_js
        assert "edited-target-flash" in rendered_js

    def test_all_edit_modals_default_to_ai_pane_in_focus(
        self, jinja_env, sample_campaign
    ) -> None:
        rendered_js = jinja_env.get_template("campaign_javascript.js").render(sample_campaign)
        assert 'setSectionEditMode("ai");' in rendered_js
        assert 'setSubsectionMode("ai");' in rendered_js
        assert 'setEditPlotMode("ai");' in rendered_js
        assert 'setPlotMediaMode("ai");' in rendered_js
        assert 'setCharacterEditMode("ai");' in rendered_js
        assert 'setSubsectionMode("manual");' not in rendered_js
        assert 'setEditPlotMode("manual");' not in rendered_js
        assert 'setCharacterEditMode("manual");' not in rendered_js



