"""Unit tests for the Open5e 5e Play Rule Engine in interactive campaign play."""

from __future__ import annotations

import copy
import json
import random
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from campaign_player import CampaignPlayEngine
from open5e_client import Open5eClient
from open5e_rule_engine import Open5eRuleEngine, build_character_rule_resources

RESOURCES_PATH = (Path(__file__).parent / ".." / "resources" / "campaign.json").resolve()


@pytest.fixture
def caster_campaign() -> dict:
    """Return a campaign whose first PC is a Level-3 Wizard with spells and a Warlock companion."""
    data = json.loads(RESOURCES_PATH.read_text(encoding="utf-8"))
    wizard = copy.deepcopy(data["playerCharacters"][0])
    wizard["name"] = "Lyra Starweave"
    wizard["characterClass"] = "Wizard"
    wizard["level"] = 3
    wizard["stats"]["HP"] = 20
    wizard["stats"]["AC"] = 13
    wizard["stats"]["Con"] = 14
    wizard["stats"]["Int"] = 16
    wizard["spells"] = [
        {"name": "Mage Hand", "level": 0, "description": "Spectral hand.", "bonus": 0, "damage": 0},
        {"name": "Magic Missile", "level": 1, "description": "Force darts.", "bonus": 0, "damage": 10},
        {"name": "Detect Magic", "level": 1, "description": "Sense magic.", "bonus": 0, "damage": 0},
        {"name": "Fireball", "level": 3, "description": "Fiery blast.", "bonus": 0, "damage": 28},
    ]

    warlock = copy.deepcopy(wizard)
    warlock["name"] = "Malakor"
    warlock["characterClass"] = "Warlock"
    warlock["level"] = 2
    warlock["stats"]["HP"] = 16
    warlock["stats"]["Con"] = 12
    warlock["stats"]["Cha"] = 16

    data["playerCharacters"] = [wizard, warlock]
    return data


def _dm_json(
    narration: str = "The scene unfolds.",
    hp_changes: list | None = None,
    requested_check: dict | None = None,
    trigger_monsters: list[str] | None = None,
) -> str:
    return json.dumps(
        {
            "narration": narration,
            "companionActions": [],
            "suggestedActions": ["Continue"],
            "requestedCheck": requested_check,
            "hpChanges": hp_changes or [],
            "advanceToStepIndex": None,
            "triggerEncounterMonsters": trigger_monsters or [],
        }
    )


def test_condition_modifiers_and_advantage_cancellation() -> None:
    """Open5e condition rules impose disadvantage/advantage, cancellation, and save auto-fails."""
    rule_engine = Open5eRuleEngine(Open5eClient(allow_network=False))

    poisoned_member = {"name": "Garret", "conditions": ["Poisoned"]}
    res = rule_engine.evaluate_roll_modifiers(poisoned_member, "Longsword Attack", "normal")
    assert res["effectiveAdvantage"] == "disadvantage"
    assert any("Poisoned" in note for note in res["ruleNotes"])

    # Advantage + Disadvantage cancel to normal per 5e SRD
    cancelled = rule_engine.evaluate_roll_modifiers(
        {"name": "Garret", "conditions": ["Poisoned", "Invisible"]},
        "Longsword Attack",
        "normal",
    )
    assert cancelled["effectiveAdvantage"] == "normal"
    assert any("cancellation" in note.lower() for note in cancelled["ruleNotes"])

    # Paralyzed auto-fails Dexterity saving throws
    paralyzed = rule_engine.evaluate_roll_modifiers(
        {"name": "Garret", "conditions": ["Paralyzed"]},
        "Dexterity Saving Throw",
        "normal",
    )
    assert paralyzed["autoFailReason"] is not None
    assert "DEX" in paralyzed["autoFailReason"]


def test_record_roll_applies_active_condition_to_dice_roll(
    tmp_path: Path, caster_campaign: dict
) -> None:
    """record_roll automatically applies Poisoned disadvantage from Open5e conditions."""
    fake_dm = MagicMock()
    fake_dm.generate_text.return_value = _dm_json("You enter the ruin.")
    engine = CampaignPlayEngine(
        tmp_path, text_client=fake_dm, open5e_client=Open5eClient(allow_network=False)
    )
    engine.start_session("camp_cond", caster_campaign, player_character_index=0)
    engine.update_tabletop(
        "camp_cond",
        caster_campaign,
        "toggleCondition",
        {"memberIndex": 0, "condition": "Poisoned"},
    )

    roll, _state = engine.record_roll("camp_cond", "1d20+4", advantage="normal", label="Dagger Attack")
    assert roll["advantage"] == "disadvantage"
    assert roll["requestedAdvantage"] == "normal"
    assert len(roll["dropped"]) == 1
    assert any("Poisoned" in n for n in roll.get("ruleNotes", []))


