"""D&D 5e character-creation spell rules (Open5e SRD) + DnD_SpellLists_1.0 spell selection."""

from __future__ import annotations

import json
import logging
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from open5e_client import (
    OPEN5E_SITE_URL,
    Open5eClient,
    get_open5e_client,
    proficiency_bonus_for_level,
)

logger = logging.getLogger(__name__)

DND_SPELL_LISTS_PATH = (Path(__file__).parent / "resources" / "dnd_spell_lists.json").resolve()

SPELLCASTING_CLASSES: tuple[str, ...] = (
    "Bard",
    "Cleric",
    "Druid",
    "Paladin",
    "Ranger",
    "Sorcerer",
    "Warlock",
    "Wizard",
)

VALID_SCHOOLS = frozenset(
    {
        "abjuration",
        "conjuration",
        "divination",
        "enchantment",
        "evocation",
        "illusion",
        "necromancy",
        "transmutation",
    }
)

# Official D&D 5e SRD / Open5e spell slot tables (levels 1..20, index 0 = level 1).
FULL_CASTER_SLOTS: tuple[dict[int, int], ...] = (
    {1: 2},
    {1: 3},
    {1: 4, 2: 2},
    {1: 4, 2: 3},
    {1: 4, 2: 3, 3: 2},
    {1: 4, 2: 3, 3: 3},
    {1: 4, 2: 3, 3: 3, 4: 1},
    {1: 4, 2: 3, 3: 3, 4: 2},
    {1: 4, 2: 3, 3: 3, 4: 3, 5: 1},
    {1: 4, 2: 3, 3: 3, 4: 3, 5: 2},
    {1: 4, 2: 3, 3: 3, 4: 3, 5: 2, 6: 1},
    {1: 4, 2: 3, 3: 3, 4: 3, 5: 2, 6: 1},
    {1: 4, 2: 3, 3: 3, 4: 3, 5: 2, 6: 1, 7: 1},
    {1: 4, 2: 3, 3: 3, 4: 3, 5: 2, 6: 1, 7: 1},
    {1: 4, 2: 3, 3: 3, 4: 3, 5: 2, 6: 1, 7: 1, 8: 1},
    {1: 4, 2: 3, 3: 3, 4: 3, 5: 2, 6: 1, 7: 1, 8: 1},
    {1: 4, 2: 3, 3: 3, 4: 3, 5: 2, 6: 1, 7: 1, 8: 1, 9: 1},
    {1: 4, 2: 3, 3: 3, 4: 3, 5: 3, 6: 1, 7: 1, 8: 1, 9: 1},
    {1: 4, 2: 3, 3: 3, 4: 3, 5: 3, 6: 2, 7: 1, 8: 1, 9: 1},
    {1: 4, 2: 3, 3: 3, 4: 3, 5: 3, 6: 2, 7: 2, 8: 1, 9: 1},
)

HALF_CASTER_SLOTS: tuple[dict[int, int], ...] = (
    {},
    {1: 2},
    {1: 3},
    {1: 3},
    {1: 4, 2: 2},
    {1: 4, 2: 2},
    {1: 4, 2: 3},
    {1: 4, 2: 3},
    {1: 4, 2: 3, 3: 2},
    {1: 4, 2: 3, 3: 2},
    {1: 4, 2: 3, 3: 3},
    {1: 4, 2: 3, 3: 3},
    {1: 4, 2: 3, 3: 3, 4: 1},
    {1: 4, 2: 3, 3: 3, 4: 1},
    {1: 4, 2: 3, 3: 3, 4: 2},
    {1: 4, 2: 3, 3: 3, 4: 2},
    {1: 4, 2: 3, 3: 3, 4: 3, 5: 1},
    {1: 4, 2: 3, 3: 3, 4: 3, 5: 1},
    {1: 4, 2: 3, 3: 3, 4: 3, 5: 2},
    {1: 4, 2: 3, 3: 3, 4: 3, 5: 2},
)

THIRD_CASTER_SLOTS: tuple[dict[int, int], ...] = (
    {},
    {},
    {1: 2},
    {1: 3},
    {1: 3},
    {1: 3},
    {1: 4, 2: 2},
    {1: 4, 2: 2},
    {1: 4, 2: 2},
    {1: 4, 2: 3},
    {1: 4, 2: 3},
    {1: 4, 2: 3},
    {1: 4, 2: 3, 3: 2},
    {1: 4, 2: 3, 3: 2},
    {1: 4, 2: 3, 3: 2},
    {1: 4, 2: 3, 3: 3},
    {1: 4, 2: 3, 3: 3},
    {1: 4, 2: 3, 3: 3},
    {1: 4, 2: 3, 3: 3, 4: 1},
    {1: 4, 2: 3, 3: 3, 4: 1},
)

# Warlock Pact Magic: (slot_count, slot_level) per level 1..20.
WARLOCK_PACT_SLOTS: tuple[tuple[int, int], ...] = (
    (1, 1),
    (2, 1),
    (2, 2),
    (2, 2),
    (2, 3),
    (2, 3),
    (2, 4),
    (2, 4),
    (2, 5),
    (2, 5),
    (3, 5),
    (3, 5),
    (3, 5),
    (3, 5),
    (3, 5),
    (3, 5),
    (4, 5),
    (4, 5),
    (4, 5),
    (4, 5),
)

