"""Canonical D&D 5e Player's Handbook Wizard spell list loader and prompt helper."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

WIZARD_SPELLS_PATH = (Path(__file__).parent / "resources" / "wizard_spells.json").resolve()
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


@lru_cache(maxsize=1)
def load_wizard_spells_resource() -> dict[str, Any]:
    """Load and cache the canonical Wizard spells resource JSON."""
    with open(file=WIZARD_SPELLS_PATH, mode="r", encoding="utf-8") as fh:
        data = json.load(fh)
    return data


def max_wizard_spell_level_for_character_level(character_level: int) -> int:
    """Return the highest spell slot level a D&D 5e Wizard unlocks at the given character level."""
    clamped = max(1, min(20, int(character_level)))
    return min(9, (clamped + 1) // 2)


def get_wizard_spells(
    level: int | None = None,
    max_level: int | None = None,
    character_level: int | None = None,
    school: str | None = None,
    ritual_only: bool = False,
    search: str | None = None,
) -> list[dict[str, Any]]:
    """Query Wizard spells with optional filters for level, character level, school, ritual, and text."""
    resource = load_wizard_spells_resource()
    spells = resource.get("spells") or []

    effective_max_level = max_level
    if character_level is not None:
        char_cap = max_wizard_spell_level_for_character_level(character_level)
        effective_max_level = char_cap if effective_max_level is None else min(effective_max_level, char_cap)

    normalized_school = school.strip().lower() if isinstance(school, str) and school.strip() else None
    if normalized_school is not None and normalized_school not in VALID_SCHOOLS:
        raise ValueError(f"Unsupported magic school: {school}")

    query = search.strip().lower() if isinstance(search, str) and search.strip() else None

    results: list[dict[str, Any]] = []
    for spell in spells:
        spell_level = spell["level"]
        if level is not None and spell_level != level:
            continue
        if effective_max_level is not None and spell_level > effective_max_level:
            continue
        if normalized_school is not None and spell["school"].lower() != normalized_school:
            continue
        if ritual_only and not spell.get("ritual", False):
            continue
        if query is not None and query not in spell["name"].lower():
            continue
        results.append(dict(spell))

    return results


def format_wizard_spells_for_prompt(character_level: int) -> str:
    """Build a compact prompt reference listing legal 5e Wizard spells for a given character level."""
    max_slot = max_wizard_spell_level_for_character_level(character_level)
    eligible = get_wizard_spells(max_level=max_slot)

    grouped: dict[int, list[str]] = {}
    for spell in eligible:
        tag = "*" if spell.get("ritual") else ""
        grouped.setdefault(spell["level"], []).append(f"{spell['name']}{tag}")

    lines = [
        f"Official D&D 5e Wizard Spells available at Character Level {character_level} "
        f"(Cantrips through Level {max_slot}; * = ritual):"
    ]
    for lvl in sorted(grouped):
        heading = "Cantrips (0)" if lvl == 0 else f"Level {lvl}"
        lines.append(f"- {heading}: {', '.join(grouped[lvl])}")
    return "\n".join(lines)