def test_spell_slot_expenditure_concentration_and_damage_concentration_dc(
    tmp_path: Path, caster_campaign: dict
) -> None:
    """Casting spells expends exact slots, tracks Concentration, and damage triggers DC max(10, dmg/2)."""
    fake_dm = MagicMock()
    fake_dm.generate_text.side_effect = [
        _dm_json("The crypt awaits."),
        _dm_json("Arcane runes shimmer around your eyes."),
        _dm_json("An arrow grazes your shoulder!", hp_changes=[{"targetName": "Lyra Starweave", "delta": -10, "reason": "Goblin arrow"}]),
        _dm_json("Your concentration shatters."),
    ]
    engine = CampaignPlayEngine(
        tmp_path, text_client=fake_dm, open5e_client=Open5eClient(allow_network=False)
    )
    state = engine.start_session("camp_spell", caster_campaign, player_character_index=0)
    # Level 3 Wizard has 4 first-level slots and 2 second-level slots
    assert state["partyState"][0]["spellSlots"]["1"] == {"max": 4, "used": 0}
    assert state["partyState"][0]["spellSlots"]["2"] == {"max": 2, "used": 0}

    # Cast Detect Magic (1st-level Concentration spell in Open5e SRD)
    s2 = engine.take_turn("camp_spell", caster_campaign, "I cast Detect Magic to scan the door.")
    assert s2["partyState"][0]["spellSlots"]["1"]["used"] == 1
    assert s2["partyState"][0]["concentration"]["spell"] == "Detect Magic"
    player_events = s2["messages"][-2]["ruleEvents"]
    assert any(ev["type"] == "spell" and ev["outcome"] == "CAST" for ev in player_events)
    assert any(ev["type"] == "concentration" and ev["outcome"] == "ACTIVE" for ev in player_events)

    # Binding ruling was forwarded to the AI DM prompt
    dm_prompt = fake_dm.generate_text.call_args_list[1].kwargs["prompt"]
    assert "BINDING OPEN5E 5E RULE ENGINE RULINGS" in dm_prompt

    # Taking 10 damage while concentrating triggers Concentration Save DC 10 (max(10, 10//2))
    s3 = engine.take_turn("camp_spell", caster_campaign, "I step forward cautiously.")
    assert s3["pendingCheck"] is not None
    assert "Concentration" in s3["pendingCheck"]["label"]
    assert s3["pendingCheck"]["dc"] == 10
    assert any(ev["outcome"] == "SAVE_REQUIRED" for ev in s3["messages"][-1]["ruleEvents"])

    # Failing the Concentration save (total 7 vs DC 10) drops Concentration automatically
    s4 = engine.take_turn(
        "camp_spell",
        caster_campaign,
        "I try to keep my focus.",
        roll_result={"expression": "1d20+2", "label": "Concentration Save", "rolls": [5], "total": 7},
    )
    assert s4["partyState"][0]["concentration"] is None
    assert any(ev["outcome"] == "BROKEN" for ev in s4["messages"][-2]["ruleEvents"])


def test_attack_resolution_and_open5e_monster_fallback(
    tmp_path: Path, caster_campaign: dict
) -> None:
    """Attacks resolve deterministically against enemy AC and missing monsters hydrate from Open5e."""
    fake_dm = MagicMock()
    fake_dm.generate_text.side_effect = [
        _dm_json("A goblin leaps out!", trigger_monsters=["Goblin"]),
        _dm_json("Your strike lands true!"),
        _dm_json("The goblin dodges!"),
    ]
    engine = CampaignPlayEngine(
        tmp_path, text_client=fake_dm, open5e_client=Open5eClient(allow_network=False)
    )
    s1 = engine.start_session("camp_atk", caster_campaign, player_character_index=0)

    # Goblin isn't in sample campaign.json, so Open5e SRD hydrated it (AC 15, HP 7)
    assert s1["combat"]["active"] is True
    goblin = next(c for c in s1["combat"]["combatants"] if "Goblin" in c["name"])
    assert goblin["ac"] == 15
    assert goblin["hp"] == 7
    assert any(ev["outcome"] == "OPEN5E_MONSTER" for ev in s1["messages"][0]["ruleEvents"])

    # Natural 20 -> CRITICAL HIT
    s2 = engine.take_turn(
        "camp_atk",
        caster_campaign,
        "I strike the Goblin with my staff!",
        roll_result={
            "expression": "1d20+3",
            "label": "Quarterstaff Attack",
            "rolls": [20],
            "total": 23,
            "isNat20": True,
            "isNat1": False,
        },
    )
    assert any(ev["outcome"] == "CRITICAL HIT" for ev in s2["messages"][-2]["ruleEvents"])

    # Roll 11 vs AC 15 -> MISS
    s3 = engine.take_turn(
        "camp_atk",
        caster_campaign,
        "I attack the Goblin again!",
        roll_result={
            "expression": "1d20+3",
            "label": "Quarterstaff Attack",
            "rolls": [8],
            "total": 11,
            "isNat20": False,
            "isNat1": False,
        },
    )
    assert any(ev["outcome"] == "MISS" for ev in s3["messages"][-2]["ruleEvents"])


