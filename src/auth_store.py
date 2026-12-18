"""File-backed multi-user authentication and per-user campaign directory isolation."""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from werkzeug.security import check_password_hash, generate_password_hash

from campaign_storage import (
    CAMPAIGN_JSON_FILENAME,
    is_valid_campaign_id,
    iter_saved_campaigns,
    resolve_campaign_path,
)

logger = logging.getLogger(__name__)

USERS_DB_FILENAME = "_users.json"
USERS_SUBDIR = "users"
USERNAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{2,31}$")
RESERVED_USERNAMES = frozenset(
    {
        "users",
        "play_sessions",
        "images",
        "static",
        "api",
        "login",
        "logout",
        "register",
    }
)
MIN_PASSWORD_LENGTH = 6
MAX_PASSWORD_LENGTH = 128


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def normalize_username(raw_username: Any) -> tuple[str, str]:
    """Validate a username and return `(canonical_key, display_name)`."""
    if not isinstance(raw_username, str):
        raise ValueError("Username is required.")
    display = raw_username.strip()
    if not USERNAME_RE.match(display):
        raise ValueError(
            "Username must be 3-32 characters, start with a letter or number, "
            "and contain only letters, numbers, '.', '_', or '-'."
        )
    if ".." in display:
        raise ValueError("Username cannot contain consecutive dots ('..').")
    key = display.lower()
    if key in RESERVED_USERNAMES:
        raise ValueError(f"Username '{display}' is reserved. Please choose another.")
    return key, display


