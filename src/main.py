"""This is the main entry point for this flaskk application"""

import os
import re
import json
import uuid
import shutil
import secrets
import logging
from pathlib import Path
from datetime import datetime, timedelta, timezone
from urllib.parse import quote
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
from auth_store import UserStore
from campaign_autoplay import (
    AutoPlayJobManager,
    MAX_AUTOPLAY_TURNS,
    MAX_TURNS_PER_HOUR,
    MIN_AUTOPLAY_TURNS,
    MIN_TURNS_PER_HOUR,
    _resolve_campaign_sessions_and_hours,
)
from campaign_generator import CampaignGenerator, extract_campaign_inputs, safe_pdf_filename
from campaign_player import CampaignPlayEngine
from campaign_storage import (
    delete_campaign_storage,
    ensure_campaign_folder,
    extract_campaign_id_from_path,
    get_campaign_json_path,
    is_valid_campaign_id,
    iter_saved_campaigns,
    localize_campaign_images,
    migrate_campaigns_to_folders,
    resolve_campaign_image_path,
    resolve_campaign_path,
)
from character_spells import (
    SPELLCASTING_CLASSES,
    detect_spellcasting_profile,
    get_class_spells,
    load_dnd_spell_lists,
)
from open5e_client import VALID_CATEGORIES as OPEN5E_VALID_CATEGORIES, get_open5e_client
from open5e_rule_engine import ensure_party_rule_state
from storyline_assistant import StorylineAssistant
from wizard_spells import get_wizard_spells, load_wizard_spells_resource

load_dotenv()
log_dir = os.environ.get("LOG_DIR", "").strip() or "./logs"
campaigns_dir = os.environ.get("CAMPAIGNS_DIR", "").strip() or "./saved_campaigns"
certs_dir = os.environ.get("CERTS_DIR", "").strip() or "./certs"
SAFE_CAMPAIGN_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
TRUTHY_VALUES = ("1", "true", "yes", "on")
PUBLIC_AUTH_PATHS = frozenset(
    {
        "/login",
        "/register",
        "/logout",
        "/api/auth/login",
        "/api/auth/register",
        "/api/auth/logout",
        "/api/auth/me",
        "/favicon.ico",
        "/favicon.svg",
        "/auth.css",
        "/style.css",
    }
)
PUBLIC_AUTH_PREFIXES = ("/images/",)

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
    """Migrate legacy campaign JSON & play session files into per-campaign folders with local images."""
    migrate_campaigns_to_folders(
        legacy_logs_dir=source_dir,
        campaigns_dir=target_dir,
    )


def _load_or_create_secret_key(base_dir: Path) -> str:
    """Return a persistent Flask secret key from env or `<base_dir>/.flask_secret_key`."""
    env_key = os.environ.get("FLASK_SECRET_KEY", "").strip()
    if env_key:
        return env_key
    base_dir.mkdir(parents=True, exist_ok=True)
    key_file = base_dir / ".flask_secret_key"
    if key_file.is_file():
        try:
            existing = key_file.read_text(encoding="utf-8").strip()
            if existing:
                return existing
        except OSError:
            pass
    generated = secrets.token_hex(32)
    try:
        key_file.write_text(generated, encoding="utf-8")
        os.chmod(key_file, 0o600)
    except OSError:
        pass
    return generated


def _safe_next_url(raw_next: str | None) -> str:
    """Validate an internal post-login redirect target and prevent open redirects."""
    if not isinstance(raw_next, str):
        return "/"
    candidate = raw_next.strip()
    if not candidate or not candidate.startswith("/") or candidate.startswith("//"):
        return "/"
    if "\\" in candidate or any(ord(ch) < 32 for ch in candidate):
        return "/"
    if candidate.startswith(("/login", "/register", "/logout")):
        return "/"
    return candidate


def create_app() -> Flask:
    active_campaigns_dir = (
        os.environ.get("CAMPAIGNS_DIR", "").strip() or campaigns_dir
    )
    migrate_legacy_campaigns(target_dir=active_campaigns_dir)

    app = Flask(__name__, template_folder="templates")
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)
    app.secret_key = _load_or_create_secret_key(Path(active_campaigns_dir))
    app.permanent_session_lifetime = timedelta(minutes=60)
    app.config["CAMPAIGNS_DIR"] = active_campaigns_dir
    app.config["AUTH_REQUIRED"] = (
        os.environ.get("DISABLE_AUTH", "").strip().lower() not in TRUTHY_VALUES
    )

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

    @app.before_request
    def require_authentication():
        if not app.config.get("AUTH_REQUIRED", True):
            return None
        path = request.path or "/"
        if path in PUBLIC_AUTH_PATHS or any(
            path.startswith(prefix) for prefix in PUBLIC_AUTH_PREFIXES
        ):
            return None
        if _get_current_user() is not None:
            return None
        if path.startswith("/api/"):
            return jsonify({"error": "Authentication required. Please log in."}), 401
        next_target = request.full_path.rstrip("?") if request.query_string else path
        safe_next = _safe_next_url(next_target)
        if safe_next and safe_next != "/":
            return redirect(f"/login?next={quote(safe_next, safe='/?=&')}")
        return redirect("/login")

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


def _get_campaigns_root_dir() -> Path:
    """Return the resolved root directory storing user accounts and campaign folders."""
    configured = Path(app.config.get("CAMPAIGNS_DIR", campaigns_dir))
    configured.mkdir(parents=True, exist_ok=True)
    return configured.resolve()


def _get_user_store() -> UserStore:
    """Return a UserStore bound to the active campaigns root directory."""
    return UserStore(_get_campaigns_root_dir())


def _get_current_user() -> dict | None:
    """Return the signed-in user's public profile if their session is valid, else None."""
    username = session.get("auth.user")
    if not isinstance(username, str) or not username.strip():
        return None
    return _get_user_store().get_user(username)


def _get_campaigns_dir() -> Path:
    """Return the active user's isolated campaigns directory (or root when auth is disabled)."""
    user = _get_current_user()
    if user is not None:
        return _get_user_store().get_user_campaigns_dir(user["username"])
    if not app.config.get("AUTH_REQUIRED", True):
        return _get_campaigns_root_dir()
    raise PermissionError("Authentication required to access campaigns.")


FORBIDDEN_CAMPAIGN_EDIT_MSG = (
    "Forbidden: you do not have permission to edit another user's campaign."
)


def _is_path_owned_by_another_user(candidate: Path) -> bool:
    """Return True if `candidate` lies inside a different user's campaigns directory."""
    user = _get_current_user()
    if user is None:
        return False
    users_root = (_get_campaigns_root_dir() / "users").resolve()
    try:
        rel = candidate.resolve().relative_to(users_root)
    except (OSError, ValueError):
        return False
    return bool(rel.parts) and rel.parts[0].lower() != user["username"]