# Exact 5e SRD / Open5e Cantrips Known per class for levels 1..20.
CANTRIPS_KNOWN_TABLE: dict[str, tuple[int, ...]] = {
    "Bard": (2, 2, 2, 3, 3, 3, 3, 3, 3, 4, 4, 4, 4, 4, 4, 4, 4, 4, 4, 4),
    "Cleric": (3, 3, 3, 4, 4, 4, 4, 4, 4, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5),
    "Druid": (2, 2, 2, 3, 3, 3, 3, 3, 3, 4, 4, 4, 4, 4, 4, 4, 4, 4, 4, 4),
    "Paladin": (0,) * 20,
    "Ranger": (0,) * 20,
    "Sorcerer": (4, 4, 4, 5, 5, 5, 5, 5, 5, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6, 6),
    "Warlock": (2, 2, 2, 3, 3, 3, 3, 3, 3, 4, 4, 4, 4, 4, 4, 4, 4, 4, 4, 4),
    "Wizard": (3, 3, 3, 4, 4, 4, 4, 4, 4, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5, 5),
    "Eldritch Knight": (0, 0, 2, 2, 2, 2, 2, 2, 2, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3, 3),
    "Arcane Trickster": (0, 0, 3, 3, 3, 3, 3, 3, 3, 4, 4, 4, 4, 4, 4, 4, 4, 4, 4, 4),
}

# Exact 5e SRD / Open5e Spells Known for known-spell casters (levels 1..20).
SPELLS_KNOWN_TABLE: dict[str, tuple[int, ...]] = {
    "Bard": (4, 5, 6, 7, 8, 9, 10, 11, 12, 14, 15, 15, 16, 18, 19, 19, 20, 22, 22, 22),
    "Ranger": (0, 2, 3, 3, 4, 4, 5, 5, 6, 6, 7, 7, 8, 8, 9, 9, 10, 10, 11, 11),
    "Sorcerer": (2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 12, 13, 13, 14, 14, 15, 15, 15, 15),
    "Warlock": (2, 3, 4, 5, 6, 7, 8, 9, 10, 10, 11, 11, 12, 12, 13, 13, 14, 14, 15, 15),
    "Eldritch Knight": (0, 0, 3, 4, 4, 4, 5, 6, 6, 7, 8, 8, 9, 10, 10, 11, 11, 11, 12, 13),
    "Arcane Trickster": (0, 0, 3, 4, 4, 4, 5, 6, 6, 7, 8, 8, 9, 10, 10, 11, 11, 11, 12, 13),
}

# Class configuration for 5e SRD / Open5e spellcasting rules.
CLASS_RULES_CONFIG: dict[str, dict[str, Any]] = {
    "Bard": {
        "spellListClass": "Bard",
        "progressionType": "full",
        "preparationStyle": "known",
        "ability": "Cha",
        "open5eSlug": "bard",
    },
    "Cleric": {
        "spellListClass": "Cleric",
        "progressionType": "full",
        "preparationStyle": "prepared",
        "ability": "Wis",
        "open5eSlug": "cleric",
    },
    "Druid": {
        "spellListClass": "Druid",
        "progressionType": "full",
        "preparationStyle": "prepared",
        "ability": "Wis",
        "open5eSlug": "druid",
    },
    "Paladin": {
        "spellListClass": "Paladin",
        "progressionType": "half",
        "preparationStyle": "prepared",
        "ability": "Cha",
        "open5eSlug": "paladin",
    },
    "Ranger": {
        "spellListClass": "Ranger",
        "progressionType": "half",
        "preparationStyle": "known",
        "ability": "Wis",
        "open5eSlug": "ranger",
    },
    "Sorcerer": {
        "spellListClass": "Sorcerer",
        "progressionType": "full",
        "preparationStyle": "known",
        "ability": "Cha",
        "open5eSlug": "sorcerer",
    },
    "Warlock": {
        "spellListClass": "Warlock",
        "progressionType": "pact",
        "preparationStyle": "known",
        "ability": "Cha",
        "open5eSlug": "warlock",
    },
    "Wizard": {
        "spellListClass": "Wizard",
        "progressionType": "full",
        "preparationStyle": "spellbook",
        "ability": "Int",
        "open5eSlug": "wizard",
    },
    "Eldritch Knight": {
        "spellListClass": "Wizard",
        "progressionType": "third",
        "preparationStyle": "known",
        "ability": "Int",
        "open5eSlug": "fighter",
        "preferredSchools": ("abjuration", "evocation"),
    },
    "Arcane Trickster": {
        "spellListClass": "Wizard",
        "progressionType": "third",
        "preparationStyle": "known",
        "ability": "Int",
        "open5eSlug": "rogue",
        "preferredSchools": ("enchantment", "illusion"),
        "requiredCantrips": ("Mage Hand",),
    },
}

