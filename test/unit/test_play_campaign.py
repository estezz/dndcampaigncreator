"""Unit tests for interactive Play Campaign mode (AI DM + tabletop tools)."""

from __future__ import annotations

import copy
import json
import random
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from jinja2 import Environment, FileSystemLoader, select_autoescape


RESOURCES_PATH = (Path(__file__).parent / ".." / "resources" / "campaign.json").resolve()
TEMPLATES_PATH = (Path(__file__).parent / ".." / ".." / "src" / "templates").resolve()


@pytest.fixture
def multi_party_campaign() -> dict:
    """Return a sample campaign with 3 distinct player characters and a subsection."""
    data = json.loads(RESOURCES_PATH.read_text(encoding="utf-8"))
    base_pc = data["playerCharacters"][0]
    pc2 = copy.deepcopy(base_pc)
    pc2["name"] = "Lyra Moonwhisper"
    pc2["characterClass"] = "Druid"
    pc2["stats"]["HP"] = 20
    pc2["stats"]["AC"] = 14
    pc2["stats"]["Initiative"] = 2

    pc3 = copy.deepcopy(base_pc)
    pc3["name"] = "Vespera Vane"
    pc3["characterClass"] = "Wizard"
    pc3["stats"]["HP"] = 16
    pc3["stats"]["AC"] = 12
    pc3["stats"]["Initiative"] = 1

    data["playerCharacters"] = [base_pc, pc2, pc3]
    data["mainPlotSteps"][0]["subsections"] = [
        {"title": "Check the Gatehouse", "description": "Inspect the rusted lock."}
    ]
    return data


class TestDiceRoller:
    """Verify D&D dice expression parsing and safety validation."""

    def test_roll_dice_standard_and_modifier(self) -> None:
        from campaign_player import roll_dice_expression

        rng = random.Random(42)
        result = roll_dice_expression("2d6+3", label="Greatsword", rng=rng)
        assert result["expression"] == "2d6+3"
        assert result["label"] == "Greatsword"
        assert len(result["rolls"]) == 2
        assert result["modifier"] == 3
        assert result["total"] == sum(result["rolls"]) + 3

    def test_roll_dice_advantage_and_disadvantage(self) -> None:
        from campaign_player import roll_dice_expression

        adv = roll_dice_expression("1d20+2", advantage="advantage", rng=random.Random(7))
        assert len(adv["rolls"]) == 1
        assert len(adv["dropped"]) == 1
        assert adv["rolls"][0] >= adv["dropped"][0]
        assert adv["total"] == adv["rolls"][0] + 2

        dis = roll_dice_expression("1d20", advantage="disadvantage", rng=random.Random(7))
        assert len(dis["rolls"]) == 1
        assert len(dis["dropped"]) == 1
        assert dis["rolls"][0] <= dis["dropped"][0]

    @pytest.mark.parametrize("bad_expr", ["", "abc", "50d6", "1d1", "1d1000", "2d6*2"])
    def test_roll_dice_rejects_invalid_expressions(self, bad_expr: str) -> None:
        from campaign_player import roll_dice_expression

        with pytest.raises(ValueError):
            roll_dice_expression(bad_expr)


