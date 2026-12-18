# System Architecture: DnD Campaign Creator

- **Status:** Current Baseline (Captured from Codebase)
- **Primary Stack:** Python 3.11+, Flask, Pydantic, Jinja2, WeasyPrint, Vanilla HTML/CSS/JS, Docker, systemd, Nginx

## 1. Overview

DnD Campaign Creator is a server-rendered and API-driven **Flask monolith** for generating, editing, exporting, playing, and auto-playing Dungeons & Dragons 5e campaigns.

Core architectural characteristics:
- **Backend-for-Frontend + Server-Rendered Templates:** `src/main.py` serves both the static SPA-style workspace assets (`src/web/`) and Jinja2 HTML templates (`src/templates/`), alongside a JSON REST API.
- **Structured AI Generation:** All LLM calls request JSON conforming to Pydantic schemas (`CampaignSchema`, `DmTurnSchema`, `AutoPlayBatchSchema`, `StorylineBrainstormSchema`, `ConsistencyReport`, etc.) via `TextGenerationInterface`.
- **Grounded 5e Rules:** Character creation, spell lists, monsters, magic items, and interactive combat/rest/spell-slot mechanics are grounded against Open5e SRD data (`Open5eClient` + `Open5eRuleEngine`) and bundled 5e spell JSON resources.
- **File-Backed Persistence:** Users, campaigns, localized images, and interactive play sessions are stored directly on the filesystem under `saved_campaigns/` (no external database required).
- **Single-Host Container Deployment:** Deployed as a Docker image to `cave` over SSH (`./deploy.sh`), managed by systemd (`dnd.service`) behind an Nginx HTTPS reverse proxy.

---

## 2. System Context

```mermaid
flowchart LR
    User["Browser (DM / Player)"]
    Nginx["Nginx Reverse Proxy\n(TLS 443 -> HTTP 8000)"]
    Flask["Flask App\n(src/main.py :8000)"]

    subgraph Engines["Domain & Rules Engines"]
        Gen["CampaignGenerator"]
        Play["CampaignPlayEngine"]
        Auto["CampaignAutoPlayer\n+ AutoPlayJobManager"]
        Story["StorylineAssistant"]
        Rules["Open5eRuleEngine\n+ Spell Rules"]
    end

    subgraph Storage["Local Filesystem"]
        FS["saved_campaigns/\n(_users.json, users/<u/>/<id>/)"]
        Logs["logs/dnd.log"]
    end

    subgraph External["External Services"]
        Gemini["Google Gemini API\n(gemini-2.5-flash)"]
        Runware["Runware API\n(runware:400@4)"]
        Open5e["Open5e SRD API\n(cached + offline fallback)"]
        Secrets["AWS Secrets Manager\n(optional key fallback)"]
    end

    User -->|HTTPS| Nginx
    Nginx -->|HTTP| Flask
    Flask --> Engines
    Flask --> Storage
    Gen --> Rules
    Play --> Rules
    Gen --> Gemini
    Gen --> Runware
    Play --> Gemini
    Auto --> Gemini
    Auto --> Runware
    Story --> Gemini
    Rules --> Open5e
    Gemini -.->|fallback| Secrets
```

---

## 3. Application Layers & Module Map

### 3.1 Frontend & Templates
| Path | Responsibility |
| :--- | :--- |
| `src/web/index.html`, `main.js`, `style.css` | Campaign generator form, saved/published campaign library, Storyline Architect chat drawer, interactive campaign viewer & section/image editors |
| `src/web/play.js`, `play.css`, `d20_roller.js`, `poly_dice_roller.js` | Interactive tabletop UI (AI DM turns, party HP/slots/conditions, animated 3D/SVG dice rolling, map/token tabletop state) |
| `src/web/autoplay.js`, `autoplay.css`, `dnd_battle_minigame.js` | AI Auto-Play launch UI, job status polling, live battle mini-game, and Chronicle PDF download |
| `src/web/auth.css` | Styling for login/registration views |
| `src/templates/campaign_html_template.html` + section partials (`setup.html`, `regional_map.html`, `starting_point.html`, `plot_hooks.html`, `main_plot.html`, `npcs.html`, `monsters.html`, `rewards.html`, `magic_items.html`, `plot_twists.html`, `player_character_sheets.html`, `modal.html`, `campaign_style.css`, `campaign_javascript.js`) | Modular Jinja2 campaign rendering for both interactive web viewing and standalone HTML export |
| `src/templates/campaign_pdf_template.html`, `autoplay_pdf_template.html` | Print-oriented Jinja2 HTML templates rendered to PDF via WeasyPrint |
| `src/templates/campaign_prompt.j2` | Jinja2 prompt template for full campaign generation |
| `src/templates/login.html`, `play_campaign.html`, `autoplay_campaign.html`, `404.html`, `500.html` | Auth, play, auto-play, and error pages |

