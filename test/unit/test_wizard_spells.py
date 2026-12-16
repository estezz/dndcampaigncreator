"""Unit tests for the D&D 5e Wizard Spells resource, prompt helper, and API endpoint."""

from __future__ import annotations

import pytest


EXPECTED_COUNTS_BY_LEVEL = {
    0: 16,
    1: 30,
    2: 34,
    3: 29,
    4: 23,
    5: 23,
    6: 20,
    7: 15,
    8: 13,
    9: 12,
}


class TestWizardSpellsResource:
    """Validate integrity, counts, schools, rituals, and filtering of wizard_spells.json."""

    def test_resource_has_exact_phb_wizard_counts_and_unique_names(self) -> None:
        from wizard_spells import VALID_SCHOOLS, load_wizard_spells_resource

        resource = load_wizard_spells_resource()
        spells = resource["spells"]
        assert resource["class"] == "Wizard"
        assert len(spells) == 215
        assert resource["totalSpells"] == len(spells)

        names = [s["name"] for s in spells]
        assert len(names) == len(set(names)), "Duplicate spell names detected"

        by_level: dict[int, int] = {}
        for spell in spells:
            assert spell["school"] in VALID_SCHOOLS
            assert isinstance(spell["ritual"], bool)
            by_level[spell["level"]] = by_level.get(spell["level"], 0) + 1

        assert by_level == EXPECTED_COUNTS_BY_LEVEL

    def test_ritual_tags_match_phb_wizard_list(self) -> None:
        from wizard_spells import get_wizard_spells

        rituals = {s["name"] for s in get_wizard_spells(ritual_only=True)}
        expected_rituals = {
            "Alarm",
            "Comprehend Languages",
            "Detect Magic",
            "Find Familiar",
            "Identify",
            "Illusory Script",
            "Tenser's Floating Disk",
            "Unseen Servant",
            "Gentle Repose",
            "Magic Mouth",
            "Feign Death",
            "Leomund's Tiny Hut",
            "Phantom Steed",
            "Water Breathing",
            "Contact Other Plane",
            "Rary's Telepathic Bond",
            "Drawmij's Instant Summons",
        }
        assert rituals == expected_rituals

    def test_character_level_progression_and_filtering(self) -> None:
        from wizard_spells import (
            format_wizard_spells_for_prompt,
            get_wizard_spells,
            max_wizard_spell_level_for_character_level,
        )

        assert max_wizard_spell_level_for_character_level(1) == 1
        assert max_wizard_spell_level_for_character_level(2) == 1
        assert max_wizard_spell_level_for_character_level(3) == 2
        assert max_wizard_spell_level_for_character_level(5) == 3
        assert max_wizard_spell_level_for_character_level(17) == 9
        assert max_wizard_spell_level_for_character_level(20) == 9

        lvl1_wizard_spells = get_wizard_spells(character_level=2)
        assert len(lvl1_wizard_spells) == 16 + 30
        assert all(s["level"] <= 1 for s in lvl1_wizard_spells)

        evocation_lvl3 = get_wizard_spells(level=3, school="evocation")
        evoc_names = {s["name"] for s in evocation_lvl3}
        assert {"Fireball", "Lightning Bolt", "Leomund's Tiny Hut", "Sending"} == evoc_names

        search_res = get_wizard_spells(search="mordenkainen")
        assert len(search_res) == 4

        prompt_block = format_wizard_spells_for_prompt(character_level=3)
        assert "- Cantrips (0):" in prompt_block
        assert "- Level 1:" in prompt_block
        assert "- Level 2:" in prompt_block
        assert "- Level 3:" not in prompt_block
        assert "Fireball" not in prompt_block
        assert "Find Familiar*" in prompt_block
        assert "Misty Step" in prompt_block


class TestWizardSpellsAPI:
    """Verify /api/resources/wizard-spells filtering and validation."""

    def test_api_returns_filtered_wizard_spells(self, monkeypatch) -> None:
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from main import app

        app.testing = True
        with app.test_client() as client:
            all_resp = client.get("/api/resources/wizard-spells")
            assert all_resp.status_code == 200
            all_data = all_resp.get_json()
            assert all_data["class"] == "Wizard"
            assert all_data["count"] == 215

            filtered_resp = client.get(
                "/api/resources/wizard-spells?characterLevel=5&school=evocation&ritual=1"
            )
            assert filtered_resp.status_code == 200
            filtered_data = filtered_resp.get_json()
            assert [s["name"] for s in filtered_data["spells"]] == ["Leomund's Tiny Hut"]

            assert client.get("/api/resources/wizard-spells?school=invalid").status_code == 400
            assert client.get("/api/resources/wizard-spells?level=99").status_code == 400
            assert client.get("/api/resources/wizard-spells?level=abc").status_code == 400