def _verify_campaign_owner(campaign_dict: dict) -> bool:
    """Verify the signed-in user owns `campaign_dict` when an explicit `owner` is set."""
    user = _get_current_user()
    if user is None:
        return not app.config.get("AUTH_REQUIRED", True)
    owner = campaign_dict.get("owner")
    if isinstance(owner, str) and owner.strip():
        return owner.strip().lower() == user["username"]
    return True


def _resolve_active_session_campaign_path() -> Path | None:
    """Return the active session's campaign JSON path only if it belongs to the active user."""
    campaign_filename = session.get("campaign.id")
    if not isinstance(campaign_filename, str) or not campaign_filename.strip():
        return None
    try:
        candidate = Path(campaign_filename).resolve()
    except OSError:
        return None
    if not candidate.is_file():
        return None

    user = _get_current_user()
    if user is None and not app.config.get("AUTH_REQUIRED", True):
        return candidate
    try:
        user_dir = _get_campaigns_dir().resolve()
        candidate.relative_to(user_dir)
    except (OSError, PermissionError, ValueError):
        return None
    return candidate


def _resolve_campaign_path(campaign_id: str) -> Path | None:
    """Safely resolve a saved campaign ID to its JSON file path, rejecting traversal."""
    return resolve_campaign_path(_get_campaigns_dir(), campaign_id)


def _resolve_playable_campaign(
    campaign_id: str,
) -> tuple[Path, dict, bool, Path] | None:
    """Resolve a campaign for Play / Auto-Play: own campaign OR any user's published campaign.

    Returns `(campaign_path, campaign_dict, is_owner, assets_dir)` or `None`.
    """
    own_dir = _get_campaigns_dir()
    own_path = resolve_campaign_path(own_dir, campaign_id)
    if own_path is not None:
        with open(file=own_path, encoding="utf-8", mode="r") as json_file:
            data = json.load(json_file)
        if isinstance(data, dict):
            return own_path, data, True, own_dir

    found_pub = _get_user_store().find_published_campaign(campaign_id)
    if found_pub is not None:
        owner_key, pub_path, pub_data, owner_dir = found_pub
        user = _get_current_user()
        is_owner = bool(user and owner_key == user["username"])
        return pub_path, pub_data, is_owner, owner_dir

    return None


def _resolve_playable_campaign_for_action(
    campaign_id: str,
) -> tuple[Path | None, dict | None, bool, Path | None, tuple | None]:
    """Resolve a playable campaign for play/autoplay POST endpoints, returning 403/404 when unauthorized."""
    resolved = _resolve_playable_campaign(campaign_id)
    if resolved is not None:
        path, data, is_owner, assets_dir = resolved
        return path, data, is_owner, assets_dir, None

    user = _get_current_user()
    if user is not None:
        other_owner = _get_user_store().find_campaign_owner(campaign_id)
        if other_owner is not None and other_owner != user["username"]:
            return None, None, False, None, (jsonify({"error": FORBIDDEN_CAMPAIGN_EDIT_MSG}), 403)
    return (
        None,
        None,
        False,
        None,
        (jsonify({"error": f"Saved campaign not found: {campaign_id}"}), 404),
    )


def _resolve_owned_campaign_for_write(
    campaign_id: str,
) -> tuple[Path | None, dict | None, tuple | None]:
    """Resolve a campaign by ID for write/edit/delete, returning 403 if owned by another user."""
    campaign_path = _resolve_campaign_path(campaign_id)
    if campaign_path is None:
        user = _get_current_user()
        if user is not None:
            other_owner = _get_user_store().find_campaign_owner(campaign_id)
            if other_owner is not None and other_owner != user["username"]:
                return None, None, (jsonify({"error": FORBIDDEN_CAMPAIGN_EDIT_MSG}), 403)
        return None, None, (jsonify({"error": f"Saved campaign not found: {campaign_id}"}), 404)

    with open(file=campaign_path, encoding="utf-8", mode="r") as json_file:
        campaign_dict = json.load(json_file)

    if not isinstance(campaign_dict, dict) or not _verify_campaign_owner(campaign_dict):
        return None, None, (jsonify({"error": FORBIDDEN_CAMPAIGN_EDIT_MSG}), 403)

    return campaign_path, campaign_dict, None


def _resolve_session_campaign_for_edit(
    requested_campaign_id: str | None = None,
    missing_message: str = "Active campaign session not found. Please generate or open a campaign first.",
) -> tuple[Path | None, dict | None, tuple | None]:
    """Resolve and authorize the target campaign for session-based edit endpoints."""
    explicit_id = requested_campaign_id
    if not isinstance(explicit_id, str) or not explicit_id.strip():
        explicit_id = request.headers.get("X-Campaign-Id")
    if isinstance(explicit_id, str) and explicit_id.strip():
        return _resolve_owned_campaign_for_write(explicit_id.strip())

    raw_session_path = session.get("campaign.id")
    if isinstance(raw_session_path, str) and raw_session_path.strip():
        try:
            raw_candidate = Path(raw_session_path).resolve()
        except OSError:
            raw_candidate = None
        if raw_candidate is not None and _is_path_owned_by_another_user(raw_candidate):
            return None, None, (jsonify({"error": FORBIDDEN_CAMPAIGN_EDIT_MSG}), 403)

    campaign_path = _resolve_active_session_campaign_path()
    if campaign_path is None:
        return None, None, (jsonify({"error": missing_message}), 404)

    with open(file=campaign_path, encoding="utf-8", mode="r") as json_file:
        campaign_dict = json.load(json_file)

    if not isinstance(campaign_dict, dict) or not _verify_campaign_owner(campaign_dict):
        return None, None, (jsonify({"error": FORBIDDEN_CAMPAIGN_EDIT_MSG}), 403)

    return campaign_path, campaign_dict, None


def _render_campaign_html_for_response(campaign_dict: dict, campaign_id: str) -> str:
    """Render campaign HTML with embedded campaignId and owner metadata for safe client edits."""
    render_payload = dict(campaign_dict)
    render_payload["campaignId"] = campaign_id
    user = _get_current_user()
    if user is not None:
        render_payload.setdefault("owner", user["username"])
    return CampaignGenerator.render_campaign_html(render_payload)


def _start_user_session(user: dict) -> None:
    """Bind a freshly authenticated user to the Flask session."""
    session.clear()
    session.permanent = True
    session["auth.user"] = user["username"]