# Iconic staple spells per class (exact names from DnD_SpellLists_1.0) used when auto-filling
# missing spells at character creation so every party member has cohesive, effective picks.
STAPLE_SPELLS_BY_CLASS: dict[str, dict[int, tuple[str, ...]]] = {
    "Bard": {
        0: ("Vicious Mockery", "Minor Illusion", "Mage Hand", "Prestidigitation"),
        1: ("Healing Word", "Faerie Fire", "Dissonant Whispers", "Tasha's Hideous Laughter", "Thunderwave"),
        2: ("Invisibility", "Shatter", "Hold Person", "Suggestion", "Heat Metal"),
        3: ("Hypnotic Pattern", "Dispel Magic", "Leomund's Tiny Hut", "Sending"),
        4: ("Dimension Door", "Polymorph", "Greater Invisibility", "Freedom of Movement"),
        5: ("Greater Restoration", "Hold Monster", "Animate Objects", "Mass Cure Wounds"),
        6: ("Mass Suggestion", "True Seeing", "Otto's Irresistible Dance"),
        7: ("Forcecage", "Teleport", "Regenerate"),
        8: ("Dominate Monster", "Power Word Stun", "Mind Blank"),
        9: ("Foresight", "True Polymorph", "Power Word Heal"),
    },
    "Cleric": {
        0: ("Sacred Flame", "Guidance", "Thaumaturgy", "Spare the Dying", "Light"),
        1: ("Bless", "Healing Word", "Guiding Bolt", "Shield of Faith", "Cure Wounds"),
        2: ("Spiritual Weapon", "Lesser Restoration", "Aid", "Hold Person", "Prayer of Healing"),
        3: ("Spirit Guardians", "Revivify", "Dispel Magic", "Mass Healing Word"),
        4: ("Banishment", "Death Ward", "Freedom of Movement", "Guardian of Faith"),
        5: ("Flame Strike", "Greater Restoration", "Mass Cure Wounds", "Raise Dead"),
        6: ("Heal", "Heroes' Feast", "Blade Barrier"),
        7: ("Conjure Celestial", "Fire Storm", "Plane Shift"),
        8: ("Holy Aura", "Antimagic Field", "Earthquake"),
        9: ("Mass Heal", "True Resurrection", "Gate"),
    },
    "Druid": {
        0: ("Produce Flame", "Guidance", "Shillelagh", "Thorn Whip"),
        1: ("Entangle", "Healing Word", "Faerie Fire", "Goodberry", "Thunderwave"),
        2: ("Pass without Trace", "Moonbeam", "Heat Metal", "Hold Person", "Spike Growth"),
        3: ("Call Lightning", "Conjure Animals", "Dispel Magic", "Daylight"),
        4: ("Polymorph", "Wall of Fire", "Blight", "Freedom of Movement"),
        5: ("Greater Restoration", "Wall of Stone", "Conjure Elemental", "Mass Cure Wounds"),
        6: ("Heal", "Sunbeam", "Heroes' Feast"),
        7: ("Fire Storm", "Plane Shift", "Reverse Gravity"),
        8: ("Sunburst", "Earthquake", "Animal Shapes"),
        9: ("Shapechange", "Foresight", "Storm of Vengeance"),
    },
    "Paladin": {
        1: ("Bless", "Shield of Faith", "Cure Wounds", "Thunderous Smite", "Command", "Wrathful Smite"),
        2: ("Find Steed", "Aid", "Lesser Restoration", "Branding Smite", "Magic Weapon"),
        3: ("Revivify", "Aura of Vitality", "Dispel Magic", "Blinding Smite"),
        4: ("Death Ward", "Banishment", "Aura of Purity", "Staggering Smite"),
        5: ("Destructive Wave", "Circle of Power", "Banishing Smite", "Raise Dead"),
    },
    "Ranger": {
        1: ("Hunter's Mark", "Goodberry", "Cure Wounds", "Ensnaring Strike", "Fog Cloud", "Hail of Thorns"),
        2: ("Pass without Trace", "Spike Growth", "Darkvision", "Lesser Restoration"),
        3: ("Conjure Animals", "Lightning Arrow", "Plant Growth", "Wind Wall"),
        4: ("Freedom of Movement", "Conjure Woodland Beings", "Stoneskin"),
        5: ("Swift Quiver", "Conjure Volley", "Tree Stride"),
    },
    "Sorcerer": {
        0: ("Fire Bolt", "Ray of Frost", "Mage Hand", "Minor Illusion", "Prestidigitation", "Shocking Grasp"),
        1: ("Shield", "Magic Missile", "Mage Armor", "Burning Hands", "Chromatic Orb", "Sleep"),
        2: ("Misty Step", "Scorching Ray", "Mirror Image", "Web", "Invisibility"),
        3: ("Fireball", "Counterspell", "Haste", "Fly", "Lightning Bolt"),
        4: ("Polymorph", "Greater Invisibility", "Dimension Door", "Banishment"),
        5: ("Animate Objects", "Cone of Cold", "Hold Monster", "Teleportation Circle"),
        6: ("Chain Lightning", "Disintegrate", "Globe of Invulnerability"),
        7: ("Teleport", "Finger of Death", "Prismatic Spray"),
        8: ("Sunburst", "Dominate Monster", "Earthquake"),
        9: ("Wish", "Meteor Swarm", "Time Stop"),
    },
    "Warlock": {
        0: ("Eldritch Blast", "Minor Illusion", "Mage Hand", "Prestidigitation"),
        1: ("Hex", "Armor of Agathys", "Hellish Rebuke", "Charm Person", "Arms of Hadar"),
        2: ("Misty Step", "Hold Person", "Invisibility", "Mirror Image", "Darkness"),
        3: ("Counterspell", "Hunger of Hadar", "Fly", "Hypnotic Pattern", "Dispel Magic"),
        4: ("Dimension Door", "Banishment", "Blight", "Hallucinatory Terrain"),
        5: ("Hold Monster", "Scrying", "Dream", "Contact Other Plane"),
        6: ("Mass Suggestion", "True Seeing", "Circle of Death"),
        7: ("Forcecage", "Plane Shift", "Finger of Death"),
        8: ("Dominate Monster", "Glibness", "Power Word Stun"),
        9: ("Foresight", "True Polymorph", "Power Word Kill"),
    },
    "Wizard": {
        0: ("Fire Bolt", "Mage Hand", "Prestidigitation", "Ray of Frost", "Minor Illusion"),
        1: ("Shield", "Magic Missile", "Mage Armor", "Detect Magic", "Find Familiar", "Sleep", "Burning Hands"),
        2: ("Misty Step", "Web", "Mirror Image", "Scorching Ray", "Invisibility", "Hold Person"),
        3: ("Fireball", "Counterspell", "Fly", "Dispel Magic", "Haste", "Leomund's Tiny Hut"),
        4: ("Polymorph", "Dimension Door", "Greater Invisibility", "Banishment", "Ice Storm"),
        5: ("Wall of Force", "Cone of Cold", "Animate Objects", "Hold Monster", "Teleportation Circle"),
        6: ("Disintegrate", "Chain Lightning", "Globe of Invulnerability", "True Seeing"),
        7: ("Forcecage", "Teleport", "Simulacrum", "Plane Shift"),
        8: ("Maze", "Mind Blank", "Sunburst", "Clone"),
        9: ("Wish", "Meteor Swarm", "Foresight", "Time Stop"),
    },
}


