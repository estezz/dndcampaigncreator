"""Unit tests for adding and removing maps and images on Main Plot Steps."""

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


class TestPlotMediaSchemaAndMarkup:
    """Verify PlotStepMedia schema, template rendering, modal controls, and JS routes."""

    def test_plot_step_media_schema_defaults_and_json_schema(self):
        from campaign import CampaignSchema, PlotStep, PlotStepMedia

        step = PlotStep(title="The Crypt", description="Descend below.")
        assert step.media == []

        step_with_map = PlotStep(
            title="The Crypt",
            description="Descend below.",
            media=[
                PlotStepMedia(
                    kind="map",
                    title="Crypt Battle Map",
                    url="https://cdn.example.com/crypt_map.jpg",
                    description="Grid map of the flooded crypt.",
                    prompt="Top-down crypt battle map",
                )
            ],
        )
        assert step_with_map.media[0].kind == "map"

        schema = CampaignSchema.model_json_schema()
        assert "PlotStepMedia" in schema["$defs"]
        assert "media" in schema["$defs"]["PlotStep"]["properties"]

    def test_main_plot_renders_add_media_buttons_and_media_cards(
        self, jinja_env, sample_campaign
    ):
        campaign = copy.deepcopy(sample_campaign)
        campaign["mainPlotSteps"][0]["media"] = [
            {
                "kind": "map",
                "title": "Hedge Maze Battle Map",
                "url": "https://cdn.example.com/maze_map.jpg",
                "description": "Top-down layout of the trapped garden maze.",
                "prompt": "Top-down garden maze battle map",
            },
            {
                "kind": "image",
                "title": "Rusted Manor Gates",
                "url": "https://cdn.example.com/gates_scene.jpg",
                "description": "Mist curls through thorny iron bars.",
                "prompt": "Gothic manor gates in fog",
            },
        ]

        rendered = jinja_env.get_template("main_plot.html").render(campaign)
        assert 'class="add-plot-media-btn"' in rendered
        assert "+ Add Map / Image" in rendered
        assert 'class="plot-media-gallery"' in rendered
        assert 'class="plot-media-card plot-media-map"' in rendered
        assert 'class="plot-media-card plot-media-image"' in rendered
        assert "Hedge Maze Battle Map" in rendered
        assert "https://cdn.example.com/maze_map.jpg" in rendered
        assert "Rusted Manor Gates" in rendered
        assert 'class="remove-plot-media-btn"' in rendered

    def test_modal_and_js_include_plot_media_controls(self, jinja_env, sample_campaign):
        modal_html = jinja_env.get_template("modal.html").render()
        assert 'id="plotMediaModal"' in modal_html
        assert 'id="plotMediaForm"' in modal_html
        assert 'data-plot-media-kind="map"' in modal_html
        assert 'data-plot-media-kind="image"' in modal_html
        assert 'data-plot-media-mode="ai"' in modal_html
        assert 'data-plot-media-mode="url"' in modal_html

        js = jinja_env.get_template("campaign_javascript.js").render(sample_campaign)
        assert 'closest(".add-plot-media-btn")' in js
        assert 'closest(".remove-plot-media-btn")' in js
        assert 'fetch("/api/mainplot/media"' in js


