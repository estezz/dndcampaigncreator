"""Unit tests for interactive AI Story Line Workshop assistant and API."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest


WEB_DIR = (Path(__file__).parent / ".." / ".." / "src" / "web").resolve()


class TestStorylineAssistant:
    """Verify multi-turn AI storyline brainstorming logic and validation."""

    def test_brainstorm_rejects_blank_message(self, monkeypatch) -> None:
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from storyline_assistant import StorylineAssistant

        assistant = StorylineAssistant()
        with pytest.raises(ValueError, match="enter a message"):
            assistant.brainstorm("   ")

    def test_brainstorm_parses_fenced_json_and_forwards_context_and_history(self) -> None:
        from storyline_assistant import StorylineAssistant

        fake_client = MagicMock()
        fake_client.generate_text.return_value = (
            "```json\n"
            + json.dumps(
                {
                    "reply": "Great twist! Let's make the guildmaster secretly a lich.",
                    "draftStoryLine": (
                        "In the storm-battered port of Saltspire, the heroes investigate vanishing "
                        "cargo ships and discover the Harbor Guildmaster is harvesting souls to fuel "
                        "a sunken phylactery."
                    ),
                    "suggestedFollowUps": [
                        "Add a rival pirate captain as a reluctant ally",
                        "Make one hero indebted to the guild",
                        "Include a ticking eclipse deadline",
                    ],
                    "suggestedSetting": "Saltspire Coast (Forgotten Realms)",
                }
            )
            + "\n```"
        )

        assistant = StorylineAssistant(text_client=fake_client)
        result = assistant.brainstorm(
            user_message="Make the guildmaster a secret lich",
            history=[
                {"role": "user", "content": "A coastal smuggling mystery"},
                {"role": "assistant", "content": "Sounds great — who is behind the smuggling?"},
            ],
            context={
                "campaignSetting": "Forgotten Realms",
                "partySize": 4,
                "characterLevel": 3,
                "numberOfSessions": 5,
                "numberOfHoursPerSession": 3,
                "currentDraft": "Smugglers are operating in Saltspire.",
            },
        )

        assert "lich" in result["reply"].lower()
        assert "Saltspire" in result["draftStoryLine"]
        assert len(result["suggestedFollowUps"]) == 3
        assert result["suggestedSetting"] == "Saltspire Coast (Forgotten Realms)"

        called_prompt = fake_client.generate_text.call_args.kwargs["prompt"]
        assert "Party Size: 4 players at Level 3" in called_prompt
        assert "A coastal smuggling mystery" in called_prompt
        assert "Make the guildmaster a secret lich" in called_prompt


class TestStorylineBrainstormAPIAndMarkup:
    """Verify /api/storyline/brainstorm endpoint and landing page UI hooks."""

    def test_api_brainstorm_valid_and_multi_turn(self, monkeypatch) -> None:
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from main import app

        app.testing = True
        with app.test_client() as client:
            first_resp = client.post(
                "/api/storyline/brainstorm",
                json={
                    "message": "A heist aboard a haunted skyship",
                    "history": [],
                    "context": {
                        "campaignSetting": "Eberron",
                        "partySize": 4,
                        "characterLevel": 3,
                        "numberOfSessions": 4,
                        "numberOfHoursPerSession": 3,
                    },
                },
            )
            assert first_resp.status_code == 200
            first_data = first_resp.get_json()
            assert first_data["reply"]
            assert "haunted skyship" in first_data["draftStoryLine"].lower()
            assert isinstance(first_data["suggestedFollowUps"], list)
            assert len(first_data["suggestedFollowUps"]) >= 1

            second_resp = client.post(
                "/api/storyline/brainstorm",
                json={
                    "message": "Add a rival airship captain hunting the same relic",
                    "history": [
                        {"role": "user", "content": "A heist aboard a haunted skyship"},
                        {"role": "assistant", "content": first_data["reply"]},
                    ],
                    "context": {
                        "campaignSetting": "Eberron",
                        "currentDraft": first_data["draftStoryLine"],
                    },
                },
            )
            assert second_resp.status_code == 200
            second_data = second_resp.get_json()
            assert "rival airship captain" in second_data["draftStoryLine"].lower()
            assert second_data["suggestedSetting"] is not None

    @pytest.mark.parametrize(
        "payload",
        [
            {},
            {"message": "   "},
            {"message": 123},
            {"message": "hello", "history": "not-a-list"},
            {"message": "hello", "context": "not-a-dict"},
        ],
    )
    def test_api_brainstorm_rejects_invalid_payloads(self, monkeypatch, payload: dict) -> None:
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from main import app

        app.testing = True
        with app.test_client() as client:
            resp = client.post("/api/storyline/brainstorm", json=payload)
            assert resp.status_code == 400
            assert "error" in resp.get_json()

    def test_landing_page_includes_storyline_ai_workshop_markup(self) -> None:
        index_html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
        main_js = (WEB_DIR / "main.js").read_text(encoding="utf-8")

        assert 'id="open-storyline-ai-btn"' in index_html
        assert 'id="storylineModal"' in index_html
        assert 'id="storylineDraftPreview"' in index_html
        assert 'id="storylineDraftStatusBadge"' in index_html
        assert 'id="revertStorylineDraftBtn"' in index_html
        assert 'id="useStorylineDraftBtn"' in index_html
        assert "/api/storyline/brainstorm" in main_js
        assert "storylineBoundCampaignId" in main_js
        assert "CAMPAIGN_REFINE_STORYLINE_CHIPS" in main_js
        assert "syncStorylineDraftMetaUI" in main_js

    def test_brainstorm_preserves_and_evolves_existing_campaign_storyline(self, monkeypatch) -> None:
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from main import app

        app.testing = True
        with app.test_client() as client:
            resp = client.post(
                "/api/storyline/brainstorm",
                json={
                    "message": "Make the village elder secretly cursed by the blight",
                    "history": [],
                    "context": {
                        "campaignSetting": "Forgotten Realms",
                        "campaignTitle": "Shadows of Oakhollow",
                        "isExistingCampaign": True,
                        "currentStoryLine": "A creeping blight spreads from the ancient woods around Oakhollow.",
                        "currentDraft": "A creeping blight spreads from the ancient woods around Oakhollow, threatening the harvest.",
                    },
                },
            )
            assert resp.status_code == 200
            data = resp.get_json()
            assert "oakhollow" in data["draftStoryLine"].lower()
            assert "village elder" in data["draftStoryLine"].lower()
