"""Unit tests for in-memory AI campaign auto-play, Chronicle PDF export, and D&D Battle progress screen."""

from __future__ import annotations

import base64
import copy
import json
import random
from pathlib import Path
from unittest.mock import MagicMock

import pytest

RESOURCES_PATH = (Path(__file__).parent / ".." / "resources" / "campaign.json").resolve()
TEMPLATES_PATH = (Path(__file__).parent / ".." / ".." / "src" / "templates").resolve()
WEB_PATH = (Path(__file__).parent / ".." / ".." / "src" / "web").resolve()

TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII="
)


@pytest.fixture
def sample_campaign() -> dict:
    """Return a multi-hero sample campaign for auto-play testing."""
    data = json.loads(RESOURCES_PATH.read_text(encoding="utf-8"))
    base_pc = data["playerCharacters"][0]
    pc2 = copy.deepcopy(base_pc)
    pc2["name"] = "Lyra Moonwhisper"
    pc2["characterClass"] = "Wizard"
    pc2["stats"]["HP"] = 18
    pc2["stats"]["AC"] = 13
    data["playerCharacters"] = [base_pc, pc2]
    return data


class TestCampaignAutoPlayer:
    """Verify strictly in-memory AI playthroughs and Chronicle PDF generation."""

    def test_play_in_memory_does_not_write_play_session_and_produces_valid_pdf(
        self, monkeypatch, tmp_path: Path, sample_campaign: dict
    ) -> None:
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from campaign_autoplay import CampaignAutoPlayer

        # Add a local starting image to verify file:// embedding inside the Chronicle PDF
        images_dir = tmp_path / "camp_mem" / "images"
        images_dir.mkdir(parents=True)
        (images_dir / "start_abc.png").write_bytes(TINY_PNG)
        sample_campaign["startingPointImage"]["url"] = "/campaigns/camp_mem/images/start_abc.png"

        progress_updates: list[tuple[str, int, int, int]] = []
        player = CampaignAutoPlayer(campaigns_dir=tmp_path, rng=random.Random(42))
        chronicle = player.play_campaign_in_memory(
            campaign_id="camp_mem",
            campaign_data=sample_campaign,
            max_turns=4,
            include_scene_images=False,
            on_progress=lambda stage, pct, cur, tot: progress_updates.append((stage, pct, cur, tot)),
        )

        # Must run strictly in memory without touching play_session.json
        assert not (tmp_path / "camp_mem" / "play_session.json").exists()
        assert not (tmp_path / "play_sessions").exists()

        assert chronicle["title"] == sample_campaign["title"]
        assert len(chronicle["chapters"]) == 4
        assert chronicle["stats"]["turnsPlayed"] == 4
        assert chronicle["stats"]["totalRolls"] >= 3
        assert chronicle["epilogue"]
        assert len(progress_updates) >= 3
        # Battle turns record and apply structured HP deltas
        assert any(ch["hpChanges"] for ch in chronicle["chapters"])

        # Render to a real PDF via WeasyPrint offline
        pdf_bytes = CampaignAutoPlayer.render_chronicle_pdf(
            chronicle,
            fetch_remote_images=False,
            campaigns_dir=tmp_path,
        )
        assert pdf_bytes.startswith(b"%PDF-")
        assert len(pdf_bytes) > 1500

    def test_rejects_invalid_max_turns_and_turns_per_hour(
        self, monkeypatch, tmp_path: Path, sample_campaign: dict
    ) -> None:
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from campaign_autoplay import CampaignAutoPlayer

        player = CampaignAutoPlayer(campaigns_dir=tmp_path)
        for bad in (0, 1, 121, -3, True):
            with pytest.raises(ValueError):
                player.play_campaign_in_memory("camp_bad", sample_campaign, max_turns=bad)  # type: ignore[arg-type]

        for bad_tph in (0, 1, 6, -2, True):
            with pytest.raises(ValueError):
                player.play_campaign_in_memory("camp_bad_tph", sample_campaign, turns_per_hour=bad_tph)  # type: ignore[arg-type]

    def test_each_hour_has_2_to_5_turns_filled_with_roleplay_and_battle(
        self, monkeypatch, tmp_path: Path, sample_campaign: dict
    ) -> None:
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from campaign_autoplay import CampaignAutoPlayer

        sample_campaign["numberOfSessions"] = 3
        sample_campaign["numberOfHoursPerSession"] = 2
        player = CampaignAutoPlayer(campaigns_dir=tmp_path, rng=random.Random(19))

        # 1. Dynamic 2-5 turns/hour mode (turns_per_hour=None)
        chronicle = player.play_campaign_in_memory(
            campaign_id="camp_hourly_auto",
            campaign_data=sample_campaign,
            turns_per_hour=None,
            include_scene_images=False,
        )

        sessions = chronicle["sessions"]
        assert len(sessions) == 3
        assert chronicle["stats"]["sessionsPlayed"] == 3
        assert chronicle["stats"]["totalHours"] == 6
        assert 12 <= chronicle["stats"]["turnsPlayed"] <= 30  # 6 hours * (2..5 turns/hr)
        assert chronicle["stats"]["roleplayTurns"] >= 3
        assert chronicle["stats"]["battleTurns"] >= 3

        for sess in sessions:
            assert sess["hourCount"] == 2
            assert sess["roleplayCount"] >= 1
            assert sess["battleCount"] >= 1
            # Verify every single hour in this session has strictly 2..5 turns
            turns_by_hour: dict[int, int] = {}
            for turn in sess["turns"]:
                h = turn["hourNumber"]
                turns_by_hour[h] = turns_by_hour.get(h, 0) + 1
            assert sorted(turns_by_hour.keys()) == [1, 2]
            for h_count in turns_by_hour.values():
                assert 2 <= h_count <= 5

        rendered_html = CampaignAutoPlayer.render_chronicle_html(chronicle, campaigns_dir=tmp_path)
        assert 'data-turn-type="roleplay"' in rendered_html
        assert 'data-turn-type="battle"' in rendered_html
        assert 'data-hour="1"' in rendered_html
        assert 'data-hour="2"' in rendered_html

        # 2. Explicit turns_per_hour=4 -> exactly 3 sessions * 2 hrs * 4 = 24 turns
        fixed_chronicle = player.play_campaign_in_memory(
            campaign_id="camp_hourly_fixed",
            campaign_data=sample_campaign,
            turns_per_hour=4,
            include_scene_images=False,
        )
        assert fixed_chronicle["stats"]["turnsPlayed"] == 24
        assert all(s["turnCount"] == 8 for s in fixed_chronicle["sessions"])
        assert all(s["roleplayCount"] >= 2 and s["battleCount"] >= 2 for s in fixed_chronicle["sessions"])

    def test_optional_scene_images_localize_and_tolerate_image_errors(
        self, monkeypatch, tmp_path: Path, sample_campaign: dict
    ) -> None:
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from campaign_autoplay import CampaignAutoPlayer

        data_uri = f"data:image/png;base64,{base64.b64encode(TINY_PNG).decode('ascii')}"
        fake_img = MagicMock()
        fake_img.generate_images.side_effect = [
            lambda prompts: {prompts[0]["prompt"]: data_uri},
            RuntimeError("Image CDN down"),
        ]

        class _FlakyImageClient:
            def __init__(self) -> None:
                self.calls = 0

            def generate_images(self, prompts: list[dict]) -> dict[str, str]:
                self.calls += 1
                if self.calls == 1:
                    return {prompts[0]["prompt"]: data_uri}
                raise RuntimeError("Image CDN down")

        player = CampaignAutoPlayer(
            campaigns_dir=tmp_path,
            image_client=_FlakyImageClient(),
            rng=random.Random(7),
        )
        chronicle = player.play_campaign_in_memory(
            campaign_id="camp_img",
            campaign_data=sample_campaign,
            max_turns=2,
            include_scene_images=True,
        )
        assert chronicle["chapters"][0]["sceneImage"]["url"].startswith(
            "/campaigns/camp_img/images/autoplay_ch_1_"
        )
        assert chronicle["chapters"][1]["sceneImage"] is None

    def test_chronicle_and_pdf_are_organized_by_session_and_nested_turns(
        self, monkeypatch, tmp_path: Path, sample_campaign: dict
    ) -> None:
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from campaign_autoplay import CampaignAutoPlayer

        sample_campaign["numberOfSessions"] = 3
        player = CampaignAutoPlayer(campaigns_dir=tmp_path, rng=random.Random(11))
        chronicle = player.play_campaign_in_memory(
            campaign_id="camp_sessions",
            campaign_data=sample_campaign,
            max_turns=6,
            include_scene_images=False,
        )

        sessions = chronicle["sessions"]
        assert len(sessions) == 3
        assert chronicle["stats"]["sessionsPlayed"] == 3
        assert [s["sessionNumber"] for s in sessions] == [1, 2, 3]
        assert [s["turnCount"] for s in sessions] == [2, 2, 2]
        assert sum(len(s["turns"]) for s in sessions) == 6

        # Each session numbers its own turns starting from 1 while keeping overall turnNumber
        for sess in sessions:
            assert [t["sessionTurnNumber"] for t in sess["turns"]] == [1, 2]
            assert all(t["sessionNumber"] == sess["sessionNumber"] for t in sess["turns"])

        rendered_html = CampaignAutoPlayer.render_chronicle_html(chronicle, campaigns_dir=tmp_path)
        assert "Chronicle Contents (By Session &amp; Turn)" in rendered_html or (
            "Chronicle Contents (By Session & Turn)" in rendered_html
        )
        assert 'data-session-number="1"' in rendered_html
        assert 'data-session-number="2"' in rendered_html
        assert 'data-session-number="3"' in rendered_html
        assert 'data-session="1" data-hour="1" data-session-turn="1"' in rendered_html
        assert 'data-session="1" data-hour="1" data-session-turn="2"' in rendered_html
        assert 'data-session="3" data-hour="1" data-session-turn="2"' in rendered_html
        # Session 1 appears before Session 2, which appears before Session 3
        pos1 = rendered_html.index('data-session-number="1"')
        pos2 = rendered_html.index('data-session-number="2"')
        pos3 = rendered_html.index('data-session-number="3"')
        assert pos1 < pos2 < pos3

        # PDF builds cleanly with the session-organized layout
        pdf_bytes = CampaignAutoPlayer.render_chronicle_pdf(
            chronicle, fetch_remote_images=False, campaigns_dir=tmp_path
        )
        assert pdf_bytes.startswith(b"%PDF-")

        # Fewer turns than configured sessions never creates empty sessions
        short_chronicle = player.play_campaign_in_memory(
            campaign_id="camp_sessions_short",
            campaign_data=sample_campaign,
            max_turns=2,
            include_scene_images=False,
        )
        assert len(short_chronicle["sessions"]) == 2
        assert all(s["turnCount"] == 1 for s in short_chronicle["sessions"])