### 3.2 Web & API Layer (`src/main.py`)
`src/main.py` owns application bootstrapping (`create_app`), request hooks, session management, and all HTTP routes:
- **Request Middleware (`before_request` / `after_request`):**
  - Optional HTTP-to-HTTPS redirect when `FORCE_HTTPS` is enabled.
  - Authentication gate requiring a logged-in session for all non-public routes (unless `DISABLE_AUTH` is truthy).
  - Security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, optional `HSTS`).
- **Route Groups:**
  - **Authentication:** `/login`, `/register`, `/logout`, `/api/auth/{me,register,login,logout}`
  - **Campaign Library & Publishing:** `/`, `/api/campaigns`, `/api/campaigns/published`, `/api/campaigns/<id>/publish`, `/campaigns/<id>`, `/campaigns/<id>/images/<filename>`, `DELETE /api/campaigns/<id>`
  - **Generation & Export:** `/api/generate/campaign`, `/campaigns/<id>/pdf`, `/api/campaign/download/pdf`
  - **Editing & Consistency:** `/api/campaigns/<id>/inputs`, `/api/campaigns/<id>/update-inputs`, `/api/edit/campaign`, `/api/campaign/section/<element_id>`, `/api/edit/campaign/manual`, `/api/mainplot/{subsection,edit-item,media}`, `/api/campaign/image/edit`, `/api/campaign/consistency/{check,rectify}`, `/api/campaign/player-characters/{sync,<idx>,<idx>/edit}`
  - **Interactive Play:** `/play`, `/campaigns/<id>/play`, `/api/campaigns/<id>/play/{state,start,action,roll,tabletop}`
  - **Auto-Play Chronicle:** `/autoplay`, `/campaigns/<id>/autoplay`, `/api/campaigns/<id>/autoplay/start`, `/api/campaigns/<id>/autoplay/<job_id>/{status,pdf}`
  - **Storyline Assistant:** `/api/storyline/brainstorm`
  - **5e Rules & Spell Resources:** `/api/rules/open5e/search`, `/api/rules/open5e/<category>`, `/api/resources/wizard-spells`, `/api/resources/spell-lists`, `/api/rules/character-spells`

### 3.3 Domain & Orchestration Engines
| Module | Key Types | Responsibility |
| :--- | :--- | :--- |
| `src/campaign.py` | `Campaign`, `CampaignSchema`, `PlayerCharacter`, `PlotStep`, `ConsistencyReport`, etc. | Canonical Pydantic data models for campaigns, character sheets, stat blocks, plot subsections/media, and consistency reports |
| `src/campaign_generator.py` | `CampaignGenerator`, `ImageEditPromptSchema` | Orchestrates end-to-end campaign generation, AI/manual section editing, player-character sync/editing, story consistency checking/rectification, Jinja2 HTML rendering, and WeasyPrint PDF export |
| `src/campaign_player.py` | `CampaignPlayEngine`, `DmTurnSchema`, `roll_dice_expression` | Interactive AI Dungeon Master turn loop, persistent tabletop state (`play_session.json`), dice rolls, companion actions, and deterministic 5e rule updates |
| `src/campaign_autoplay.py` | `CampaignAutoPlayer`, `AutoPlayJobManager` | Runs multi-session in-memory AI campaign playthroughs in background daemon threads (without mutating saved play sessions) and compiles a Chronicle PDF via WeasyPrint |
| `src/storyline_assistant.py` | `StorylineAssistant`, `StorylineBrainstormSchema` | Multi-turn AI Story Architect that refines the user's campaign premise and extracts structured form fields |

