"""This is the main entry point for this flaskk application"""

import os
import re
import json
import uuid
import shutil
import logging
from pathlib import Path
from datetime import datetime, timedelta, timezone
from dotenv import load_dotenv
from flask import (
    Flask,
    jsonify,
    make_response,
    redirect,
    request,
    send_file,
    send_from_directory,
    render_template,
    session,
)
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix
from campaign_generator import CampaignGenerator, safe_pdf_filename
from campaign_player import CampaignPlayEngine
from storyline_assistant import StorylineAssistant

load_dotenv()
log_dir = "./logs"
campaigns_dir = "./saved_campaigns"
certs_dir = "./certs"
SAFE_CAMPAIGN_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
TRUTHY_VALUES = ("1", "true", "yes", "on")

Path(log_dir).mkdir(parents=True, exist_ok=True)
Path(campaigns_dir).mkdir(parents=True, exist_ok=True)

logging.basicConfig(filename=f"{log_dir}/dnd.log", level=logging.DEBUG)
logger = logging.getLogger(__name__)


def is_https_enabled() -> bool:
    """Return True when HTTPS is explicitly enabled or TLS cert/key paths are configured."""
    flag = os.environ.get("ENABLE_HTTPS", "").strip().lower()
    if flag in TRUTHY_VALUES:
        return True
    if flag in ("0", "false", "no", "off"):
        return False
    return bool(os.environ.get("TLS_CERT_FILE") and os.environ.get("TLS_KEY_FILE"))


def is_force_https_enabled() -> bool:
    """Return True when HTTP requests should be redirected to HTTPS."""
    return os.environ.get("FORCE_HTTPS", "").strip().lower() in TRUTHY_VALUES


def resolve_ssl_context() -> tuple[str, str] | None:
    """Return (cert_path, key_path) when HTTPS is enabled, or None for plain HTTP."""
    if not is_https_enabled():
        return None
    cert_path = Path(os.environ.get("TLS_CERT_FILE", f"{certs_dir}/cert.pem"))
    key_path = Path(os.environ.get("TLS_KEY_FILE", f"{certs_dir}/key.pem"))
    if not cert_path.is_file() or not key_path.is_file():
        raise FileNotFoundError(
            f"TLS certificate or key not found ({cert_path}, {key_path}). "
            "Run ./generate_ssl_cert.sh or set TLS_CERT_FILE and TLS_KEY_FILE."
        )
    return (str(cert_path), str(key_path))


def migrate_legacy_campaigns(
    source_dir: str = log_dir, target_dir: str = campaigns_dir
) -> None:
    """Move any legacy campaign_*.json files from logs/ into saved_campaigns/ without deleting them."""
    src_path = Path(source_dir)
    dst_path = Path(target_dir)
    dst_path.mkdir(parents=True, exist_ok=True)

    if not src_path.is_dir():
        return

    for item in src_path.iterdir():
        if item.is_file() and item.name.startswith("campaign_") and item.suffix == ".json":
            destination = dst_path / item.name
            if destination.exists():
                continue
            try:
                shutil.move(str(item), str(destination))
                logger.debug("Migrated legacy campaign %s -> %s", item, destination)
            except OSError as exc:
                logger.error("Error migrating %s: %s", item, exc)


def create_app() -> Flask:
    migrate_legacy_campaigns()

    app = Flask(__name__, template_folder="templates")
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)
    app.secret_key = os.urandom(24)
    app.permanent_session_lifetime = timedelta(
        minutes=60
    )  # Set session timeout to 60 minutes
    app.config["CAMPAIGNS_DIR"] = campaigns_dir

    https_active = is_https_enabled() or is_force_https_enabled()
    app.config["FORCE_HTTPS"] = is_force_https_enabled()
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["SESSION_COOKIE_SECURE"] = https_active
    app.config["PREFERRED_URL_SCHEME"] = "https" if https_active else "http"

    @app.before_request
    def enforce_https_redirect():
        if app.config.get("FORCE_HTTPS") and not request.is_secure:
            https_url = request.url.replace("http://", "https://", 1)
            return redirect(https_url, code=301)
        return None

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        if request.is_secure:
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        return response

    with app.app_context():
        # Code to run at startup goes here
        print("Function running at application startup within the app context.")
        # Example: initialize database
        # init_db()

    return app


app = create_app()


def _get_campaigns_dir() -> Path:
    """Return the resolved directory storing saved campaign JSON files."""
    configured = Path(app.config.get("CAMPAIGNS_DIR", campaigns_dir))
    configured.mkdir(parents=True, exist_ok=True)
    return configured.resolve()