class TestCampaignPlayEngine:
    """Verify AI DM turns, single-character control, companion reactions, and tabletop tools."""

    def test_start_session_sets_single_player_and_ai_companions(
        self, monkeypatch, tmp_path, multi_party_campaign
    ) -> None:
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from campaign_player import CampaignPlayEngine

        engine = CampaignPlayEngine(tmp_path)
        state = engine.start_session(
            campaign_id="campaign_alpha",
            campaign_data=multi_party_campaign,
            player_character_index=1,
        )

        assert state["playerCharacterIndex"] == 1
        assert state["playerCharacterName"] == "Lyra Moonwhisper"
        roles = [m["role"] for m in state["partyState"]]
        assert roles == ["companion", "player", "companion"]
        assert len(state["messages"]) == 1
        assert state["messages"][0]["role"] == "dm"
        assert len(state["messages"][0]["companionLines"]) >= 1
        assert len(state["messages"][0]["suggestedActions"]) >= 1
        assert engine.session_path("campaign_alpha").is_file()

    def test_take_turn_applies_dm_hp_step_check_and_encounter_updates(
        self, tmp_path, multi_party_campaign
    ) -> None:
        from campaign_player import CampaignPlayEngine

        monster_name = multi_party_campaign["monsters"][0]["name"]
        fake_client = MagicMock()
        fake_client.generate_text.side_effect = [
            json.dumps(
                {
                    "narration": "The manor gates creak open.",
                    "companionActions": [{"name": "Lyra Moonwhisper", "text": "Draws her staff."}],
                    "suggestedActions": ["Enter the courtyard"],
                    "requestedCheck": None,
                    "hpChanges": [],
                    "advanceToStepIndex": None,
                    "triggerEncounterMonsters": [],
                }
            ),
            json.dumps(
                {
                    "narration": "A spectral ambush erupts from the mist!",
                    "companionActions": [{"name": "Vespera Vane", "text": "Channels arcane frost."}],
                    "suggestedActions": ["Strike the guardian", "Take cover"],
                    "requestedCheck": {
                        "label": "Dexterity Saving Throw",
                        "ability": "Dex",
                        "dc": 13,
                        "dice": "1d20",
                        "reason": "Dodge the chilling slash.",
                    },
                    "hpChanges": [
                        {
                            "targetName": "Garret Ironheart",
                            "delta": -5,
                            "reason": "Spectral chill",
                        }
                    ],
                    "advanceToStepIndex": 1,
                    "triggerEncounterMonsters": [monster_name],
                }
            ),
        ]

        engine = CampaignPlayEngine(tmp_path, text_client=fake_client)
        initial = engine.start_session("camp_1", multi_party_campaign, player_character_index=0)
        start_hp = initial["partyState"][0]["hp"]

        updated = engine.take_turn(
            campaign_id="camp_1",
            campaign_data=multi_party_campaign,
            action_text="I step into the courtyard and scan the shadows.",
            roll_result={
                "expression": "1d20+2",
                "label": "Perception Check",
                "rolls": [15],
                "total": 17,
                "isNat20": False,
                "isNat1": False,
            },
        )

        assert len(updated["messages"]) == 3
        assert updated["messages"][1]["role"] == "player"
        assert "Perception Check" in updated["messages"][1]["rollSummary"]
        assert updated["partyState"][0]["hp"] == start_hp - 5
        assert updated["currentStepIndex"] == 1
        assert 0 in updated["completedSteps"]
        assert updated["pendingCheck"]["label"] == "Dexterity Saving Throw"
        assert updated["combat"]["active"] is True
        monster_names = [c["name"] for c in updated["combat"]["combatants"]]
        assert any(monster_name in n for n in monster_names)

    def test_tabletop_combat_hp_conditions_plot_and_notes(
        self, monkeypatch, tmp_path, multi_party_campaign
    ) -> None:
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from campaign_player import CampaignPlayEngine

        engine = CampaignPlayEngine(tmp_path)
        state = engine.start_session("camp_tt", multi_party_campaign, player_character_index=0)
        max_hp = state["partyState"][0]["maxHp"]

        # HP & conditions
        state = engine.update_tabletop("camp_tt", multi_party_campaign, "updatePartyHp", {"memberIndex": 0, "delta": -4})
        assert state["partyState"][0]["hp"] == max_hp - 4
        state = engine.update_tabletop("camp_tt", multi_party_campaign, "toggleCondition", {"memberIndex": 0, "condition": "Poisoned"})
        assert "Poisoned" in state["partyState"][0]["conditions"]
        state = engine.update_tabletop("camp_tt", multi_party_campaign, "toggleCondition", {"memberIndex": 0, "condition": "Poisoned"})
        assert "Poisoned" not in state["partyState"][0]["conditions"]

        # Combat tracker
        state = engine.update_tabletop("camp_tt", multi_party_campaign, "combatAddMonster", {"monsterIndex": 0})
        state = engine.update_tabletop(
            "camp_tt",
            multi_party_campaign,
            "combatAddCustom",
            {"name": "Cultist Scout", "hp": 11, "ac": 12, "initiativeMod": 2},
        )
        state = engine.update_tabletop("camp_tt", multi_party_campaign, "combatStart", {})
        assert state["combat"]["active"] is True
        assert state["combat"]["round"] == 1
        combatant_count = len(state["combat"]["combatants"])
        assert combatant_count == 5  # 3 party + 1 campaign monster + 1 custom

        # Cycle through full round to verify round increments
        for _ in range(combatant_count):
            state = engine.update_tabletop("camp_tt", multi_party_campaign, "combatNextTurn", {})
        assert state["combat"]["round"] == 2
        assert state["combat"]["turnIndex"] == 0

        # End combat
        state = engine.update_tabletop("camp_tt", multi_party_campaign, "combatEnd", {})
        assert state["combat"]["active"] is False
        assert state["combat"]["combatants"] == []

        # Plot progress & notes
        state = engine.update_tabletop("camp_tt", multi_party_campaign, "toggleStepComplete", {"stepIndex": 0})
        assert 0 in state["completedSteps"]
        state = engine.update_tabletop(
            "camp_tt",
            multi_party_campaign,
            "toggleSubsectionComplete",
            {"stepIndex": 0, "subsectionIndex": 0},
        )
        assert 0 in state["completedSubsections"]["0"]
        state = engine.update_tabletop("camp_tt", multi_party_campaign, "setCurrentStep", {"stepIndex": 1})
        assert state["currentStepIndex"] == 1
        state = engine.update_tabletop("camp_tt", multi_party_campaign, "updateNotes", {"notes": "Found silver key."})
        assert state["sessionNotes"] == "Found silver key."


