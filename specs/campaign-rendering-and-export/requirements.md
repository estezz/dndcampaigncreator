# Feature Spec: Campaign Rendering & HTML Export

- **Area Prefix:** `REQ-RND`
- **Status:** Baseline (Captured from Current Project)
- **Related Code:**
  - `src/templates/main_campaign_template.html`
  - `src/templates/campaign_html_template.html`
  - `src/templates/campaign_style.css`
  - `src/templates/campaign_javascript.js`
  - `src/templates/setup.html`, `starting_point.html`, `plot_hooks.html`, `main_plot.html`, `plot_twists.html`, `regional_map.html`, `npcs.html`, `monsters.html`, `rewards.html`, `magic_items.html`
- **Related Tests:**
  - `test/unit/test_jinga_templates.py`

## Overview

Renders the generated campaign JSON into a single self-contained HTML page with embedded CSS and JavaScript, table of contents navigation, D&D-styled stat blocks, imagery, and one-click offline HTML export.

## Requirements

### REQ-RND-001: Self-Contained Campaign Document Structure
- **Status:** Partial
- **Description:** The main template (`main_campaign_template.html`) must produce a standalone HTML document with inline styles and scripts so it works both in-browser and when downloaded locally.
- **Acceptance Criteria:**
  - [x] Embeds `campaign_style.css` in `<style>` and `campaign_javascript.js` in `<script>`.
  - [x] Sets `<title>` to the campaign `title`.
  - [ ] Produces valid HTML5 markup. *(Currently wraps `<html>` inside a non-standard `<container id="content-to-download">` tag outside `<html>`.)*
- **Verification / Tests:** `test/unit/test_jinga_templates.py::TestCampaignTemplates::test_campaign_template_renders_correctly`

### REQ-RND-002: Table of Contents Navigation
- **Status:** Broken
- **Description:** The campaign document must provide a Table of Contents whose anchor links navigate accurately to every rendered campaign section.
- **Acceptance Criteria:**
  - [x] Lists sections 1–9 (`#setup`, `#start`, `#hooks`, `#mainplot`, `#twists`, `#map`, `#npcs`, `#monsters`, `#rewards`).
  - [ ] Regional Map TOC link (`#map`) matches the rendered section ID. *(Broken: `regional_map.html` uses `id="regional_map"`, not `id="map"`.)*
  - [ ] TOC includes links to Section 10 (`Magic Items`) and `Player Character Sheets`. *(Currently omitted from TOC.)*
- **Verification / Tests:** None currently automated.

### REQ-RND-003: Narrative & World Sections
- **Status:** Partial
- **Description:** Campaign narrative sections must render all corresponding schema fields cleanly without broken markup or missing variable references.
- **Acceptance Criteria:**
  - [x] `setup.html` displays `setting`, `history`, `atmosphere`, and `setup`.
  - [x] `starting_point.html` displays `startingPointImage.url` with `startingPointImage.description` alt text.
  - [x] `plot_hooks.html` renders ordered `plotHooks` with `title` and `description`.
  - [x] `main_plot.html` renders ordered `mainPlotSteps` with `title` and `description`.
  - [x] `plot_twists.html` renders `generatedPlotTwists` with `title` and `description`.
  - [ ] `regional_map.html` renders valid `<img>` attributes and description from schema fields. *(Broken: has duplicate quote `src="{{ mapImagePrompt.url }}""`, and references undefined `regionalMapTitle` and `reginal_map_description` instead of `mapImagePrompt.description`.)*
- **Verification / Tests:** `test/unit/test_jinga_templates.py::TestCampaignTemplates::test_campaign_template_renders_correctly`

### REQ-RND-004: NPC & Monster Stat Blocks
- **Status:** Broken
- **Description:** NPC (`npcs.html`) and Monster (`monsters.html`) cards must accurately render each creature's stats, D&D 5e ability modifiers, image, and flavor text without hardcoded placeholder values.
- **Acceptance Criteria:**
  - [x] Renders creature name, image, AC, HP, Speed, Swim, Initiative, six ability scores (STR/DEX/CON/INT/WIS/CHA), CR, XP, and PB.
  - [ ] Displays only dynamic AC and HP values (no hardcoded placeholders). *(Broken: both `npcs.html` and `monsters.html` hardcode `<p>15 (natural armor)</p>` under AC and `<p>45</p>` under HP.)*
  - [ ] Computes standard D&D 5e ability modifiers as `floor((score - 10) / 2)` with proper `+`/`-` sign. *(Broken: currently renders `(+{{ score - 10 }})`, e.g., `18 (+8)` and `8 (+-2)`.)*
  - [ ] `npcs.html` renders NPC `description`, `role`, `goal`, `quirk` without stray text or undefined fields. *(Broken: contains stray literal text `Tharivol` on line 30 and references `character.Traits` which is not on the `Character` model.)*
- **Verification / Tests:** None currently automated for stat accuracy.

### REQ-RND-005: Rewards & Magic Items Rendering
- **Status:** Partial
- **Description:** Rewards (`rewards.html`) and Magic Items (`magic_items.html`) sections must display item name, description, and image in valid HTML.
- **Acceptance Criteria:**
  - [x] Iterates over `rewardsList` and `generatedMagicItems`, rendering name, description, and image.
  - [ ] Uses matching heading tags (`<h3>...</h3>`). *(Currently opens `<h3>` and closes with `</h4>` in both templates.)*
- **Verification / Tests:** `test/unit/test_jinga_templates.py::TestCampaignTemplates::test_campaign_template_renders_correctly`

### REQ-RND-006: Standalone HTML Download
- **Status:** Implemented
- **Description:** Users must be able to download the rendered campaign as a local `.html` file from the browser.
- **Acceptance Criteria:**
  - [x] Clicking `#download-button` ("Download as HTML") reads `#content-to-download`, creates a `text/html` Blob, and triggers a browser download named `<title>.html`.
  - [x] Temporary object URL is revoked after download.
  - [ ] Downloaded HTML preserves valid document structure and renders cleanly when opened directly from disk.
- **Verification / Tests:** Manual browser check (no automated test yet).

## Known Issues / Gaps

1. **Invalid root wrapper:** `<container id="content-to-download">` wraps `<html>` in `main_campaign_template.html`.
2. **Broken TOC links & omissions:** `#map` does not match `id="regional_map"`; Magic Items and Player Character Sheets are missing from TOC.
3. **Hardcoded stat values & wrong modifier math:** `15 (natural armor)`, `45` HP, and `score - 10` instead of `(score - 10) // 2` in `npcs.html` and `monsters.html`.
4. **Template typos / broken markup:** Stray `Tharivol` in `npcs.html`; `""` and `reginal_map_description` in `regional_map.html`; `<h3>...</h4>` mismatch in `rewards.html` and `magic_items.html`.
5. **HTML unescaping:** `CampaignGenerator` calls `html.unescape(...)` on the entire rendered page to allow HTML in AI descriptions, which bypasses Jinja2 XSS escaping for all fields.