### 3.4 D&D 5e Rules & Grounding
| Module / Resource | Responsibility |
| :--- | :--- |
| `src/open5e_client.py` | Cached, timeout-safe client for `https://api.open5e.com` (`spells`, `monsters`, `magicitems`, `conditions`, `sections`, `classes`, `races`) with in-memory TTL/LRU cache (600s / 256 entries) and built-in offline SRD fallback |
| `src/open5e_rule_engine.py` | Deterministic 5e SRD rule enforcement for interactive play (spell slots, HP/hit dice, short/long rests, conditions, proficiency/ability checks, attack/damage math) |
| `src/character_spells.py` & `src/resources/dnd_spell_lists.json` | Enforces 5e class-legal starting cantrips and spells during character creation and party sync |
| `src/wizard_spells.py` & `src/resources/wizard_spells.json` | Canonical Wizard spell list loader and prompt formatter |

### 3.5 AI Provider Abstraction Layer
Both text and image generation sit behind abstract interfaces so live APIs and offline/debug mocks are interchangeable:
- **Text (`src/text_generation_interface.py`):**
  - Production: `GeminiTextClient` (`src/gemini_text_client.py`) — uses `google-genai` SDK (`gemini-2.5-flash` default) with JSON-schema constrained output and retry on transient `500/503/504` errors. Reads `GEMINI_API_KEY` from env, falling back to AWS Secrets Manager (`us-east-2`).
  - Debug/Offline (`FLASK_DEBUG=1`): `MockTextClient` (`src/mock_text_client.py`).
- **Images (`src/image_generation_interface.py`):**
  - Production (active): `RunwareImageClient` (`src/runware_image_client.py`) — async concurrent batch generation via Runware (`runware:400@4`), resolving aspect ratios (`square`, `landscape`, `panoramic`, `portrait`) from explicit hints or prompt text. Reads `RUNWARE_API_KEY` from env.
  - Alternate/Legacy clients: `GeminiImageClient` (`src/gemini_image_client.py`), `ReplicateImageClient` (`src/replicate_image_client.py`).
  - Debug/Offline (`FLASK_DEBUG=1`): `MockImageClient` (`src/mock_image_client.py`).

### 3.6 Persistence & Authentication
| Module | Responsibility |
| :--- | :--- |
| `src/auth_store.py` | `UserStore`: file-backed user registry (`saved_campaigns/_users.json`), Werkzeug salted password hashing, atomic temp-file writes, per-user campaign directory resolution, and legacy root-campaign migration |
| `src/campaign_storage.py` | Path-traversal-safe campaign ID validation, per-campaign folder layout, remote-URL and base64 image localization to `<campaign_dir>/images/`, legacy flat-file migration, and deletion |

---

## 4. Core Data Flows

### 4.1 Campaign Generation & Localization
```mermaid
sequenceDiagram
    participant UI as Browser (main.js)
    participant API as Flask (main.py)
    participant Gen as CampaignGenerator
    participant O5E as Open5eClient
    participant LLM as GeminiTextClient
    participant IMG as RunwareImageClient
    participant FS as Campaign Storage

    UI->>API: POST /api/generate/campaign (form parameters)
    API->>Gen: generate_campaign(params)
    Gen->>O5E: Fetch SRD monsters/spells/items/classes (cached)
    Gen->>LLM: Render campaign_prompt.j2 + CampaignSchema
    LLM-->>Gen: Structured campaign JSON
    Gen->>Gen: Enforce party size & 5e character creation spells
    Gen->>IMG: Batch generate image prompts asynchronously
    IMG-->>Gen: Temporary image URLs
    Gen->>FS: Save campaign.json + download images to images/
    FS-->>API: Localized /campaigns/<id>/images/<file> URLs
    API->>Gen: Render campaign_html_template.html
    API-->>UI: JSON {campaignId, html, campaign}
```

### 4.2 Interactive Play vs. Auto-Play Chronicle
- **Interactive Play (`/campaigns/<id>/play`):**
  - Stateful and persisted on disk in `<campaign_dir>/play_session.json`.
  - Each player action (`POST /api/campaigns/<id>/play/action`) runs through `CampaignPlayEngine`, combines AI DM narration (`DmTurnSchema`) with deterministic `Open5eRuleEngine` mechanical state transitions (HP, spell slots, rests, conditions, dice checks), and saves the updated session.
- **Auto-Play Chronicle (`/campaigns/<id>/autoplay`):**
  - Strictly **in-memory** (never mutates `play_session.json`).
  - `POST /api/campaigns/<id>/autoplay/start` enqueues a background daemon thread managed by `AutoPlayJobManager`.
  - The browser polls `/status` while `CampaignAutoPlayer` simulates sessions/turns (optionally generating scene images), then compiles an in-memory Chronicle PDF via WeasyPrint (`autoplay_pdf_template.html`) served at `/pdf`.
  - Completed/failed jobs are pruned automatically by TTL and maximum retained job count.