def _resolve_campaign_path(campaign_id: str) -> Path | None:
    """Safely resolve a saved campaign ID to its JSON file path, rejecting traversal."""
    if not isinstance(campaign_id, str) or not SAFE_CAMPAIGN_ID_RE.match(campaign_id):
        return None
    base_dir = _get_campaigns_dir()
    candidate = (base_dir / f"{campaign_id}.json").resolve()
    if candidate.parent != base_dir or not candidate.is_file():
        return None
    return candidate


@app.route("/")
def index():
    """entry point for base url"""
    return send_file("web/index.html")


@app.route("/api/campaigns", methods=["GET"])
def list_campaigns_api():
    """Return metadata for all saved campaigns sorted by most recently updated."""
    base_dir = _get_campaigns_dir()
    saved_campaigns = []

    for item in base_dir.glob("*.json"):
        if not item.is_file() or not SAFE_CAMPAIGN_ID_RE.match(item.stem):
            continue
        try:
            with open(file=item, encoding="utf-8", mode="r") as json_file:
                data = json.load(json_file)
            if not isinstance(data, dict):
                continue
            stat = item.stat()
            updated_at = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat()
            steps = data.get("mainPlotSteps")
            saved_campaigns.append(
                {
                    "id": item.stem,
                    "title": data.get("title") or "Untitled Campaign",
                    "setting": data.get("setting") or "",
                    "partySize": data.get("partySize"),
                    "characterLevel": data.get("characterLevel"),
                    "stepCount": len(steps) if isinstance(steps, list) else 0,
                    "updatedAt": updated_at,
                    "updatedTimestamp": stat.st_mtime,
                }
            )
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Skipping unreadable campaign file %s: %s", item, exc)

    saved_campaigns.sort(key=lambda entry: entry["updatedTimestamp"], reverse=True)
    return jsonify({"campaigns": saved_campaigns})


@app.route("/campaigns/<campaign_id>", methods=["GET"])
def open_campaign_page(campaign_id: str):
    """Open a previously saved campaign, bind it to the active session, and render its HTML."""
    campaign_path = _resolve_campaign_path(campaign_id)
    if campaign_path is None:
        return jsonify({"error": f"Saved campaign not found: {campaign_id}"}), 404

    with open(file=campaign_path, encoding="utf-8", mode="r") as json_file:
        campaign_dict = json.load(json_file)

    session.permanent = True
    session["campaign.id"] = str(campaign_path)

    return CampaignGenerator.render_campaign_html(campaign_dict)


def _build_pdf_response(campaign_dict: dict):
    """Render a campaign dictionary to a downloadable PDF HTTP response."""
    fetch_remote = bool(app.config.get("PDF_FETCH_REMOTE_IMAGES", True))
    pdf_bytes = CampaignGenerator.render_campaign_pdf(
        campaign_dict,
        fetch_remote_images=fetch_remote,
    )
    filename = safe_pdf_filename(campaign_dict.get("title"))
    response = make_response(pdf_bytes, 200)
    response.headers["Content-Type"] = "application/pdf"
    response.headers["Content-Disposition"] = f'attachment; filename="{filename}"'
    return response


@app.route("/campaigns/<campaign_id>/pdf", methods=["GET"])
def download_saved_campaign_pdf(campaign_id: str):
    """Download a previously saved campaign directly as a styled PDF."""
    campaign_path = _resolve_campaign_path(campaign_id)
    if campaign_path is None:
        return jsonify({"error": f"Saved campaign not found: {campaign_id}"}), 404

    with open(file=campaign_path, encoding="utf-8", mode="r") as json_file:
        campaign_dict = json.load(json_file)

    return _build_pdf_response(campaign_dict)


@app.route("/api/campaign/download/pdf", methods=["GET"])
def download_active_campaign_pdf_api():
    """Download the currently open session campaign as a styled PDF."""
    campaign_filename = session.get("campaign.id")
    if not campaign_filename or not os.path.isfile(campaign_filename):
        return (
            jsonify(
                {
                    "error": "Active campaign session not found. Please generate or open a campaign first."
                }
            ),
            404,
        )

    with open(file=campaign_filename, encoding="utf-8", mode="r") as json_file:
        campaign_dict = json.load(json_file)

    return _build_pdf_response(campaign_dict)


@app.route("/api/campaigns/<campaign_id>", methods=["DELETE"])
def delete_campaign_api(campaign_id: str):
    """Delete a saved campaign JSON file."""
    campaign_path = _resolve_campaign_path(campaign_id)
    if campaign_path is None:
        return jsonify({"error": f"Saved campaign not found: {campaign_id}"}), 404

    campaign_path.unlink()
    CampaignPlayEngine(_get_campaigns_dir()).delete_session(campaign_id)
    if session.get("campaign.id") == str(campaign_path):
        session.pop("campaign.id", None)

    return jsonify({"status": "deleted", "id": campaign_id}), 200