class TestCampaignGeneratorPlotMedia:
    """Unit tests for add_plot_media, remove_plot_media, and image preservation."""

    @pytest.fixture
    def mock_generator(self, monkeypatch):
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from campaign_generator import CampaignGenerator

        gen = CampaignGenerator()
        gen.image_client = MagicMock()
        gen.text_client = MagicMock()
        return gen

    def test_add_ai_battle_map_enriches_prompt_and_renders(
        self, mock_generator, sample_campaign
    ):
        mock_generator.image_client.generate_images.side_effect = lambda prompts: {
            prompts[0]["prompt"]: "https://cdn.example.com/generated_map.jpg"
        }

        rendered = mock_generator.add_plot_media(
            step_index=2,
            campaign_json=sample_campaign,
            kind="map",
            mode="ai",
            title="Crypt Battle Map",
            description="5-foot grid crypt encounter.",
            prompt="Flooded underground stone crypt with pillars",
        )

        called = mock_generator.image_client.generate_images.call_args[0][0]
        assert len(called) == 1
        assert "top-down battle map" in called[0]["prompt"].lower()
        assert "Flooded underground stone crypt with pillars" in called[0]["prompt"]

        media = mock_generator.campaign.json["mainPlotSteps"][2]["media"]
        assert len(media) == 1
        assert media[0]["kind"] == "map"
        assert media[0]["url"] == "https://cdn.example.com/generated_map.jpg"
        assert "https://cdn.example.com/generated_map.jpg" in rendered
        assert "Crypt Battle Map" in rendered

    def test_add_url_image_skips_image_client_and_blocks_unsafe_schemes(
        self, mock_generator, sample_campaign
    ):
        rendered = mock_generator.add_plot_media(
            step_index=0,
            campaign_json=sample_campaign,
            kind="image",
            mode="url",
            title="Foggy Courtyard",
            description="Custom DM art.",
            url="https://example.org/courtyard.png",
        )

        mock_generator.image_client.generate_images.assert_not_called()
        assert "https://example.org/courtyard.png" in rendered
        assert mock_generator.campaign.json["mainPlotSteps"][0]["media"][0]["kind"] == "image"

        for bad_url in ("javascript:alert(1)", "data:text/html,<script>x</script>", "//evil.com/x.png"):
            with pytest.raises(ValueError, match="http://"):
                mock_generator.add_plot_media(
                    step_index=0,
                    campaign_json=sample_campaign,
                    kind="image",
                    mode="url",
                    url=bad_url,
                )

    def test_remove_plot_media_removes_only_selected_item(self, sample_campaign):
        from campaign_generator import CampaignGenerator

        campaign = copy.deepcopy(sample_campaign)
        campaign["mainPlotSteps"][1]["media"] = [
            {"kind": "map", "title": "Keep Map", "url": "https://example.com/1.png", "description": "", "prompt": ""},
            {"kind": "image", "title": "Delete Image", "url": "https://example.com/2.png", "description": "", "prompt": ""},
        ]

        updated, rendered = CampaignGenerator.remove_plot_media(
            step_index=1, media_index=1, campaign_json=campaign
        )

        assert len(updated["mainPlotSteps"][1]["media"]) == 1
        assert updated["mainPlotSteps"][1]["media"][0]["title"] == "Keep Map"
        assert "Keep Map" in rendered
        assert "Delete Image" not in rendered

    def test_existing_plot_media_urls_preserved_during_section_edit(
        self, mock_generator, sample_campaign
    ):
        campaign = copy.deepcopy(sample_campaign)
        campaign["mainPlotSteps"][0]["media"] = [
            {
                "kind": "map",
                "title": "Maze Map",
                "url": "https://cdn.example.com/preserved_maze.jpg",
                "description": "Maze layout.",
                "prompt": "Top-down hedge maze battle map",
            }
        ]

        ai_response = copy.deepcopy(campaign)
        ai_response["mainPlotSteps"][0]["description"] = "Updated maze description."
        ai_response["mainPlotSteps"][0]["media"][0]["url"] = ""
        mock_generator.text_client.generate_text.return_value = json.dumps(ai_response)

        rendered = mock_generator.edit_campaign_text(
            "Tighten step 1 wording", "mainplot", campaign
        )

        mock_generator.image_client.generate_images.assert_not_called()
        assert (
            mock_generator.campaign.json["mainPlotSteps"][0]["media"][0]["url"]
            == "https://cdn.example.com/preserved_maze.jpg"
        )
        assert "https://cdn.example.com/preserved_maze.jpg" in rendered


class TestPlotMediaAPI:
    """Verify POST and DELETE /api/mainplot/media endpoints and persistence."""

    @pytest.fixture
    def client(self, monkeypatch):
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from main import app

        app.testing = True
        with app.test_client() as test_client:
            yield test_client

    def test_validation_and_missing_session(self, client):
        assert client.post("/api/mainplot/media", json={}).status_code == 400
        assert (
            client.post(
                "/api/mainplot/media",
                json={"stepIndex": 0, "kind": "video", "mode": "ai", "prompt": "x"},
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/api/mainplot/media",
                json={"stepIndex": 0, "kind": "map", "mode": "ai", "prompt": "   "},
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/api/mainplot/media",
                json={"stepIndex": 0, "kind": "map", "mode": "ai", "prompt": "Cave map"},
            ).status_code
            == 404
        )
        assert (
            client.delete(
                "/api/mainplot/media", json={"stepIndex": 0, "mediaIndex": 0}
            ).status_code
            == 404
        )

    def test_add_ai_map_url_image_and_delete_persist(self, client, tmp_path, sample_campaign):
        session_file = tmp_path / "campaign_plot_media.json"
        session_file.write_text(json.dumps(sample_campaign), encoding="utf-8")

        with client.session_transaction() as sess:
            sess["campaign.id"] = str(session_file)

        # 1. Add AI battle map
        r1 = client.post(
            "/api/mainplot/media",
            json={
                "stepIndex": 0,
                "kind": "map",
                "mode": "ai",
                "title": "Garden Maze Map",
                "prompt": "Overgrown hedge maze with stone fountain",
            },
        )
        assert r1.status_code == 200
        assert "Garden Maze Map" in r1.get_data(as_text=True)

        # 2. Add URL scene image
        r2 = client.post(
            "/api/mainplot/media",
            json={
                "stepIndex": 0,
                "kind": "image",
                "mode": "url",
                "title": "Iron Gates",
                "url": "https://example.com/iron_gates.jpg",
                "description": "Entrance to the estate.",
            },
        )
        assert r2.status_code == 200
        html2 = r2.get_data(as_text=True)
        assert "Garden Maze Map" in html2
        assert "https://example.com/iron_gates.jpg" in html2

        persisted = json.loads(session_file.read_text(encoding="utf-8"))
        assert len(persisted["mainPlotSteps"][0]["media"]) == 2

        # 3. Remove the first media item
        r3 = client.delete(
            "/api/mainplot/media",
            json={"stepIndex": 0, "mediaIndex": 0},
        )
        assert r3.status_code == 200
        html3 = r3.get_data(as_text=True)
        assert "Garden Maze Map" not in html3
        assert "https://example.com/iron_gates.jpg" in html3

        persisted_after = json.loads(session_file.read_text(encoding="utf-8"))
        assert len(persisted_after["mainPlotSteps"][0]["media"]) == 1
        assert persisted_after["mainPlotSteps"][0]["media"][0]["title"] == "Iron Gates"
