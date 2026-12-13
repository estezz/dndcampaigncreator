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
        assert (saved_dir / "campaign_abc123.json").is_file()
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
        assert (saved_dir / f"{campaign_id}.json").is_file()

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
