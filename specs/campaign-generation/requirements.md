# Feature Spec: Campaign Generation

- **Area Prefix:** `REQ-GEN`
- **Status:** Baseline (Captured from Current Project)
- **Related Code:**
  - `src/web/index.html`, `src/web/main.js`, `src/web/style.css`
  - `src/main.py`
  - `src/campaign.py`
  - `src/campaign_generator.py`
  - `src/templates/campaign_prompt.j2`
  - `src/text_generation_interface.py`, `src/gemini_text_client.py`, `src/mock_text_client.py`
  - `src/image_generation_interface.py`, `src/runware_image_client.py`, `src/replicate_image_client.py`, `src/gemini_image_client.py`, `src/mock_image_client.py`
- **Related Tests:**
  - `test/unit/test_main.py`
  - `test/unit/test_campaign_generator.py`
  - `test/integration/test_integrate_campaign_generator.py`
  - `test/integration/test_integrate_gemini_client.py`
  - `test/integration/test_integrate_runware_image_client.py`

## Overview

Allows a Dungeon Master to submit campaign parameters through a web form and receive a complete, AI-generated D&D 5e campaign (structured text + generated imagery) rendered as an interactive HTML document.

## Requirements

### REQ-GEN-001: Campaign Input Form
- **Status:** Implemented
- **Description:** The landing page (`GET /`) must present a form for configuring a D&D campaign with sensible defaults and client-side validation.
- **Acceptance Criteria:**
  - [x] `GET /` serves `src/web/index.html` with HTTP 200 and `text/html`.
  - [x] The form collects `campaignSetting`, `partySize` (1–10), `characterLevel` (1–20), `numberOfSessions` (>=1), `numberOfHoursPerSession` (>=1), and `storyLine`, all marked `required`.
  - [x] Submitting the form sends a `POST /api/generate/campaign` request with `Content-Type: application/json` and displays a loading spinner (`#spinner`) until completion or failure.
  - [x] On HTTP error, an error message is rendered in `.output` and the spinner is hidden.
  - [ ] On success, the rendered campaign HTML replaces the view cleanly without legacy `document.write()` side effects. *(Currently uses `document.write(responseData)`.)*
- **Verification / Tests:** `test/unit/test_main.py::test_index`

### REQ-GEN-002: Request Validation on Generation API
- **Status:** Partial
- **Description:** `POST /api/generate/campaign` must validate incoming JSON payloads before invoking AI services.
- **Acceptance Criteria:**
  - [x] Empty JSON body (`{}`) or `None` returns HTTP `400` with `{"error": "Invalid request"}`.
  - [ ] Missing required fields or out-of-range numeric values (e.g., `partySize`, `characterLevel`) return HTTP `400` with descriptive validation errors. *(Not yet implemented; only checks `None` / `{}`.)*
- **Verification / Tests:** `test/unit/test_main.py` *(validation test currently commented out)*

### REQ-GEN-003: Structured Campaign Text Generation
- **Status:** Implemented
- **Description:** The generator must build a prompt from `src/templates/campaign_prompt.j2` and request structured JSON conforming to `CampaignSchema` (`src/campaign.py`) via a `TextGenerationInterface` implementation.
- **Acceptance Criteria:**
  - [x] User inputs are rendered into `campaign_prompt.j2` and newlines are stripped before sending to the text client.
  - [x] Production mode uses `GeminiTextClient` (`gemini-2.5-flash` by default) with `response_mime_type="application/json"` and `response_json_schema=CampaignSchema.model_json_schema()`.
  - [x] Returned JSON includes `title`, `setting`, `partySize`, `characterLevel`, `history`, `atmosphere`, `setup`, `startingPointImage`, `mapImagePrompt`, `plotHooks`, `mainPlotSteps`, `mainCharacters`, `monsters`, `rewardsImagePrompt`, `rewardsList`, `generatedMagicItems`, `generatedPlotTwists`, and `playerCharacters`.
  - [x] `string_to_json()` strips optional markdown code fences (````json ... ````) and parses valid JSON, raising `JSONDecodeError` on invalid input.
  - [ ] Prompt template does not hardcode unrelated player demographics unless explicitly provided by the user. *(Note: `campaign_prompt.j2` currently hardcodes "The players ages are 40 and 50 years old.")*
