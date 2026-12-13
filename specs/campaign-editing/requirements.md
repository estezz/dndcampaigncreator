# Feature Spec: Interactive Campaign Editing

- **Area Prefix:** `REQ-EDT`
- **Status:** Complete
- **Related Code:**
  - `src/templates/modal.html`
  - `src/templates/campaign_javascript.js`
  - `src/templates/campaign_style.css`
  - `src/templates/campaign_html_template.html`
  - `src/templates/setup.html`, `starting_point.html`, `plot_hooks.html`, `main_plot.html`, `plot_twists.html`, `regional_map.html`, `npcs.html`, `monsters.html`, `rewards.html`, `magic_items.html`, `player_character_sheets.html`
  - `src/main.py` (`POST /api/edit/campaign`)
  - `src/campaign_generator.py` (`EDITABLE_SECTIONS`, `edit_campaign_text`)
  - `src/mock_image_client.py`
- **Related Tests:**
  - `test/unit/test_campaign_editing.py`
  - `test/unit/test_jinga_templates.py`

## Overview

Allows a Dungeon Master to edit any of the 11 sections of a generated campaign via a dedicated **Edit** button on each section header. Submitting an AI edit prompt regenerates only that section's data, preserves unchanged images (regenerating only new or modified image prompts), persists the updated campaign JSON to the active session, and seamlessly replaces the section in the DOM.

## Editable Sections Registry

Every editable section has a canonical DOM `id`, template filename, display label, and owned `CampaignSchema` fields:

| Section ID | Template | Display Label | Owned Schema Fields |
| :--- | :--- | :--- | :--- |
| `setup` | `setup.html` | 1. Setup & Background | `setting`, `history`, `atmosphere`, `setup` |
| `start` | `starting_point.html` | 2. Starting Point | `startingPointImage` |
| `hooks` | `plot_hooks.html` | 3. Plot Hooks | `plotHooks` |
| `mainplot` | `main_plot.html` | 4. Main Plot Steps | `mainPlotSteps` |
| `twists` | `plot_twists.html` | 5. Plot Twists | `generatedPlotTwists` |
| `regional_map` | `regional_map.html` | 6. Regional Map | `mapImagePrompt` |
| `npcs` | `npcs.html` | 7. Main Characters | `mainCharacters` |
| `monsters` | `monsters.html` | 8. Monsters | `monsters` |
| `rewards` | `rewards.html` | 9. Rewards | `rewardsList` |
| `magicItems` | `magic_items.html` | 10. Magic Items | `generatedMagicItems` |
| `player_characters` | `player_character_sheets.html` | 11. Player Character Sheets | `playerCharacters` |

## Requirements

### REQ-EDT-001: Dedicated Edit Triggers & Accessible Modal UI
- **Status:** Implemented
- **Priority:** High
- **Description:** Every editable section (all 11 sections including Player Character Sheets) must display a dedicated **Edit** button in its section header so text selection inside sections is never intercepted. Clicking the button opens a modal dialog for entering an AI edit prompt.
- **Acceptance Criteria:**
  - [x] All 11 campaign sections render a `.section` root element with the canonical `id` and an `.edit-section-btn` button carrying `data-section-id` and `data-section-label` (no whole-section `clickable="true"` click trap).
  - [x] Clicking `.edit-section-btn` opens `#myModal`, displays the section's human-readable title (`#modalSectionTitle`), stores the canonical section ID in a hidden `#elementID` input, clears any prior error message, and focuses the `#prompt` textarea.
  - [x] Users can dismiss the modal via a close (`×`) button, a Cancel button, clicking the modal backdrop, or pressing `Escape` (disabled while a submission is in flight).
  - [x] Submitting an empty/whitespace-only prompt displays an inline validation error inside `#editError` without sending a network request.
  - [x] While the request is in flight, the submit button is disabled and `#editStatus` indicates progress; on server/network error, the error message is shown inside `#editError` (without referencing any undefined global variables).
  - [x] Edit trigger handling uses event delegation so replaced sections remain editable for unlimited subsequent edits.
- **Verification / Tests:** `test/unit/test_campaign_editing.py::TestEditTemplatesAndMarkup`

### REQ-EDT-002: Edit API Validation, Allowlisting & Session Handling
- **Status:** Implemented
- **Priority:** High
- **Description:** `POST /api/edit/campaign` must validate the request payload against the `EDITABLE_SECTIONS` allowlist, verify the active campaign session, and return clear HTTP error responses on invalid input or missing session state.
- **Acceptance Criteria:**
  - [x] Missing JSON body, missing/blank `prompt`, or missing `elementID` returns HTTP `400` with JSON `{"error": "..."}`.
  - [x] An `elementID` not present in `EDITABLE_SECTIONS` (including path-traversal strings like `../main`) returns HTTP `400` with JSON `{"error": "..."}` and never touches the Jinja2 template loader.
  - [x] Missing `session["campaign.id"]` or a missing campaign JSON file on disk returns HTTP `404` with JSON `{"error": "..."}`.
  - [x] `POST /api/generate/campaign` sets `session.permanent = True` so session lifetime is enforced consistently.
  - [x] Valid requests resolve all 11 canonical section IDs to their corresponding templates via `EDITABLE_SECTIONS` and return HTTP `200` with `text/html`.