### 4.3 PDF Export Security
Both campaign PDF export (`CampaignGenerator.render_pdf`) and auto-play Chronicle PDF export (`CampaignAutoPlayer`) use WeasyPrint with a restricted `URLFetcher` so local campaign images are resolved safely while arbitrary external protocols/paths are blocked.

---

## 5. Authentication & Multi-User Isolation

- **Session Auth:** Flask signed cookies (`HttpOnly`, `SameSite=Lax`, `Secure` when HTTPS is active). Secret key comes from `FLASK_SECRET_KEY` or is auto-generated and persisted at `saved_campaigns/.flask_secret_key`.
- **User Store:** `saved_campaigns/_users.json` stores normalized usernames, Werkzeug password hashes, and timestamps.
- **Directory Isolation:** Authenticated users only read/write campaigns inside `saved_campaigns/users/<username>/`.
- **Published Gallery:** A user may mark a campaign as published (`POST /api/campaigns/<id>/publish`), exposing read-only access in `/api/campaigns/published` and `/campaigns/<id>` (with author attribution) while keeping editing/deletion restricted to the owner.
- **Auth Bypass:** Setting `DISABLE_AUTH=1` disables login requirements and uses the root `saved_campaigns/` folder (also toggled by `test/unit/conftest.py` for legacy unit tests).

---

## 6. Filesystem Storage Layout

```text
<app_root>/
├── logs/
│   └── dnd.log                             # Application debug/error log
└── saved_campaigns/
    ├── .flask_secret_key                   # Auto-generated Flask session signing key (if env unset)
    ├── _users.json                         # File-backed user accounts registry
    └── users/
        └── <username>/
            └── <campaign_id>/
                ├── campaign.json           # Canonical campaign data + publication metadata
                ├── play_session.json       # Interactive tabletop play state (if started)
                └── images/                 # Localized campaign, NPC, monster, map & PC images
                    └── <hash_or_name>.jpg
```

*(When `DISABLE_AUTH=1` or prior to first user registration, campaigns live directly under `saved_campaigns/<campaign_id>/`. Legacy flat `campaign_*.json` files in `logs/` or `saved_campaigns/` are migrated automatically on startup by `migrate_legacy_campaigns()`.)*

---

## 7. Deployment & Runtime Topology

### 7.1 Primary Deployment: Remote Host `cave` (Docker + systemd + Nginx)

```mermaid
flowchart LR
    Dev["Dev Machine\n(./deploy.sh)"]
    Tests["1. .venv/bin/pytest\ntest/unit"]
    Build["2. docker build\n:latest + :<ts>-<sha>"]
    Pipe["3. docker save | gzip\n| ssh cave docker load"]

    subgraph Cave["Remote Host: cave"]
        Env["/opt/dndcampaigncreator/.env"]
        Systemd["systemd: dnd.service"]
        Docker["Docker Container\ndndcampaigncreator:latest (:8000)"]
        Nginx["Nginx TLS Proxy\n(dndcampaign.myddns.me :443)"]
    end

    Dev --> Tests --> Build --> Pipe --> Docker
    Env --> Docker
    Systemd -->|manages| Docker
    Nginx -->|proxy_pass :8000| Docker
```

- **Pipeline Script (`deploy.sh`):**
  - Runs unit tests locally, probes `cave` over SSH (architecture, Docker/`sudo` mode, `/opt/dndcampaigncreator/.env`, `dnd.service` checksum), builds the Docker image locally (auto-setting `--platform` on arch mismatch), backs up the current remote `:latest` tag as `:previous`, streams the compressed image over SSH directly into `docker load`, syncs `dnd.service` when changed, restarts `dnd.service`, and polls `http://127.0.0.1:8000/login` for health.
  - Supports `--rollback` to restore `dndcampaigncreator:previous` without rebuilding.
- **Container Entrypoint (`Dockerfile` + `run.bash`):**
  - Based on `python:3.11-slim`, exposes port `8000`, defaults `ENABLE_HTTPS=0` (TLS terminates at Nginx), and executes `/app/run.bash` which launches Flask on `0.0.0.0:8000`.
  - `.dockerignore` excludes `.env`, `saved_campaigns/`, `logs/`, `certs/`, and `terraform/` from the build context.