def test_zero_hp_unconscious_death_saves_and_rests(
    tmp_path: Path, caster_campaign: dict
) -> None:
    """0 HP applies Unconscious + Death Saves; Short & Long Rests restore HP, Hit Dice, and slots."""
    fake_dm = MagicMock()
    fake_dm.generate_text.return_value = _dm_json("Adventure starts.")
    engine = CampaignPlayEngine(
        tmp_path, text_client=fake_dm, open5e_client=Open5eClient(allow_network=False)
    )
    engine.start_session("camp_rest", caster_campaign, player_character_index=0)

    # Drop player to 0 HP via tabletop -> Unconscious added automatically
    s_down = engine.update_tabletop(
        "camp_rest", caster_campaign, "updatePartyHp", {"memberIndex": 0, "hp": 0}
    )
    assert "Unconscious" in s_down["partyState"][0]["conditions"]

    # Direct Death Save rule tests (Nat 20, Nat 1, 3 successes -> Stabilized)
    rule_engine = Open5eRuleEngine(Open5eClient(allow_network=False))
    hero = copy.deepcopy(s_down["partyState"][0])
    ev_fail = rule_engine.apply_death_save_roll(hero, {"rolls": [1], "total": 1, "isNat1": True})
    assert ev_fail["outcome"] == "TWO_FAILURES"
    assert hero["deathSaves"]["failures"] == 2

    ev_nat20 = rule_engine.apply_death_save_roll(hero, {"rolls": [20], "total": 20, "isNat20": True})
    assert ev_nat20["outcome"] == "REGAINED_1_HP"
    assert hero["hp"] == 1
    assert "Unconscious" not in hero["conditions"]

    # Tabletop rollDeathSave works while at 0 HP
    s_ds = engine.update_tabletop("camp_rest", caster_campaign, "rollDeathSave", {"memberIndex": 0})
    assert s_ds["lastRuleEvents"][0]["type"] == "death_save"

    # Heal back above 0 HP, expend a spell slot, then test Short Rest and Long Rest
    engine.update_tabletop("camp_rest", caster_campaign, "updatePartyHp", {"memberIndex": 0, "hp": 10})
    s_slot = engine.update_tabletop(
        "camp_rest",
        caster_campaign,
        "toggleSpellSlot",
        {"memberIndex": 0, "slotType": "standard", "spellLevel": 1, "delta": 1},
    )
    assert s_slot["partyState"][0]["spellSlots"]["1"]["used"] == 1

    # Short Rest spends 1 Hit Die and heals
    s_short = engine.update_tabletop(
        "camp_rest", caster_campaign, "shortRest", {"memberIndex": 0, "spendHitDie": True}
    )
    assert s_short["partyState"][0]["hp"] > 10
    assert s_short["partyState"][0]["hitDice"]["remaining"] == 2

    # Long Rest restores full HP and all spell slots
    s_long = engine.update_tabletop("camp_rest", caster_campaign, "longRest", {})
    assert s_long["partyState"][0]["hp"] == s_long["partyState"][0]["maxHp"]
    assert s_long["partyState"][0]["spellSlots"]["1"]["used"] == 0
    assert s_long["partyState"][0]["hitDice"]["remaining"] == 3


def test_warlock_pact_magic_recharges_on_short_rest(caster_campaign: dict) -> None:
    """Warlock Pact Magic slots recharge on a 5e Short Rest."""
    rule_engine = Open5eRuleEngine(Open5eClient(allow_network=False))
    warlock_pc = caster_campaign["playerCharacters"][1]
    res = build_character_rule_resources(warlock_pc)
    assert res["pactSlots"] == {"level": 1, "max": 2, "used": 0}

    member = {
        "name": "Malakor",
        "characterClass": "Warlock",
        "level": 2,
        "hp": 10,
        "maxHp": 16,
        **res,
    }
    member["pactSlots"]["used"] = 2
    ev = rule_engine.apply_short_rest(member, warlock_pc, spend_hit_die=True, rng=random.Random(3))
    assert ev["outcome"] == "SHORT_REST"
    assert member["pactSlots"]["used"] == 0
    assert member["hp"] > 10
