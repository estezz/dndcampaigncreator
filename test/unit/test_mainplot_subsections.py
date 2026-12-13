"""Unit tests for adding subsections to Main Plot Steps."""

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
    with open(RESOURCES_PATH, mode="r", encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture
def jinja_env():
    """Configure Jinja2 environment pointing at src/templates."""
    return Environment(
        loader=FileSystemLoader(TEMPLATES_PATH),
        autoescape=select_autoescape(["html", "js"]),
    )


class TestPlotSubsectionSchema:
    """Verify PlotSubsection and PlotStep schema backwards compatibility and JSON schema output."""

    def test_plot_step_defaults_subsections_to_empty_list(self):
        from campaign import PlotStep

        step = PlotStep(title="Act I", description="The journey begins.")
        assert step.subsections == []

    def test_plot_step_accepts_subsections_and_exposes_schema(self):
        from campaign import CampaignSchema, PlotStep, PlotSubsection

        step = PlotStep(
            title="The Crypt",
            description="Descend beneath the manor.",
            subsections=[
                PlotSubsection(
                    title="Whispering Antechamber",
                    description="A DC 13 Investigation check reveals a concealed lever.",
                )
            ],
        )
        assert len(step.subsections) == 1
        assert step.subsections[0].title == "Whispering Antechamber"

        schema = CampaignSchema.model_json_schema()
        assert "PlotSubsection" in schema["$defs"]
        assert "subsections" in schema["$defs"]["PlotStep"]["properties"]


class TestMainPlotTemplatesAndMarkup:
    """Verify main_plot.html, modal.html, and campaign_javascript.js markup for subsections."""

    def test_main_plot_renders_add_subsection_buttons_without_existing_subsections(
        self, jinja_env, sample_campaign
    ):
        rendered = jinja_env.get_template("main_plot.html").render(sample_campaign)

        assert '<div id="mainplot" class="section">' in rendered
        assert 'class="plot-steps-list"' in rendered
        assert 'class="plot-subsections"' not in rendered

        for idx, step in enumerate(sample_campaign["mainPlotSteps"]):
            assert f'data-step-index="{idx}"' in rendered
            assert f'data-step-title="{step["title"]}"' in rendered
            assert "+ Add Subsection" in rendered

    def test_main_plot_renders_nested_subsections_when_present(
        self, jinja_env, sample_campaign
    ):
        campaign_with_subs = copy.deepcopy(sample_campaign)
        campaign_with_subs["mainPlotSteps"][1]["subsections"] = [
            {
                "title": "The Butler's Riddle",
                "description": "Solve the rhyming riddle etched into the chandelier.",
            },
            {
                "title": "Spectral Duel",
                "description": "Defeat the butler in an honor duel to earn his skeleton key.",
            },
        ]

        rendered = jinja_env.get_template("main_plot.html").render(campaign_with_subs)

        assert '<ol class="plot-subsections">' in rendered
        assert "<h4>The Butler&#39;s Riddle</h4>" in rendered or "<h4>The Butler's Riddle</h4>" in rendered
        assert "Solve the rhyming riddle etched into the chandelier." in rendered
        assert "<h4>Spectral Duel</h4>" in rendered
        assert "Defeat the butler in an honor duel to earn his skeleton key." in rendered

    def test_modal_and_javascript_include_subsection_controls(self, jinja_env, sample_campaign):
        modal_html = jinja_env.get_template("modal.html").render()
        assert 'id="subsectionModal"' in modal_html
        assert 'id="subsectionForm"' in modal_html
        assert 'id="subsectionStepIndex"' in modal_html
        assert 'id="subsectionMode"' in modal_html
        assert 'id="subsectionTitle"' in modal_html
        assert 'id="subsectionDescription"' in modal_html
        assert 'id="subsectionPrompt"' in modal_html
        assert 'data-subsection-mode="manual"' in modal_html
        assert 'data-subsection-mode="ai"' in modal_html

        rendered_js = jinja_env.get_template("campaign_javascript.js").render(sample_campaign)
        assert 'closest(".add-subsection-btn")' in rendered_js
        assert 'fetch("/api/mainplot/subsection"' in rendered_js
        assert 'document.getElementById("mainplot")' in rendered_js


class TestCampaignGeneratorSubsections:
    """Unit tests for CampaignGenerator.add_plot_subsection (manual and AI modes)."""

    @pytest.fixture
    def mock_generator(self, monkeypatch):
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from campaign_generator import CampaignGenerator

        gen = CampaignGenerator()
        gen.text_client = MagicMock()
        gen.image_client = MagicMock()
        return gen

    def test_add_manual_subsection_appends_and_preserves_other_sections(
        self, mock_generator, sample_campaign
    ):
        rendered = mock_generator.add_plot_subsection(
            step_index=0,
            campaign_json=sample_campaign,
            mode="manual",
            title="Hedge Maze Trap",
            description="A DC 14 Perception check spots pressure plates hidden under ivy.",
        )

        mock_generator.text_client.generate_text.assert_not_called()
        assert '<div id="mainplot" class="section">' in rendered
        assert "<h4>Hedge Maze Trap</h4>" in rendered
        assert "DC 14 Perception check" in rendered

        updated_steps = mock_generator.campaign.json["mainPlotSteps"]
        assert len(updated_steps[0]["subsections"]) == 1
        assert updated_steps[0]["subsections"][0] == {
            "title": "Hedge Maze Trap",
            "description": "A DC 14 Perception check spots pressure plates hidden under ivy.",
        }
        # Unrelated sections and other steps remain untouched
        assert "subsections" not in updated_steps[1]
        assert mock_generator.campaign.json["title"] == sample_campaign["title"]
        assert mock_generator.campaign.json["monsters"] == sample_campaign["monsters"]

    def test_manual_subsection_neutralizes_script_tags_while_keeping_punctuation(
        self, mock_generator, sample_campaign
    ):
        rendered = mock_generator.add_plot_subsection(
            step_index=1,
            campaign_json=sample_campaign,
            mode="manual",
            title="Butler's Secret & <script>alert(1)</script>",
            description="Check behind <b>the</b> portrait.",
        )

        assert "<script>" not in rendered
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in rendered
        assert "Butler's Secret" in mock_generator.campaign.json["mainPlotSteps"][1]["subsections"][0]["title"]

    def test_add_ai_subsection_parses_fenced_json_and_preserves_existing_subsections(
        self, mock_generator, sample_campaign
    ):
        campaign_with_existing = copy.deepcopy(sample_campaign)
        campaign_with_existing["mainPlotSteps"][2]["subsections"] = [
            {
                "title": "Descending the Stairs",
                "description": "Cold air rises from the stone spiral staircase.",
            }
        ]

        ai_payload = {
            "title": "The Ancestral Sarcophagi",
            "description": "Three marble lids slide open as the party approaches the vault.",
        }
        mock_generator.text_client.generate_text.return_value = (
            f"```json\n{json.dumps(ai_payload)}\n```"
        )

        rendered = mock_generator.add_plot_subsection(
            step_index=2,
            campaign_json=campaign_with_existing,
            mode="ai",
            prompt="Add an undead ambush around the family sarcophagi",
        )

        mock_generator.text_client.generate_text.assert_called_once()
        call_kwargs = mock_generator.text_client.generate_text.call_args.kwargs
        assert "The Crypt" in call_kwargs["prompt"]
        assert "Add an undead ambush around the family sarcophagi" in call_kwargs["prompt"]
        assert call_kwargs["schema"]["title"] == "PlotSubsection"

        subs = mock_generator.campaign.json["mainPlotSteps"][2]["subsections"]
        assert len(subs) == 2
        assert subs[0]["title"] == "Descending the Stairs"
        assert subs[1] == ai_payload
        assert "The Ancestral Sarcophagi" in rendered

    @pytest.mark.parametrize("bad_index", [-1, 3, 99, "0", True, None])
    def test_rejects_invalid_step_index(self, mock_generator, sample_campaign, bad_index):
        with pytest.raises(ValueError):
            mock_generator.add_plot_subsection(
                step_index=bad_index,
                campaign_json=sample_campaign,
                mode="manual",
                title="Valid",
                description="Valid",
            )

    def test_rejects_invalid_mode_and_blank_inputs(self, mock_generator, sample_campaign):
        with pytest.raises(ValueError, match="Unsupported subsection mode"):
            mock_generator.add_plot_subsection(
                step_index=0, campaign_json=sample_campaign, mode="invalid"
            )

        with pytest.raises(ValueError, match="title"):
            mock_generator.add_plot_subsection(
                step_index=0,
                campaign_json=sample_campaign,
                mode="manual",
                title="   ",
                description="Desc",
            )

        with pytest.raises(ValueError, match="description"):
            mock_generator.add_plot_subsection(
                step_index=0,
                campaign_json=sample_campaign,
                mode="manual",
                title="Title",
                description="",
            )

        with pytest.raises(ValueError, match="prompt"):
            mock_generator.add_plot_subsection(
                step_index=0,
                campaign_json=sample_campaign,
                mode="ai",
                prompt="   ",
            )


class TestMockSubsectionSimulation:
    """Verify FLASK_DEBUG=1 mock client handles AI subsection generation and subsection edits."""

    def test_mock_ai_subsection_end_to_end(self, monkeypatch, sample_campaign):
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from campaign_generator import CampaignGenerator

        generator = CampaignGenerator()
        rendered = generator.add_plot_subsection(
            step_index=1,
            campaign_json=sample_campaign,
            mode="ai",
            prompt="Add a haunted grand piano clue",
        )

        assert "The Foyer Ghost — Subsection (Mock AI)" in rendered
        assert "Add a haunted grand piano clue" in rendered
        assert len(generator.campaign.json["mainPlotSteps"][1]["subsections"]) == 1

    def test_mock_edit_mainplot_with_subsection_keyword_adds_subsection(
        self, monkeypatch, sample_campaign
    ):
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from campaign_generator import CampaignGenerator

        generator = CampaignGenerator()
        rendered = generator.edit_campaign_text(
            "Add a subsection about a secret ivy gate", "mainplot", sample_campaign
        )

        assert "New Plot Subsection (Mock Edit)" in rendered
        assert "Add a subsection about a secret ivy gate" in rendered
        assert len(generator.campaign.json["mainPlotSteps"][0]["subsections"]) == 1


class TestMainPlotSubsectionAPI:
    """Verify Flask POST /api/mainplot/subsection validation, session handling, and persistence."""

    @pytest.fixture
    def client(self, monkeypatch):
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from main import app

        app.testing = True
        with app.test_client() as test_client:
            yield test_client

    def test_invalid_json_returns_400(self, client):
        response = client.post(
            "/api/mainplot/subsection", data="not json", content_type="application/json"
        )
        assert response.status_code == 400
        assert "error" in response.get_json()

    @pytest.mark.parametrize(
        "payload",
        [
            {"mode": "manual", "title": "T", "description": "D"},
            {"stepIndex": -1, "mode": "manual", "title": "T", "description": "D"},
            {"stepIndex": "0", "mode": "manual", "title": "T", "description": "D"},
            {"stepIndex": True, "mode": "manual", "title": "T", "description": "D"},
            {"stepIndex": 0, "mode": "bad", "title": "T", "description": "D"},
            {"stepIndex": 0, "mode": "manual", "title": "  ", "description": "D"},
            {"stepIndex": 0, "mode": "manual", "title": "T", "description": ""},
            {"stepIndex": 0, "mode": "ai", "prompt": "   "},
        ],
    )
    def test_invalid_payloads_return_400(self, client, payload):
        response = client.post("/api/mainplot/subsection", json=payload)
        assert response.status_code == 400
        assert "error" in response.get_json()

    def test_missing_session_returns_404(self, client):
        response = client.post(
            "/api/mainplot/subsection",
            json={
                "stepIndex": 0,
                "mode": "manual",
                "title": "Gate Puzzle",
                "description": "Align the moon emblems.",
            },
        )
        assert response.status_code == 404
        assert "error" in response.get_json()

    def test_out_of_range_step_index_returns_400(self, client, tmp_path, sample_campaign):
        session_file = tmp_path / "campaign_oob.json"
        session_file.write_text(json.dumps(sample_campaign), encoding="utf-8")

        with client.session_transaction() as sess:
            sess["campaign.id"] = str(session_file)

        response = client.post(
            "/api/mainplot/subsection",
            json={
                "stepIndex": 10,
                "mode": "manual",
                "title": "Ghostly Echo",
                "description": "Should fail because only 3 steps exist.",
            },
        )
        assert response.status_code == 400
        assert "out of range" in response.get_json()["error"].lower()

    def test_manual_and_ai_subsections_persist_sequentially(
        self, client, tmp_path, sample_campaign
    ):
        session_file = tmp_path / "campaign_subs.json"
        session_file.write_text(json.dumps(sample_campaign), encoding="utf-8")

        with client.session_transaction() as sess:
            sess["campaign.id"] = str(session_file)

        # 1. Add manual subsection to step 0
        resp1 = client.post(
            "/api/mainplot/subsection",
            json={
                "stepIndex": 0,
                "mode": "manual",
                "title": "The Rusted Lock",
                "description": "DC 12 Thieves' Tools check opens the side gate quietly.",
            },
        )
        assert resp1.status_code == 200
        html1 = resp1.get_data(as_text=True)
        assert '<div id="mainplot" class="section">' in html1
        assert "The Rusted Lock" in html1

        # 2. Add AI subsection to step 0 (using FLASK_DEBUG=1 mock client)
        resp2 = client.post(
            "/api/mainplot/subsection",
            json={
                "stepIndex": 0,
                "mode": "ai",
                "prompt": "Add a thorny vine ambush inside the maze",
            },
        )
        assert resp2.status_code == 200
        html2 = resp2.get_data(as_text=True)
        assert "The Rusted Lock" in html2
        assert "Add a thorny vine ambush inside the maze" in html2

        persisted = json.loads(session_file.read_text(encoding="utf-8"))
        step0_subs = persisted["mainPlotSteps"][0]["subsections"]
        assert len(step0_subs) == 2
        assert step0_subs[0]["title"] == "The Rusted Lock"
        assert "Add a thorny vine ambush inside the maze" in step0_subs[1]["description"]


class TestMainPlotEntryEditMarkup:
    """Verify Edit buttons on individual steps/subsections and #editPlotItemModal wiring."""

    def test_main_plot_renders_edit_buttons_for_steps_and_subsections(
        self, jinja_env, sample_campaign
    ):
        campaign_with_subs = copy.deepcopy(sample_campaign)
        campaign_with_subs["mainPlotSteps"][0]["subsections"] = [
            {"title": "Iron Gate Puzzle", "description": "Match the rusted crests."}
        ]

        rendered = jinja_env.get_template("main_plot.html").render(campaign_with_subs)

        assert 'class="edit-plot-item-btn" data-step-index="0"' in rendered
        assert "Edit Step" in rendered
        assert (
            'class="edit-plot-item-btn edit-subsection-btn" data-step-index="0" '
            'data-subsection-index="0"'
        ) in rendered
        assert 'class="plot-step-description"' in rendered
        assert 'class="plot-subsection-description"' in rendered

    def test_plot_descriptions_use_div_containers_to_avoid_nested_p_truncation(
        self, jinja_env, sample_campaign
    ):
        import html as html_lib

        campaign_with_html_subs = copy.deepcopy(sample_campaign)
        campaign_with_html_subs["mainPlotSteps"][0]["description"] = "<p>Step paragraph text.</p>"
        campaign_with_html_subs["mainPlotSteps"][0]["subsections"] = [
            {
                "title": "Iron Gate Puzzle",
                "description": "<p>Match the rusted crests.</p>",
            }
        ]

        rendered = html_lib.unescape(
            jinja_env.get_template("main_plot.html").render(campaign_with_html_subs)
        )

        assert '<div class="plot-step-description"><p>Step paragraph text.</p></div>' in rendered
        assert (
            '<div class="plot-subsection-description"><p>Match the rusted crests.</p></div>'
            in rendered
        )
        assert '<p class="plot-step-description">' not in rendered
        assert '<p class="plot-subsection-description">' not in rendered

    def test_modal_and_js_include_plot_item_edit_controls(self, jinja_env, sample_campaign):
        modal_html = jinja_env.get_template("modal.html").render()
        assert 'id="editPlotItemModal"' in modal_html
        assert 'id="editPlotItemForm"' in modal_html
        assert 'id="editPlotStepIndex"' in modal_html
        assert 'id="editPlotSubsectionIndex"' in modal_html
        assert 'id="editPlotMode"' in modal_html
        assert 'id="editPlotTitle"' in modal_html
        assert 'id="editPlotDescription"' in modal_html
        assert 'id="editPlotPrompt"' in modal_html

        rendered_js = jinja_env.get_template("campaign_javascript.js").render(sample_campaign)
        assert 'subsectionModal.querySelectorAll(".mode-tab")' in rendered_js
        assert 'closest(".edit-plot-item-btn")' in rendered_js
        assert 'fetch("/api/mainplot/edit-item"' in rendered_js


class TestCampaignGeneratorEditPlotEntry:
    """Unit tests for CampaignGenerator.edit_plot_entry (steps and subsections, manual and AI)."""

    @pytest.fixture
    def mock_generator(self, monkeypatch):
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from campaign_generator import CampaignGenerator

        gen = CampaignGenerator()
        gen.text_client = MagicMock()
        gen.image_client = MagicMock()
        return gen

    def test_manual_edit_plot_step_preserves_existing_subsections_and_other_steps(
        self, mock_generator, sample_campaign
    ):
        campaign = copy.deepcopy(sample_campaign)
        campaign["mainPlotSteps"][0]["subsections"] = [
            {"title": "Hidden Lever", "description": "Concealed behind the gargoyle."}
        ]

        rendered = mock_generator.edit_plot_entry(
            step_index=0,
            campaign_json=campaign,
            subsection_index=None,
            mode="manual",
            title="Storming the Iron Gates",
            description="The party braves the fog-choked courtyard and thorns.",
        )

        mock_generator.text_client.generate_text.assert_not_called()
        step0 = mock_generator.campaign.json["mainPlotSteps"][0]
        assert step0["title"] == "Storming the Iron Gates"
        assert step0["description"] == "The party braves the fog-choked courtyard and thorns."
        assert step0["subsections"] == [
            {"title": "Hidden Lever", "description": "Concealed behind the gargoyle."}
        ]
        assert mock_generator.campaign.json["mainPlotSteps"][1] == campaign["mainPlotSteps"][1]
        assert "Storming the Iron Gates" in rendered
        assert "Hidden Lever" in rendered

    def test_manual_edit_subsection_updates_only_target_subsection_and_sanitizes_html(
        self, mock_generator, sample_campaign
    ):
        campaign = copy.deepcopy(sample_campaign)
        campaign["mainPlotSteps"][1]["subsections"] = [
            {"title": "First Sub", "description": "Original first."},
            {"title": "Second Sub", "description": "Original second."},
        ]

        rendered = mock_generator.edit_plot_entry(
            step_index=1,
            campaign_json=campaign,
            subsection_index=1,
            mode="manual",
            title="Butler's <script>alert(1)</script> Challenge",
            description="A ghostly duel beneath the chandelier.",
        )

        subs = mock_generator.campaign.json["mainPlotSteps"][1]["subsections"]
        assert subs[0] == {"title": "First Sub", "description": "Original first."}
        assert subs[1]["description"] == "A ghostly duel beneath the chandelier."
        assert "<script>" not in rendered
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in rendered
        assert mock_generator.campaign.json["mainPlotSteps"][1]["title"] == "The Foyer Ghost"

    def test_ai_edit_step_and_subsection_parse_fenced_json_and_preserve_siblings(
        self, mock_generator, sample_campaign
    ):
        campaign = copy.deepcopy(sample_campaign)
        campaign["mainPlotSteps"][2]["subsections"] = [
            {"title": "Stone Stairs", "description": "Slippery moss covers the steps."}
        ]

        # 1. AI edit of parent step
        mock_generator.text_client.generate_text.return_value = (
            '```json\n{"title": "The Flooded Crypt", '
            '"description": "Waist-deep black water hides skeletal guardians."}\n```'
        )
        rendered_step = mock_generator.edit_plot_entry(
            step_index=2,
            campaign_json=campaign,
            subsection_index=None,
            mode="ai",
            prompt="Flood the crypt to raise the danger",
        )
        assert "The Flooded Crypt" in rendered_step
        assert mock_generator.campaign.json["mainPlotSteps"][2]["subsections"] == [
            {"title": "Stone Stairs", "description": "Slippery moss covers the steps."}
        ]

        # 2. AI edit of subsection
        mock_generator.text_client.generate_text.return_value = json.dumps(
            {
                "title": "Submerged Spiral Stairs",
                "description": "Every step requires a DC 12 Acrobatics check.",
            }
        )
        rendered_sub = mock_generator.edit_plot_entry(
            step_index=2,
            campaign_json=mock_generator.campaign.json,
            subsection_index=0,
            mode="ai",
            prompt="Make the stairs flooded and slippery",
        )
        assert "Submerged Spiral Stairs" in rendered_sub
        assert mock_generator.campaign.json["mainPlotSteps"][2]["title"] == "The Flooded Crypt"
        assert (
            mock_generator.campaign.json["mainPlotSteps"][2]["subsections"][0]["title"]
            == "Submerged Spiral Stairs"
        )

    @pytest.mark.parametrize("bad_sub", [-1, 1, "0", True])
    def test_rejects_invalid_subsection_index(self, mock_generator, sample_campaign, bad_sub):
        campaign = copy.deepcopy(sample_campaign)
        campaign["mainPlotSteps"][0]["subsections"] = [
            {"title": "Only Sub", "description": "One entry."}
        ]
        with pytest.raises(ValueError):
            mock_generator.edit_plot_entry(
                step_index=0,
                campaign_json=campaign,
                subsection_index=bad_sub,
                mode="manual",
                title="Updated",
                description="Updated desc",
            )


class TestMainPlotEditItemAPI:
    """Verify Flask POST /api/mainplot/edit-item validation, AI mock edits, and persistence."""

    @pytest.fixture
    def client(self, monkeypatch):
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from main import app

        app.testing = True
        with app.test_client() as test_client:
            yield test_client

    @pytest.mark.parametrize(
        "payload",
        [
            {"mode": "manual", "title": "T", "description": "D"},
            {"stepIndex": -1, "mode": "manual", "title": "T", "description": "D"},
            {"stepIndex": 0, "subsectionIndex": -1, "mode": "manual", "title": "T", "description": "D"},
            {"stepIndex": 0, "subsectionIndex": True, "mode": "manual", "title": "T", "description": "D"},
            {"stepIndex": 0, "subsectionIndex": "0", "mode": "manual", "title": "T", "description": "D"},
            {"stepIndex": 0, "mode": "unknown", "title": "T", "description": "D"},
            {"stepIndex": 0, "mode": "manual", "title": "  ", "description": "D"},
            {"stepIndex": 0, "mode": "manual", "title": "T", "description": ""},
            {"stepIndex": 0, "mode": "ai", "prompt": "   "},
        ],
    )
    def test_invalid_payloads_return_400(self, client, payload):
        response = client.post("/api/mainplot/edit-item", json=payload)
        assert response.status_code == 400
        assert "error" in response.get_json()

    def test_missing_session_returns_404(self, client):
        response = client.post(
            "/api/mainplot/edit-item",
            json={"stepIndex": 0, "mode": "manual", "title": "New", "description": "Desc"},
        )
        assert response.status_code == 404
        assert "error" in response.get_json()

    def test_step_and_subsection_edits_persist_across_manual_and_ai_modes(
        self, client, tmp_path, sample_campaign
    ):
        campaign = copy.deepcopy(sample_campaign)
        campaign["mainPlotSteps"][0]["subsections"] = [
            {"title": "Garden Statue", "description": "A weeping stone angel."}
        ]
        session_file = tmp_path / "campaign_edit_items.json"
        session_file.write_text(json.dumps(campaign), encoding="utf-8")

        with client.session_transaction() as sess:
            sess["campaign.id"] = str(session_file)

        # 1. Manual edit of step 0
        resp1 = client.post(
            "/api/mainplot/edit-item",
            json={
                "stepIndex": 0,
                "subsectionIndex": None,
                "mode": "manual",
                "title": "Breaking Through the Iron Gates",
                "description": "The rusted hinges shriek as thunder rolls overhead.",
            },
        )
        assert resp1.status_code == 200
        assert "Breaking Through the Iron Gates" in resp1.get_data(as_text=True)

        # 2. AI edit of subsection 0 under step 0 (using FLASK_DEBUG=1 mock client)
        resp2 = client.post(
            "/api/mainplot/edit-item",
            json={
                "stepIndex": 0,
                "subsectionIndex": 0,
                "mode": "ai",
                "prompt": "Make the statue whisper a cryptic warning",
            },
        )
        assert resp2.status_code == 200
        html2 = resp2.get_data(as_text=True)
        assert "Breaking Through the Iron Gates" in html2
        assert "Garden Statue (Mock AI Edit)" in html2
        assert "Make the statue whisper a cryptic warning" in html2

        persisted = json.loads(session_file.read_text(encoding="utf-8"))
        assert persisted["mainPlotSteps"][0]["title"] == "Breaking Through the Iron Gates"
        assert (
            persisted["mainPlotSteps"][0]["subsections"][0]["title"]
            == "Garden Statue (Mock AI Edit)"
        )
        assert (
            "Make the statue whisper a cryptic warning"
            in persisted["mainPlotSteps"][0]["subsections"][0]["description"]
        )


class TestApiErrorResilience:
    """Verify /api/ routes return clean JSON errors (not 500.html) and GeminiTextClient retries 503s."""

    def test_api_503_returns_json_instead_of_html_error_page(
        self, monkeypatch, tmp_path, sample_campaign
    ):
        from unittest.mock import patch
        from google.genai import errors as genai_errors
        from main import app

        monkeypatch.setenv("FLASK_DEBUG", "1")
        session_file = tmp_path / "campaign_503.json"
        session_file.write_text(json.dumps(sample_campaign), encoding="utf-8")

        app.testing = False
        app.config["PROPAGATE_EXCEPTIONS"] = False
        try:
            with app.test_client() as client:
                with client.session_transaction() as sess:
                    sess["campaign.id"] = str(session_file)

                err = genai_errors.ServerError(
                    503,
                    {
                        "error": {
                            "code": 503,
                            "message": "This model is currently experiencing high demand.",
                            "status": "UNAVAILABLE",
                        }
                    },
                )
                with patch(
                    "campaign_generator.MockTextClient.generate_text", side_effect=err
                ):
                    resp = client.post(
                        "/api/edit/campaign",
                        json={"elementID": "mainplot", "prompt": "Add a twist"},
                    )

            assert resp.status_code == 503
            assert resp.is_json
            body = resp.get_json()
            assert "high demand" in body["error"].lower()
            assert "<!DOCTYPE html>" not in resp.get_data(as_text=True)
        finally:
            app.testing = True

    def test_gemini_client_retries_transient_503_and_recovers(self, monkeypatch):
        from unittest.mock import MagicMock, patch
        from google.genai import errors as genai_errors
        from gemini_text_client import GeminiTextClient

        monkeypatch.setenv("GEMINI_API_KEY", "test-key")
        with patch("gemini_text_client.genai.Client") as mock_client_cls:
            mock_models = MagicMock()
            mock_client_cls.return_value.models = mock_models

            transient_err = genai_errors.ServerError(
                503,
                {"error": {"code": 503, "message": "high demand", "status": "UNAVAILABLE"}},
            )
            ok_resp = MagicMock(text='{"title": "OK", "description": "Recovered"}')
            mock_models.generate_content.side_effect = [transient_err, ok_resp]

            client = GeminiTextClient()
            with patch("gemini_text_client.time.sleep") as mock_sleep:
                result = client.generate_text("prompt", {"type": "object"})

            assert result == '{"title": "OK", "description": "Recovered"}'
            assert mock_models.generate_content.call_count == 2
            mock_sleep.assert_called_once()
