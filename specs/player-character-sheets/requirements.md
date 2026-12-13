# Feature Spec: Player Character Sheets

- **Area Prefix:** `REQ-PCS`
- **Status:** Complete
- **Related Code:**
  - `src/campaign.py` (`PlayerCharacter`, `StatBlock`, `Skill`, `Attack`, `Spell`, `Equipment`, `FeaturesAndTraits`, `Money`, `Image`)
  - `src/templates/player_character_sheets.html`
  - `src/templates/campaign_style.css`
  - `test/generate_pc_sheet.py`
  - `generate_character_sheet.py`
- **Related Tests:**
  - `test/unit/test_player_character_sheets.py`
  - `test/unit/test_jinga_templates.py::TestCampaignTemplates::test_player_character_template`
  - `test/generate_pc_sheet.py` (standalone preview generator -> `test/player_character_output.html`)

## Overview

Generates and renders D&D 5e pre-generated Player Character (PC) sheets as part of every campaign, and supports standalone rendering for rapid template development and testing.

## Requirements

### REQ-PCS-001: Player Character Data Model
- **Status:** Implemented
- **Description:** `PlayerCharacter` in `src/campaign.py` must define a complete 5e character structure validated via Pydantic and included in `CampaignSchema.playerCharacters`.
- **Acceptance Criteria:**
  - [x] Captures identity (`name`, `characterClass`, `level`, `race`, `background`, `alignment`, `description`, `image`).
  - [x] Captures `stats` (`StatBlock`: AC, Initiative, HP, Speed, Swim, Str, Dex, Con, Int, Wis, Cha, CR, XP, PB).
  - [x] Captures roleplay traits (`personalityTraits`, `ideals`, `bonds`, `flaws`).
  - [x] Captures mechanics: `skills`, `attacks`, `spells`, `equipment`, `features`, proficiencies (`Armor`, `Weapons`, `Tools`, `Languages`), and `money` (`goldPieces`, `silverPieces`, `copperPieces`).
- **Verification / Tests:** `test/generate_pc_sheet.py`

### REQ-PCS-002: Character Sheet Header & Identity Rendering
- **Status:** Implemented
- **Description:** Each character sheet in `player_character_sheets.html` must display the character's identity, summary metadata, and portrait cleanly.
- **Acceptance Criteria:**
  - [x] Renders `name`, `description`, `characterClass`, `level`, `background`, `race`, and `alignment`.
  - [x] Renders XP from `character.stats.XP` and Proficiency Bonus from `character.stats.PB`.
  - [x] Renders character portrait (`character.image.url`) when present and omits the container cleanly when empty.
  - [x] Does not emit a stray `<title>` element inside the campaign `<body>`, and uses valid HTML entities (`&amp;`).
  - [x] Each character in `playerCharacters` is visually separated in its own `<article class="sheet character-sheet">` card with print page breaks.
- **Verification / Tests:** `test/unit/test_player_character_sheets.py`

### REQ-PCS-003: Ability Scores & Skills Rendering
- **Status:** Implemented
- **Description:** Character sheets must display all 6 ability scores with accurate D&D 5e modifiers and the character's skill list with clear proficiency indicators.
- **Acceptance Criteria:**
  - [x] Renders STR, DEX, CON, INT, WIS, and CHA scores in a dedicated 6-card strip.
  - [x] Computes 5e ability modifiers as `floor((score - 10) / 2)` formatted with sign (e.g., `18` -> `+4`, `13` -> `+1`, `10` -> `+0`, `8` -> `-1`).
  - [x] Renders skill proficiency status from `skill.proficiency` as a visual indicator (`●` / `○`).
  - [x] Renders each skill's `name`, `description`, and `attribute` with comfortable layout width.
- **Verification / Tests:** `test/unit/test_player_character_sheets.py`

### REQ-PCS-004: Combat, Spells, Attacks & Equipment Rendering
- **Status:** Implemented
- **Description:** Combat, Spellcasting, Attacks, Equipment, and Currency must be organized in distinct, cleanly styled cards with empty-state handling.
- **Acceptance Criteria:**
  - [x] Displays AC, Initiative, Speed (plus optional Swim speed), Max HP, and Current HP from `character.stats`.
  - [x] Displays Attacks, Spellcasting, Equipment, and styled GP/SP/CP currency badges.
  - [x] Gracefully handles empty tables (e.g., non-spellcasters with empty `spells` list) with a clean empty-state message.
- **Verification / Tests:** `test/unit/test_player_character_sheets.py`

### REQ-PCS-005: Features, Proficiencies & Personality Rendering
- **Status:** Implemented
- **Description:** Features & Traits, Proficiencies & Languages, and Personality & Roleplay must be rendered in clearly separated sections.
- **Acceptance Criteria:**
  - [x] Lists all `features` with `name` and `description`.
  - [x] Joins `proficienciesArmor`, `proficienciesWeapons`, `proficienciesTools`, and `proficienciesLanguages` with `, ` (displaying `None` when empty).
  - [x] Displays `personalityTraits`, `ideals`, `bonds`, and `flaws` in distinct labeled blocks.
- **Verification / Tests:** `test/unit/test_player_character_sheets.py`

### REQ-PCS-006: Standalone Character Sheet Preview Script
- **Status:** Implemented
- **Description:** Developers must be able to render `player_character_sheets.html` standalone using sample `PlayerCharacter` data to preview layout changes without calling AI APIs.
- **Acceptance Criteria:**
  - [x] `test/generate_pc_sheet.py` builds a Pydantic `PlayerCharacter` and renders `src/templates/player_character_sheets.html` to `test/player_character_output.html`.
  - [x] Standalone preview embeds `src/templates/campaign_style.css` in `<head>` so the rendered sheet is styled accurately.
- **Verification / Tests:** `test/unit/test_player_character_sheets.py::TestPlayerCharacterSheetRendering::test_standalone_preview_script_embeds_campaign_style_css`
