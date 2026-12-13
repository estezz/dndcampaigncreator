"""Unit tests for Story Consistency Checking and Rectification."""

import copy
import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from jinja2 import Environment, FileSystemLoader, select_autoescape


RESOURCES_PATH = (Path(__file__).parent / ".." / "resources" / "campaign.json").resolve()
TEMPLATES_PATH = (Path(__file__).parent / ".." / ".." / "src" / "templates").resolve()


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


class TestConsistencyMarkupAndSchema:
    """Verify UI controls, modal markup, JS wiring, and dynamic partial schema generation."""

    def test_campaign_template_includes_consistency_button_modal_and_js(
        self, jinja_env, sample_campaign
    ):
        rendered = jinja_env.get_template("main_campaign_template.html").render(sample_campaign)
        assert 'id="consistency-button"' in rendered
        assert 'id="consistencyModal"' in rendered
        assert 'id="scanConsistencyBtn"' in rendered
        assert 'id="rectifyConsistencyBtn"' in rendered
        assert 'fetch("/api/campaign/consistency/check"' in rendered
        assert 'fetch("/api/campaign/consistency/rectify"' in rendered

    def test_partial_campaign_schema_contains_only_targeted_fields(self):
        from campaign_generator import CampaignGenerator

        schema = CampaignGenerator._build_partial_campaign_schema(
            ["plotHooks", "generatedPlotTwists"]
        )
        assert set(schema["properties"].keys()) == {"plotHooks", "generatedPlotTwists"}
        assert "monsters" not in schema["properties"]
        assert "playerCharacters" not in schema["properties"]


class TestCampaignGeneratorConsistency:
    """Unit tests for analyze_story_inconsistencies and rectify_story_inconsistencies."""

    @pytest.fixture
    def mock_generator(self, monkeypatch):
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from campaign_generator import CampaignGenerator

        gen = CampaignGenerator()
        gen.text_client = MagicMock()
        gen.image_client = MagicMock()
        return gen

    def test_analyze_parses_fenced_report_and_filters_unknown_section_ids(
        self, mock_generator, sample_campaign
    ):
        ai_report = {
            "summary": "Found 2 issues after your edit.",
            "inconsistencies": [
                {
                    "id": "inc_1",
                    "severity": "high",
                    "title": "Heir Name Mismatch",
                    "description": "Plot Hooks still say Julianne while Setup says Victoria.",
                    "affectedSections": ["hooks", "not_a_real_section", "hooks"],
                    "suggestedFix": "Rename Julianne to Victoria in Plot Hooks.",
                },
                {
                    "id": "inc_2",
                    "severity": "low",
                    "title": "Invalid Section Only",
                    "description": "Should be filtered out.",
                    "affectedSections": ["bogus_section"],
                    "suggestedFix": "Ignore.",
                },
            ],
        }
        mock_generator.text_client.generate_text.return_value = (
            f"```json\n{json.dumps(ai_report)}\n```"
        )

        report = mock_generator.analyze_story_inconsistencies(
            sample_campaign, focus_note="Renamed heir to Victoria"
        )

        call_prompt = mock_generator.text_client.generate_text.call_args.kwargs["prompt"]
        assert "Renamed heir to Victoria" in call_prompt
        assert len(report["inconsistencies"]) == 1
        assert report["inconsistencies"][0]["affectedSections"] == ["hooks"]
        assert report["inconsistencies"][0]["affectedSectionLabels"] == ["3. Plot Hooks"]

    def test_rectify_updates_only_affected_sections_and_preserves_images(
        self, mock_generator, sample_campaign
    ):
        original_npc_url = sample_campaign["mainCharacters"][0]["image"]["url"]
        updated_npc = copy.deepcopy(sample_campaign["mainCharacters"][0])
        updated_npc["goal"] = "Reclaim the flooded crypt's deed."
        updated_npc["image"]["url"] = ""  # Should be restored because prompt is unchanged

        ai_rectified = {
            "plotHooks": [
                {
                    "title": "Victoria's Request",
                    "description": "<p>Victoria Blackwood hires the party to retrieve the deed.</p>",
                }
            ],
            "mainCharacters": [updated_npc],
            # Unrelated mutation that MUST be ignored by scoped merge:
            "title": "SHOULD NOT OVERWRITE",
            "monsters": [],
        }
        mock_generator.text_client.generate_text.return_value = json.dumps(ai_rectified)

        result = mock_generator.rectify_story_inconsistencies(
            sample_campaign,
            inconsistencies=[
                {
                    "title": "Name & Goal Drift",
                    "description": "Update hooks and NPC goal to match Setup.",
                    "affectedSections": ["hooks", "npcs"],
                    "suggestedFix": "Align hooks and NPC goal.",
                }
            ],
            guidance="Keep Setup authoritative.",
        )

        # Unchanged image prompt must not trigger image regeneration
        mock_generator.image_client.generate_images.assert_not_called()
        assert result["updatedSectionIds"] == ["hooks", "npcs"]
        assert "Victoria Blackwood" in result["updatedSections"]["hooks"]
        assert "Reclaim the flooded crypt's deed." in result["updatedSections"]["npcs"]
        assert original_npc_url in result["updatedSections"]["npcs"]

        # Unrelated sections preserved intact
        assert mock_generator.campaign.json["title"] == sample_campaign["title"]
        assert mock_generator.campaign.json["monsters"] == sample_campaign["monsters"]
        assert (
            mock_generator.campaign.json["mainCharacters"][0]["image"]["url"] == original_npc_url
        )

    def test_rectify_rejects_empty_or_invalid_inconsistencies(
        self, mock_generator, sample_campaign
    ):
        with pytest.raises(ValueError, match="At least one inconsistency"):
            mock_generator.rectify_story_inconsistencies(sample_campaign, [])

        with pytest.raises(ValueError, match="valid campaign sections"):
            mock_generator.rectify_story_inconsistencies(
                sample_campaign,
                [{"title": "Bad", "description": "Bad", "affectedSections": ["../nope"]}],
            )


