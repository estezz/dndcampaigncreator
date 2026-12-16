"""Unit tests for Open5e + DnD_SpellLists_1.0 character-creation spell rules & selection."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

SRC_DIR = str(Path(__file__).resolve().parents[2] / "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

import main as flask_main  # noqa: E402
from campaign_generator import CampaignGenerator  # noqa: E402
from character_spells import (  # noqa: E402
    SPELLCASTING_CLASSES,
    STAPLE_SPELLS_BY_CLASS,
    detect_spellcasting_profile,
    enforce_character_creation_spells,
    format_character_creation_spell_rules_for_prompt,
    get_class_spells,
    load_dnd_spell_lists,
)
from open5e_client import Open5eClient  # noqa: E402


EXPECTED_CLASS_COUNTS: dict[str, int] = {
    "Bard": 120,
    "Cleric": 106,
    "Druid": 110,
    "Paladin": 45,
    "Ranger": 46,
    "Sorcerer": 129,
    "Warlock": 74,
    "Wizard": 215,
}


def test_dnd_spell_lists_resource_matches_pdf_counts_and_uniqueness() -> None:
    resource = load_dnd_spell_lists()
    classes = resource["classes"]
    assert set(classes.keys()) == set(SPELLCASTING_CLASSES)

    for cls, expected_count in EXPECTED_CLASS_COUNTS.items():
        spells = classes[cls]
        assert len(spells) == expected_count, f"Unexpected count for {cls}"
        names = [s["name"] for s in spells]
        assert len(names) == len(set(names)), f"Duplicate spell names in {cls}"

    # Verify every curated staple spell exists in DnD_SpellLists_1.0 at the exact level
    for cls, by_lvl in STAPLE_SPELLS_BY_CLASS.items():
        official_map = {(s["name"], s["level"]) for s in classes[cls]}
        for lvl, staple_names in by_lvl.items():
            for sname in staple_names:
                assert (sname, lvl) in official_map, f"Missing staple {cls} L{lvl}: {sname}"


def test_detect_spellcasting_profile_all_archetypes() -> None:
    # Full known caster: Bard L1 (CHA 16 -> +3)
    bard1 = detect_spellcasting_profile("Bard", 1, {"Cha": 16})
    assert bard1["isSpellcaster"] is True
    assert bard1["cantripsCount"] == 2
    assert bard1["leveledSpellsCount"] == 4
    assert bard1["maxSpellLevel"] == 1
    assert bard1["spellSaveDc"] == 13
    assert bard1["spellAttackBonus"] == 5

    # Full prepared caster: Life Domain Cleric L1 (WIS 16 -> +3 -> 4 prepared)
    cleric1 = detect_spellcasting_profile("Life Domain Cleric", 1, {"Wis": 16})
    assert cleric1["canonicalClass"] == "Cleric"
    assert cleric1["cantripsCount"] == 3
    assert cleric1["leveledSpellsCount"] == 4
    assert cleric1["maxSpellLevel"] == 1

    # Spellbook caster: Evocation Wizard L5 (INT 18 -> +4 -> 9 prepared, 14 in spellbook)
    wiz5 = detect_spellcasting_profile("Evocation Wizard", 5, {"Int": 18})
    assert wiz5["canonicalClass"] == "Wizard"
    assert wiz5["cantripsCount"] == 4
    assert wiz5["leveledSpellsCount"] == 9
    assert wiz5["spellbookCount"] == 14
    assert wiz5["maxSpellLevel"] == 3
    assert wiz5["spellSaveDc"] == 15
    assert wiz5["spellAttackBonus"] == 7

    # Half casters: Paladin & Ranger have NO spells at Level 1, unlock at Level 2
    pal1 = detect_spellcasting_profile("Paladin", 1, {"Cha": 16})
    assert pal1["isSpellcaster"] is False
    assert pal1["leveledSpellsCount"] == 0

    pal2 = detect_spellcasting_profile("Oath of Devotion Paladin", 2, {"Cha": 16})
    assert pal2["isSpellcaster"] is True
    assert pal2["cantripsCount"] == 0
    assert pal2["leveledSpellsCount"] == 4  # CHA +3 + level//2 (1)
    assert pal2["maxSpellLevel"] == 1

    rng1 = detect_spellcasting_profile("Ranger", 1, {"Wis": 14})
    assert rng1["isSpellcaster"] is False

    rng5 = detect_spellcasting_profile("Ranger", 5, {"Wis": 14})
    assert rng5["isSpellcaster"] is True
    assert rng5["cantripsCount"] == 0
    assert rng5["leveledSpellsCount"] == 4
    assert rng5["maxSpellLevel"] == 2

    # Pact Magic + Mystic Arcanum: Warlock L13
    lock13 = detect_spellcasting_profile("Warlock", 13, {"Cha": 20})
    assert lock13["cantripsCount"] == 4
    assert lock13["leveledSpellsCount"] == 12
    assert lock13["pactSlotLevel"] == 5
    assert lock13["mysticArcanumLevels"] == [6, 7]
    assert lock13["maxSpellLevel"] == 7

    # Third casters: Eldritch Knight & Arcane Trickster unlock at Level 3
    ek2 = detect_spellcasting_profile("Eldritch Knight", 2, {"Int": 14})
    assert ek2["isSpellcaster"] is False
    ek3 = detect_spellcasting_profile("Fighter (Eldritch Knight)", 3, {"Int": 14})
    assert ek3["isSpellcaster"] is True
    assert ek3["cantripsCount"] == 2
    assert ek3["leveledSpellsCount"] == 3
    assert ek3["maxSpellLevel"] == 1

    # Non-casters
    for non_caster in ("Fighter", "Barbarian", "Monk", "Rogue"):
        prof = detect_spellcasting_profile(non_caster, 5, {"Int": 10, "Wis": 10, "Cha": 10})
        assert prof["isSpellcaster"] is False
        assert prof["cantripsCount"] == 0
        assert prof["leveledSpellsCount"] == 0


def test_enforce_character_creation_spells_drops_illegal_and_fills_exact_counts() -> None:
    client = Open5eClient(allow_network=False)

    # 1. Non-caster with bogus AI spells -> cleared to []
    fighter: dict[str, Any] = {
        "name": "Garrick",
        "characterClass": "Fighter",
        "level": 3,
        "stats": {"Str": 16, "Dex": 12, "Con": 15, "Int": 10, "Wis": 11, "Cha": 10},
        "spells": [{"name": "Fireball", "level": 3, "description": "Boom", "bonus": 5, "damage": 28}],
    }
    enforce_character_creation_spells(fighter, open5e_client=client)
    assert fighter["spells"] == []

    # 2. Level 1 Cleric (WIS 16 -> 3 cantrips, 4 L1 spells) given illegal Wizard Fireball + 1 valid Bless
    cleric: dict[str, Any] = {
        "name": "Sister Mara",
        "characterClass": "Cleric",
        "level": 1,
        "stats": {"Str": 14, "Dex": 10, "Con": 14, "Int": 10, "Wis": 16, "Cha": 12},
        "spells": [
            {"name": "Fireball", "level": 3, "description": "Illegal for Cleric!", "bonus": 5, "damage": 28},
            {"name": "Bless", "level": 9, "description": "Buff allies", "bonus": 0, "damage": 0},
        ],
    }
    enforce_character_creation_spells(cleric, open5e_client=client)
    cantrips = [s for s in cleric["spells"] if s["level"] == 0]
    leveled = [s for s in cleric["spells"] if s["level"] > 0]
    official_cleric_l0_l1 = {
        (s["name"], s["level"]) for s in get_class_spells("Cleric", character_level=1)
    }

    assert len(cantrips) == 3
    assert len(leveled) == 4
    assert all((s["name"], s["level"]) in official_cleric_l0_l1 for s in cleric["spells"])
    assert not any(s["name"] == "Fireball" for s in cleric["spells"])
    # Bless was kept and its incorrect level (9) was corrected to 1
    bless = next(s for s in leveled if s["name"] == "Bless")
    assert bless["level"] == 1
    assert bless["description"] == "Buff allies"
    # Auto-filled spells must have non-empty descriptions
    assert all(s["description"].strip() for s in cleric["spells"])


def test_enforce_warlock_mystic_arcanum_and_arcane_trickster_mage_hand() -> None:
    client = Open5eClient(allow_network=False)

    warlock11: dict[str, Any] = {
        "name": "Malakor",
        "characterClass": "Warlock",
        "level": 11,
        "stats": {"Cha": 18},
        "spells": [],
    }
    enforce_character_creation_spells(warlock11, open5e_client=client)
    cantrips = [s for s in warlock11["spells"] if s["level"] == 0]
    pact_spells = [s for s in warlock11["spells"] if 1 <= s["level"] <= 5]
    arcanum_6 = [s for s in warlock11["spells"] if s["level"] == 6]
    assert len(cantrips) == 4
    assert len(pact_spells) == 11
    assert len(arcanum_6) == 1
    assert any(s["name"] == "Eldritch Blast" for s in cantrips)

    trickster3: dict[str, Any] = {
        "name": "Vex",
        "characterClass": "Arcane Trickster Rogue",
        "level": 3,
        "stats": {"Int": 16},
        "spells": [],
    }
    enforce_character_creation_spells(trickster3, open5e_client=client)
    t_cantrips = [s for s in trickster3["spells"] if s["level"] == 0]
    t_leveled = [s for s in trickster3["spells"] if s["level"] > 0]
    assert len(t_cantrips) == 3
    assert any(s["name"] == "Mage Hand" for s in t_cantrips)
    assert len(t_leveled) == 3
    assert all(s["level"] == 1 for s in t_leveled)


def test_campaign_generation_enforces_creation_spells_for_all_party_members(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FLASK_DEBUG", "1")
    captured_prompts: list[str] = []
    generator = CampaignGenerator(open5e_client=Open5eClient(allow_network=False))
    orig_gen = generator.text_client.generate_text

    def spy_gen(prompt: str, schema: Any = None) -> str:
        captured_prompts.append(prompt)
        return orig_gen(prompt=prompt, schema=schema)

    monkeypatch.setattr(generator.text_client, "generate_text", spy_gen)

    campaign = generator.generate_campaign(
        {
            "campaignSetting": "Sunken Spire",
            "partySize": "4",
            "characterLevel": "3",
            "numberOfSessions": "2",
            "numberOfHoursPerSession": "3",
            "storyLine": "Retrieve the astral compass.",
        }
    )

    assert captured_prompts
    assert "DnD_SpellLists_1.0" in captured_prompts[0]
    assert "Open5e 5e" in captured_prompts[0]

    pcs = campaign.json["playerCharacters"]
    assert len(pcs) == 4
    for pc in pcs:
        profile = detect_spellcasting_profile(pc["characterClass"], pc["level"], pc.get("stats"))
        if not profile["isSpellcaster"]:
            assert pc["spells"] == [], f"Non-caster {pc['characterClass']} should have no spells"
        else:
            official = {
                (s["name"], s["level"])
                for s in get_class_spells(profile["canonicalClass"], character_level=pc["level"])
            }
            cantrips = [s for s in pc["spells"] if s["level"] == 0]
            leveled = [s for s in pc["spells"] if s["level"] > 0]
            assert len(cantrips) == profile["cantripsCount"]
            assert len(leveled) == profile["leveledSpellsCount"] + len(profile["mysticArcanumLevels"])
            assert all((s["name"], s["level"]) in official for s in pc["spells"])


def test_format_prompt_rules_single_class_and_party() -> None:
    pal1_txt = format_character_creation_spell_rules_for_prompt(1, character_class="Paladin")
    assert "Non-spellcaster at this level" in pal1_txt

    bard3_txt = format_character_creation_spell_rules_for_prompt(3, character_class="Bard", stats={"Cha": 16})
    assert "2 cantrip(s) + 6 known leveled spell(s)" in bard3_txt
    assert "Vicious Mockery" in bard3_txt
    assert "Shatter" in bard3_txt
    assert "Fireball" not in bard3_txt  # Not on Bard list

    party_txt = format_character_creation_spell_rules_for_prompt(5)
    for cls in SPELLCASTING_CLASSES:
        assert cls in party_txt


def test_flask_spell_list_and_character_rules_endpoints(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLASK_DEBUG", "1")
    client = flask_main.app.test_client()

    summary_resp = client.get("/api/resources/spell-lists")
    assert summary_resp.status_code == 200
    assert summary_resp.get_json()["classes"] == EXPECTED_CLASS_COUNTS

    cleric_resp = client.get("/api/resources/spell-lists?class=Cleric&level=1&ritual=1")
    assert cleric_resp.status_code == 200
    cleric_data = cleric_resp.get_json()
    assert cleric_data["count"] >= 2
    assert all(sp["ritual"] and sp["level"] == 1 for sp in cleric_data["spells"])

    bad_cls = client.get("/api/resources/spell-lists?class=Artificer")
    assert bad_cls.status_code == 400

    rules_resp = client.get("/api/rules/character-spells?class=Wizard&level=3&int=16")
    assert rules_resp.status_code == 200
    rules_data = rules_resp.get_json()
    assert rules_data["profile"]["cantripsCount"] == 3
    assert rules_data["profile"]["leveledSpellsCount"] == 6  # INT +3 + level 3
    assert rules_data["profile"]["maxSpellLevel"] == 2
    assert rules_data["legalSpellCount"] == 16 + 30 + 34  # L0 + L1 + L2 Wizard spells

    missing_cls = client.get("/api/rules/character-spells?level=3")
    assert missing_cls.status_code == 400