def validate_password(raw_password: Any) -> str:
    """Validate password length and type."""
    if not isinstance(raw_password, str) or len(raw_password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.")
    if len(raw_password) > MAX_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at most {MAX_PASSWORD_LENGTH} characters long.")
    return raw_password


class UserStore:
    """Manages registered user accounts and isolated per-user campaign directories."""

    def __init__(self, base_campaigns_dir: Path | str) -> None:
        self.base_dir = Path(base_campaigns_dir).resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.db_path = self.base_dir / USERS_DB_FILENAME
        self.users_root = self.base_dir / USERS_SUBDIR

    def _load_db(self) -> dict[str, dict[str, Any]]:
        if not self.db_path.is_file():
            return {}
        try:
            data = json.loads(self.db_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            logger.error("Failed reading user store %s: %s", self.db_path, exc)
            return {}
        users = data.get("users") if isinstance(data, dict) else None
        return users if isinstance(users, dict) else {}

    def _save_db(self, users: dict[str, dict[str, Any]]) -> None:
        self.base_dir.mkdir(parents=True, exist_ok=True)
        tmp_path = self.db_path.with_suffix(".json.tmp")
        payload = {"version": 1, "users": users}
        tmp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        try:
            os.chmod(tmp_path, 0o600)
        except OSError:
            pass
        tmp_path.replace(self.db_path)

    @staticmethod
    def _public_user(username_key: str, record: dict[str, Any]) -> dict[str, Any]:
        return {
            "username": username_key,
            "displayName": str(record.get("displayName") or username_key),
            "createdAt": str(record.get("createdAt") or ""),
        }

    def has_any_users(self) -> bool:
        """Return True if at least one user account exists."""
        return bool(self._load_db())

    def get_user(self, username: str | None) -> dict[str, Any] | None:
        """Look up a user by username and return public profile metadata, or None."""
        if not isinstance(username, str) or not username.strip():
            return None
        key = username.strip().lower()
        users = self._load_db()
        record = users.get(key)
        if not isinstance(record, dict):
            return None
        return self._public_user(key, record)

    def get_user_campaigns_dir(self, username: str) -> Path:
        """Return the isolated `<base_dir>/users/<username_key>` folder for a user."""
        key, _ = normalize_username(username)
        self.users_root.mkdir(parents=True, exist_ok=True)
        user_dir = (self.users_root / key).resolve()
        if user_dir.parent != self.users_root.resolve():
            raise ValueError(f"Invalid user campaigns directory for '{username}'.")
        user_dir.mkdir(parents=True, exist_ok=True)
        return user_dir

    def count_unowned_root_campaigns(self) -> int:
        """Count pre-auth campaign folders or flat JSONs living directly under base_dir."""
        count = 0
        if not self.base_dir.is_dir():
            return 0
        for entry in self.base_dir.iterdir():
            if (
                entry.name in (USERS_SUBDIR, USERS_DB_FILENAME, "play_sessions")
                or entry.name.startswith((".", "_"))
            ):
                continue
            if entry.is_dir() and is_valid_campaign_id(entry.name) and (entry / CAMPAIGN_JSON_FILENAME).is_file():
                count += 1
            elif entry.is_file() and entry.suffix == ".json" and is_valid_campaign_id(entry.stem):
                count += 1
        return count

    def find_campaign_owner(self, campaign_id: str) -> str | None:
        """Return the canonical username that owns `campaign_id`, or None if unowned/absent."""
        if not is_valid_campaign_id(campaign_id) or not self.users_root.is_dir():
            return None
        for user_dir in self.users_root.iterdir():
            if not user_dir.is_dir():
                continue
            folder_json = user_dir / campaign_id / CAMPAIGN_JSON_FILENAME
            legacy_json = user_dir / f"{campaign_id}.json"
            if folder_json.is_file() or legacy_json.is_file():
                return user_dir.name.lower()
        return None

    def iter_published_campaigns(self) -> list[tuple[str, str, Path, dict[str, Any]]]:
        """Return `(campaign_id, owner_key, json_path, data)` for all published campaigns across users."""
        published: list[tuple[str, str, Path, dict[str, Any]]] = []
        seen_ids: set[str] = set()

        search_roots: list[tuple[str, Path]] = []
        if self.users_root.is_dir():
            for user_dir in sorted(self.users_root.iterdir()):
                if user_dir.is_dir():
                    search_roots.append((user_dir.name.lower(), user_dir))
        if self.base_dir.is_dir():
            search_roots.append(("", self.base_dir))

        for dir_owner, root_dir in search_roots:
            for campaign_id, json_path in iter_saved_campaigns(root_dir):
                if campaign_id in seen_ids:
                    continue
                try:
                    data = json.loads(json_path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                if not isinstance(data, dict) or data.get("published") is not True:
                    continue
                owner_key = str(data.get("owner") or dir_owner or "").strip().lower()
                seen_ids.add(campaign_id)
                published.append((campaign_id, owner_key, json_path, data))
        return published

    def find_published_campaign(
        self, campaign_id: str
    ) -> tuple[str, Path, dict[str, Any], Path] | None:
        """Return `(owner_key, json_path, data, owner_dir)` if `campaign_id` exists and is published."""
        if not is_valid_campaign_id(campaign_id):
            return None

        search_roots: list[tuple[str, Path]] = []
        if self.users_root.is_dir():
            for user_dir in self.users_root.iterdir():
                if user_dir.is_dir():
                    search_roots.append((user_dir.name.lower(), user_dir))
        if self.base_dir.is_dir():
            search_roots.append(("", self.base_dir))

        for dir_owner, root_dir in search_roots:
            json_path = resolve_campaign_path(root_dir, campaign_id)
            if json_path is None:
                continue
            try:
                data = json.loads(json_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            if isinstance(data, dict) and data.get("published") is True:
                owner_key = str(data.get("owner") or dir_owner or "").strip().lower()
                return owner_key, json_path, data, root_dir.resolve()
        return None

    @staticmethod
    def _stamp_owner_in_json(campaign_json_path: Path, owner_key: str) -> None:
        """Record the canonical owner username inside a campaign JSON file if readable."""
        if not campaign_json_path.is_file():
            return
        try:
            data = json.loads(campaign_json_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("owner") != owner_key:
                data["owner"] = owner_key
                campaign_json_path.write_text(json.dumps(data, indent=4), encoding="utf-8")
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("Could not stamp owner on %s: %s", campaign_json_path, exc)

    def claim_unowned_campaigns(self, username: str) -> int:
        """Move any legacy unowned campaigns from root `saved_campaigns/` into `users/<username>/`."""
        key, _ = normalize_username(username)
        user_dir = self.get_user_campaigns_dir(key)
        moved = 0
        if not self.base_dir.is_dir():
            return 0

        for entry in list(self.base_dir.iterdir()):
            if (
                entry.name in (USERS_SUBDIR, USERS_DB_FILENAME, "play_sessions")
                or entry.name.startswith((".", "_"))
            ):
                continue
            if entry.is_dir() and is_valid_campaign_id(entry.name) and (entry / CAMPAIGN_JSON_FILENAME).is_file():
                target = user_dir / entry.name
                if not target.exists():
                    try:
                        shutil.move(str(entry), str(target))
                        self._stamp_owner_in_json(target / CAMPAIGN_JSON_FILENAME, key)
                        moved += 1
                    except OSError as exc:
                        logger.warning("Could not claim campaign folder %s: %s", entry, exc)
            elif entry.is_file() and entry.suffix == ".json" and is_valid_campaign_id(entry.stem):
                target_folder = user_dir / entry.stem
                target_json = target_folder / CAMPAIGN_JSON_FILENAME
                if not target_json.exists():
                    try:
                        (target_folder / "images").mkdir(parents=True, exist_ok=True)
                        shutil.move(str(entry), str(target_json))
                        self._stamp_owner_in_json(target_json, key)
                        moved += 1
                    except OSError as exc:
                        logger.warning("Could not claim legacy campaign %s: %s", entry, exc)
        return moved

    def register_user(
        self,
        username: str,
        password: str,
        claim_unowned: bool = True,
    ) -> dict[str, Any]:
        """Create a new user account, hash password, create their campaign folder, and return profile."""
        key, display = normalize_username(username)
        valid_pw = validate_password(password)

        users = self._load_db()
        if key in users:
            raise ValueError("An account with that username already exists.")

        is_first_user = len(users) == 0
        record = {
            "displayName": display,
            "passwordHash": generate_password_hash(valid_pw),
            "createdAt": _now_iso(),
        }
        users[key] = record
        self._save_db(users)
        self.get_user_campaigns_dir(key)

        claimed_count = 0
        if is_first_user and claim_unowned:
            claimed_count = self.claim_unowned_campaigns(key)

        profile = self._public_user(key, record)
        profile["claimedCampaigns"] = claimed_count
        return profile

    def authenticate(self, username: str, password: str) -> dict[str, Any] | None:
        """Verify username & password and return public user profile if valid, else None."""
        if not isinstance(username, str) or not isinstance(password, str):
            return None
        key = username.strip().lower()
        if not key or not password:
            return None
        users = self._load_db()
        record = users.get(key)
        if not isinstance(record, dict):
            return None
        pw_hash = record.get("passwordHash")
        if not isinstance(pw_hash, str) or not check_password_hash(pw_hash, password):
            return None
        return self._public_user(key, record)
