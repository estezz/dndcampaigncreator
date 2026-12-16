"""Unit tests for Campaign PDF download (active session and saved campaigns)."""

import json
from pathlib import Path

import pytest
from jinja2 import Environment, FileSystemLoader, select_autoescape


RESOURCES_PATH = (Path(__file__).parent / ".." / "resources" / "campaign.json").resolve()
TEMPLATES_PATH = (Path(__file__).parent / ".." / ".." / "src" / "templates").resolve()


@pytest.fixture
def sample_campaign():
    """Load a fresh copy of the sample campaign JSON."""
    return json.loads(RESOURCES_PATH.read_text(encoding="utf-8"))


class TestPdfGenerationAndEndpoints:
    """Verify PDF rendering, filename sanitization, UI buttons, and download routes."""

    def test_safe_pdf_filename_sanitizes_titles(self):
        from campaign_generator import safe_pdf_filename

        assert safe_pdf_filename("The Curse of Blackwood Manor") == "The_Curse_of_Blackwood_Manor.pdf"
        assert safe_pdf_filename("../../evil/title?!") == "evil_title.pdf"
        assert safe_pdf_filename("   ") == "campaign.pdf"
        assert safe_pdf_filename(None) == "campaign.pdf"

    def test_render_campaign_pdf_produces_valid_pdf_bytes(self, sample_campaign):
        from campaign_generator import CampaignGenerator

        pdf_bytes = CampaignGenerator.render_campaign_pdf(
            sample_campaign, fetch_remote_images=False
        )
        assert isinstance(pdf_bytes, bytes)
        assert pdf_bytes.startswith(b"%PDF-")
        assert len(pdf_bytes) > 5000

    def test_each_character_sheet_renders_on_its_own_pdf_page(self, sample_campaign):
        import copy
        import html as html_lib
        import weasyprint
        from campaign_generator import CampaignGenerator

        base_pc = sample_campaign["playerCharacters"][0]
        pc_names = ["Garret Ironheart", "Lyra Moonwhisper", "Vespera Vane"]
        sample_campaign["playerCharacters"] = []
        for name in pc_names:
            pc = copy.deepcopy(base_pc)
            pc["name"] = name
            sample_campaign["playerCharacters"].append(pc)

        env = Environment(
            loader=FileSystemLoader(TEMPLATES_PATH),
            autoescape=select_autoescape(["html", "js", "j2"]),
        )
        rendered = html_lib.unescape(
            env.get_template("campaign_pdf_template.html").render(sample_campaign)
        )
        doc = weasyprint.HTML(
            string=rendered,
            base_url=str(CampaignGenerator.base_path / "web"),
            url_fetcher=weasyprint.URLFetcher(
                timeout=5, allowed_protocols=("data", "file"), fail_on_errors=False
            ),
        ).render()

        page_texts = []
        for page in doc.pages:
            chunks = []

            def walk(box):
                if hasattr(box, "text") and box.text:
                    chunks.append(box.text.strip())
                for child in getattr(box, "children", []):
                    walk(child)

            walk(page._page_box)
            page_texts.append(" ".join(c for c in chunks if c))

        pc_pages = {}
        for name in pc_names:
            matching_pages = [idx for idx, text in enumerate(page_texts) if name in text]
            assert len(matching_pages) == 1, f"{name} should appear on exactly 1 page, got {matching_pages}"
            pc_pages[name] = matching_pages[0]

        # Every character sheet must be on a distinct page and separate from section 10
        assert len(set(pc_pages.values())) == len(pc_names)
        for page_idx in pc_pages.values():
            assert "10. Magic Items" not in page_texts[page_idx]

    def test_templates_and_js_include_pdf_download_controls(self, sample_campaign):
        env = Environment(
            loader=FileSystemLoader(TEMPLATES_PATH),
            autoescape=select_autoescape(["html", "js"]),
        )
        rendered = env.get_template("main_campaign_template.html").render(sample_campaign)
        assert 'id="download-pdf-button"' in rendered
        assert "Download as PDF" in rendered
        assert 'fetch("/api/campaign/download/pdf"' in rendered
        assert 'id="pdf-progress-overlay"' in rendered
        assert "Binding the Campaign Tome" in rendered
        assert "Unrolling the Ancient Parchment" in rendered
        assert "Sealing the Dragon's Wax" in rendered

        # Exported PDF template must NOT render the interactive progress overlay
        pdf_rendered = env.get_template("campaign_pdf_template.html").render(sample_campaign)
        assert 'id="pdf-progress-overlay"' not in pdf_rendered

    def test_workspace_includes_dnd_pdf_progress_screen(self):
        web_dir = (Path(__file__).parent / ".." / ".." / "src" / "web").resolve()
        index_html = (web_dir / "index.html").read_text(encoding="utf-8")
        main_js = (web_dir / "main.js").read_text(encoding="utf-8")

        assert 'id="pdf-progress-overlay"' in index_html
        assert "Binding the Campaign Tome" in index_html
        assert "Illuminating Maps &amp; Portraits" in index_html
        assert "Inscribing Character Grimoires" in index_html
        assert "downloadCampaignPdfWithProgress" in main_js
        assert "storyPanePdfLink.addEventListener('click'" in main_js

    def test_api_download_active_and_saved_campaign_pdfs(self, monkeypatch, tmp_path, sample_campaign):
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from main import app

        prev_dir = app.config.get("CAMPAIGNS_DIR")
        prev_fetch = app.config.get("PDF_FETCH_REMOTE_IMAGES", True)
        app.config["CAMPAIGNS_DIR"] = str(tmp_path)
        app.config["PDF_FETCH_REMOTE_IMAGES"] = False
        app.testing = True

        saved_path = tmp_path / "campaign_pdf_test.json"
        saved_path.write_text(json.dumps(sample_campaign), encoding="utf-8")

        try:
            with app.test_client() as client:
                # Active session missing -> 404
                assert client.get("/api/campaign/download/pdf").status_code == 404
                # Unknown or traversal campaign ID -> 404
                assert client.get("/campaigns/does_not_exist/pdf").status_code == 404
                assert client.get("/campaigns/bad.json/pdf").status_code == 404

                # Direct saved campaign PDF download
                saved_resp = client.get("/campaigns/campaign_pdf_test/pdf")
                assert saved_resp.status_code == 200
                assert saved_resp.content_type == "application/pdf"
                assert (
                    'filename="The_Curse_of_Blackwood_Manor.pdf"'
                    in saved_resp.headers["Content-Disposition"]
                )
                assert saved_resp.data.startswith(b"%PDF-")

                # Active session PDF download
                with client.session_transaction() as sess:
                    sess["campaign.id"] = str(saved_path)

                active_resp = client.get("/api/campaign/download/pdf")
                assert active_resp.status_code == 200
                assert active_resp.content_type == "application/pdf"
                assert (
                    'filename="The_Curse_of_Blackwood_Manor.pdf"'
                    in active_resp.headers["Content-Disposition"]
                )
                assert active_resp.data.startswith(b"%PDF-")
        finally:
            app.config["CAMPAIGNS_DIR"] = prev_dir
            app.config["PDF_FETCH_REMOTE_IMAGES"] = prev_fetch