@app.route("/login", methods=["GET", "POST"])
def login_page():
    """Render or process the D&D user sign-in page."""
    next_url = _safe_next_url(
        request.form.get("next") if request.method == "POST" else request.args.get("next")
    )
    if _get_current_user() is not None:
        return redirect(next_url)

    user_store = _get_user_store()
    has_users = user_store.has_any_users()
    unowned_count = user_store.count_unowned_root_campaigns() if not has_users else 0

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        user = user_store.authenticate(username, password)
        if user is None:
            return (
                render_template(
                    "login.html",
                    mode="login",
                    error="Invalid username or password.",
                    username=username,
                    next_url=next_url,
                    has_users=has_users,
                    unowned_campaign_count=unowned_count,
                ),
                401,
            )
        _start_user_session(user)
        return redirect(next_url)

    return render_template(
        "login.html",
        mode="login",
        error=None,
        username="",
        next_url=next_url,
        has_users=has_users,
        unowned_campaign_count=unowned_count,
    )


@app.route("/register", methods=["GET", "POST"])
def register_page():
    """Render or process the new user registration page."""
    next_url = _safe_next_url(
        request.form.get("next") if request.method == "POST" else request.args.get("next")
    )
    if _get_current_user() is not None:
        return redirect(next_url)

    user_store = _get_user_store()
    has_users = user_store.has_any_users()
    unowned_count = user_store.count_unowned_root_campaigns() if not has_users else 0

    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        confirm_password = request.form.get("confirmPassword") or ""
        if password != confirm_password:
            return (
                render_template(
                    "login.html",
                    mode="register",
                    error="Passwords do not match.",
                    username=username,
                    next_url=next_url,
                    has_users=has_users,
                    unowned_campaign_count=unowned_count,
                ),
                400,
            )
        try:
            user = user_store.register_user(username, password, claim_unowned=True)
        except ValueError as exc:
            status_code = 409 if "already exists" in str(exc).lower() else 400
            return (
                render_template(
                    "login.html",
                    mode="register",
                    error=str(exc),
                    username=username,
                    next_url=next_url,
                    has_users=has_users,
                    unowned_campaign_count=unowned_count,
                ),
                status_code,
            )
        _start_user_session(user)
        return redirect(next_url)

    return render_template(
        "login.html",
        mode="register",
        error=None,
        username="",
        next_url=next_url,
        has_users=has_users,
        unowned_campaign_count=unowned_count,
    )


@app.route("/logout", methods=["GET", "POST"])
def logout_page():
    """Clear the active user session and redirect to the login page."""
    session.clear()
    return redirect("/login")


@app.route("/api/auth/me", methods=["GET"])
def auth_me_api():
    """Return the current authentication state and user profile."""
    user = _get_current_user()
    return jsonify(
        {
            "authenticated": user is not None,
            "user": user,
            "authRequired": bool(app.config.get("AUTH_REQUIRED", True)),
        }
    )


@app.route("/api/auth/register", methods=["POST"])
def auth_register_api():
    """Register a new user account via JSON API and sign them in."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400

    username = payload.get("username")
    password = payload.get("password")
    confirm_password = payload.get("confirmPassword")
    if confirm_password is not None and password != confirm_password:
        return jsonify({"error": "Passwords do not match."}), 400

    user_store = _get_user_store()
    try:
        user = user_store.register_user(username, password, claim_unowned=True)
    except ValueError as exc:
        status_code = 409 if "already exists" in str(exc).lower() else 400
        return jsonify({"error": str(exc)}), status_code

    _start_user_session(user)
    return jsonify({"user": user}), 201


@app.route("/api/auth/login", methods=["POST"])
def auth_login_api():
    """Authenticate an existing user via JSON API and start their session."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400

    username = payload.get("username")
    password = payload.get("password")
    user = _get_user_store().authenticate(username, password)
    if user is None:
        return jsonify({"error": "Invalid username or password."}), 401

    _start_user_session(user)
    return jsonify({"user": user}), 200


@app.route("/api/auth/logout", methods=["POST"])
def auth_logout_api():
    """Log out the current user and clear their session."""
    session.clear()
    return jsonify({"status": "logged_out"}), 200


def _localize_and_persist_campaign(
    campaign_filename: str | Path,
    campaign_dict: dict,
    localize_images: bool = True,
) -> str:
    """Localize campaign images into the campaign folder, stamp owner, and persist campaign JSON."""
    path = Path(campaign_filename)
    campaign_id = extract_campaign_id_from_path(path)
    user = _get_current_user()
    if user is not None:
        if not _verify_campaign_owner(campaign_dict):
            raise PermissionError(FORBIDDEN_CAMPAIGN_EDIT_MSG)
        campaign_dict["owner"] = user["username"]
    if localize_images and SAFE_CAMPAIGN_ID_RE.match(campaign_id):
        localize_campaign_images(
            campaign_dict,
            campaigns_dir=_get_campaigns_dir(),
            campaign_id=campaign_id,
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(file=path, encoding="utf-8", mode="w") as json_file:
        json.dump(campaign_dict, json_file, indent=4)
    return campaign_id


@app.route("/")
def index():
    """entry point for base url"""
    return send_file("web/index.html")


@app.route("/favicon.ico")
def favicon():
    """Serve the D&D D20 favicon for browsers requesting /favicon.ico."""
    return send_file("web/favicon.svg", mimetype="image/svg+xml")


@app.route("/campaigns/<campaign_id>/images/<filename>", methods=["GET"])
def serve_campaign_image(campaign_id: str, filename: str):
    """Serve a locally stored campaign image (own campaign or a published campaign's artwork)."""
    image_path = resolve_campaign_image_path(_get_campaigns_dir(), campaign_id, filename)
    if image_path is None:
        found_pub = _get_user_store().find_published_campaign(campaign_id)
        if found_pub is not None:
            _owner_key, _pub_path, _pub_data, owner_dir = found_pub
            image_path = resolve_campaign_image_path(owner_dir, campaign_id, filename)
    if image_path is None:
        return jsonify({"error": "Campaign image not found."}), 404
    return send_file(str(image_path))


@app.route("/api/campaigns", methods=["GET"])
def list_campaigns_api():
    """Return metadata for all saved campaigns sorted by most recently updated."""
    base_dir = _get_campaigns_dir()
    saved_campaigns = []

    for campaign_id, item in iter_saved_campaigns(base_dir):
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
                    "id": campaign_id,
                    "title": data.get("title") or "Untitled Campaign",
                    "setting": data.get("setting") or "",
                    "partySize": data.get("partySize"),
                    "characterLevel": data.get("characterLevel"),
                    "stepCount": len(steps) if isinstance(steps, list) else 0,
                    "published": bool(data.get("published", False)),
                    "publishedAt": str(data.get("publishedAt") or ""),
                    "publishedBy": str(data.get("publishedBy") or ""),
                    "updatedAt": updated_at,
                    "updatedTimestamp": stat.st_mtime,
                }
            )
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Skipping unreadable campaign file %s: %s", item, exc)

    saved_campaigns.sort(key=lambda entry: entry["updatedTimestamp"], reverse=True)
    return jsonify({"campaigns": saved_campaigns})