- **Verification / Tests:** `test/unit/test_campaign_generator.py::TestCampaignGenerator::test_string_to_json_with_json`, `test_string_to_json_no_json`, `test/integration/test_integrate_gemini_client.py`

### REQ-GEN-004: Parallel Campaign Image Generation
- **Status:** Partial
- **Description:** All image fields in the generated campaign JSON must have their prompts extracted, generated in parallel via an `ImageGenerationInterface`, and populated with resulting URLs.
- **Acceptance Criteria:**
  - [x] `collect_images_prompts()` recursively traverses dicts and lists in campaign JSON, collecting `{"prompt": value["prompt"], "context": str(dictionary)}` for any key containing `"Image"` or `"image"`.
  - [x] Production mode uses `RunwareImageClient` (`runware:400@4`, 1024x1024 JPG URL output) with `asyncio.gather` for concurrent generation.
  - [x] `add_images()` writes returned URLs into `value["url"]`, defaulting to `""` and logging an error if a prompt is missing from results.
  - [ ] Image generation handles partial/single-image failures gracefully without failing the entire campaign request. *(Currently `asyncio.gather(*tasks)` raises on any failure.)*
  - [ ] `RunwareImageClient` uses consistent secret lookup (env var + AWS Secrets Manager fallback, matching `GeminiTextClient`) rather than direct `os.environ["RUNWARE_API_KEY"]`.
- **Verification / Tests:** `test/integration/test_integrate_runware_image_client.py`, `test/integration/test_integrate_campaign_generator.py`

### REQ-GEN-005: Session State Persistence & Startup Cleanup
- **Status:** Implemented
- **Description:** Generated campaign JSON must be persisted per session so follow-up edit requests can modify the active campaign, and stale files must be cleaned on app startup.
- **Acceptance Criteria:**
  - [x] On generation, campaign JSON is written to `./logs/campaign_<uuid>.json` and the filename is stored in `session["campaign.id"]`.
  - [x] Session lifetime is configured (`app.permanent_session_lifetime = timedelta(minutes=5)`).
  - [x] On app initialization (`create_app()`), `clean_log_dir()` deletes files in `./logs` starting with `campaign_`.
  - [ ] `logs/` directory is ensured to exist at startup before configuring file logging. *(Currently assumes `./logs` already exists.)*
- **Verification / Tests:** None currently automated.

### REQ-GEN-006: Debug / Mock Mode for Local Development
- **Status:** Broken
- **Description:** Running with `FLASK_DEBUG=1` must substitute mock text and image clients so the app can run offline without external API keys.
- **Acceptance Criteria:**
  - [x] When `FLASK_DEBUG == "1"`, `CampaignGenerator` instantiates `MockTextClient` (reading `test/resources/campaign.json`) and `MockImageClient`.
  - [ ] `MockImageClient.generate_images(prompts)` accepts the `[{"prompt": ..., "context": ...}]` list format produced by `collect_images_prompts()` and returns `{prompt_str: url}`. *(Broken: currently uses the dict item itself as a dict key `image_dict[prompt] = ...`, raising `TypeError: unhashable type: 'dict'`.)*
  - [ ] `TextGenerationInterface.generate_text` signature matches its concrete implementations (`prompt, schema`). *(Currently interface defines `generate_text(self, prompt)` while implementations take `(self, prompt, schema, ...)`.)*
- **Verification / Tests:** `test/unit/test_campaign_generator.py::TestCampaignGenerator::test_generate_campaign`

## Known Issues / Gaps

1. **`MockImageClient` TypeError:** `collect_images_prompts` passes a list of dicts, but `MockImageClient.generate_images` indexes a dictionary by each list item directly.
2. **Unused/incomplete image clients:** `src/gemini_image_client.py` has top-level executable sample code and references an undefined `gemini.Client`, and `src/replicate_image_client.py` expects string prompts rather than prompt dicts.
3. **Hardcoded prompt text:** `src/templates/campaign_prompt.j2` contains typos (`Campaings`, `campign`) and hardcoded player ages (`40 and 50 years old`).
4. **Session persistence:** `session.permanent = True` is not set when assigning `session["campaign.id"]`, so `permanent_session_lifetime` is not actively enforced.
5. **Input form duplicate listener:** `src/web/index.html` attaches an inline `submit` event listener in addition to `src/web/main.js`, and references a non-existent `#error-popup` element.