@lru_cache(maxsize=1)
def load_dnd_spell_lists() -> dict[str, Any]:
    """Load and cache the complete DnD_SpellLists_1.0 resource JSON for all 8 PHB classes."""
    with open(file=DND_SPELL_LISTS_PATH, mode="r", encoding="utf-8") as fh:
        return json.load(fh)


def _normalize_spell_key(name: str) -> str:
    """Normalize a spell name for resilient lookup across apostrophes and spacing."""
    cleaned = name.replace("\u2019", "'").replace("\u2018", "'").replace("`", "'").strip()
    cleaned = re.sub(r"\*+$", "", cleaned).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.lower()


def _ability_mod(score: Any, default: int = 2) -> int:
    try:
        numeric = int(score)
    except (TypeError, ValueError):
        return default
    return (numeric - 10) // 2


def _clamp_level(level: Any) -> int:
    try:
        val = int(level)
    except (TypeError, ValueError):
        return 1
    return max(1, min(20, val))


def resolve_canonical_class(character_class: str) -> str | None:
    """Resolve a free-form D&D class string (e.g. 'Life Domain Cleric') to a canonical caster name."""
    if not isinstance(character_class, str) or not character_class.strip():
        return None
    low = character_class.strip().lower()

    # Check third-caster subclasses before base Fighter/Rogue
    if "eldritch knight" in low:
        return "Eldritch Knight"
    if "arcane trickster" in low:
        return "Arcane Trickster"

    for cls in SPELLCASTING_CLASSES:
        if re.search(rf"\b{cls.lower()}\b", low):
            return cls
    return None


def get_class_spells(
    class_name: str,
    level: int | None = None,
    max_level: int | None = None,
    character_level: int | None = None,
    school: str | None = None,
    ritual_only: bool = False,
    search: str | None = None,
) -> list[dict[str, Any]]:
    """Query DnD_SpellLists_1.0 spells for any PHB spellcasting class with optional filters."""
    canonical = resolve_canonical_class(class_name)
    if canonical is None:
        raise ValueError(
            f"Unsupported spellcasting class '{class_name}'. "
            f"Supported classes: {', '.join(SPELLCASTING_CLASSES)}."
        )
    list_class = CLASS_RULES_CONFIG[canonical]["spellListClass"]
    resource = load_dnd_spell_lists()
    spells = (resource.get("classes") or {}).get(list_class) or []

    effective_max = max_level
    if character_level is not None:
        profile = detect_spellcasting_profile(canonical, character_level)
        char_cap = profile["maxSpellLevel"]
        if not profile["isSpellcaster"]:
            return []
        effective_max = char_cap if effective_max is None else min(effective_max, char_cap)

    norm_school = school.strip().lower() if isinstance(school, str) and school.strip() else None
    if norm_school is not None and norm_school not in VALID_SCHOOLS:
        raise ValueError(f"Unsupported magic school: {school}")

    query = search.strip().lower() if isinstance(search, str) and search.strip() else None

    results: list[dict[str, Any]] = []
    for spell in spells:
        s_level = spell["level"]
        if level is not None and s_level != level:
            continue
        if effective_max is not None and s_level > effective_max:
            continue
        if norm_school is not None and spell["school"].lower() != norm_school:
            continue
        if ritual_only and not spell.get("ritual", False):
            continue
        if query is not None and query not in spell["name"].lower():
            continue
        results.append(dict(spell))

    return results