@app.route("/api/campaigns/published", methods=["GET"])
def list_published_campaigns_api():
    """Return all published campaigns across users so any user can discover and play them."""
    user = _get_current_user()
    current_username = user["username"] if user else ""
    user_store = _get_user_store()
    published_campaigns = []

    for campaign_id, owner_key, item_path, data in user_store.iter_published_campaigns():
        try:
            stat = item_path.stat()
            updated_at = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat()
        except OSError:
            updated_at = ""
            stat = None
        steps = data.get("mainPlotSteps")
        published_by = str(data.get("publishedBy") or "").strip()
        if not published_by and owner_key:
            owner_profile = user_store.get_user(owner_key)
            published_by = (
                owner_profile["displayName"] if owner_profile else owner_key
            )
        published_at = str(data.get("publishedAt") or updated_at)
        published_campaigns.append(
            {
                "id": campaign_id,
                "title": data.get("title") or "Untitled Campaign",
                "setting": data.get("setting") or "",
                "partySize": data.get("partySize"),
                "characterLevel": data.get("characterLevel"),
                "stepCount": len(steps) if isinstance(steps, list) else 0,
                "owner": owner_key,
                "publishedBy": published_by or "Community DM",
                "publishedAt": published_at,
                "updatedAt": updated_at,
                "sortKey": published_at or updated_at,
                "isOwner": bool(current_username and owner_key == current_username),
                "playUrl": f"/campaigns/{campaign_id}/play",
                "autoplayUrl": f"/campaigns/{campaign_id}/autoplay",
            }
        )

    published_campaigns.sort(key=lambda entry: entry["sortKey"], reverse=True)
    for entry in published_campaigns:
        entry.pop("sortKey", None)
    return jsonify({"campaigns": published_campaigns})


