"""Unit tests for saving, listing, opening, editing, and deleting previous campaigns."""

import copy
import json
import os
from pathlib import Path

import pytest


RESOURCES_PATH = (Path(__file__).parent / ".." / "resources" / "campaign.json").resolve()


@pytest.fixture
def sample_campaign():
    """Load a fresh copy of the sample campaign JSON."""
    return json.loads(RESOURCES_PATH.read_text(encoding="utf-8"))


@pytest.fixture
def client(monkeypatch, tmp_path):
    """Return a Flask test client isolated to a temporary campaigns directory."""
    monkeypatch.setenv("FLASK_DEBUG", "1")
    from main import app

    previous_dir = app.config.get("CAMPAIGNS_DIR")
    app.config["CAMPAIGNS_DIR"] = str(tmp_path)
    app.testing = True
    try:
        with app.test_client() as test_client:
            yield test_client, tmp_path
    finally:
        app.config["CAMPAIGNS_DIR"] = previous_dir


class TestSavedCampaignsPersistence:
    """Verify legacy migration, listing, opening, editing, and deleting saved campaigns."""

    def test_migrate_legacy_campaigns_moves_without_overwriting(self, tmp_path, sample_campaign):
        from main import migrate_legacy_campaigns

        legacy_dir = tmp_path / "logs"
        saved_dir = tmp_path / "saved_campaigns"
        legacy_dir.mkdir()
        saved_dir.mkdir()

        legacy_file = legacy_dir / "campaign_abc123.json"
        legacy_file.write_text(json.dumps(sample_campaign), encoding="utf-8")
        # Non-campaign file should remain untouched
        (legacy_dir / "dnd.log").write_text("log line", encoding="utf-8")

        migrate_legacy_campaigns(str(legacy_dir), str(saved_dir))

        assert not legacy_file.exists()
        assert (saved_dir / "campaign_abc123" / "campaign.json").is_file()
        assert (saved_dir / "campaign_abc123" / "images").is_dir()
        assert (legacy_dir / "dnd.log").is_file()

    def test_list_campaigns_returns_sorted_metadata_and_skips_corrupt_files(
        self, client, sample_campaign
    ):
        test_client, saved_dir = client

        older = copy.deepcopy(sample_campaign)
        older["title"] = "Older Adventure"
        older_path = saved_dir / "campaign_older.json"
        older_path.write_text(json.dumps(older), encoding="utf-8")
        os.utime(older_path, (1_700_000_000, 1_700_000_000))

        newer = copy.deepcopy(sample_campaign)
        newer["title"] = "Newer Adventure"
        newer_path = saved_dir / "campaign_newer.json"
        newer_path.write_text(json.dumps(newer), encoding="utf-8")
        os.utime(newer_path, (1_800_000_000, 1_800_000_000))

        # Corrupt JSON should be ignored without failing the endpoint
        (saved_dir / "campaign_broken.json").write_text("{not valid json", encoding="utf-8")

        resp = test_client.get("/api/campaigns")
        assert resp.status_code == 200
        campaigns = resp.get_json()["campaigns"]

        assert [c["id"] for c in campaigns] == ["campaign_newer", "campaign_older"]
        assert campaigns[0]["title"] == "Newer Adventure"
        assert campaigns[0]["setting"] == "Gothic Horror / Dark Fantasy"
        assert campaigns[0]["partySize"] == 4
        assert campaigns[0]["characterLevel"] == 3
        assert campaigns[0]["stepCount"] == 3

    def test_open_saved_campaign_renders_html_and_binds_session_for_edits(
        self, client, sample_campaign
    ):
        test_client, saved_dir = client

        saved_path = saved_dir / "campaign_resume_1.json"
        saved_path.write_text(json.dumps(sample_campaign), encoding="utf-8")

        # Open saved campaign
        open_resp = test_client.get("/campaigns/campaign_resume_1")
        assert open_resp.status_code == 200
        open_html = open_resp.get_data(as_text=True)
        assert "The Curse of Blackwood Manor" in open_html
        assert 'id="back-to-campaigns-btn"' in open_html
        assert 'href="/"' in open_html

        # Edit a step on the opened campaign (relies on session["campaign.id"] bound by open)
        edit_resp = test_client.post(
            "/api/mainplot/edit-item",
            json={
                "stepIndex": 0,
                "subsectionIndex": None,
                "mode": "manual",
                "title": "Reopened & Edited Step",
                "description": "Updated after reopening the saved campaign.",
            },
        )
        assert edit_resp.status_code == 200
        assert "Reopened &amp; Edited Step" in edit_resp.get_data(as_text=True) or (
            "Reopened & Edited Step" in edit_resp.get_data(as_text=True)
        )

        # Re-open from URL to verify persisted state is rendered
        reopen_resp = test_client.get("/campaigns/campaign_resume_1")
        assert reopen_resp.status_code == 200
        reopen_html = reopen_resp.get_data(as_text=True)
        assert "Reopened & Edited Step" in reopen_html
        assert "Updated after reopening the saved campaign." in reopen_html

    @pytest.mark.parametrize("bad_id", ["does_not_exist", "../secret", "campaign.json", "bad/id"])
    def test_open_and_delete_reject_invalid_or_missing_ids(self, client, bad_id):
        test_client, _ = client
        assert test_client.get(f"/campaigns/{bad_id}").status_code == 404
        assert test_client.delete(f"/api/campaigns/{bad_id}").status_code in (404, 405)

    def test_delete_saved_campaign_removes_file_and_clears_session(self, client, sample_campaign):
        test_client, saved_dir = client

        saved_path = saved_dir / "campaign_to_delete.json"
        saved_path.write_text(json.dumps(sample_campaign), encoding="utf-8")

        # Open first so it becomes active in session
        assert test_client.get("/campaigns/campaign_to_delete").status_code == 200

        del_resp = test_client.delete("/api/campaigns/campaign_to_delete")
        assert del_resp.status_code == 200
        assert del_resp.get_json() == {"status": "deleted", "id": "campaign_to_delete"}
        assert not saved_path.exists()
        assert test_client.get("/campaigns/campaign_to_delete").status_code == 404

    def test_generate_campaign_saves_to_campaigns_dir_and_sets_header(self, client):
        test_client, saved_dir = client

        resp = test_client.post(
            "/api/generate/campaign",
            json={
                "campaignSetting": "Forgotten Realms",
                "partySize": 4,
                "characterLevel": 3,
                "numberOfSessions": 2,
                "numberOfHoursPerSession": 3,
                "storyLine": "A haunted manor.",
            },
        )
        assert resp.status_code == 200
        campaign_id = resp.headers.get("X-Campaign-Id")
        assert campaign_id and campaign_id.startswith("campaign_")
        assert (saved_dir / campaign_id / "campaign.json").is_file()
        assert (saved_dir / campaign_id / "images").is_dir()

        list_resp = test_client.get("/api/campaigns")
        ids = [c["id"] for c in list_resp.get_json()["campaigns"]]
        assert campaign_id in ids

    def test_index_contains_saved_campaigns_panel(self, client):
        test_client, _ = client
        resp = test_client.get("/")
        assert resp.status_code == 200
        html_body = resp.get_data(as_text=True)
        assert 'id="saved-campaigns-section"' in html_body
        assert 'id="saved-campaigns-list"' in html_body
        assert "Previously Worked On Campaigns" in html_body
        assert 'id="workspace-layout"' in html_body
        assert 'id="inputs-pane"' in html_body
        assert 'id="story-pane"' in html_body
        assert 'id="story-pane-frame"' in html_body
        assert 'id="editing-mode-banner"' in html_body
        assert 'id="new-campaign-btn"' in html_body
        assert html_body.index('id="inputs-pane"') < html_body.index('id="story-pane"')

    def test_update_inputs_modifies_existing_campaign_in_place_without_creating_new_file(
        self, client, sample_campaign
    ):
        test_client, saved_dir = client

        # Create initial campaign via generate endpoint
        create_resp = test_client.post(
            "/api/generate/campaign",
            json={
                "campaignSetting": "Forgotten Realms",
                "partySize": 2,
                "characterLevel": 2,
                "numberOfSessions": 3,
                "numberOfHoursPerSession": 3,
                "campaignDifficulty": "Hard",
                "campaignPace": "2",
                "storyLine": "Initial forest blight mystery.",
            },
        )
        assert create_resp.status_code == 200
        campaign_id = create_resp.headers.get("X-Campaign-Id")
        assert campaign_id

        # Add a custom plot media item to verify in-place updates preserve it
        camp_file = saved_dir / campaign_id / "campaign.json"
        saved_before = json.loads(camp_file.read_text(encoding="utf-8"))
        saved_before["mainPlotSteps"][0]["media"] = [
            {
                "kind": "map",
                "title": "Existing Village Map",
                "url": "https://example.com/village_map.png",
                "description": "Custom map",
                "prompt": "Village map",
            }
        ]
        camp_file.write_text(json.dumps(saved_before, indent=4), encoding="utf-8")

        # GET /api/campaigns/<id>/inputs returns saved original inputs
        inputs_resp = test_client.get(f"/api/campaigns/{campaign_id}/inputs")
        assert inputs_resp.status_code == 200
        orig_inputs = inputs_resp.get_json()["inputs"]
        assert orig_inputs["campaignSetting"] == "Forgotten Realms"
        assert orig_inputs["partySize"] == 2
        assert orig_inputs["campaignDifficulty"] == "Hard"
        assert orig_inputs["campaignPace"] == 2
        assert orig_inputs["storyLine"] == "Initial forest blight mystery."

        # Update inputs on the active campaign -> MUST update same file, NOT create a second file
        update_resp = test_client.post(
            f"/api/campaigns/{campaign_id}/update-inputs",
            json={
                "campaignSetting": "Eberron — Sharn Skyways",
                "partySize": 4,
                "characterLevel": 5,
                "numberOfSessions": 4,
                "numberOfHoursPerSession": 4,
                "campaignDifficulty": "Deadly",
                "campaignPace": 4,
                "storyLine": "A skyship relic heist across the towers of Sharn.",
            },
        )
        assert update_resp.status_code == 200
        assert update_resp.headers.get("X-Campaign-Id") == campaign_id

        # Verify still only 1 saved campaign folder exists
        campaign_folders = [
            p for p in saved_dir.iterdir() if p.is_dir() and (p / "campaign.json").is_file()
        ]
        assert len(campaign_folders) == 1
        assert campaign_folders[0].name == campaign_id

        updated = json.loads(camp_file.read_text(encoding="utf-8"))
        assert updated["setting"] == "Eberron — Sharn Skyways"
        assert updated["partySize"] == 4
        assert updated["characterLevel"] == 5
        assert len(updated["playerCharacters"]) == 4
        assert len(updated["mainPlotSteps"]) == 4
        assert "skyship relic heist" in updated["setup"].lower()
        assert updated["originalInputs"]["numberOfHoursPerSession"] == 4
        assert updated["originalInputs"]["campaignDifficulty"] == "Deadly"
        assert updated["originalInputs"]["campaignPace"] == 4
        assert updated["mainPlotSteps"][0]["media"][0]["title"] == "Existing Village Map"

        # Invalid/missing campaign ID -> 404; empty payload -> 400
        assert test_client.get("/api/campaigns/missing_id/inputs").status_code == 404
        assert test_client.post("/api/campaigns/missing_id/update-inputs", json={"partySize": 3}).status_code == 404
        assert test_client.post(f"/api/campaigns/{campaign_id}/update-inputs", json={}).status_code == 400

    def test_favicon_routes_and_html_links(self, client):
        test_client, _ = client

        svg_resp = test_client.get("/favicon.svg")
        assert svg_resp.status_code == 200
        assert b"<svg" in svg_resp.data

        ico_resp = test_client.get("/favicon.ico")
        assert ico_resp.status_code == 200
        assert b"<svg" in ico_resp.data

        index_html = test_client.get("/").get_data(as_text=True)
        assert 'rel="icon" type="image/svg+xml" href="/favicon.svg"' in index_html

        templates_dir = (Path(__file__).parent / ".." / ".." / "src" / "templates").resolve()
        for tmpl_name in ("main_campaign_template.html", "play_campaign.html", "404.html", "500.html"):
            tmpl_text = (templates_dir / tmpl_name).read_text(encoding="utf-8")
            assert 'href="/favicon.svg"' in tmpl_text

    def test_campaign_generation_progress_plays_three_10s_animations(self, client):
        test_client, _ = client
        index_html = test_client.get("/").get_data(as_text=True)

        assert 'data-gen-stage="d20"' in index_html
        assert 'data-gen-stage="map"' in index_html
        assert 'data-gen-stage="forge"' in index_html
        assert 'id="d20-canvas"' in index_html
        assert 'id="realm-map-canvas"' in index_html
        assert 'id="dragon-forge-canvas"' in index_html

        web_dir = (Path(__file__).parent / ".." / ".." / "src" / "web").resolve()
        anim_js = (web_dir / "campaign_progress_animations.js").read_text(encoding="utf-8")
        main_js = (web_dir / "main.js").read_text(encoding="utf-8")
        assert "STAGE_DURATION_MS = 10000" in anim_js
        assert "class RealmMapAnimator" in anim_js
        assert "class DragonForgeAnimator" in anim_js
        assert "class CampaignProgressShowcase" in anim_js
        assert "durationMs: 10000" in main_js

    def test_landing_page_includes_difficulty_and_pace_dropdowns(self, client) -> None:
        """Verify the initial inputs form renders Campaign Difficulty and Campaign Pace dropdowns."""
        test_client, _ = client
        index_html = test_client.get("/").get_data(as_text=True)

        assert '<select id="campaignDifficulty" name="campaignDifficulty"' in index_html
        for difficulty in ("Story", "Easy", "Medium", "Hard", "Deadly"):
            assert f'value="{difficulty}"' in index_html

        assert '<select id="campaignPace" name="campaignPace"' in index_html
        for pace in ("2", "3", "4", "5"):
            assert f'value="{pace}"' in index_html
            assert f"{pace} turns / hr" in index_html

        assert 'id="tab-btn-builder"' in index_html
        assert 'id="tab-btn-campaigns"' in index_html
        assert 'id="tab-btn-published"' in index_html
        assert 'id="saved-campaigns-search"' in index_html
        assert 'id="published-campaigns-search"' in index_html