class TestAutoPlayRoutesAndBattleScreen:
    """Verify Flask endpoints, background job polling, PDF download, auth isolation, and battle UI."""

    def test_autoplay_routes_end_to_end_and_pdf_download(
        self, monkeypatch, tmp_path: Path, sample_campaign: dict
    ) -> None:
        monkeypatch.setenv("FLASK_DEBUG", "1")
        import main as flask_main

        prev_dir = flask_main.app.config.get("CAMPAIGNS_DIR")
        prev_fetch = flask_main.app.config.get("PDF_FETCH_REMOTE_IMAGES")
        prev_async = flask_main.app.config.get("AUTOPLAY_ASYNC")
        flask_main.app.config["CAMPAIGNS_DIR"] = str(tmp_path)
        flask_main.app.config["PDF_FETCH_REMOTE_IMAGES"] = False
        flask_main.app.config["AUTOPLAY_ASYNC"] = False
        flask_main.app.testing = True

        camp_id = "campaign_auto_1"
        camp_dir = tmp_path / camp_id
        (camp_dir / "images").mkdir(parents=True)
        (camp_dir / "campaign.json").write_text(json.dumps(sample_campaign), encoding="utf-8")

        try:
            with flask_main.app.test_client() as client:
                # /autoplay without active session -> 404
                assert client.get("/autoplay").status_code == 404

                # Opening campaign autoplay page sets session and renders Battle Progress Screen
                page = client.get(f"/campaigns/{camp_id}/autoplay")
                assert page.status_code == 200
                html_text = page.get_data(as_text=True)
                assert "battleArenaCanvas" in html_text
                assert "downloadChroniclePdfBtn" in html_text
                assert "chronicleFeed" not in html_text  # No chat displayed!

                # /autoplay now redirects to active campaign's autoplay page
                redir = client.get("/autoplay")
                assert redir.status_code == 302
                assert redir.headers["Location"].endswith(f"/campaigns/{camp_id}/autoplay")

                # Invalid maxTurns or turnsPerHour returns 400
                bad_resp = client.post(
                    f"/api/campaigns/{camp_id}/autoplay/start",
                    json={"maxTurns": 999},
                )
                assert bad_resp.status_code == 400
                bad_tph_resp = client.post(
                    f"/api/campaigns/{camp_id}/autoplay/start",
                    json={"turnsPerHour": 6},
                )
                assert bad_tph_resp.status_code == 400

                # Start in-memory AI playthrough (runs synchronously in test config)
                start_resp = client.post(
                    f"/api/campaigns/{camp_id}/autoplay/start",
                    json={"maxTurns": 3, "includeSceneImages": False},
                )
                assert start_resp.status_code == 202
                job = start_resp.get_json()["job"]
                job_id = job["jobId"]
                assert job["status"] == "completed"
                assert job["pdfReady"] is True
                assert job["downloadUrl"] == f"/api/campaigns/{camp_id}/autoplay/{job_id}/pdf"

                # Status endpoint confirms ready & includes summary
                status_resp = client.get(f"/api/campaigns/{camp_id}/autoplay/{job_id}/status")
                assert status_resp.status_code == 200
                status_job = status_resp.get_json()["job"]
                assert status_job["percent"] == 100
                assert status_job["summary"]["stats"]["turnsPlayed"] == 3

                # Download PDF endpoint returns real PDF attachment
                pdf_resp = client.get(f"/api/campaigns/{camp_id}/autoplay/{job_id}/pdf")
                assert pdf_resp.status_code == 200
                assert pdf_resp.headers["Content-Type"].startswith("application/pdf")
                assert "attachment;" in pdf_resp.headers["Content-Disposition"]
                assert pdf_resp.data.startswith(b"%PDF-")

                # Play session file was NEVER created on disk
                assert not (camp_dir / "play_session.json").exists()
        finally:
            flask_main.app.config["CAMPAIGNS_DIR"] = prev_dir
            flask_main.app.config["PDF_FETCH_REMOTE_IMAGES"] = prev_fetch
            flask_main.app.config["AUTOPLAY_ASYNC"] = prev_async

    def test_pdf_endpoint_returns_409_while_job_still_running(
        self, monkeypatch, tmp_path: Path, sample_campaign: dict
    ) -> None:
        monkeypatch.setenv("FLASK_DEBUG", "1")
        import main as flask_main

        prev_dir = flask_main.app.config.get("CAMPAIGNS_DIR")
        flask_main.app.config["CAMPAIGNS_DIR"] = str(tmp_path)
        camp_id = "campaign_auto_pending"
        camp_dir = tmp_path / camp_id
        (camp_dir / "images").mkdir(parents=True)
        (camp_dir / "campaign.json").write_text(json.dumps(sample_campaign), encoding="utf-8")

        fake_job_id = "pending12345"
        with flask_main.autoplay_jobs._lock:
            flask_main.autoplay_jobs._jobs[fake_job_id] = {
                "jobId": fake_job_id,
                "campaignId": camp_id,
                "campaignTitle": "Pending",
                "owner": "",
                "status": "playing",
                "stage": "Playing Turn 1 of 4",
                "percent": 25,
                "currentTurn": 1,
                "totalTurns": 4,
                "pdfReady": False,
                "pdfFilename": "pending.pdf",
                "pdfBytes": None,
                "summary": None,
                "error": None,
                "createdAt": "2026-12-17T00:00:00+00:00",
                "updatedAt": "2026-12-17T00:00:00+00:00",
                "createdMono": 0.0,
                "updatedMono": 1e12,
            }

        try:
            with flask_main.app.test_client() as client:
                resp = client.get(f"/api/campaigns/{camp_id}/autoplay/{fake_job_id}/pdf")
                assert resp.status_code == 409
        finally:
            with flask_main.autoplay_jobs._lock:
                flask_main.autoplay_jobs._jobs.pop(fake_job_id, None)
            flask_main.app.config["CAMPAIGNS_DIR"] = prev_dir

    @pytest.mark.auth_required
    def test_autoplay_jobs_enforce_strict_per_user_isolation(
        self, monkeypatch, tmp_path: Path, sample_campaign: dict
    ) -> None:
        monkeypatch.setenv("FLASK_DEBUG", "1")
        import main as flask_main
        from auth_store import UserStore

        campaigns_root = tmp_path / "saved_campaigns"
        campaigns_root.mkdir()
        monkeypatch.setitem(flask_main.app.config, "CAMPAIGNS_DIR", str(campaigns_root))
        monkeypatch.setitem(flask_main.app.config, "AUTH_REQUIRED", True)
        monkeypatch.setitem(flask_main.app.config, "PDF_FETCH_REMOTE_IMAGES", False)
        monkeypatch.setitem(flask_main.app.config, "AUTOPLAY_ASYNC", False)

        store = UserStore(campaigns_root)
        store.register_user("alice", "password123")
        store.register_user("bob", "password456")

        camp_id = "campaign_alice_only"
        alice_camp_dir = campaigns_root / "users" / "alice" / camp_id
        (alice_camp_dir / "images").mkdir(parents=True)
        alice_data = copy.deepcopy(sample_campaign)
        alice_data["owner"] = "alice"
        (alice_camp_dir / "campaign.json").write_text(json.dumps(alice_data), encoding="utf-8")

        client_a = flask_main.app.test_client()
        client_b = flask_main.app.test_client()
        assert client_a.post("/api/auth/login", json={"username": "alice", "password": "password123"}).status_code == 200
        assert client_b.post("/api/auth/login", json={"username": "bob", "password": "password456"}).status_code == 200

        start = client_a.post(f"/api/campaigns/{camp_id}/autoplay/start", json={"maxTurns": 2})
        assert start.status_code == 202
        job_id = start.get_json()["job"]["jobId"]

        # Alice can poll and download
        assert client_a.get(f"/api/campaigns/{camp_id}/autoplay/{job_id}/status").status_code == 200
        assert client_a.get(f"/api/campaigns/{camp_id}/autoplay/{job_id}/pdf").status_code == 200

        # Bob cannot view status, download PDF, or launch autoplay on Alice's campaign
        assert client_b.get(f"/api/campaigns/{camp_id}/autoplay/{job_id}/status").status_code == 404
        assert client_b.get(f"/api/campaigns/{camp_id}/autoplay/{job_id}/pdf").status_code == 404
        assert client_b.post(f"/api/campaigns/{camp_id}/autoplay/start", json={"maxTurns": 2}).status_code in (403, 404)

    def test_battle_minigame_and_navigation_markup_wired(self) -> None:
        autoplay_html = (TEMPLATES_PATH / "autoplay_campaign.html").read_text(encoding="utf-8")
        battle_js = (WEB_PATH / "dnd_battle_minigame.js").read_text(encoding="utf-8")
        autoplay_js = (WEB_PATH / "autoplay.js").read_text(encoding="utf-8")
        index_html = (WEB_PATH / "index.html").read_text(encoding="utf-8")
        campaign_tpl = (TEMPLATES_PATH / "campaign_html_template.html").read_text(encoding="utf-8")
        play_tpl = (TEMPLATES_PATH / "play_campaign.html").read_text(encoding="utf-8")

        # Progress screen + D&D Battle Mini-Game elements
        for token in (
            'id="autoplayProgressFill"',
            'id="turnsPerHourSelect"',
            'id="pdfReadyBanner"',
            'id="downloadChroniclePdfBtn"',
            'id="battleArenaCanvas"',
            'data-battle-action="melee"',
            'data-battle-action="spell"',
            'data-battle-action="guard"',
            'data-battle-action="potion"',
            'data-battle-action="smite"',
        ):
            assert token in autoplay_html

        assert "class DnDBattleMiniGame" in battle_js
        assert "performAction" in battle_js
        assert "nextWave" in battle_js
        assert "/autoplay/start" in autoplay_js
        assert "downloadChroniclePdfBtn" in autoplay_js

        # Navigation entry points across workspace, campaign page, and play page
        assert 'id="story-pane-autoplay-link"' in index_html
        assert 'id="autoplay-campaign-button"' in campaign_tpl
        assert 'id="autoplayCampaignLink"' in play_tpl