@app.route("/api/campaigns/<campaign_id>/publish", methods=["POST"])
def toggle_publish_campaign_api(campaign_id: str):
    """Publish or unpublish an owned campaign so any signed-in user can play it."""
    campaign_path, campaign_dict, err_resp = _resolve_owned_campaign_for_write(campaign_id)
    if err_resp is not None or campaign_path is None or campaign_dict is None:
        return err_resp

    input_json = request.get_json(silent=True)
    if input_json is None:
        input_json = {}
    if not isinstance(input_json, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400

    if "published" in input_json:
        if not isinstance(input_json["published"], bool):
            return jsonify({"error": "'published' must be a boolean."}), 400
        next_published = input_json["published"]
    else:
        next_published = not bool(campaign_dict.get("published", False))

    user = _get_current_user()
    campaign_dict["published"] = next_published
    if next_published:
        campaign_dict["publishedAt"] = datetime.now(timezone.utc).isoformat()
        if user is not None:
            campaign_dict["owner"] = user["username"]
            campaign_dict["publishedBy"] = user["displayName"]
        else:
            campaign_dict.setdefault("publishedBy", "Community DM")
    else:
        campaign_dict["publishedAt"] = ""

    _localize_and_persist_campaign(campaign_path, campaign_dict)
    return jsonify(
        {
            "campaignId": campaign_id,
            "published": next_published,
            "publishedAt": campaign_dict.get("publishedAt") or "",
            "publishedBy": campaign_dict.get("publishedBy") or "",
        }
    )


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

    return _render_campaign_html_for_response(campaign_dict, campaign_id)


def _build_pdf_response(campaign_dict: dict):
    """Render a campaign dictionary to a downloadable PDF HTTP response."""
    fetch_remote = bool(app.config.get("PDF_FETCH_REMOTE_IMAGES", True))
    pdf_bytes = CampaignGenerator.render_campaign_pdf(
        campaign_dict,
        fetch_remote_images=fetch_remote,
        campaigns_dir=_get_campaigns_dir(),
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
    campaign_filename = _resolve_active_session_campaign_path()
    if campaign_filename is None:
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
    """Delete a saved campaign folder and all of its stored resources."""
    campaign_path, _campaign_dict, err_resp = _resolve_owned_campaign_for_write(campaign_id)
    if err_resp is not None or campaign_path is None:
        return err_resp

    delete_campaign_storage(_get_campaigns_dir(), campaign_id)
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
    base_dir = _get_campaigns_dir()
    ensure_campaign_folder(base_dir, campaign_id)
    campaign_filename = str(get_campaign_json_path(base_dir, campaign_id))
    session.permanent = True
    session["campaign.id"] = campaign_filename

    _localize_and_persist_campaign(campaign_filename, campaign.json)
    rendered_html = _render_campaign_html_for_response(campaign.json, campaign_id)

    response = make_response(rendered_html, 200)
    response.headers["X-Campaign-Id"] = campaign_id
    return response


@app.route("/api/campaigns/<campaign_id>/inputs", methods=["GET"])
def get_campaign_inputs_api(campaign_id: str):
    """Return the original or derived starting inputs for a saved campaign."""
    campaign_path = _resolve_campaign_path(campaign_id)
    if campaign_path is None:
        return jsonify({"error": f"Saved campaign not found: {campaign_id}"}), 404

    with open(file=campaign_path, encoding="utf-8", mode="r") as json_file:
        campaign_dict = json.load(json_file)

    return jsonify(
        {
            "campaignId": campaign_id,
            "title": campaign_dict.get("title") or campaign_id,
            "inputs": extract_campaign_inputs(campaign_dict),
        }
    )


@app.route("/api/campaigns/<campaign_id>/update-inputs", methods=["POST"])
def update_campaign_inputs_api(campaign_id: str):
    """Update an existing saved campaign in place from modified starting inputs."""
    campaign_path, existing_campaign, err_resp = _resolve_owned_campaign_for_write(campaign_id)
    if err_resp is not None or campaign_path is None or existing_campaign is None:
        return err_resp

    campaign_input = request.get_json(silent=True)
    if not isinstance(campaign_input, dict) or not campaign_input:
        return jsonify({"error": "Invalid request"}), 400

    campaign_generator = CampaignGenerator()
    try:
        campaign = campaign_generator.update_campaign_from_inputs(
            campaign_json=existing_campaign,
            parameter_dict=campaign_input,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    session.permanent = True
    session["campaign.id"] = str(campaign_path)

    _localize_and_persist_campaign(campaign_path, campaign.json)
    rendered_html = _render_campaign_html_for_response(campaign.json, campaign_id)

    response = make_response(rendered_html, 200)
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

    campaign_filename, campaign_dict, err_resp = _resolve_session_campaign_for_edit(
        requested_campaign_id=input_json.get("campaignId"),
        missing_message="Active campaign session not found. Please generate a campaign first.",
    )
    if err_resp is not None or campaign_filename is None or campaign_dict is None:
        return err_resp

    logger.debug("loaded the campaign from file")
    campaign_generator = CampaignGenerator()
    campaign_generator.edit_campaign_text(
        prompt.strip(), element_id, campaign_dict
    )

    _localize_and_persist_campaign(campaign_filename, campaign_generator.campaign.json)
    return CampaignGenerator.render_section_html(element_id, campaign_generator.campaign.json)


@app.route("/api/campaign/section/<element_id>", methods=["GET"])
def get_campaign_section_api(element_id: str):
    """Return the current structured JSON data for an editable campaign section."""
    if element_id not in CampaignGenerator.EDITABLE_SECTIONS:
        return jsonify({"error": f"Invalid section ID: {element_id}"}), 400

    campaign_filename, campaign_dict, err_resp = _resolve_session_campaign_for_edit()
    if err_resp is not None or campaign_filename is None or campaign_dict is None:
        return err_resp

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

    campaign_filename, campaign_dict, err_resp = _resolve_session_campaign_for_edit(
        requested_campaign_id=input_json.get("campaignId"),
    )
    if err_resp is not None or campaign_filename is None or campaign_dict is None:
        return err_resp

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

    _localize_and_persist_campaign(campaign_filename, updated_campaign)

    return CampaignGenerator.render_section_html(element_id, updated_campaign)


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

    campaign_filename, campaign_dict, err_resp = _resolve_session_campaign_for_edit(
        requested_campaign_id=input_json.get("campaignId"),
        missing_message="Active campaign session not found. Please generate a campaign first.",
    )
    if err_resp is not None or campaign_filename is None or campaign_dict is None:
        return err_resp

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

    _localize_and_persist_campaign(
        campaign_filename, campaign_generator.campaign.json, localize_images=False
    )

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

    campaign_filename, campaign_dict, err_resp = _resolve_session_campaign_for_edit(
        requested_campaign_id=input_json.get("campaignId"),
        missing_message="Active campaign session not found. Please generate a campaign first.",
    )
    if err_resp is not None or campaign_filename is None or campaign_dict is None:
        return err_resp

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

    _localize_and_persist_campaign(
        campaign_filename, campaign_generator.campaign.json, localize_images=False
    )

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

    campaign_filename, campaign_dict, err_resp = _resolve_session_campaign_for_edit(
        requested_campaign_id=input_json.get("campaignId"),
    )
    if err_resp is not None or campaign_filename is None or campaign_dict is None:
        return err_resp

    campaign_generator = CampaignGenerator()
    try:
        campaign_generator.add_plot_media(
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

    _localize_and_persist_campaign(campaign_filename, campaign_generator.campaign.json)

    return CampaignGenerator.render_section_html("mainplot", campaign_generator.campaign.json)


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

    campaign_filename, campaign_dict, err_resp = _resolve_session_campaign_for_edit(
        requested_campaign_id=input_json.get("campaignId"),
    )
    if err_resp is not None or campaign_filename is None or campaign_dict is None:
        return err_resp

    try:
        updated_campaign, _section_html = CampaignGenerator.remove_plot_media(
            step_index=step_index,
            media_index=media_index,
            campaign_json=campaign_dict,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    _localize_and_persist_campaign(campaign_filename, updated_campaign, localize_images=False)

    return CampaignGenerator.render_section_html("mainplot", updated_campaign)


@app.route("/api/campaign/consistency/check", methods=["POST"])
def check_campaign_consistency_api():
    """Analyze the active campaign across all sections for story inconsistencies."""
    input_json = request.get_json(silent=True)
    if input_json is not None and not isinstance(input_json, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400

    focus_note = input_json.get("focusNote") if isinstance(input_json, dict) else None
    if focus_note is not None and not isinstance(focus_note, str):
        return jsonify({"error": "focusNote must be a string."}), 400

    campaign_filename, campaign_dict, err_resp = _resolve_session_campaign_for_edit(
        requested_campaign_id=input_json.get("campaignId") if isinstance(input_json, dict) else None,
    )
    if err_resp is not None or campaign_filename is None or campaign_dict is None:
        return err_resp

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

    campaign_filename, campaign_dict, err_resp = _resolve_session_campaign_for_edit(
        requested_campaign_id=input_json.get("campaignId"),
    )
    if err_resp is not None or campaign_filename is None or campaign_dict is None:
        return err_resp

    campaign_generator = CampaignGenerator()
    try:
        result = campaign_generator.rectify_story_inconsistencies(
            campaign_json=campaign_dict,
            inconsistencies=inconsistencies,
            guidance=guidance,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    _localize_and_persist_campaign(campaign_filename, campaign_generator.campaign.json)
    if isinstance(result.get("sections"), dict):
        for sec_id in list(result["sections"].keys()):
            if sec_id in CampaignGenerator.EDITABLE_SECTIONS:
                result["sections"][sec_id] = CampaignGenerator.render_section_html(
                    sec_id, campaign_generator.campaign.json
                )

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

    campaign_filename, campaign_dict, err_resp = _resolve_session_campaign_for_edit(
        requested_campaign_id=input_json.get("campaignId") if isinstance(input_json, dict) else None,
    )
    if err_resp is not None or campaign_filename is None or campaign_dict is None:
        return err_resp

    campaign_generator = CampaignGenerator()
    try:
        campaign_generator.sync_party_character_sheets(
            campaign_json=campaign_dict,
            target_party_size=party_size,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    _localize_and_persist_campaign(campaign_filename, campaign_generator.campaign.json)

    return CampaignGenerator.render_section_html("player_characters", campaign_generator.campaign.json)


@app.route("/api/campaign/player-characters/<int:character_index>", methods=["GET"])
def get_player_character_api(character_index: int):
    """Return the current structured JSON data for a single Player Character."""
    campaign_filename, campaign_dict, err_resp = _resolve_session_campaign_for_edit()
    if err_resp is not None or campaign_filename is None or campaign_dict is None:
        return err_resp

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

    campaign_filename, campaign_dict, err_resp = _resolve_session_campaign_for_edit(
        requested_campaign_id=input_json.get("campaignId"),
    )
    if err_resp is not None or campaign_filename is None or campaign_dict is None:
        return err_resp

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

    _localize_and_persist_campaign(campaign_filename, updated_campaign)

    return CampaignGenerator.render_section_html("player_characters", updated_campaign)


@app.route("/play", methods=["GET"])
def play_active_campaign():
    """Redirect the currently open session campaign to its interactive Play view."""
    campaign_filename = _resolve_active_session_campaign_path()
    if campaign_filename is None:
        return render_template("404.html"), 404
    campaign_id = extract_campaign_id_from_path(campaign_filename)
    if not SAFE_CAMPAIGN_ID_RE.match(campaign_id):
        return render_template("404.html"), 404
    return redirect(f"/campaigns/{campaign_id}/play", code=302)


@app.route("/campaigns/<campaign_id>/play", methods=["GET"])
def play_saved_campaign(campaign_id: str):
    """Render the interactive Play Campaign view for own or published campaigns."""
    resolved = _resolve_playable_campaign(campaign_id)
    if resolved is None:
        return render_template("404.html"), 404

    campaign_path, campaign_dict, is_owner, _assets_dir = resolved
    if is_owner:
        session.permanent = True
        session["campaign.id"] = str(campaign_path)
    return render_template(
        "play_campaign.html",
        campaign_id=campaign_id,
        campaign_title=campaign_dict.get("title") or campaign_id,
        campaign_setting=campaign_dict.get("setting") or "",
        current_user=_get_current_user(),
        is_owner=is_owner,
        is_published=bool(campaign_dict.get("published", False)),
        published_by=str(campaign_dict.get("publishedBy") or campaign_dict.get("owner") or ""),
    )


@app.route("/api/campaigns/<campaign_id>/play/state", methods=["GET"])
def get_play_state_api(campaign_id: str):
    """Return the campaign JSON and current user's isolated interactive play session state."""
    resolved = _resolve_playable_campaign(campaign_id)
    if resolved is None:
        return jsonify({"error": f"Saved campaign not found: {campaign_id}"}), 404

    _campaign_path, campaign_dict, is_owner, _assets_dir = resolved

    engine = CampaignPlayEngine(_get_campaigns_dir())
    play_state = engine.load_session(campaign_id)
    if play_state is not None:
        ensure_party_rule_state(play_state, campaign_dict)
    return jsonify(
        {
            "campaignId": campaign_id,
            "campaign": campaign_dict,
            "playState": play_state,
            "isOwner": is_owner,
            "published": bool(campaign_dict.get("published", False)),
        }
    )


@app.route("/api/campaigns/<campaign_id>/play/start", methods=["POST"])
def start_play_session_api(campaign_id: str):
    """Start or restart an interactive play session (isolated per player) for own or published campaigns."""
    campaign_path, campaign_dict, _is_owner, _assets_dir, err_resp = (
        _resolve_playable_campaign_for_action(campaign_id)
    )
    if err_resp is not None or campaign_path is None or campaign_dict is None:
        return err_resp

    input_json = request.get_json(silent=True)
    if input_json is None:
        input_json = {}
    if not isinstance(input_json, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400

    player_idx = input_json.get("playerCharacterIndex", 0)
    if isinstance(player_idx, bool) or not isinstance(player_idx, int) or player_idx < 0:
        return jsonify({"error": "playerCharacterIndex must be a non-negative integer."}), 400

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
    campaign_path, campaign_dict, _is_owner, _assets_dir, err_resp = (
        _resolve_playable_campaign_for_action(campaign_id)
    )
    if err_resp is not None or campaign_path is None or campaign_dict is None:
        return err_resp

    input_json = request.get_json(silent=True)
    if not isinstance(input_json, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400

    action_text = input_json.get("action", "")
    if not isinstance(action_text, str):
        return jsonify({"error": "action must be a string."}), 400
    roll_result = input_json.get("rollResult")
    if roll_result is not None and not isinstance(roll_result, dict):
        return jsonify({"error": "rollResult must be an object or null."}), 400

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
    """Roll a D&D dice expression and store it in the player's isolated play history."""
    campaign_path, _campaign_dict, _is_owner, _assets_dir, err_resp = (
        _resolve_playable_campaign_for_action(campaign_id)
    )
    if err_resp is not None or campaign_path is None:
        return err_resp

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
    campaign_path, campaign_dict, _is_owner, _assets_dir, err_resp = (
        _resolve_playable_campaign_for_action(campaign_id)
    )
    if err_resp is not None or campaign_path is None or campaign_dict is None:
        return err_resp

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


autoplay_jobs = AutoPlayJobManager()


def _current_owner_key() -> str:
    """Return canonical username for the logged-in user, or empty string when auth is disabled."""
    user = _get_current_user()
    if user and isinstance(user.get("username"), str):
        return user["username"].strip().lower()
    return ""


@app.route("/autoplay", methods=["GET"])
def autoplay_active_campaign():
    """Redirect the currently open session campaign to its AI Auto-Play Chronicle page."""
    campaign_filename = _resolve_active_session_campaign_path()
    if campaign_filename is None:
        return render_template("404.html"), 404
    campaign_id = extract_campaign_id_from_path(campaign_filename)
    if not is_valid_campaign_id(campaign_id):
        return render_template("404.html"), 404
    return redirect(f"/campaigns/{campaign_id}/autoplay", code=302)


@app.route("/campaigns/<campaign_id>/autoplay", methods=["GET"])
def autoplay_campaign_page(campaign_id: str):
    """Render the AI Auto-Play Progress & D&D Battle Mini-Game screen (own or published campaign)."""
    resolved = _resolve_playable_campaign(campaign_id)
    if resolved is None:
        return render_template("404.html"), 404

    campaign_path, campaign_dict, is_owner, _assets_dir = resolved
    if is_owner:
        session.permanent = True
        session["campaign.id"] = str(campaign_path)

    sessions_count, hours_per_session = _resolve_campaign_sessions_and_hours(campaign_dict)
    orig_inputs = (
        campaign_dict.get("originalInputs")
        if isinstance(campaign_dict.get("originalInputs"), dict)
        else {}
    )
    saved_pace = orig_inputs.get("campaignPace")
    default_tph: int | str = "auto"
    if (
        isinstance(saved_pace, int)
        and not isinstance(saved_pace, bool)
        and MIN_TURNS_PER_HOUR <= saved_pace <= MAX_TURNS_PER_HOUR
    ):
        default_tph = saved_pace
    bootstrap_payload = {
        "heroes": campaign_dict.get("playerCharacters") or [],
        "monsters": campaign_dict.get("monsters") or [],
        "numberOfSessions": sessions_count,
        "hoursPerSession": hours_per_session,
        "defaultTurnsPerHour": default_tph,
    }
    bootstrap_json = json.dumps(bootstrap_payload).replace("</", "<\\/")

    return render_template(
        "autoplay_campaign.html",
        campaign_id=campaign_id,
        campaign_title=campaign_dict.get("title") or campaign_id,
        campaign_setting=campaign_dict.get("setting") or "",
        sessions_count=sessions_count,
        hours_per_session=hours_per_session,
        current_user=_get_current_user(),
        is_owner=is_owner,
        is_published=bool(campaign_dict.get("published", False)),
        published_by=str(campaign_dict.get("publishedBy") or campaign_dict.get("owner") or ""),
        bootstrap_json=bootstrap_json,
    )


@app.route("/api/campaigns/<campaign_id>/autoplay/start", methods=["POST"])
def start_autoplay_campaign_api(campaign_id: str):
    """Start an in-memory AI campaign playthrough + PDF build job for own or published campaigns."""
    campaign_path, campaign_dict, _is_owner, assets_dir, err_resp = (
        _resolve_playable_campaign_for_action(campaign_id)
    )
    if err_resp is not None or campaign_path is None or campaign_dict is None or assets_dir is None:
        return err_resp

    input_json = request.get_json(silent=True)
    if input_json is None:
        input_json = {}
    if not isinstance(input_json, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400

    raw_tph = input_json.get("turnsPerHour")
    turns_per_hour: int | None = None
    if raw_tph is not None and raw_tph != "" and str(raw_tph).strip().lower() != "auto":
        if (
            isinstance(raw_tph, bool)
            or not isinstance(raw_tph, int)
            or raw_tph < MIN_TURNS_PER_HOUR
            or raw_tph > MAX_TURNS_PER_HOUR
        ):
            return (
                jsonify(
                    {
                        "error": (
                            f"turnsPerHour must be 'auto' or an integer between "
                            f"{MIN_TURNS_PER_HOUR} and {MAX_TURNS_PER_HOUR}."
                        )
                    }
                ),
                400,
            )
        turns_per_hour = raw_tph

    max_turns = input_json.get("maxTurns")
    if max_turns is not None:
        if (
            isinstance(max_turns, bool)
            or not isinstance(max_turns, int)
            or max_turns < MIN_AUTOPLAY_TURNS
            or max_turns > MAX_AUTOPLAY_TURNS
        ):
            return (
                jsonify(
                    {
                        "error": (
                            f"maxTurns must be an integer between "
                            f"{MIN_AUTOPLAY_TURNS} and {MAX_AUTOPLAY_TURNS}."
                        )
                    }
                ),
                400,
            )

    include_scene_images = bool(input_json.get("includeSceneImages", False))
    fetch_remote = bool(app.config.get("PDF_FETCH_REMOTE_IMAGES", True))
    run_async = bool(app.config.get("AUTOPLAY_ASYNC", True))

    try:
        job = autoplay_jobs.start_job(
            campaign_id=campaign_id,
            campaign_data=campaign_dict,
            campaigns_dir=assets_dir,
            owner=_current_owner_key(),
            max_turns=max_turns,
            turns_per_hour=turns_per_hour,
            include_scene_images=include_scene_images,
            fetch_remote_images=fetch_remote,
            run_async=run_async,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify({"campaignId": campaign_id, "job": job}), 202


@app.route("/api/campaigns/<campaign_id>/autoplay/<job_id>/status", methods=["GET"])
def get_autoplay_status_api(campaign_id: str, job_id: str):
    """Poll progress for an in-memory AI playthrough & PDF generation job."""
    if _resolve_playable_campaign(campaign_id) is None:
        return jsonify({"error": f"Saved campaign not found: {campaign_id}"}), 404

    job = autoplay_jobs.get_status(
        job_id=job_id,
        campaign_id=campaign_id,
        owner=_current_owner_key(),
    )
    if job is None:
        return jsonify({"error": "Auto-play job not found."}), 404
    return jsonify({"campaignId": campaign_id, "job": job})


@app.route("/api/campaigns/<campaign_id>/autoplay/<job_id>/pdf", methods=["GET"])
def download_autoplay_pdf_api(campaign_id: str, job_id: str):
    """Download the generated PDF chronicle from a completed in-memory AI playthrough."""
    if _resolve_playable_campaign(campaign_id) is None:
        return jsonify({"error": f"Saved campaign not found: {campaign_id}"}), 404

    pdf_bytes, filename, status = autoplay_jobs.get_pdf(
        job_id=job_id,
        campaign_id=campaign_id,
        owner=_current_owner_key(),
    )
    if status == "missing":
        return jsonify({"error": "Auto-play job not found."}), 404
    if pdf_bytes is None:
        return jsonify({"error": f"Chronicle PDF is not ready yet (status: {status})."}), 409

    response = make_response(pdf_bytes, 200)
    response.headers["Content-Type"] = "application/pdf"
    response.headers["Content-Disposition"] = (
        f'attachment; filename="{filename or "adventure_chronicle.pdf"}"'
    )
    return response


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


@app.route("/api/campaign/image/edit", methods=["POST"])
def edit_campaign_image_api():
    """Edit or regenerate any campaign image using AI and persist the updated campaign."""
    input_json = request.get_json(silent=True)
    if not isinstance(input_json, dict):
        return jsonify({"error": "Invalid JSON request body."}), 400

    target_type = input_json.get("targetType")
    if not isinstance(target_type, str) or not target_type.strip():
        return jsonify({"error": "targetType is required."}), 400

    instruction = input_json.get("instruction")
    if not isinstance(instruction, str) or not instruction.strip():
        return jsonify({"error": "Please describe how you want the AI to edit this image."}), 400

    mode = input_json.get("mode", "edit")
    if mode not in ("edit", "regenerate"):
        return jsonify({"error": f"Invalid mode: {mode}. Expected 'edit' or 'regenerate'."}), 400

    aspect_ratio = str(input_json.get("aspectRatio", "auto") or "auto").strip().lower()
    if aspect_ratio not in ("auto", "square", "landscape", "panoramic", "portrait"):
        return jsonify({"error": f"Invalid aspectRatio: {aspect_ratio}."}), 400

    raw_strength = input_json.get("strength", 0.65)
    try:
        if isinstance(raw_strength, bool):
            raise ValueError("strength cannot be boolean")
        strength = float(raw_strength)
    except (TypeError, ValueError):
        return jsonify({"error": "strength must be a number between 0.25 and 0.95."}), 400

    def _optional_int(field_name: str) -> int | None:
        val = input_json.get(field_name)
        if val is None or val == "":
            return None
        if isinstance(val, bool) or not isinstance(val, int) or val < 0:
            raise ValueError(f"{field_name} must be a non-negative integer.")
        return val

    try:
        item_index = _optional_int("itemIndex")
        step_index = _optional_int("stepIndex")
        media_index = _optional_int("mediaIndex")
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    campaign_filename, campaign_dict, err_resp = _resolve_session_campaign_for_edit(
        requested_campaign_id=input_json.get("campaignId"),
    )
    if err_resp is not None or campaign_filename is None or campaign_dict is None:
        return err_resp

    campaign_generator = CampaignGenerator()
    try:
        result = campaign_generator.edit_campaign_image(
            campaign_json=campaign_dict,
            target_type=target_type.strip(),
            instruction=instruction,
            mode=mode,
            strength=strength,
            item_index=item_index,
            step_index=step_index,
            media_index=media_index,
            aspect_ratio=aspect_ratio,
            campaigns_dir=_get_campaigns_dir(),
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    _localize_and_persist_campaign(campaign_filename, campaign_generator.campaign.json)
    sec_id = result.get("sectionId")
    if sec_id in CampaignGenerator.EDITABLE_SECTIONS:
        result["sectionHtml"] = CampaignGenerator.render_section_html(
            sec_id, campaign_generator.campaign.json
        )
        _, localized_target, _ = CampaignGenerator._resolve_image_target(
            campaign_generator.campaign.json,
            target_type=target_type.strip(),
            item_index=item_index,
            step_index=step_index,
            media_index=media_index,
        )
        if isinstance(result.get("image"), dict) and localized_target.get("url"):
            result["image"]["url"] = localized_target["url"]

    return jsonify(result)


@app.route("/api/resources/wizard-spells", methods=["GET"])
def wizard_spells_resource_api():
    """Return the official D&D 5e Wizard spells resource, with optional filters."""
    def _parse_query_int(param_name: str, min_val: int, max_val: int) -> int | None:
        raw = request.args.get(param_name)
        if raw is None or raw == "":
            return None
        try:
            val = int(raw)
        except ValueError as exc:
            raise ValueError(f"{param_name} must be an integer.") from exc
        if val < min_val or val > max_val:
            raise ValueError(f"{param_name} must be between {min_val} and {max_val}.")
        return val

    try:
        level = _parse_query_int("level", 0, 9)
        max_level = _parse_query_int("maxLevel", 0, 9)
        character_level = _parse_query_int("characterLevel", 1, 20)
        school = request.args.get("school")
        ritual_only = request.args.get("ritual", "").strip().lower() in TRUTHY_VALUES
        search = request.args.get("q")
        spells = get_wizard_spells(
            level=level,
            max_level=max_level,
            character_level=character_level,
            school=school,
            ritual_only=ritual_only,
            search=search,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    resource = load_wizard_spells_resource()
    return jsonify(
        {
            "class": resource.get("class", "Wizard"),
            "edition": resource.get("edition", "D&D 5e"),
            "source": resource.get("source", ""),
            "count": len(spells),
            "spells": spells,
        }
    )


def _parse_open5e_int_param(param_name: str, min_val: int, max_val: int, default: int | None = None) -> int | None:
    """Parse an optional bounded integer query parameter for Open5e API routes."""
    raw = request.args.get(param_name)
    if raw is None or raw == "":
        return default
    try:
        val = int(raw)
    except ValueError as exc:
        raise ValueError(f"{param_name} must be an integer.") from exc
    if val < min_val or val > max_val:
        raise ValueError(f"{param_name} must be between {min_val} and {max_val}.")
    return val


@app.route("/api/rules/open5e/search", methods=["GET"])
def open5e_rules_search_api():
    """Search D&D 5e rules, spells, monsters, conditions, and items via Open5e (https://open5e.com/)."""
    query = request.args.get("q", "")
    category = (request.args.get("category") or "all").strip().lower()
    if category != "all" and category not in OPEN5E_VALID_CATEGORIES:
        return (
            jsonify(
                {
                    "error": (
                        f"Unsupported category '{category}'. "
                        f"Valid options: all, {', '.join(OPEN5E_VALID_CATEGORIES)}."
                    )
                }
            ),
            400,
        )
    try:
        limit = _parse_open5e_int_param("limit", 1, 25, default=10) or 10
        result = get_open5e_client().search(query=query, category=category, limit=limit)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(result)


@app.route("/api/rules/open5e/<category>", methods=["GET"])
def open5e_rules_category_api(category: str):
    """Query a specific Open5e 5e category (spells, monsters, magicitems, conditions, sections, classes, races)."""
    clean_cat = category.strip().lower()
    if clean_cat not in OPEN5E_VALID_CATEGORIES:
        return (
            jsonify(
                {
                    "error": (
                        f"Unsupported Open5e category '{category}'. "
                        f"Choose from: {', '.join(OPEN5E_VALID_CATEGORIES)}."
                    )
                }
            ),
            400,
        )
    try:
        limit = _parse_open5e_int_param("limit", 1, 25, default=10) or 10
        level = _parse_open5e_int_param("level", 0, 9, default=None)
        query = request.args.get("q", "")
        cr = request.args.get("cr")
        result = get_open5e_client().query_category(
            category=clean_cat,
            query=query,
            limit=limit,
            level=level,
            cr=cr,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(result)


@app.route("/api/resources/spell-lists", methods=["GET"])
def dnd_spell_lists_resource_api():
    """Return official DnD_SpellLists_1.0 spells for any PHB spellcasting class, with optional filters."""
    class_name = request.args.get("class")
    resource = load_dnd_spell_lists()

    if not class_name or not class_name.strip():
        summary = {
            cls: len((resource.get("classes") or {}).get(cls) or [])
            for cls in SPELLCASTING_CLASSES
        }
        return jsonify(
            {
                "edition": resource.get("edition", "D&D 5e"),
                "source": resource.get("source", ""),
                "classes": summary,
            }
        )

    try:
        level = _parse_open5e_int_param("level", 0, 9, default=None)
        max_level = _parse_open5e_int_param("maxLevel", 0, 9, default=None)
        character_level = _parse_open5e_int_param("characterLevel", 1, 20, default=None)
        school = request.args.get("school")
        ritual_only = request.args.get("ritual", "").strip().lower() in TRUTHY_VALUES
        search = request.args.get("q")
        spells = get_class_spells(
            class_name=class_name,
            level=level,
            max_level=max_level,
            character_level=character_level,
            school=school,
            ritual_only=ritual_only,
            search=search,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify(
        {
            "class": class_name.strip(),
            "edition": resource.get("edition", "D&D 5e"),
            "source": resource.get("source", ""),
            "count": len(spells),
            "spells": spells,
        }
    )


@app.route("/api/rules/character-spells", methods=["GET"])
def character_creation_spell_rules_api():
    """Return Open5e 5e creation spellcasting rules + legal DnD_SpellLists_1.0 spells for a class & level."""
    class_name = (request.args.get("class") or "").strip()
    if not class_name:
        return jsonify({"error": "Query parameter 'class' is required."}), 400
    try:
        level = _parse_open5e_int_param("level", 1, 20, default=1) or 1
        stats: dict[str, int] = {}
        for param, stat_key in (("int", "Int"), ("wis", "Wis"), ("cha", "Cha")):
            val = _parse_open5e_int_param(param, 1, 30, default=None)
            if val is not None:
                stats[stat_key] = val
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    profile = detect_spellcasting_profile(
        character_class=class_name,
        level=level,
        stats=stats,
        open5e_client=get_open5e_client(),
    )
    legal_spells = (
        get_class_spells(profile["canonicalClass"], character_level=level)
        if profile["isSpellcaster"]
        else []
    )
    return jsonify(
        {
            "profile": profile,
            "legalSpellCount": len(legal_spells),
            "legalSpells": legal_spells,
            "spellListSource": load_dnd_spell_lists().get("source", ""),
        }
    )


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


