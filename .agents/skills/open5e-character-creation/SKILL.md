---
name: open5e-character-creation
description: >-
  Guides the agent on using Open5e D&D 5e SRD rules and DnD_SpellLists_1.0 when
  creating, updating, validating, or troubleshooting player character sheets,
  ability scores, Hit Points, AC, proficiencies, racial traits, class features,
  and starting spells in this project. Use when modifying character generation,
  character-sheet templates, spell enforcement, or Open5e rules integration.
---

# Open5e D&D 5e Character Creation Rules

Follow this runbook whenever generating, editing, or implementing code that creates or validates D&D 5e player characters in this repository.

For full 5e SRD reference tables (Hit Dice, Proficiency Bonus, Spell Slots, Cantrips/Spells Known, and Open5e API categories), read [references/srd_tables.md](./references/srd_tables.md).

## Key Project Modules & Data Sources

| Component                               | Path                                                                             | Role                                                                                                                                              |
|:--------------------------------------- |:-------------------------------------------------------------------------------- |:------------------------------------------------------------------------------------------------------------------------------------------------- |
| Open5e API client & SRD cache           | `src/open5e_client.py`                                                           | Queries `https://api.open5e.com/v1/` (`classes`, `races`, `spells`, `monsters`, `conditions`, `sections`, `magicitems`) with offline SRD fallback |
| Character creation spell rules          | `src/character_spells.py`                                                        | Enforces Open5e 5e cantrip counts, spells known/prepared/spellbook, spell slots, Spell Save DC, and Spell Attack Bonus                            |
| Class spell lists resource              | `src/resources/dnd_spell_lists.json`                                             | Official `DnD_SpellLists_1.0` spell lists for all 8 PHB spellcasting classes                                                                      |
| Character Pydantic schema               | `src/campaign.py`                                                                | Defines `PlayerCharacter`, `StatBlock`, `Skill`, `Spell`, `Attack`, `Equipment`, `FeaturesAndTraits`, `Money`                                     |
| Campaign & party generation             | `src/campaign_generator.py`                                                      | Generates party sheets (`generate_campaign`, `_ensure_party_character_sheets`, `update_campaign_from_inputs`, `edit_player_character`)            |
| Character sheet template & print layout | `src/templates/player_character_sheets.html`, `src/templates/campaign_style.css` | Renders full-width spellcasting grimoires and printable spell-slot checkboxes (`10pt × 10pt`)                                                     |

## Workflow: Creating or Validating a 5e Character

### 1. Ground Rules with Open5e

1. Query `Open5eClient.query_category("classes", query=<class_slug>, limit=1)` and `Open5eClient.query_category("races", query=<race_slug>, limit=1)` via `get_open5e_client()` in `src/open5e_client.py` (falls back gracefully to built-in SRD data when offline).
2. Use `Open5eClient.format_rules_guidance_for_campaign_prompt(level)` and `format_character_creation_spell_rules_for_prompt(level)` whenever building AI prompts that generate or edit characters.

### 2. Core Stats, HP, Proficiency & AC Rules (`PlayerCharacter.stats`)

Ensure every `PlayerCharacter` conforms to 5e SRD math:

- **Ability Modifier:** `floor((score - 10) / 2)` for `Str`, `Dex`, `Con`, `Int`, `Wis`, `Cha`.
- **Proficiency Bonus (`stats.PB`):** `proficiency_bonus_for_level(level)` (`+2` at levels 1–4, `+3` at 5–8, `+4` at 9–12, `+5` at 13–16, `+6` at 17–20).
- **Initiative (`stats.Initiative`):** Equals Dexterity modifier (plus any explicit class/feat bonus).
- **Max HP (`stats.HP`):**
  - Level 1: `hit_die_max + con_mod` (minimum 1).
  - Levels `2..N`: add `max(1, (hit_die_max // 2 + 1) + con_mod)` per level (fixed average).
- **Armor Class (`stats.AC`):** Single integer (never two AC numbers). Compute from equipped armor/shield + Dexterity modifier (respecting medium armor `+2` cap and heavy armor no-Dex rule) or class unarmored defense.
- **Speed (`stats.Speed`):** Match the character's Open5e race speed (e.g., `25` for Dwarf/Halfling/Gnome, `30` for Human/Elf/Tiefling/Dragonborn/Half-Orc/Half-Elf).
- **Attack Bonus:** `PB + Str mod` (melee / thrown) or `PB + Dex mod` (finesse / ranged).

### 3. Class & Race Features and Proficiencies

- Populate `proficienciesArmor`, `proficienciesWeapons`, `proficienciesTools`, and `proficienciesLanguages` from the Open5e class and race definitions.
- Include level-appropriate class features (e.g., Second Wind, Sneak Attack, Rage, Channel Divinity, Arcane Recovery) and racial traits (e.g., Darkvision, Fey Ancestry, Dwarven Resilience, Lucky) in `features`.
- Ensure party size matches `partySize`: one distinct `PlayerCharacter` per player.

### 4. Spellcasting & Spell Selection (Mandatory Enforcement)

Always call `enforce_character_creation_spells(pc, open5e_client=client)` or `enforce_party_creation_spells(pcs, open5e_client=client)` from `src/character_spells.py` after any AI generation, party sync, input update, or AI character edit. This guarantees:

- Non-casters (and level-1 Paladins/Rangers or level 1–2 Eldritch Knights/Arcane Tricksters) receive zero leveled spells.
- Every spell belongs to the character's official class list in `src/resources/dnd_spell_lists.json` and does not exceed their maximum castable spell level.
- Exact cantrip counts and exact leveled-spell counts (Known, Prepared = `level + mod` / `floor(level/2) + mod`, or Wizard Spellbook = `6 + 2 * (level - 1)`).
- Exact `spellcasting` metadata (`ability`, `spellSaveDC`, `spellAttackBonus`, `spellSlots`, `pactSlots`, `cantripsKnown`, `leveledSpellsCount`) so printable spell-slot checkboxes render accurately on both screen and PDF.

### 5. HTTP Endpoints for Live Inspection

- `GET /api/rules/open5e/search?q=<term>&category=<cat>` — search Open5e 5e rules.
- `GET /api/rules/open5e/<category>` — query `classes`, `races`, `spells`, `monsters`, `conditions`, `sections`, or `magicitems`.
- `GET /api/resources/spell-lists?class=<Class>&characterLevel=<N>` — inspect legal `DnD_SpellLists_1.0` spells.
- `GET /api/rules/character-spells?class=<Class>&level=<N>&int=<I>&wis=<W>&cha=<C>` — preview the exact Open5e creation spellcasting profile and legal spells.

## Validation & Testing

After modifying any character creation, Open5e, or spell logic, run the project virtual environment test suite:

```bash
.venv/bin/pytest test/unit/test_open5e.py test/unit/test_character_spells.py test/unit/test_player_character_sheets.py -q
```

Before finishing, run the full unit test suite (excluding the pre-existing legacy `test_campaign_generator.py`):

```bash
.venv/bin/pytest test/unit/ --ignore=test/unit/test_campaign_generator.py -q
```
