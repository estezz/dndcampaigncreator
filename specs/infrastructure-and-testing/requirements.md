# Feature Spec: Infrastructure, Configuration & Testing

- **Area Prefix:** `REQ-INF`
- **Status:** Baseline (Captured from Current Project)
- **Related Code:**
  - `src/main.py`, `src/templates/500.html`
  - `src/gemini_text_client.py`, `src/runware_image_client.py`, `src/replicate_image_client.py`
  - `run.bash`, `devserver.sh`, `Dockerfile`, `nginx.conf`, `nginx-dnd-campaing.conf`, `dnd.service`, `deploy_to_systemd.sh`, `terraform/main.tf`
  - `requirements.txt`, `pytest.ini`, `run_unit_tests.bash`, `run_integration_test.bash`, `.github/workflows/python-app.yml`, `.github/workflows/pylint.yml`
- **Related Tests:**
  - `test/unit/test_main.py`, `test/unit/test_campaign_generator.py`, `test/unit/test_jinga_templates.py`
  - `test/integration/*.py`

## Overview

Covers runtime configuration, secret retrieval, HTTP error handling, local/container/cloud deployment, and automated testing & CI workflows.

## Requirements

### REQ-INF-001: Secret & API Key Management
- **Status:** Partial
- **Description:** API keys must never be hardcoded in source code; clients must load keys from environment variables (`.env` / OS env) with optional AWS Secrets Manager fallback in production.
- **Acceptance Criteria:**
  - [x] `src/main.py` calls `load_dotenv()` on startup.
  - [x] `GeminiTextClient` checks `GEMINI_API_KEY` in `os.environ` first, then falls back to AWS Secrets Manager (`us-east-2`).
  - [ ] `RunwareImageClient` checks `RUNWARE_API_KEY` cleanly with a clear error message (and optional AWS Secrets Manager fallback consistent with `GeminiTextClient`).
  - [ ] No live Terraform state or secrets are committed to version control. *(Note: `terraform/terraform.tfstate*` files exist in the repository.)*
- **Verification / Tests:** `test/unit/test_main.py` (with `moto`)

### REQ-INF-002: HTTP Error Pages
- **Status:** Partial
- **Description:** Unhandled server errors and missing routes must render themed D&D error pages with appropriate HTTP status codes.
- **Acceptance Criteria:**
  - [x] Unhandled exceptions return HTTP `500` using `src/templates/500.html` and log the exception to `./logs/dnd.log`.
  - [ ] `404` responses render `src/templates/404.html` with HTTP `404`. *(Broken: `main.py` calls `render_template("404.html")`, but `src/templates/404.html` does not exist, causing a `TemplateNotFound` 500 error.)*
- **Verification / Tests:** None currently automated.

### REQ-INF-003: Local & Containerized Execution
- **Status:** Partial
- **Description:** Developers and deployment targets must be able to start the Flask app reproducibly via `run.bash`, `devserver.sh`, or Docker.
- **Acceptance Criteria:**
  - [x] `run.bash` sets up `.venv`, installs `requirements.txt`, defaults `PORT=8000`, sets `PYTHONPATH=./src`, and starts Flask on `0.0.0.0:$PORT`.
  - [x] `Dockerfile` builds a Python 3.11-slim image, installs dependencies, creates `/app/logs/`, exposes `8000`, and runs `/app/run.bash`.
  - [ ] `devserver.sh` sets `PYTHONPATH=./src` and defaults `PORT` so it runs cleanly outside IDX.
  - [ ] `requirements.txt` omits redundant/stdlib/deprecated packages (`asyncio`, `google.generativeai` alongside `google-genai`, `pip`, `dotenv` vs `python-dotenv`).
- **Verification / Tests:** Local startup / Docker build check.

### REQ-INF-004: Automated Unit Testing & CI
- **Status:** Broken
- **Description:** Unit tests must run offline without external APIs or hardcoded machine paths and pass consistently locally and in GitHub Actions.
- **Acceptance Criteria:**
  - [x] GitHub Actions workflow (`.github/workflows/python-app.yml`) runs `pytest test/unit` on pushes and PRs to `main`.
  - [ ] `pytest.ini` configures `pythonpath = src test` (matching the actual `test/` directory). *(Currently configured as `pythonpath = src tests`.)*
  - [ ] `run_unit_tests.bash` and `run_integration_test.bash` use relative/repo-root paths instead of hardcoded `/home/user/dndcampaigncreator`.
  - [ ] All unit tests in `test/unit/` pass offline. *(Broken: `test_campaign_generator.py` sets `FLASK_DEBUG="True"` while `CampaignGenerator` checks `== "1"`, causing it to initialize real clients; and `MockImageClient` fails on dict prompts.)*
- **Verification / Tests:** `pytest test/unit`

## Known Issues / Gaps

1. **Missing `404.html`:** Referenced in `src/main.py` line 141, causing 404s to raise 500s.
2. **Broken unit test suite:** `FLASK_DEBUG="True"` vs `"1"` mismatch in `test_campaign_generator.py`, `pythonpath = src tests` typo in `pytest.ini`, and hardcoded `/home/user/dndcampaigncreator` in bash test scripts.
3. **Requirements cleanup:** `requirements.txt` lists `dotenv` instead of `python-dotenv`, stdlib `asyncio`, and both `google-genai` and legacy `google.generativeai`.
4. **Duplicate Flask import:** `src/main.py` imports `Flask` twice (lines 11 and 28).
5. **Repo hygiene:** Generated artifacts (`campaign.html`, `campaign.json`, `character_sheet.html`, `output_image.jpg`, `test/unit/player.html`) and `terraform/terraform.tfstate*` are tracked in the repo root.