class TestConsistencyAPI:
    """Verify Flask consistency check & rectify endpoints, validation, and disk persistence."""

    @pytest.fixture
    def client(self, monkeypatch):
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from main import app

        app.testing = True
        with app.test_client() as test_client:
            yield test_client

    def test_missing_session_returns_404(self, client):
        assert client.post("/api/campaign/consistency/check", json={}).status_code == 404
        assert (
            client.post(
                "/api/campaign/consistency/rectify",
                json={"inconsistencies": [{"affectedSections": ["hooks"]}]},
            ).status_code
            == 404
        )

    def test_invalid_payloads_return_400(self, client):
        assert (
            client.post(
                "/api/campaign/consistency/check", json={"focusNote": 123}
            ).status_code
            == 400
        )
        assert (
            client.post("/api/campaign/consistency/rectify", json={}).status_code == 400
        )
        assert (
            client.post(
                "/api/campaign/consistency/rectify", json={"inconsistencies": []}
            ).status_code
            == 400
        )

    def test_full_mock_check_rectify_and_recheck_flow_persists(
        self, client, tmp_path, sample_campaign
    ):
        session_file = tmp_path / "campaign_consistency.json"
        session_file.write_text(json.dumps(sample_campaign), encoding="utf-8")

        with client.session_transaction() as sess:
            sess["campaign.id"] = str(session_file)

        # 1. Scan for inconsistencies
        check_resp = client.post(
            "/api/campaign/consistency/check",
            json={"focusNote": "Changed the manor into a sunken lighthouse"},
        )
        assert check_resp.status_code == 200
        report = check_resp.get_json()
        assert len(report["inconsistencies"]) >= 1

        # 2. Rectify detected inconsistencies
        rectify_resp = client.post(
            "/api/campaign/consistency/rectify",
            json={
                "inconsistencies": report["inconsistencies"],
                "guidance": "Use the sunken lighthouse setting everywhere",
            },
        )
        assert rectify_resp.status_code == 200
        rectify_body = rectify_resp.get_json()
        assert "hooks" in rectify_body["updatedSections"]
        assert "twists" in rectify_body["updatedSections"]
        assert "Use the sunken lighthouse setting everywhere" in rectify_body["updatedSections"]["hooks"]

        # Verify persisted to disk
        persisted = json.loads(session_file.read_text(encoding="utf-8"))
        assert "Use the sunken lighthouse setting everywhere" in persisted["plotHooks"][0]["description"]

        # 3. Re-scan without new focus note confirms consistency
        recheck_resp = client.post("/api/campaign/consistency/check", json={})
        assert recheck_resp.status_code == 200
        assert recheck_resp.get_json()["inconsistencies"] == []