def detect_spellcasting_profile(
    character_class: str,
    level: int,
    stats: dict[str, Any] | None = None,
    open5e_client: Open5eClient | None = None,
) -> dict[str, Any]:
    """Compute exact D&D 5e SRD (Open5e) spellcasting counts & caps at character creation."""
    lvl = _clamp_level(level)
    pb = proficiency_bonus_for_level(lvl)
    canonical = resolve_canonical_class(character_class)

    if canonical is None:
        return {
            "isSpellcaster": False,
            "canonicalClass": (character_class or "Adventurer").strip() or "Adventurer",
            "spellListClass": None,
            "level": lvl,
            "progressionType": "none",
            "preparationStyle": "none",
            "spellcastingAbility": None,
            "spellSaveDc": None,
            "spellAttackBonus": None,
            "cantripsCount": 0,
            "leveledSpellsCount": 0,
            "spellbookCount": None,
            "maxSpellLevel": 0,
            "pactSlotLevel": None,
            "mysticArcanumLevels": [],
            "spellSlots": {},
            "open5eClassUrl": f"{OPEN5E_SITE_URL}classes",
            "open5eSource": "open5e-rules",
        }

    cfg = CLASS_RULES_CONFIG[canonical]
    progression = cfg["progressionType"]
    prep_style = cfg["preparationStyle"]
    ability = cfg["ability"]
    stat_val = (stats or {}).get(ability) if isinstance(stats, dict) else None
    ability_mod = _ability_mod(stat_val, default=2)
    spell_save_dc = 8 + pb + ability_mod
    spell_attack_bonus = pb + ability_mod

    cantrips_count = CANTRIPS_KNOWN_TABLE[canonical][lvl - 1]
    spellbook_count: int | None = None
    pact_slot_level: int | None = None
    mystic_arcanum_levels: list[int] = []

    if progression == "full":
        slots = dict(FULL_CASTER_SLOTS[lvl - 1])
        max_spell_level = max(slots.keys()) if slots else 0
    elif progression == "half":
        slots = dict(HALF_CASTER_SLOTS[lvl - 1])
        max_spell_level = max(slots.keys()) if slots else 0
    elif progression == "third":
        slots = dict(THIRD_CASTER_SLOTS[lvl - 1])
        max_spell_level = max(slots.keys()) if slots else 0
    else:  # Warlock Pact Magic + Mystic Arcanum
        pact_count, pact_lvl = WARLOCK_PACT_SLOTS[lvl - 1]
        slots = {pact_lvl: pact_count}
        pact_slot_level = pact_lvl
        for arcanum_lvl, unlock_lvl in ((6, 11), (7, 13), (8, 15), (9, 17)):
            if lvl >= unlock_lvl:
                mystic_arcanum_levels.append(arcanum_lvl)
        max_spell_level = max([pact_lvl, *mystic_arcanum_levels])

    # Half-casters at level 1 and third-casters at levels 1-2 have not unlocked Spellcasting yet.
    if max_spell_level == 0 and cantrips_count == 0:
        return {
            "isSpellcaster": False,
            "canonicalClass": canonical,
            "spellListClass": cfg["spellListClass"],
            "level": lvl,
            "progressionType": progression,
            "preparationStyle": prep_style,
            "spellcastingAbility": ability,
            "spellSaveDc": None,
            "spellAttackBonus": None,
            "cantripsCount": 0,
            "leveledSpellsCount": 0,
            "spellbookCount": None,
            "maxSpellLevel": 0,
            "pactSlotLevel": None,
            "mysticArcanumLevels": [],
            "spellSlots": {},
            "open5eClassUrl": f"{OPEN5E_SITE_URL}classes/{cfg['open5eSlug']}",
            "open5eSource": "open5e-rules",
        }

    if prep_style == "known":
        leveled_count = SPELLS_KNOWN_TABLE[canonical][lvl - 1]
    elif prep_style == "spellbook":
        # Wizard prepares INT mod + level spells from a spellbook of 6 + 2*(level - 1) spells.
        spellbook_count = 6 + 2 * (lvl - 1)
        leveled_count = max(1, ability_mod + lvl)
    else:  # prepared (Cleric, Druid, Paladin)
        if progression == "half":
            leveled_count = max(1, ability_mod + (lvl // 2))
        else:
            leveled_count = max(1, ability_mod + lvl)

    open5e_source = "open5e-rules"
    client = open5e_client
    if client is not None and client.network_enabled:
        try:
            class_resp = client.query_category("classes", query=cfg["open5eSlug"], limit=1)
            open5e_source = class_resp.get("source", open5e_source)
        except Exception as exc:  # noqa: BLE001 - never block character creation
            logger.debug("Skipping optional Open5e class lookup for %s: %s", canonical, exc)

    return {
        "isSpellcaster": True,
        "canonicalClass": canonical,
        "spellListClass": cfg["spellListClass"],
        "level": lvl,
        "progressionType": progression,
        "preparationStyle": prep_style,
        "spellcastingAbility": ability,
        "spellSaveDc": spell_save_dc,
        "spellAttackBonus": spell_attack_bonus,
        "cantripsCount": cantrips_count,
        "leveledSpellsCount": leveled_count,
        "spellbookCount": spellbook_count,
        "maxSpellLevel": max_spell_level,
        "pactSlotLevel": pact_slot_level,
        "mysticArcanumLevels": mystic_arcanum_levels,
        "spellSlots": slots,
        "open5eClassUrl": f"{OPEN5E_SITE_URL}classes/{cfg['open5eSlug']}",
        "open5eSource": open5e_source,
    }


def _build_spell_description(
    spell_meta: dict[str, Any],
    existing_description: str,
    open5e_client: Open5eClient | None,
    fetch_descriptions: bool,
) -> str:
    """Return a clean spell description, enriching empty ones via Open5e + DnD_SpellLists_1.0."""
    cleaned = (existing_description or "").strip()
    if cleaned:
        return cleaned

    spell_name = spell_meta["name"]
    if fetch_descriptions and open5e_client is not None:
        try:
            resp = open5e_client.query_category("spells", query=spell_name, limit=3)
            target_key = _normalize_spell_key(spell_name)
            matched = next(
                (
                    item
                    for item in (resp.get("results") or [])
                    if _normalize_spell_key(str(item.get("name") or "")) == target_key
                ),
                None,
            )
            if matched and matched.get("description"):
                summary = matched.get("summary") or ""
                desc = re.sub(r"\s+", " ", str(matched["description"])).strip()
                if len(desc) > 220:
                    desc = desc[:217].rstrip() + "..."
                return f"{summary}. {desc}" if summary else desc
        except Exception as exc:  # noqa: BLE001 - graceful fallback
            logger.debug("Skipping Open5e spell detail fetch for %s: %s", spell_name, exc)

    school = spell_meta["school"].title()
    lvl = spell_meta["level"]
    lvl_txt = "Cantrip" if lvl == 0 else f"Level {lvl}"
    ritual_txt = ", Ritual" if spell_meta.get("ritual") else ""
    return f"{lvl_txt} {school}{ritual_txt} spell (D&D 5e PHB / Open5e)."


def _pick_fill_candidates(
    canonical_class: str,
    spell_list_class: str,
    spell_level: int,
    catalog_by_level: dict[int, list[dict[str, Any]]],
    exclude_keys: set[str],
    preferred_schools: tuple[str, ...] = (),
) -> list[dict[str, Any]]:
    """Return ordered official DnD_SpellLists_1.0 candidates at a given spell level."""
    level_spells = catalog_by_level.get(spell_level) or []
    by_key = {_normalize_spell_key(sp["name"]): sp for sp in level_spells}
    ordered: list[dict[str, Any]] = []
    seen = set(exclude_keys)

    # 1. Curated iconic class staples first (only if actually present in DnD_SpellLists_1.0)
    staples = (STAPLE_SPELLS_BY_CLASS.get(spell_list_class) or {}).get(spell_level) or ()
    for staple_name in staples:
        k = _normalize_spell_key(staple_name)
        sp = by_key.get(k)
        if sp is not None and k not in seen:
            if not preferred_schools or sp["school"] in preferred_schools:
                ordered.append(sp)
                seen.add(k)

    # 2. Subclass preferred schools next (e.g., Abjuration/Evocation for Eldritch Knight)
    if preferred_schools:
        for sp in level_spells:
            k = _normalize_spell_key(sp["name"])
            if k not in seen and sp["school"] in preferred_schools:
                ordered.append(sp)
                seen.add(k)

    # 3. Any remaining official DnD_SpellLists_1.0 spells at this level
    for sp in level_spells:
        k = _normalize_spell_key(sp["name"])
        if k not in seen:
            ordered.append(sp)
            seen.add(k)

    return ordered


def _parse_int_or_zero(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def enforce_character_creation_spells(
    character: dict[str, Any],
    open5e_client: Open5eClient | None = None,
    fetch_descriptions: bool = True,
) -> dict[str, Any]:
    """Validate and reconcile a character's spells using Open5e 5e rules + DnD_SpellLists_1.0.

    Mutates and returns the character dictionary so its `spells` list strictly contains legal
    spells from `DnD_SpellLists_1.0` matching the exact Open5e 5e cantrip and leveled-spell
    counts for the character's class, level, and spellcasting ability score.
    """
    if not isinstance(character, dict):
        return character

    client = open5e_client or get_open5e_client()
    char_class = str(character.get("characterClass") or "")
    level = _clamp_level(character.get("level", 1))
    stats = character.get("stats") if isinstance(character.get("stats"), dict) else {}

    profile = detect_spellcasting_profile(
        character_class=char_class,
        level=level,
        stats=stats,
        open5e_client=client,
    )

    if not profile["isSpellcaster"]:
        character["spells"] = []
        return character

    canonical = profile["canonicalClass"]
    list_class = profile["spellListClass"]
    cfg = CLASS_RULES_CONFIG[canonical]
    preferred_schools: tuple[str, ...] = tuple(cfg.get("preferredSchools") or ())
    required_cantrips: tuple[str, ...] = tuple(cfg.get("requiredCantrips") or ())
    spell_attack_bonus = int(profile["spellAttackBonus"] or 0)

    all_class_spells = get_class_spells(canonical, character_level=level)
    catalog_by_key: dict[str, dict[str, Any]] = {}
    catalog_by_level: dict[int, list[dict[str, Any]]] = {}
    for sp in all_class_spells:
        key = _normalize_spell_key(sp["name"])
        catalog_by_key[key] = sp
        catalog_by_level.setdefault(sp["level"], []).append(sp)

    pact_cap = profile["pactSlotLevel"] or profile["maxSpellLevel"]
    arcanum_levels = list(profile["mysticArcanumLevels"] or [])

    # Step 1: Partition AI-proposed legal spells into cantrips, standard leveled, and Mystic Arcanum
    kept_cantrips: list[dict[str, Any]] = []
    kept_leveled: list[dict[str, Any]] = []
    kept_arcanum: dict[int, dict[str, Any]] = {}
    seen_keys: set[str] = set()

    for raw_spell in character.get("spells") or []:
        if not isinstance(raw_spell, dict):
            continue
        raw_name = str(raw_spell.get("name") or "").strip()
        if not raw_name:
            continue
        key = _normalize_spell_key(raw_name)
        if key in seen_keys:
            continue
        official = catalog_by_key.get(key)
        if official is None:
            # Drop spells not on this class's DnD_SpellLists_1.0 list or above maxSpellLevel
            continue

        official_level = official["level"]
        normalized_entry = {
            "name": official["name"],
            "level": official_level,
            "description": _build_spell_description(
                official,
                str(raw_spell.get("description") or ""),
                client,
                fetch_descriptions,
            ),
            "bonus": _parse_int_or_zero(raw_spell.get("bonus"), default=spell_attack_bonus),
            "damage": _parse_int_or_zero(raw_spell.get("damage"), default=0),
        }

        if official_level == 0:
            kept_cantrips.append(normalized_entry)
            seen_keys.add(key)
        elif official_level in arcanum_levels:
            if official_level not in kept_arcanum:
                kept_arcanum[official_level] = normalized_entry
                seen_keys.add(key)
        elif official_level <= pact_cap:
            kept_leveled.append(normalized_entry)
            seen_keys.add(key)

    # Step 2: Reconcile Cantrips to exact Open5e count
    cantrips_target = int(profile["cantripsCount"])
    # Ensure required subclass cantrips (e.g., Mage Hand for Arcane Trickster)
    for req_name in required_cantrips:
        req_key = _normalize_spell_key(req_name)
        if req_key not in seen_keys and req_key in catalog_by_key and cantrips_target > 0:
            official = catalog_by_key[req_key]
            kept_cantrips.insert(
                0,
                {
                    "name": official["name"],
                    "level": 0,
                    "description": _build_spell_description(official, "", client, fetch_descriptions),
                    "bonus": spell_attack_bonus,
                    "damage": 0,
                },
            )
            seen_keys.add(req_key)

    if len(kept_cantrips) > cantrips_target:
        removed = kept_cantrips[cantrips_target:]
        for rem in removed:
            seen_keys.discard(_normalize_spell_key(rem["name"]))
        kept_cantrips = kept_cantrips[:cantrips_target]

    if len(kept_cantrips) < cantrips_target:
        candidates = _pick_fill_candidates(
            canonical, list_class, 0, catalog_by_level, seen_keys, preferred_schools
        )
        for official in candidates:
            if len(kept_cantrips) >= cantrips_target:
                break
            kept_cantrips.append(
                {
                    "name": official["name"],
                    "level": 0,
                    "description": _build_spell_description(official, "", client, fetch_descriptions),
                    "bonus": spell_attack_bonus,
                    "damage": 0,
                }
            )
            seen_keys.add(_normalize_spell_key(official["name"]))

    # Step 3: Reconcile Standard Leveled Spells to exact Open5e Known/Prepared count
    leveled_target = int(profile["leveledSpellsCount"])
    if len(kept_leveled) > leveled_target:
        # Prefer keeping higher-level + earliest picks cleanly within target count
        kept_leveled.sort(key=lambda sp: (-sp["level"], sp["name"]))
        removed = kept_leveled[leveled_target:]
        for rem in removed:
            seen_keys.discard(_normalize_spell_key(rem["name"]))
        kept_leveled = kept_leveled[:leveled_target]

    if len(kept_leveled) < leveled_target and pact_cap >= 1:
        # Fill across unlocked spell levels from highest unlocked down to 1st, cycling smoothly
        # so higher-level characters always receive signature spells at their highest slot level.
        unlocked_levels = list(range(pact_cap, 0, -1))
        per_level_queues = {
            slvl: _pick_fill_candidates(
                canonical, list_class, slvl, catalog_by_level, seen_keys, preferred_schools
            )
            for slvl in unlocked_levels
        }
        progressed = True
        while len(kept_leveled) < leveled_target and progressed:
            progressed = False
            for slvl in unlocked_levels:
                if len(kept_leveled) >= leveled_target:
                    break
                queue = per_level_queues[slvl]
                while queue and _normalize_spell_key(queue[0]["name"]) in seen_keys:
                    queue.pop(0)
                if queue:
                    official = queue.pop(0)
                    kept_leveled.append(
                        {
                            "name": official["name"],
                            "level": slvl,
                            "description": _build_spell_description(
                                official, "", client, fetch_descriptions
                            ),
                            "bonus": spell_attack_bonus,
                            "damage": 0,
                        }
                    )
                    seen_keys.add(_normalize_spell_key(official["name"]))
                    progressed = True

    # Step 4: Reconcile Warlock Mystic Arcanum (1 spell of each unlocked 6th-9th level)
    final_arcanum: list[dict[str, Any]] = []
    for arc_lvl in arcanum_levels:
        if arc_lvl in kept_arcanum:
            final_arcanum.append(kept_arcanum[arc_lvl])
        else:
            candidates = _pick_fill_candidates(
                canonical, list_class, arc_lvl, catalog_by_level, seen_keys
            )
            if candidates:
                official = candidates[0]
                final_arcanum.append(
                    {
                        "name": official["name"],
                        "level": arc_lvl,
                        "description": _build_spell_description(
                            official, "", client, fetch_descriptions
                        ),
                        "bonus": spell_attack_bonus,
                        "damage": 0,
                    }
                )
                seen_keys.add(_normalize_spell_key(official["name"]))

    final_spells = kept_cantrips + kept_leveled + final_arcanum
    final_spells.sort(key=lambda sp: (sp["level"], sp["name"]))
    character["spells"] = final_spells
    return character


def enforce_party_creation_spells(
    player_characters: list[dict[str, Any]],
    open5e_client: Open5eClient | None = None,
    fetch_descriptions: bool = True,
) -> list[dict[str, Any]]:
    """Validate and reconcile spells for every PlayerCharacter in a generated party."""
    if not isinstance(player_characters, list):
        return player_characters
    client = open5e_client or get_open5e_client()
    for pc in player_characters:
        if isinstance(pc, dict):
            enforce_character_creation_spells(
                pc,
                open5e_client=client,
                fetch_descriptions=fetch_descriptions,
            )
    return player_characters


def format_character_creation_spell_rules_for_prompt(
    character_level: int,
    character_class: str | None = None,
    stats: dict[str, Any] | None = None,
) -> str:
    """Format Open5e 5e creation spell rules + DnD_SpellLists_1.0 spell lists for AI prompts."""
    lvl = _clamp_level(character_level)

    if character_class:
        profile = detect_spellcasting_profile(character_class, lvl, stats=stats)
        if not profile["isSpellcaster"]:
            return (
                f"Open5e 5e Spellcasting Rule for Level {lvl} {profile['canonicalClass']}: "
                "Non-spellcaster at this level (0 cantrips, 0 spells — `spells` must be an empty list `[]`)."
            )

        canonical = profile["canonicalClass"]
        spells = get_class_spells(canonical, character_level=lvl)
        grouped: dict[int, list[str]] = {}
        for sp in spells:
            tag = "*" if sp.get("ritual") else ""
            grouped.setdefault(sp["level"], []).append(f"{sp['name']}{tag}")

        arcanum_note = (
            f" + 1 Mystic Arcanum spell each for levels {', '.join(str(x) for x in profile['mysticArcanumLevels'])}"
            if profile["mysticArcanumLevels"]
            else ""
        )
        spellbook_note = (
            f" (prepared from a spellbook of {profile['spellbookCount']} spells)"
            if profile["spellbookCount"]
            else ""
        )
        lines = [
            f"Open5e 5e Character Creation Spell Rules for Level {lvl} {canonical} "
            f"(https://open5e.com/ & DnD_SpellLists_1.0):",
            f"- Spellcasting Ability: {profile['spellcastingAbility']} "
            f"(Spell Save DC {profile['spellSaveDc']}, Spell Attack +{profile['spellAttackBonus']}).",
            f"- Exact Starting Spells: {profile['cantripsCount']} cantrip(s) + "
            f"{profile['leveledSpellsCount']} {profile['preparationStyle']} leveled spell(s) "
            f"(max spell level {profile['maxSpellLevel']}){spellbook_note}{arcanum_note}.",
            f"- Choose spells STRICTLY from this official DnD_SpellLists_1.0 {profile['spellListClass']} list (* = ritual):",
        ]
        for s_lvl in sorted(grouped):
            heading = "Cantrips (0)" if s_lvl == 0 else f"Level {s_lvl}"
            lines.append(f"  * {heading}: {', '.join(grouped[s_lvl])}")
        return "\n".join(lines)

    # Full-party creation summary across all 8 PHB spellcasting classes at Level `lvl`
    lines = [
        f"Open5e 5e & DnD_SpellLists_1.0 Character Creation Spell Rules at Level {lvl} (https://open5e.com/):",
        "- Select each spellcasting character's starting spells STRICTLY from their class's official DnD_SpellLists_1.0 list "
        "and follow these exact Open5e 5e creation counts:",
    ]
    for cls in SPELLCASTING_CLASSES:
        prof = detect_spellcasting_profile(cls, lvl)
        if not prof["isSpellcaster"]:
            lines.append(f"  * {cls}: No spells yet at Level {lvl} (`spells: []`).")
            continue
        ability = prof["spellcastingAbility"]
        if prof["preparationStyle"] == "known":
            arcanum = (
                f" + Mystic Arcanum ({'/'.join(f'L{x}' for x in prof['mysticArcanumLevels'])})"
                if prof["mysticArcanumLevels"]
                else ""
            )
            leveled_desc = f"{prof['leveledSpellsCount']} spells known{arcanum}"
        elif prof["preparationStyle"] == "spellbook":
            leveled_desc = (
                f"{ability} mod + {lvl} prepared spells (min 1) from spellbook of {prof['spellbookCount']}"
            )
        elif prof["progressionType"] == "half":
            leveled_desc = f"{ability} mod + {lvl // 2} prepared spells (min 1)"
        else:
            leveled_desc = f"{ability} mod + {lvl} prepared spells (min 1)"

        lines.append(
            f"  * {cls} ({ability}): {prof['cantripsCount']} cantrips, {leveled_desc}, "
            f"max spell level {prof['maxSpellLevel']}."
        )
    lines.append(
        "  * Non-spellcasters (Barbarian, Fighter, Monk, Rogue unless Eldritch Knight / Arcane Trickster L3+): "
        "0 cantrips, 0 spells (`spells: []`)."
    )
    return "\n".join(lines)