- **Verification / Tests:** `test/unit/test_campaign_editing.py::TestEditCampaignAPI`, `test/unit/test_campaign_editing.py::TestEditCampaignGenerator`

### REQ-EDT-003: Scoped Section Update, Persistence & Clean DOM Replacement
- **Status:** Implemented
- **Priority:** High
- **Description:** Editing a section must update only that section's owned schema fields, persist the merged campaign JSON back to the session file, and replace the section element in the DOM without nesting duplicate containers.
- **Acceptance Criteria:**
  - [x] `CampaignGenerator.edit_campaign_text()` parses AI output using `string_to_json()` (tolerating markdown JSON code fences) and merges only the target section's owned fields into a copy of the existing campaign JSON, leaving all other sections untouched.
  - [x] `POST /api/edit/campaign` writes the updated campaign JSON back to `session["campaign.id"]` on disk so subsequent edits and downloads retain all prior changes.
  - [x] Each section template renders a single root `<div id="<section_id>" class="section">...</div>`, and the frontend replaces it using `outerHTML` so no duplicate nested `<div id="<section_id>">` wrappers are created.
  - [x] Table of Contents links include `#regional_map`, `#magicItems`, and `#player_characters` so all 11 editable sections are navigable.
- **Verification / Tests:** `test/unit/test_campaign_editing.py::TestEditCampaignGenerator`, `test/unit/test_campaign_editing.py::TestEditCampaignAPI`, `test/unit/test_campaign_editing.py::TestEditTemplatesAndMarkup`

### REQ-EDT-004: Image Preservation & Selective Regeneration on Edit
- **Status:** Implemented
- **Priority:** High
- **Description:** Editing a section containing images must preserve existing image URLs when image prompts have not changed, and invoke `ImageGenerationInterface.generate_images()` only for newly added or modified image prompts.
- **Acceptance Criteria:**
  - [x] When an edited section's image `prompt` matches an existing image's `prompt` with a non-empty `url`, the existing `url` is preserved and `image_client.generate_images()` is not called for that image.
  - [x] When an edited section introduces a new image `prompt`, modifies an existing image `prompt`, or has an empty `url`, `image_client.generate_images()` is called for only those prompts and the returned URLs are populated into the updated section JSON before rendering.
  - [x] `MockImageClient.generate_images()` supports the `[{"prompt": ..., "context": ...}]` input format used by `CampaignGenerator` so debug/offline editing works without `TypeError`.
- **Verification / Tests:** `test/unit/test_campaign_editing.py::TestEditImageHandling`

### REQ-EDT-005: Offline / Debug Mode Mock Edit Simulation
- **Status:** Implemented
- **Priority:** Medium
- **Description:** When running in `FLASK_DEBUG=1` (mock mode), editing any of the 11 sections must visibly reflect the user's edit prompt in the updated section and preserve previous edits across sequential requests, so the Interactive Campaign Editor can be verified offline without API keys.
- **Acceptance Criteria:**
  - [x] For standard campaign generation prompts, `MockTextClient.generate_text()` continues returning the baseline `test/resources/campaign.json`.
  - [x] For section edit prompts from `CampaignGenerator.edit_campaign_text()`, `MockTextClient.generate_text()` parses the current campaign JSON embedded in the prompt and visibly applies the user's edit text to the targeted section's fields across all 11 editable sections.
  - [x] Unchanged image prompts remain intact during mock edits unless the user's edit explicitly requests a visual/image change.
  - [x] `starting_point.html` displays `startingPointImage.description` so edits to the Starting Point section are visible in the UI.
  - [x] Session lifetime (`app.permanent_session_lifetime`) is at least 60 minutes so active editing sessions do not expire after 5 minutes.
- **Verification / Tests:** `test/unit/test_campaign_editing.py::TestMockEditSimulation`

## Implementation Tasks

- [x] Define `EDITABLE_SECTIONS` registry in `src/campaign_generator.py` and implement scoped merge + selective image preservation/regeneration in `edit_campaign_text()`.
- [x] Fix `MockImageClient.generate_images()` to accept prompt dicts (`{"prompt": ..., "context": ...}`).
- [x] Harden `POST /api/edit/campaign` in `src/main.py` with payload validation, allowlist check, session-file check, and JSON persistence back to `session["campaign.id"]`.
- [x] Update all 11 section templates + `campaign_html_template.html` with `.section-header` + `.edit-section-btn` and consistent canonical IDs (including wrapping `player_character_sheets.html` in `#player_characters`).
- [x] Update `src/templates/modal.html`, `src/templates/campaign_style.css`, and `src/templates/campaign_javascript.js` for accessible modal UX, delegated click handling, loading/error states, and `outerHTML` replacement.
- [x] Add comprehensive unit tests in `test/unit/test_campaign_editing.py` covering `REQ-EDT-001` through `REQ-EDT-004`.
- [x] Enhance `src/mock_text_client.py` to visibly simulate edits for all 11 sections, display `startingPointImage.description` in `starting_point.html`, and extend session timeout to 60 minutes in `src/main.py` (`REQ-EDT-005`).
- [x] Add unit tests for `REQ-EDT-005` in `test/unit/test_campaign_editing.py` and run pytest to verify.