@app.route("/api/generate/campaign", methods=["POST"])
def generate_campaign_api():
    """
    This api method generates a campaign from the initial user input.
    This is the main method that is called from the frontend.
    It creates a dictionary of the state of the campaign.

    It then creates HTML from the campaign state that is returned to the frontend.
    """

    campaign_generator = CampaignGenerator()
    campaign_input = request.get_json()
    logger.debug(campaign_input)
    if campaign_input is None or campaign_input == {}:
        return jsonify({"error": "Invalid request"}), 400

    campaign = campaign_generator.generate_campaign(campaign_input)

    campaign_id = f"campaign_{uuid.uuid4()}"
    campaign_filename = str(_get_campaigns_dir() / f"{campaign_id}.json")
    session.permanent = True
    session["campaign.id"] = campaign_filename

    # save the campaign to a file
    with open(file=campaign_filename, encoding="utf-8", mode="w") as json_file:
        json.dump(campaign.json, json_file, indent=4)

    response = make_response(campaign.html, 200)
    response.headers["X-Campaign-Id"] = campaign_id
    return response


@app.route("/api/edit/campaign", methods=["POST"])
def edit_campaign_api():
    """Edit a single campaign section from user prompt input and persist the updated campaign."""

    input_json = request.get_json(silent=True)
    if not isinstance(input_json, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400

    element_id = input_json.get("elementID")
    prompt = input_json.get("prompt")

    if not isinstance(element_id, str) or element_id not in CampaignGenerator.EDITABLE_SECTIONS:
        return jsonify({"error": f"Invalid section ID: {element_id}"}), 400

    if not isinstance(prompt, str) or not prompt.strip():
        return jsonify({"error": "Edit prompt is required."}), 400

    campaign_filename = session.get("campaign.id")
    if not campaign_filename or not os.path.isfile(campaign_filename):
        return (
            jsonify(
                {
                    "error": "Active campaign session not found. Please generate a campaign first."
                }
            ),
            404,
        )

    with open(file=campaign_filename, encoding="utf-8", mode="r") as json_file:
        campaign_dict = json.load(json_file)

    logger.debug("loaded the campaign from file")
    campaign_generator = CampaignGenerator()
    campaign_text = campaign_generator.edit_campaign_text(
        prompt.strip(), element_id, campaign_dict
    )

    with open(file=campaign_filename, encoding="utf-8", mode="w") as json_file:
        json.dump(campaign_generator.campaign.json, json_file, indent=4)

    return campaign_text


@app.route("/api/campaign/section/<element_id>", methods=["GET"])
def get_campaign_section_api(element_id: str):
    """Return the current structured JSON data for an editable campaign section."""
    if element_id not in CampaignGenerator.EDITABLE_SECTIONS:
        return jsonify({"error": f"Invalid section ID: {element_id}"}), 400

    campaign_filename = session.get("campaign.id")
    if not campaign_filename or not os.path.isfile(campaign_filename):
        return (
            jsonify(
                {
                    "error": "Active campaign session not found. Please generate or open a campaign first."
                }
            ),
            404,
        )

    with open(file=campaign_filename, encoding="utf-8", mode="r") as json_file:
        campaign_dict = json.load(json_file)

    section_payload = CampaignGenerator.get_section_data(element_id, campaign_dict)
    return jsonify(section_payload), 200


@app.route("/api/edit/campaign/manual", methods=["POST"])
def manual_edit_campaign_api():
    """Manually update any allowlisted campaign section with structured data and persist."""
    input_json = request.get_json(silent=True)
    if not isinstance(input_json, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400

    element_id = input_json.get("elementID")
    section_data = input_json.get("data")
    regenerate_images = bool(input_json.get("regenerateImages", False))

    if not isinstance(element_id, str) or element_id not in CampaignGenerator.EDITABLE_SECTIONS:
        return jsonify({"error": f"Invalid section ID: {element_id}"}), 400

    if not isinstance(section_data, dict):
        return jsonify({"error": "Section data object is required."}), 400

    campaign_filename = session.get("campaign.id")
    if not campaign_filename or not os.path.isfile(campaign_filename):
        return (
            jsonify(
                {
                    "error": "Active campaign session not found. Please generate or open a campaign first."
                }
            ),
            404,
        )

    with open(file=campaign_filename, encoding="utf-8", mode="r") as json_file:
        campaign_dict = json.load(json_file)

    try:
        if regenerate_images:
            campaign_generator = CampaignGenerator()
            section_html = campaign_generator.save_manual_section_edit(
                element_id=element_id,
                section_data=section_data,
                campaign_json=campaign_dict,
                regenerate_images=True,
            )
            updated_campaign = campaign_generator.campaign.json
        else:
            updated_campaign, section_html = CampaignGenerator.apply_manual_section_edit(
                element_id=element_id,
                section_data=section_data,
                campaign_json=campaign_dict,
            )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    with open(file=campaign_filename, encoding="utf-8", mode="w") as json_file:
        json.dump(updated_campaign, json_file, indent=4)

    return section_html


@app.route("/api/mainplot/subsection", methods=["POST"])
def add_mainplot_subsection_api():
    """Add a manual or AI-generated subsection to a specific Main Plot Step and persist."""

    input_json = request.get_json(silent=True)
    if not isinstance(input_json, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400

    step_index = input_json.get("stepIndex")
    if isinstance(step_index, bool) or not isinstance(step_index, int) or step_index < 0:
        return jsonify({"error": "A valid non-negative integer stepIndex is required."}), 400

    mode = input_json.get("mode", "manual")
    if mode not in ("manual", "ai"):
        return jsonify({"error": f"Invalid mode: {mode}. Expected 'manual' or 'ai'."}), 400

    title = input_json.get("title")
    description = input_json.get("description")
    prompt = input_json.get("prompt")

    if mode == "manual":
        if not isinstance(title, str) or not title.strip():
            return jsonify({"error": "Subsection title is required."}), 400
        if not isinstance(description, str) or not description.strip():
            return jsonify({"error": "Subsection description is required."}), 400
    else:
        if not isinstance(prompt, str) or not prompt.strip():
            return jsonify({"error": "Subsection AI prompt is required."}), 400

    campaign_filename = session.get("campaign.id")
    if not campaign_filename or not os.path.isfile(campaign_filename):
        return (
            jsonify(
                {
                    "error": "Active campaign session not found. Please generate a campaign first."
                }
            ),
            404,
        )

    with open(file=campaign_filename, encoding="utf-8", mode="r") as json_file:
        campaign_dict = json.load(json_file)

    campaign_generator = CampaignGenerator()
    try:
        section_html = campaign_generator.add_plot_subsection(
            step_index=step_index,
            campaign_json=campaign_dict,
            mode=mode,
            title=title,
            description=description,
            prompt=prompt,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    with open(file=campaign_filename, encoding="utf-8", mode="w") as json_file:
        json.dump(campaign_generator.campaign.json, json_file, indent=4)

    return section_html


@app.route("/api/mainplot/edit-item", methods=["POST"])
def edit_mainplot_item_api():
    """Edit an individual Main Plot Step or one of its subsections and persist."""

    input_json = request.get_json(silent=True)
    if not isinstance(input_json, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400

    step_index = input_json.get("stepIndex")
    if isinstance(step_index, bool) or not isinstance(step_index, int) or step_index < 0:
        return jsonify({"error": "A valid non-negative integer stepIndex is required."}), 400

    subsection_index = input_json.get("subsectionIndex")
    if subsection_index is not None and (
        isinstance(subsection_index, bool)
        or not isinstance(subsection_index, int)
        or subsection_index < 0
    ):
        return jsonify({"error": "subsectionIndex must be a non-negative integer or null."}), 400

    mode = input_json.get("mode", "manual")
    if mode not in ("manual", "ai"):
        return jsonify({"error": f"Invalid mode: {mode}. Expected 'manual' or 'ai'."}), 400

    title = input_json.get("title")
    description = input_json.get("description")
    prompt = input_json.get("prompt")

    if mode == "manual":
        if not isinstance(title, str) or not title.strip():
            return jsonify({"error": "Title is required."}), 400
        if not isinstance(description, str) or not description.strip():
            return jsonify({"error": "Description is required."}), 400
    else:
        if not isinstance(prompt, str) or not prompt.strip():
            return jsonify({"error": "AI edit prompt is required."}), 400

    campaign_filename = session.get("campaign.id")
    if not campaign_filename or not os.path.isfile(campaign_filename):
        return (
            jsonify(
                {
                    "error": "Active campaign session not found. Please generate a campaign first."
                }
            ),
            404,
        )

    with open(file=campaign_filename, encoding="utf-8", mode="r") as json_file:
        campaign_dict = json.load(json_file)

    campaign_generator = CampaignGenerator()
    try:
        section_html = campaign_generator.edit_plot_entry(
            step_index=step_index,
            campaign_json=campaign_dict,
            subsection_index=subsection_index,
            mode=mode,
            title=title,
            description=description,
            prompt=prompt,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    with open(file=campaign_filename, encoding="utf-8", mode="w") as json_file:
        json.dump(campaign_generator.campaign.json, json_file, indent=4)

    return section_html


@app.route("/api/mainplot/media", methods=["POST"])
def add_mainplot_media_api():
    """Add an AI-generated or URL-referenced map or image to a Main Plot Step and persist."""
    input_json = request.get_json(silent=True)
    if not isinstance(input_json, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400

    step_index = input_json.get("stepIndex")
    if isinstance(step_index, bool) or not isinstance(step_index, int) or step_index < 0:
        return jsonify({"error": "A valid non-negative integer stepIndex is required."}), 400

    kind = input_json.get("kind", "image")
    if kind not in ("image", "map"):
        return jsonify({"error": f"Invalid media kind: {kind}. Expected 'image' or 'map'."}), 400

    mode = input_json.get("mode", "ai")
    if mode not in ("ai", "url"):
        return jsonify({"error": f"Invalid media mode: {mode}. Expected 'ai' or 'url'."}), 400

    title = input_json.get("title")
    description = input_json.get("description")
    prompt = input_json.get("prompt")
    url = input_json.get("url")

    if mode == "ai" and (not isinstance(prompt, str) or not prompt.strip()):
        return jsonify({"error": "An image or map prompt is required."}), 400
    if mode == "url" and (not isinstance(url, str) or not url.strip()):
        return jsonify({"error": "Image URL is required."}), 400

    campaign_filename = session.get("campaign.id")
    if not campaign_filename or not os.path.isfile(campaign_filename):
        return (
            jsonify(
                {
                    "error": "Active campaign session not found. Please generate or open a campaign first."
                }
            ),
            404,
        )

    with open(file=campaign_filename, encoding="utf-8", mode="r") as json_file:
        campaign_dict = json.load(json_file)

    campaign_generator = CampaignGenerator()
    try:
        section_html = campaign_generator.add_plot_media(
            step_index=step_index,
            campaign_json=campaign_dict,
            kind=kind,
            mode=mode,
            title=title,
            description=description,
            prompt=prompt,
            url=url,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    with open(file=campaign_filename, encoding="utf-8", mode="w") as json_file:
        json.dump(campaign_generator.campaign.json, json_file, indent=4)

    return section_html


@app.route("/api/mainplot/media", methods=["DELETE"])
def remove_mainplot_media_api():
    """Remove a map or image from a Main Plot Step and persist."""
    input_json = request.get_json(silent=True)
    if not isinstance(input_json, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400

    step_index = input_json.get("stepIndex")
    media_index = input_json.get("mediaIndex")
    if isinstance(step_index, bool) or not isinstance(step_index, int) or step_index < 0:
        return jsonify({"error": "A valid non-negative integer stepIndex is required."}), 400
    if isinstance(media_index, bool) or not isinstance(media_index, int) or media_index < 0:
        return jsonify({"error": "A valid non-negative integer mediaIndex is required."}), 400

    campaign_filename = session.get("campaign.id")
    if not campaign_filename or not os.path.isfile(campaign_filename):
        return (
            jsonify(
                {
                    "error": "Active campaign session not found. Please generate or open a campaign first."
                }
            ),
            404,
        )

    with open(file=campaign_filename, encoding="utf-8", mode="r") as json_file:
        campaign_dict = json.load(json_file)

    try:
        updated_campaign, section_html = CampaignGenerator.remove_plot_media(
            step_index=step_index,
            media_index=media_index,
            campaign_json=campaign_dict,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    with open(file=campaign_filename, encoding="utf-8", mode="w") as json_file:
        json.dump(updated_campaign, json_file, indent=4)

    return section_html


@app.route("/api/campaign/consistency/check", methods=["POST"])
def check_campaign_consistency_api():
    """Analyze the active campaign across all sections for story inconsistencies."""
    input_json = request.get_json(silent=True)
    if input_json is not None and not isinstance(input_json, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400

    focus_note = input_json.get("focusNote") if isinstance(input_json, dict) else None
    if focus_note is not None and not isinstance(focus_note, str):
        return jsonify({"error": "focusNote must be a string."}), 400

    campaign_filename = session.get("campaign.id")
    if not campaign_filename or not os.path.isfile(campaign_filename):
        return (
            jsonify(
                {
                    "error": "Active campaign session not found. Please generate or open a campaign first."
                }
            ),
            404,
        )

    with open(file=campaign_filename, encoding="utf-8", mode="r") as json_file:
        campaign_dict = json.load(json_file)

    campaign_generator = CampaignGenerator()
    report = campaign_generator.analyze_story_inconsistencies(
        campaign_json=campaign_dict,
        focus_note=focus_note,
    )
    return jsonify(report), 200


@app.route("/api/campaign/consistency/rectify", methods=["POST"])
def rectify_campaign_consistency_api():
    """Rectify selected story inconsistencies across affected sections and persist the campaign."""
    input_json = request.get_json(silent=True)
    if not isinstance(input_json, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400

    inconsistencies = input_json.get("inconsistencies")
    if not isinstance(inconsistencies, list) or not inconsistencies:
        return jsonify({"error": "At least one inconsistency must be selected to rectify."}), 400

    guidance = input_json.get("guidance")
    if guidance is not None and not isinstance(guidance, str):
        return jsonify({"error": "guidance must be a string."}), 400

    campaign_filename = session.get("campaign.id")
    if not campaign_filename or not os.path.isfile(campaign_filename):
        return (
            jsonify(
                {
                    "error": "Active campaign session not found. Please generate or open a campaign first."
                }
            ),
            404,
        )

    with open(file=campaign_filename, encoding="utf-8", mode="r") as json_file:
        campaign_dict = json.load(json_file)

    campaign_generator = CampaignGenerator()
    try:
        result = campaign_generator.rectify_story_inconsistencies(
            campaign_json=campaign_dict,
            inconsistencies=inconsistencies,
            guidance=guidance,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    with open(file=campaign_filename, encoding="utf-8", mode="w") as json_file:
        json.dump(campaign_generator.campaign.json, json_file, indent=4)

    return jsonify(result), 200


@app.route("/api/campaign/player-characters/sync", methods=["POST"])
def sync_player_characters_api():
    """Generate any missing player character sheets so the count matches partySize."""
    input_json = request.get_json(silent=True)
    if input_json is not None and not isinstance(input_json, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400

    party_size = input_json.get("partySize") if isinstance(input_json, dict) else None
    if party_size is not None and (
        isinstance(party_size, bool)
        or not isinstance(party_size, int)
        or not (1 <= party_size <= 10)
    ):
        return jsonify({"error": "partySize must be an integer between 1 and 10."}), 400

    campaign_filename = session.get("campaign.id")
    if not campaign_filename or not os.path.isfile(campaign_filename):
        return (
            jsonify(
                {
                    "error": "Active campaign session not found. Please generate or open a campaign first."
                }
            ),
            404,
        )

    with open(file=campaign_filename, encoding="utf-8", mode="r") as json_file:
        campaign_dict = json.load(json_file)

    campaign_generator = CampaignGenerator()
    try:
        section_html = campaign_generator.sync_party_character_sheets(
            campaign_json=campaign_dict,
            target_party_size=party_size,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    with open(file=campaign_filename, encoding="utf-8", mode="w") as json_file:
        json.dump(campaign_generator.campaign.json, json_file, indent=4)

    return section_html


@app.route("/api/campaign/player-characters/<int:character_index>", methods=["GET"])
def get_player_character_api(character_index: int):
    """Return the current structured JSON data for a single Player Character."""
    campaign_filename = session.get("campaign.id")
    if not campaign_filename or not os.path.isfile(campaign_filename):
        return (
            jsonify(
                {
                    "error": "Active campaign session not found. Please generate or open a campaign first."
                }
            ),
            404,
        )

    with open(file=campaign_filename, encoding="utf-8", mode="r") as json_file:
        campaign_dict = json.load(json_file)

    try:
        payload = CampaignGenerator.get_player_character_data(character_index, campaign_dict)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify(payload), 200


@app.route("/api/campaign/player-characters/<int:character_index>/edit", methods=["POST"])
def edit_player_character_api(character_index: int):
    """Edit an individual Player Character manually or with AI and persist."""
    input_json = request.get_json(silent=True)
    if not isinstance(input_json, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400

    mode = input_json.get("mode", "manual")
    if mode not in ("manual", "ai"):
        return jsonify({"error": f"Invalid mode: {mode}. Expected 'manual' or 'ai'."}), 400

    character_data = input_json.get("character")
    prompt = input_json.get("prompt")
    regenerate_image = bool(input_json.get("regenerateImage", False))

    if mode == "manual" and not isinstance(character_data, dict):
        return jsonify({"error": "Character data object is required."}), 400
    if mode == "ai" and (not isinstance(prompt, str) or not prompt.strip()):
        return jsonify({"error": "AI edit prompt is required."}), 400

    campaign_filename = session.get("campaign.id")
    if not campaign_filename or not os.path.isfile(campaign_filename):
        return (
            jsonify(
                {
                    "error": "Active campaign session not found. Please generate or open a campaign first."
                }
            ),
            404,
        )

    with open(file=campaign_filename, encoding="utf-8", mode="r") as json_file:
        campaign_dict = json.load(json_file)

    try:
        if mode == "manual" and not regenerate_image:
            updated_campaign, section_html = (
                CampaignGenerator.apply_manual_player_character_edit(
                    character_index=character_index,
                    character_data=character_data,
                    campaign_json=campaign_dict,
                )
            )
        else:
            campaign_generator = CampaignGenerator()
            section_html = campaign_generator.edit_player_character(
                character_index=character_index,
                campaign_json=campaign_dict,
                mode=mode,
                character_data=character_data,
                prompt=prompt,
                regenerate_image=regenerate_image,
            )
            updated_campaign = campaign_generator.campaign.json
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    with open(file=campaign_filename, encoding="utf-8", mode="w") as json_file:
        json.dump(updated_campaign, json_file, indent=4)

    return section_html


@app.route("/play", methods=["GET"])
def play_active_campaign():
    """Redirect the currently open session campaign to its interactive Play view."""
    campaign_filename = session.get("campaign.id")
    if not campaign_filename or not os.path.isfile(campaign_filename):
        return render_template("404.html"), 404
    campaign_id = Path(campaign_filename).stem
    if not SAFE_CAMPAIGN_ID_RE.match(campaign_id):
        return render_template("404.html"), 404
    return redirect(f"/campaigns/{campaign_id}/play", code=302)


@app.route("/campaigns/<campaign_id>/play", methods=["GET"])
def play_saved_campaign(campaign_id: str):
    """Render the interactive Play Campaign view (AI DM + live tabletop tools)."""
    campaign_path = _resolve_campaign_path(campaign_id)
    if campaign_path is None:
        return render_template("404.html"), 404

    with open(file=campaign_path, encoding="utf-8", mode="r") as json_file:
        campaign_dict = json.load(json_file)

    session.permanent = True
    session["campaign.id"] = str(campaign_path)
    return render_template(
        "play_campaign.html",
        campaign_id=campaign_id,
        campaign_title=campaign_dict.get("title") or campaign_id,
        campaign_setting=campaign_dict.get("setting") or "",
    )


@app.route("/api/campaigns/<campaign_id>/play/state", methods=["GET"])
def get_play_state_api(campaign_id: str):
    """Return the full campaign JSON and any saved interactive play session state."""
    campaign_path = _resolve_campaign_path(campaign_id)
    if campaign_path is None:
        return jsonify({"error": f"Saved campaign not found: {campaign_id}"}), 404

    with open(file=campaign_path, encoding="utf-8", mode="r") as json_file:
        campaign_dict = json.load(json_file)

    engine = CampaignPlayEngine(_get_campaigns_dir())
    play_state = engine.load_session(campaign_id)
    return jsonify(
        {
            "campaignId": campaign_id,
            "campaign": campaign_dict,
            "playState": play_state,
        }
    )


@app.route("/api/campaigns/<campaign_id>/play/start", methods=["POST"])
def start_play_session_api(campaign_id: str):
    """Start or restart an interactive play session with a chosen player character."""
    campaign_path = _resolve_campaign_path(campaign_id)
    if campaign_path is None:
        return jsonify({"error": f"Saved campaign not found: {campaign_id}"}), 404

    input_json = request.get_json(silent=True)
    if input_json is None:
        input_json = {}
    if not isinstance(input_json, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400

    player_idx = input_json.get("playerCharacterIndex", 0)
    if isinstance(player_idx, bool) or not isinstance(player_idx, int) or player_idx < 0:
        return jsonify({"error": "playerCharacterIndex must be a non-negative integer."}), 400

    with open(file=campaign_path, encoding="utf-8", mode="r") as json_file:
        campaign_dict = json.load(json_file)

    engine = CampaignPlayEngine(_get_campaigns_dir())
    try:
        play_state = engine.start_session(
            campaign_id=campaign_id,
            campaign_data=campaign_dict,
            player_character_index=player_idx,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify({"campaignId": campaign_id, "playState": play_state})


@app.route("/api/campaigns/<campaign_id>/play/action", methods=["POST"])
def play_action_api(campaign_id: str):
    """Send a player action (and optional dice roll) to the AI Dungeon Master."""
    campaign_path = _resolve_campaign_path(campaign_id)
    if campaign_path is None:
        return jsonify({"error": f"Saved campaign not found: {campaign_id}"}), 404

    input_json = request.get_json(silent=True)
    if not isinstance(input_json, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400

    action_text = input_json.get("action", "")
    if not isinstance(action_text, str):
        return jsonify({"error": "action must be a string."}), 400
    roll_result = input_json.get("rollResult")
    if roll_result is not None and not isinstance(roll_result, dict):
        return jsonify({"error": "rollResult must be an object or null."}), 400

    with open(file=campaign_path, encoding="utf-8", mode="r") as json_file:
        campaign_dict = json.load(json_file)

    engine = CampaignPlayEngine(_get_campaigns_dir())
    try:
        play_state = engine.take_turn(
            campaign_id=campaign_id,
            campaign_data=campaign_dict,
            action_text=action_text,
            roll_result=roll_result,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify({"campaignId": campaign_id, "playState": play_state})


@app.route("/api/campaigns/<campaign_id>/play/roll", methods=["POST"])
def play_roll_dice_api(campaign_id: str):
    """Roll a D&D dice expression and store it in the campaign's play history."""
    campaign_path = _resolve_campaign_path(campaign_id)
    if campaign_path is None:
        return jsonify({"error": f"Saved campaign not found: {campaign_id}"}), 404

    input_json = request.get_json(silent=True)
    if not isinstance(input_json, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400

    expression = input_json.get("expression", "1d20")
    advantage = input_json.get("advantage", "normal")
    label = input_json.get("label", "")
    bonus_override = input_json.get("bonusOverride")
    if bonus_override is not None and (
        isinstance(bonus_override, bool) or not isinstance(bonus_override, int)
    ):
        return jsonify({"error": "bonusOverride must be an integer or null."}), 400

    engine = CampaignPlayEngine(_get_campaigns_dir())
    try:
        roll_result, play_state = engine.record_roll(
            campaign_id=campaign_id,
            expression=str(expression),
            advantage=str(advantage),
            label=str(label),
            bonus_override=bonus_override,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify({"roll": roll_result, "playState": play_state})


@app.route("/api/campaigns/<campaign_id>/play/tabletop", methods=["POST"])
def play_tabletop_api(campaign_id: str):
    """Update live tabletop state (combat tracker, HP, conditions, plot progress, notes)."""
    campaign_path = _resolve_campaign_path(campaign_id)
    if campaign_path is None:
        return jsonify({"error": f"Saved campaign not found: {campaign_id}"}), 404

    input_json = request.get_json(silent=True)
    if not isinstance(input_json, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400

    action = input_json.get("action")
    if not isinstance(action, str) or not action.strip():
        return jsonify({"error": "Tabletop action is required."}), 400

    payload = input_json.get("payload")
    if payload is None:
        payload = {}
    if not isinstance(payload, dict):
        return jsonify({"error": "payload must be an object."}), 400

    with open(file=campaign_path, encoding="utf-8", mode="r") as json_file:
        campaign_dict = json.load(json_file)

    engine = CampaignPlayEngine(_get_campaigns_dir())
    try:
        play_state = engine.update_tabletop(
            campaign_id=campaign_id,
            campaign_data=campaign_dict,
            action=action.strip(),
            payload=payload,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify({"campaignId": campaign_id, "playState": play_state})


@app.route("/api/storyline/brainstorm", methods=["POST"])
def brainstorm_storyline_api():
    """Collaborate interactively with AI to craft or refine the initial campaign story line."""
    input_json = request.get_json(silent=True)
    if not isinstance(input_json, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400

    message = input_json.get("message")
    if not isinstance(message, str) or not message.strip():
        return jsonify({"error": "A non-empty message is required."}), 400

    history = input_json.get("history")
    if history is not None and not isinstance(history, list):
        return jsonify({"error": "history must be a list of messages."}), 400

    context = input_json.get("context")
    if context is not None and not isinstance(context, dict):
        return jsonify({"error": "context must be an object."}), 400

    assistant = StorylineAssistant()
    try:
        result = assistant.brainstorm(
            user_message=message,
            history=history,
            context=context,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify(result)


@app.route("/<path:path>")
def serve_static(path):
    """this serves the static files"""

    return send_from_directory("web", path)


@app.errorhandler(404)
def page_not_found(e: Exception):
    """Return JSON 404 for API routes and 404.html for browser routes."""

    logger.warning("Page Not Found: %s", e)
    if request.path.startswith("/api/"):
        return jsonify({"error": "Not found."}), 404
    return render_template("404.html"), 404


@app.errorhandler(Exception)
def internal_server_error(e: Exception):
    """Return clean JSON errors for /api/ routes and 500.html for browser routes."""
    if isinstance(e, HTTPException):
        if request.path.startswith("/api/"):
            return jsonify({"error": e.description or e.name}), e.code
        return e

    logger.exception("Internal Server Error: %s", e)

    if request.path.startswith("/api/"):
        status_code = getattr(e, "code", None)
        error_text = str(e)
        if status_code == 503 or "503" in error_text or "UNAVAILABLE" in error_text:
            return (
                jsonify(
                    {
                        "error": (
                            "The AI service is temporarily experiencing high demand (503). "
                            "Please wait a few seconds and try again."
                        )
                    }
                ),
                503,
            )
        if status_code == 429 or "RESOURCE_EXHAUSTED" in error_text:
            return (
                jsonify(
                    {
                        "error": (
                            "AI rate limit or quota reached (429). "
                            "Please wait a moment and try again."
                        )
                    }
                ),
                429,
            )
        return (
            jsonify({"error": "An internal server error occurred. Please try again."}),
            500,
        )

    return render_template("500.html"), 500


if __name__ == "__main__":
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8000"))
    debug = os.environ.get("FLASK_DEBUG", "0") == "1"
    ssl_context = resolve_ssl_context()
    app.run(host=host, port=port, debug=debug, ssl_context=ssl_context)


