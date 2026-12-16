# Open5e / D&D 5e SRD Character Creation Reference Tables

Quick lookup tables aligned with `https://open5e.com/` (5e SRD) and `src/character_spells.py`.

## Proficiency Bonus by Level

| Character Level | Proficiency Bonus (`stats.PB`) |
| :---: | :---: |
| 1 – 4 | +2 |
| 5 – 8 | +3 |
| 9 – 12 | +4 |
| 13 – 16 | +5 |
| 17 – 20 | +6 |

## Class Hit Dice, Saving Throws & Spellcasting Ability

| Class | Hit Die | Fixed HP / Level (after Lvl 1) | Saving Throws | Spellcasting Progression | Spellcasting Ability |
| :--- | :---: | :---: | :--- | :--- | :---: |
| Barbarian | d12 | 7 + CON | STR, CON | None | — |
| Bard | d8 | 5 + CON | DEX, CHA | Full (Known) | CHA |
| Cleric | d8 | 5 + CON | WIS, CHA | Full (Prepared: `lvl + WIS`) | WIS |
| Druid | d8 | 5 + CON | INT, WIS | Full (Prepared: `lvl + WIS`) | WIS |
| Fighter | d10 | 6 + CON | STR, CON | None (Third at Lvl 3 if Eldritch Knight) | INT (EK) |
| Monk | d8 | 5 + CON | STR, DEX | None | — |
| Paladin | d10 | 6 + CON | WIS, CHA | Half from Lvl 2 (Prepared: `floor(lvl/2) + CHA`) | CHA |
| Ranger | d10 | 6 + CON | STR, DEX | Half from Lvl 2 (Known) | WIS |
| Rogue | d8 | 5 + CON | DEX, INT | None (Third at Lvl 3 if Arcane Trickster) | INT (AT) |
| Sorcerer | d6 | 4 + CON | CON, CHA | Full (Known) | CHA |
| Warlock | d8 | 5 + CON | WIS, CHA | Pact Magic (Known) | CHA |
| Wizard | d6 | 4 + CON | INT, WIS | Full (Spellbook: `6 + 2*(lvl - 1)`) | INT |

## Standard Array & Ability Modifiers

- **Standard Array:** `15, 14, 13, 12, 10, 8` (before racial Ability Score Increases).
- **Modifier Formula:** `floor((score - 10) / 2)`.
- **Spell Save DC:** `8 + PB + spellcasting_mod`.
- **Spell Attack Bonus:** `+PB + spellcasting_mod`.

## Common SRD Races (Open5e `/v1/races/`)

| Race | Speed | Key Racial Traits |
| :--- | :---: | :--- |
| Dwarf | 25 ft | Darkvision (60 ft), Dwarven Resilience, Stonecunning |
| Elf | 30 ft | Darkvision (60 ft), Keen Senses (Perception), Fey Ancestry, Trance |
| Halfling | 25 ft | Lucky, Brave, Halfling Nimbleness |
| Human | 30 ft | +1 to all ability scores, Extra Language |
| Dragonborn | 30 ft | Draconic Ancestry, Breath Weapon, Damage Resistance |
| Gnome | 25 ft | Darkvision (60 ft), Gnome Cunning |
| Half-Elf | 30 ft | Darkvision (60 ft), Fey Ancestry, Skill Versatility |
| Half-Orc | 30 ft | Darkvision (60 ft), Menacing, Relentless Endurance, Savage Attacks |
| Tiefling | 30 ft | Darkvision (60 ft), Hellish Resistance, Infernal Legacy |

## Spell Slot Summary (Levels 1–10)

### Full Casters (Bard, Cleric, Druid, Sorcerer, Wizard)

| Level | 1st | 2nd | 3rd | 4th | 5th |
| :---: | :---: | :---: | :---: | :---: | :---: |
| 1 | 2 | — | — | — | — |
| 2 | 3 | — | — | — | — |
| 3 | 4 | 2 | — | — | — |
| 4 | 4 | 3 | — | — | — |
| 5 | 4 | 3 | 2 | — | — |
| 6 | 4 | 3 | 3 | — | — |
| 7 | 4 | 3 | 3 | 1 | — |
| 8 | 4 | 3 | 3 | 2 | — |
| 9 | 4 | 3 | 3 | 3 | 1 |
| 10 | 4 | 3 | 3 | 3 | 2 |

### Half Casters (Paladin, Ranger)

| Level | 1st | 2nd | 3rd |
| :---: | :---: | :---: | :---: |
| 1 | — | — | — |
| 2 | 2 | — | — |
| 3 – 4 | 3 | — | — |
| 5 – 6 | 4 | 2 | — |
| 7 – 8 | 4 | 3 | — |
| 9 – 10 | 4 | 3 | 2 |

### Warlock Pact Magic

| Level | Pact Slots | Slot Level |
| :---: | :---: | :---: |
| 1 | 1 | 1st |
| 2 | 2 | 1st |
| 3 – 4 | 2 | 2nd |
| 5 – 6 | 2 | 3rd |
| 7 – 8 | 2 | 4th |
| 9 – 10 | 2 | 5th |

For levels 11–20 and exact per-class Cantrips/Spells Known tables, see `src/character_spells.py`.