class TestPlayCampaignRoutes:
    """Verify Flask play routes, API responses, and deletion cleanup."""

    def test_play_routes_end_to_end_and_delete_cleanup(
        self, monkeypatch, tmp_path, multi_party_campaign
    ) -> None:
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from main import app

        prev_dir = app.config.get("CAMPAIGNS_DIR")
        app.config["CAMPAIGNS_DIR"] = str(tmp_path)
        app.testing = True

        camp_id = "campaign_play_test"
        camp_file = tmp_path / f"{camp_id}.json"
        camp_file.write_text(json.dumps(multi_party_campaign), encoding="utf-8")

        try:
            with app.test_client() as client:
                # /play without session -> 404
                assert client.get("/play").status_code == 404

                # Opening play page sets session and renders UI
                page_resp = client.get(f"/campaigns/{camp_id}/play")
                assert page_resp.status_code == 200
                assert b"Choose Your Hero" in page_resp.data
                assert b"/play.js" in page_resp.data

                # /play now redirects to active campaign play page
                redir = client.get("/play")
                assert redir.status_code == 302
                assert redir.headers["Location"].endswith(f"/campaigns/{camp_id}/play")

                # Initial play state has no saved session yet
                state_resp = client.get(f"/api/campaigns/{camp_id}/play/state")
                assert state_resp.status_code == 200
                assert state_resp.get_json()["playState"] is None

                # Start session as second character
                start_resp = client.post(
                    f"/api/campaigns/{camp_id}/play/start",
                    json={"playerCharacterIndex": 1},
                )
                assert start_resp.status_code == 200
                play_state = start_resp.get_json()["playState"]
                assert play_state["playerCharacterName"] == "Lyra Moonwhisper"

                # Roll dice
                roll_resp = client.post(
                    f"/api/campaigns/{camp_id}/play/roll",
                    json={"expression": "1d20+3", "advantage": "advantage", "label": "Perception"},
                )
                assert roll_resp.status_code == 200
                roll_data = roll_resp.get_json()["roll"]
                assert 4 <= roll_data["total"] <= 23

                # Submit player action with roll
                act_resp = client.post(
                    f"/api/campaigns/{camp_id}/play/action",
                    json={"action": "I inspect the gatehouse lock.", "rollResult": roll_data},
                )
                assert act_resp.status_code == 200
                act_state = act_resp.get_json()["playState"]
                assert len(act_state["messages"]) == 3
                assert act_state["pendingCheck"]["label"] == "Perception Check"

                # Tabletop update
                tt_resp = client.post(
                    f"/api/campaigns/{camp_id}/play/tabletop",
                    json={"action": "updateNotes", "payload": {"notes": "Gate is trapped"}},
                )
                assert tt_resp.status_code == 200
                assert tt_resp.get_json()["playState"]["sessionNotes"] == "Gate is trapped"

                # Deleting campaign removes its saved play session file inside its folder too
                session_file = tmp_path / camp_id / "play_session.json"
                assert session_file.is_file()
                del_resp = client.delete(f"/api/campaigns/{camp_id}")
                assert del_resp.status_code == 200
                assert not session_file.exists()
                assert not (tmp_path / camp_id).exists()
        finally:
            app.config["CAMPAIGNS_DIR"] = prev_dir

    def test_campaign_template_includes_play_button(self, multi_party_campaign) -> None:
        env = Environment(
            loader=FileSystemLoader(TEMPLATES_PATH),
            autoescape=select_autoescape(["html", "js"]),
        )
        rendered = env.get_template("main_campaign_template.html").render(multi_party_campaign)
        assert 'id="play-campaign-button"' in rendered
        assert 'href="/play"' in rendered
        assert "Play Campaign" in rendered

    def test_play_template_and_js_include_read_aloud_controls(self) -> None:
        play_html = (TEMPLATES_PATH / "play_campaign.html").read_text(encoding="utf-8")
        play_js = (TEMPLATES_PATH.parent / "web" / "play.js").read_text(encoding="utf-8")
        play_css = (TEMPLATES_PATH.parent / "web" / "play.css").read_text(encoding="utf-8")

        assert 'id="readLatestBtn"' in play_html
        assert 'id="autoReadToggle"' in play_html
        assert 'id="voiceSelect"' in play_html
        assert "speechSynthesis" in play_js
        assert "msg-read-btn" in play_js
        assert "splitTextIntoSpeechChunks" in play_js
        assert ".msg-read-btn" in play_css

    def test_play_template_and_js_include_3d_dice_roll_animation(self) -> None:
        play_html = (TEMPLATES_PATH / "play_campaign.html").read_text(encoding="utf-8")
        play_js = (TEMPLATES_PATH.parent / "web" / "play.js").read_text(encoding="utf-8")
        play_css = (TEMPLATES_PATH.parent / "web" / "play.css").read_text(encoding="utf-8")
        poly_js = (TEMPLATES_PATH.parent / "web" / "poly_dice_roller.js").read_text(encoding="utf-8")

        assert '/poly_dice_roller.js' in play_html
        assert 'id="diceRollOverlay"' in play_html
        assert 'id="playDiceCanvas"' in play_html
        assert "PlayDiceTrayAnimator" in play_js
        assert "animateDiceRoll" in play_js
        assert "buildPlayerInitiativeRoll" in play_js
        assert ".dice-roll-overlay" in play_css
        assert "class PlayDiceTrayAnimator" in poly_js

    def test_play_layout_keeps_side_panes_in_view_while_story_scrolls(self) -> None:
        play_css = (TEMPLATES_PATH.parent / "web" / "play.css").read_text(encoding="utf-8")
        assert "height: 100dvh;" in play_css
        assert "grid-template-rows: minmax(0, 1fr);" in play_css
        assert "overscroll-behavior: contain;" in play_css

    def test_play_story_renders_character_sheet_thumbnails_next_to_actions(self) -> None:
        play_js = (TEMPLATES_PATH.parent / "web" / "play.js").read_text(encoding="utf-8")
        play_css = (TEMPLATES_PATH.parent / "web" / "play.css").read_text(encoding="utf-8")
        assert "getCharacterThumbnailUrl" in play_js
        assert "createCharacterAvatarElement" in play_js
        assert '"msg-avatar"' in play_js
        assert '"companion-avatar"' in play_js
        assert ".msg-avatar" in play_css
        assert ".companion-avatar" in play_css

    def test_every_turn_generates_and_localizes_situation_scene_image(
        self, tmp_path, multi_party_campaign
    ) -> None:
        import base64
        from campaign_player import CampaignPlayEngine

        tiny_png = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII="
        )
        data_uri_1 = f"data:image/png;base64,{base64.b64encode(tiny_png).decode('ascii')}"
        data_uri_2 = f"data:image/png;base64,{base64.b64encode(tiny_png + b'turn2').decode('ascii')}"

        fake_text = MagicMock()
        fake_text.generate_text.side_effect = [
            json.dumps(
                {
                    "narration": "Rain lashes the iron gates of Blackwood Manor.",
                    "companionActions": [],
                    "suggestedActions": ["Open the gate"],
                    "requestedCheck": None,
                    "hpChanges": [],
                    "advanceToStepIndex": None,
                    "triggerEncounterMonsters": [],
                    "sceneImagePrompt": "Stormy gothic manor gates illuminated by lightning and lantern light.",
                }
            ),
            json.dumps(
                {
                    "narration": "Inside the foyer, spectral armor rattles to life!",
                    "companionActions": [],
                    "suggestedActions": ["Draw steel"],
                    "requestedCheck": None,
                    "hpChanges": [],
                    "advanceToStepIndex": None,
                    "triggerEncounterMonsters": [],
                    # Omit sceneImagePrompt to verify automatic narration fallback
                }
            ),
        ]

        recorded_calls: list[list[dict]] = []

        class _FakeImageClient:
            def __init__(self) -> None:
                self._urls = [data_uri_1, data_uri_2]

            def generate_images(self, prompts: list[dict]) -> dict[str, str]:
                recorded_calls.append(prompts)
                url = self._urls.pop(0)
                return {prompts[0]["prompt"]: url}

        engine = CampaignPlayEngine(
            tmp_path,
            text_client=fake_text,
            image_client=_FakeImageClient(),
        )
        state1 = engine.start_session("camp_scenes", multi_party_campaign, player_character_index=0)
        dm1 = state1["messages"][0]
        assert dm1["sceneImage"] is not None
        assert dm1["sceneImage"]["url"].startswith("/campaigns/camp_scenes/images/play_turn_1_")
        assert dm1["sceneImage"]["prompt"] == (
            "Stormy gothic manor gates illuminated by lightning and lantern light."
        )
        assert dm1["sceneImage"]["caption"].startswith("Opening Scene")
        assert state1["currentSceneImage"] == dm1["sceneImage"]
        assert recorded_calls[0][0]["aspectRatio"] == "landscape"

        state2 = engine.take_turn(
            campaign_id="camp_scenes",
            campaign_data=multi_party_campaign,
            action_text="I push open the heavy iron gates.",
        )
        dm2 = state2["messages"][-1]
        assert dm2["role"] == "dm"
        assert dm2["sceneImage"] is not None
        assert dm2["sceneImage"]["url"].startswith("/campaigns/camp_scenes/images/play_turn_2_")
        assert dm2["sceneImage"]["url"] != dm1["sceneImage"]["url"]
        assert "spectral armor" in dm2["sceneImage"]["prompt"].lower()
        assert dm2["sceneImage"]["caption"].startswith("Turn 2")
        assert state2["currentSceneImage"] == dm2["sceneImage"]

        # Both image files are persisted locally inside the campaign folder
        saved_images = list((tmp_path / "camp_scenes" / "images").iterdir())
        assert len(saved_images) == 2

    def test_turn_succeeds_gracefully_if_scene_image_generation_fails(
        self, tmp_path, multi_party_campaign
    ) -> None:
        from campaign_player import CampaignPlayEngine

        fake_text = MagicMock()
        fake_text.generate_text.return_value = json.dumps(
            {
                "narration": "A quiet mist curls around the flagstones.",
                "companionActions": [],
                "suggestedActions": ["Proceed"],
                "requestedCheck": None,
                "hpChanges": [],
                "advanceToStepIndex": None,
                "triggerEncounterMonsters": [],
                "sceneImagePrompt": "Misty stone courtyard at dusk.",
            }
        )
        failing_img = MagicMock()
        failing_img.generate_images.side_effect = RuntimeError("Image API offline")

        engine = CampaignPlayEngine(
            tmp_path,
            text_client=fake_text,
            image_client=failing_img,
        )
        state = engine.start_session("camp_img_fail", multi_party_campaign, player_character_index=0)
        assert len(state["messages"]) == 1
        assert state["messages"][0]["content"] == "A quiet mist curls around the flagstones."
        assert state["messages"][0]["sceneImage"] is None

    def test_play_ui_includes_turn_scene_images_and_lightbox(self) -> None:
        play_html = (TEMPLATES_PATH / "play_campaign.html").read_text(encoding="utf-8")
        play_js = (TEMPLATES_PATH.parent / "web" / "play.js").read_text(encoding="utf-8")
        play_css = (TEMPLATES_PATH.parent / "web" / "play.css").read_text(encoding="utf-8")

        assert 'id="sceneLightboxOverlay"' in play_html
        assert 'id="sceneLightboxImg"' in play_html
        assert "msg.sceneImage" in play_js
        assert "openSceneLightbox" in play_js
        assert "turn-scene-figure" in play_js
        assert ".turn-scene-image" in play_css
        assert ".scene-lightbox-overlay" in play_css