- **Reverse Proxy (`nginx.conf`, `nginx-dnd-campaing.conf`):**
  - Redirects HTTP `:80` to HTTPS `:443`, terminates TLS 1.2/1.3 with HSTS, configures 300s proxy timeouts for long-running AI generation requests, and proxies to `http://localhost:8000`.

### 7.2 Local Development
- `./run.bash` or `./devserver.sh` using the local `.venv` virtual environment (`PYTHONPATH=./src`).
- Optional direct HTTPS via `ENABLE_HTTPS=1` and `./generate_ssl_cert.sh` (`certs/cert.pem`, `certs/key.pem`).

### 7.3 Alternate / Legacy Cloud Topology (`terraform/main.tf`, `buildAndPushDocker.bash`)
- Defines an AWS ECS Fargate cluster (`dnd-cluster`), task definition (`dnd_task`, port `8080`, CloudWatch Logs `/ecs/dnd`, ECR image in `us-east-2`), and IAM roles with `SecretsManagerReadWrite` access. Not used by the `cave` deployment pipeline.

---

## 8. Configuration & Environment Variables

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `GEMINI_API_KEY` | *(AWS Secrets Manager fallback)* | API key for `GeminiTextClient` |
| `RUNWARE_API_KEY` | *(required in live mode)* | API key for `RunwareImageClient` |
| `FLASK_DEBUG` | `0` | When `1`, switches `CampaignGenerator`, `CampaignPlayEngine`, and `CampaignAutoPlayer` to mock AI clients and disables network Open5e calls |
| `FLASK_SECRET_KEY` | *(persisted file)* | Flask session signing key; auto-created in `saved_campaigns/.flask_secret_key` if omitted |
| `DISABLE_AUTH` | `0` | When truthy (`1`/`true`/`yes`/`on`), bypasses user login and uses root `saved_campaigns/` |
| `HOST` / `PORT` | `0.0.0.0` / `8000` | Bind interface and port |
| `ENABLE_HTTPS` / `FORCE_HTTPS` | `0` / `0` | Toggle direct TLS serving in Flask and HTTP->HTTPS redirects |
| `TLS_CERT_FILE` / `TLS_KEY_FILE` | `./certs/cert.pem`, `./certs/key.pem` | TLS certificate/key paths when direct HTTPS is enabled |
| `OPEN5E_API_BASE_URL` | `https://api.open5e.com` | Override Open5e SRD API base URL |
| `OPEN5E_OFFLINE` | `0` | Force offline SRD fallback without live HTTP requests |

---

## 9. Testing & CI Architecture

- **Unit Tests (`test/unit/`):** Pytest suite covering campaign generation/editing, main-plot subsections & media, character sheets & spell enforcement, Open5e client & rule engine, interactive play, auto-play & PDF export, storyline assistant, HTTPS, multi-user auth, and the `deploy.sh` pipeline.
  - `test/unit/conftest.py` adds `src/` to `sys.path` and automatically disables auth except on tests marked `@pytest.mark.auth_required`.
- **Integration Tests (`test/integration/`):** End-to-end tests intended to run against live/running services.
- **GitHub Actions (`.github/workflows/`):**
  - `python-app.yml`: Runs `pytest test/unit` on Python 3.11 for pushes/PRs to `main`.
  - `pylint.yml`: Runs `pylint` on `src/*.py` and `test/*/*.py` (`--fail-under=8`).

---

## 10. Architectural Constraints & Known Trade-offs

1. **In-Memory Background Jobs:** `AutoPlayJobManager` stores active jobs and generated PDFs in process memory using Python threads. Running multiple Gunicorn worker processes without shared job storage (e.g., Redis) would cause polling requests to miss job state across workers.
2. **Filesystem Storage Without Container Volume Mounts on `cave`:** `dnd.service` currently runs `docker run --rm ...` without host `-v` volume mounts for `/app/saved_campaigns` or `/app/logs`, meaning user accounts, campaigns, and logs created inside the container do not survive container recreation unless host volumes are added.
3. **Container Startup Server & Dependencies:** `Dockerfile` invokes `/app/run.bash`, which runs Flask's built-in server and re-checks `.venv`/`pip install` on container startup rather than invoking `gunicorn` directly with pre-installed system dependencies (e.g., WeasyPrint's Pango/Cairo libraries).
4. **File-Based Concurrency:** `_users.json`, `campaign.json`, and `play_session.json` rely on atomic file renames without cross-process file locking; suitable for single-instance personal/small-group hosting rather than high-concurrency multi-node scaling.
