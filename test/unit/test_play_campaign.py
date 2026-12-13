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

                # Deleting campaign removes its saved play session file too
                session_file = tmp_path / "play_sessions" / f"{camp_id}.json"
                assert session_file.is_file()
                del_resp = client.delete(f"/api/campaigns/{camp_id}")
                assert del_resp.status_code == 200
                assert not session_file.is_file()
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
