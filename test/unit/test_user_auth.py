"""Unit tests for multi-user authentication and per-user campaign separation."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Generator
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../../src")))

import main as main_module
from auth_store import UserStore

pytestmark = pytest.mark.auth_required

TINY_PNG = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc```\x00\x00"
    b"\x00\x04\x00\x01\xf6\x178U\x00\x00\x00\x00IEND\xaeB`\x82"
)


def _sample_campaign(title: str = "Tower of Shadows", image_url: str = "") -> dict[str, Any]:
    from mock_text_client import MockTextClient

    data = json.loads(MockTextClient().generate_text("Create a D&D module"))
    data["title"] = title
    data["setting"] = "Forgotten Realms"
    data["atmosphere"] = "Mist-shrouded harbor beneath an eclipse."
    if image_url:
        data["startingPointImage"] = {"url": image_url, "description": "Spire at dusk", "prompt": "spire"}
        if data.get("playerCharacters"):
            data["playerCharacters"][0]["image"] = {
                "url": image_url,
                "description": "Elven wizard",
                "prompt": "wizard",
            }
    return data


@pytest.fixture()
def auth_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Generator[Path, None, None]:
    """Configure an isolated temporary campaigns directory with authentication strictly enabled."""
    campaigns_root = tmp_path / "saved_campaigns"
    campaigns_root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setitem(main_module.app.config, "CAMPAIGNS_DIR", str(campaigns_root))
    monkeypatch.setitem(main_module.app.config, "AUTH_REQUIRED", True)
    monkeypatch.setitem(main_module.app.config, "TESTING", True)
    monkeypatch.setitem(main_module.app.config, "PDF_FETCH_REMOTE_IMAGES", False)
    yield campaigns_root


def test_auth_required_enabled_by_default() -> None:
    """Authentication enforcement must be enabled by default in the application."""
    assert main_module.app.config.get("AUTH_REQUIRED") is True


def test_unauthenticated_requests_are_blocked(auth_env: Path) -> None:
    """Unauthenticated page requests redirect to /login and API routes return 401."""
    client = main_module.app.test_client()

    home_resp = client.get("/", follow_redirects=False)
    assert home_resp.status_code == 302
    assert home_resp.headers["Location"].endswith("/login")

    camp_resp = client.get("/campaigns/campaign_test", follow_redirects=False)
    assert camp_resp.status_code == 302
    assert "/login?next=/campaigns/campaign_test" in camp_resp.headers["Location"]

    play_resp = client.get("/campaigns/campaign_test/play", follow_redirects=False)
    assert play_resp.status_code == 302
    assert "/login?next=/campaigns/campaign_test/play" in play_resp.headers["Location"]

    for method, url in (
        ("GET", "/api/campaigns"),
        ("POST", "/api/generate/campaign"),
        ("POST", "/api/edit/campaign"),
        ("GET", "/api/campaign/download/pdf"),
    ):
        resp = client.open(url, method=method, json={})
        assert resp.status_code == 401
        assert "Authentication required" in resp.get_json()["error"]

    me_resp = client.get("/api/auth/me")
    assert me_resp.status_code == 200
    assert me_resp.get_json() == {
        "authenticated": False,
        "user": None,
        "authRequired": True,
    }


def test_register_validation_and_duplicate_rejection(auth_env: Path) -> None:
    """Registration enforces username & password rules and case-insensitive uniqueness."""
    client = main_module.app.test_client()

    # Short username
    resp = client.post("/api/auth/register", json={"username": "ab", "password": "secret123"})
    assert resp.status_code == 400

    # Reserved username
    resp = client.post("/api/auth/register", json={"username": "users", "password": "secret123"})
    assert resp.status_code == 400

    # Short password
    resp = client.post("/api/auth/register", json={"username": "alice", "password": "123"})
    assert resp.status_code == 400

    # Password mismatch
    resp = client.post(
        "/api/auth/register",
        json={"username": "alice", "password": "secret123", "confirmPassword": "different"},
    )
    assert resp.status_code == 400

    # Valid registration
    ok = client.post(
        "/api/auth/register",
        json={"username": "Alice_DM", "password": "secret123", "confirmPassword": "secret123"},
    )
    assert ok.status_code == 201
    user = ok.get_json()["user"]
    assert user["username"] == "alice_dm"
    assert user["displayName"] == "Alice_DM"

    # Case-insensitive duplicate rejected with 409
    dup = client.post(
        "/api/auth/register",
        json={"username": "ALICE_dm", "password": "anotherpassword"},
    )
    assert dup.status_code == 409


def test_login_logout_and_password_verification(auth_env: Path) -> None:
    """Users can sign in via form or JSON API, inspect /api/auth/me, and sign out cleanly."""
    store = UserStore(auth_env)
    store.register_user("Gandalf", "you_shall_not_pass")

    client = main_module.app.test_client()

    # Wrong password rejected
    bad = client.post("/api/auth/login", json={"username": "gandalf", "password": "wrong"})
    assert bad.status_code == 401

    # Valid login via HTML form with safe next redirect
    good = client.post(
        "/login",
        data={"username": "gandalf", "password": "you_shall_not_pass", "next": "/"},
        follow_redirects=False,
    )
    assert good.status_code == 302
    assert good.headers["Location"].endswith("/")

    me = client.get("/api/auth/me")
    assert me.status_code == 200
    body = me.get_json()
    assert body["authenticated"] is True
    assert body["user"]["username"] == "gandalf"
    assert body["user"]["displayName"] == "Gandalf"

    # Can access workspace now
    home = client.get("/")
    assert home.status_code == 200

    # Logout clears session
    out = client.post("/api/auth/logout")
    assert out.status_code == 200
    assert client.get("/api/campaigns").status_code == 401


def test_open_redirect_protection_on_login(auth_env: Path) -> None:
    """External or protocol-relative next URLs are sanitized back to '/'."""
    store = UserStore(auth_env)
    store.register_user("bilbo", "ringbearer1")
    client = main_module.app.test_client()

    for evil_next in ("https://evil.example/phish", "//evil.example/phish", "/\\evil.example"):
        resp = client.post(
            "/login",
            data={"username": "bilbo", "password": "ringbearer1", "next": evil_next},
            follow_redirects=False,
        )
        assert resp.status_code == 302
        assert resp.headers["Location"].endswith("/")
        client.post("/api/auth/logout")


def test_first_user_claims_pre_existing_unowned_campaigns(auth_env: Path) -> None:
    """Registering the very first account moves pre-auth root campaigns into their private folder."""
    legacy_id = "campaign_legacy_001"
    legacy_folder = auth_env / legacy_id
    (legacy_folder / "images").mkdir(parents=True)
    (legacy_folder / "images" / "cover.png").write_bytes(TINY_PNG)
    (legacy_folder / "campaign.json").write_text(
        json.dumps(_sample_campaign("Legacy Quest", f"/campaigns/{legacy_id}/images/cover.png")),
        encoding="utf-8",
    )

    client_first = main_module.app.test_client()
    # Register page informs first user about existing campaigns
    reg_page = client_first.get("/register")
    assert reg_page.status_code == 200
    assert b"Existing Campaigns Found" in reg_page.data

    reg_resp = client_first.post(
        "/api/auth/register",
        json={"username": "founder", "password": "password123"},
    )
    assert reg_resp.status_code == 201
    assert reg_resp.get_json()["user"]["claimedCampaigns"] == 1

    # Folder moved out of root and into users/founder/
    assert not legacy_folder.exists()
    assert (auth_env / "users" / "founder" / legacy_id / "campaign.json").is_file()
    assert (auth_env / "users" / "founder" / legacy_id / "images" / "cover.png").is_file()

    # Founder sees and can open the claimed campaign + its image
    campaigns = client_first.get("/api/campaigns").get_json()["campaigns"]
    assert [c["id"] for c in campaigns] == [legacy_id]
    assert client_first.get(f"/campaigns/{legacy_id}/images/cover.png").status_code == 200

    # A second user does NOT see or claim founder's campaign
    client_second = main_module.app.test_client()
    reg_second = client_second.post(
        "/api/auth/register",
        json={"username": "second_dm", "password": "password123"},
    )
    assert reg_second.status_code == 201
    assert reg_second.get_json()["user"]["claimedCampaigns"] == 0
    assert client_second.get("/api/campaigns").get_json()["campaigns"] == []
    assert client_second.get(f"/campaigns/{legacy_id}").status_code == 404
    assert client_second.get(f"/campaigns/{legacy_id}/images/cover.png").status_code == 404


def test_strict_per_user_campaign_isolation(auth_env: Path) -> None:
    """User B cannot view, edit, play, download PDF, fetch images, or delete User A's campaigns."""
    client_a = main_module.app.test_client()
    client_b = main_module.app.test_client()

    assert (
        client_a.post(
            "/api/auth/register",
            json={"username": "alice", "password": "alice_password"},
        ).status_code
        == 201
    )
    assert (
        client_b.post(
            "/api/auth/register",
            json={"username": "bob", "password": "bob_password"},
        ).status_code
        == 201
    )

    # Seed one campaign directly inside Alice's isolated folder and one inside Bob's
    alice_cid = "campaign_alice_only"
    alice_dir = auth_env / "users" / "alice" / alice_cid
    (alice_dir / "images").mkdir(parents=True)
    (alice_dir / "images" / "hero.png").write_bytes(TINY_PNG)
    (alice_dir / "campaign.json").write_text(
        json.dumps(_sample_campaign("Alice's Secret Citadel", f"/campaigns/{alice_cid}/images/hero.png")),
        encoding="utf-8",
    )

    bob_cid = "campaign_bob_only"
    bob_dir = auth_env / "users" / "bob" / bob_cid
    (bob_dir / "images").mkdir(parents=True)
    (bob_dir / "campaign.json").write_text(
        json.dumps(_sample_campaign("Bob's Goblin Caverns")),
        encoding="utf-8",
    )

    # Listing returns strictly each user's own campaigns
    alice_list = client_a.get("/api/campaigns").get_json()["campaigns"]
    bob_list = client_b.get("/api/campaigns").get_json()["campaigns"]
    assert [c["id"] for c in alice_list] == [alice_cid]
    assert [c["id"] for c in bob_list] == [bob_cid]

    # Alice can open her campaign, view its play page, image, and inputs
    assert client_a.get(f"/campaigns/{alice_cid}").status_code == 200
    assert client_a.get(f"/campaigns/{alice_cid}/play").status_code == 200
    assert client_a.get(f"/campaigns/{alice_cid}/images/hero.png").status_code == 200
    assert client_a.get(f"/api/campaigns/{alice_cid}/inputs").status_code == 200
    assert client_a.get("/api/campaign/section/setup").status_code == 200

    # Bob CANNOT read Alice's campaigns, play page, images, or inputs
    assert client_b.get(f"/campaigns/{alice_cid}").status_code == 404
    assert client_b.get(f"/campaigns/{alice_cid}/pdf").status_code == 404
    assert client_b.get(f"/campaigns/{alice_cid}/play").status_code == 404
    assert client_b.get(f"/campaigns/{alice_cid}/images/hero.png").status_code == 404
    assert client_b.get(f"/api/campaigns/{alice_cid}/inputs").status_code == 404
    assert client_b.get(f"/api/campaigns/{alice_cid}/play/state").status_code == 404

    # Bob CANNOT edit, play-mutate, or delete Alice's campaign (explicit 403 Forbidden)
    assert client_b.post(f"/api/campaigns/{alice_cid}/play/start", json={}).status_code == 403
    assert client_b.post(f"/api/campaigns/{alice_cid}/play/action", json={"action": "look"}).status_code == 403
    assert client_b.post(f"/api/campaigns/{alice_cid}/play/roll", json={"expression": "1d20"}).status_code == 403
    assert (
        client_b.post(
            f"/api/campaigns/{alice_cid}/play/tabletop",
            json={"action": "add_note", "payload": {"text": "intrusion"}},
        ).status_code
        == 403
    )
    assert client_b.post(f"/api/campaigns/{alice_cid}/update-inputs", json={"partySize": 5}).status_code == 403
    assert client_b.delete(f"/api/campaigns/{alice_cid}").status_code == 403

    # Open Bob's own campaign so Bob has a valid active session, then simulate a stale tab
    # sending X-Campaign-Id for Alice's campaign across ALL edit endpoints -> all 403!
    assert client_b.get(f"/campaigns/{bob_cid}").status_code == 200
    cross_headers = {"X-Campaign-Id": alice_cid}

    cross_edit_requests = [
        ("POST", "/api/edit/campaign", {"elementID": "setup", "prompt": "Overwrite Alice"}),
        (
            "POST",
            "/api/edit/campaign/manual",
            {"elementID": "setup", "data": {"atmosphere": "Hacked!"}},
        ),
        (
            "POST",
            "/api/mainplot/subsection",
            {"stepIndex": 0, "mode": "manual", "title": "Bad", "description": "Bad"},
        ),
        (
            "POST",
            "/api/mainplot/edit-item",
            {"stepIndex": 0, "mode": "manual", "title": "Bad", "description": "Bad"},
        ),
        (
            "POST",
            "/api/mainplot/media",
            {"stepIndex": 0, "kind": "image", "mode": "url", "url": "https://example.com/x.png"},
        ),
        ("DELETE", "/api/mainplot/media", {"stepIndex": 0, "mediaIndex": 0}),
        (
            "POST",
            "/api/campaign/consistency/rectify",
            {"inconsistencies": [{"summary": "x", "affectedSections": ["setup"]}]},
        ),
        ("POST", "/api/campaign/player-characters/sync", {"partySize": 4}),
        (
            "POST",
            "/api/campaign/player-characters/0/edit",
            {"mode": "manual", "character": {"name": "Hijacked"}},
        ),
        (
            "POST",
            "/api/campaign/image/edit",
            {"targetType": "startingPoint", "instruction": "Change image"},
        ),
    ]
    for method, url, payload in cross_edit_requests:
        resp = client_b.open(url, method=method, json=payload, headers=cross_headers)
        assert resp.status_code == 403, f"Expected 403 for {method} {url}, got {resp.status_code}"
        assert "permission" in resp.get_json()["error"].lower()

    # Even if Bob somehow had a stale session['campaign.id'] pointing to Alice's JSON, edits return 403!
    with client_b.session_transaction() as sess:
        sess["campaign.id"] = str(alice_dir / "campaign.json")
    assert client_b.get("/api/campaign/section/setup").status_code == 403
    assert client_b.get("/api/campaign/download/pdf").status_code == 404
    assert client_b.get("/play").status_code == 404
    assert (
        client_b.post(
            "/api/edit/campaign/manual",
            json={"elementID": "setup", "data": {"atmosphere": "Hacked!"}},
        ).status_code
        == 403
    )

    # Explicit 'owner' field mismatch blocks edits even if a file somehow lives in Bob's folder
    mismatched_cid = "campaign_mismatched_owner"
    mismatched_dir = auth_env / "users" / "bob" / mismatched_cid
    (mismatched_dir / "images").mkdir(parents=True)
    mismatched_data = _sample_campaign("Owned By Alice")
    mismatched_data["owner"] = "alice"
    (mismatched_dir / "campaign.json").write_text(json.dumps(mismatched_data), encoding="utf-8")
    assert (
        client_b.post(
            f"/api/campaigns/{mismatched_cid}/update-inputs",
            json={"partySize": 6},
        ).status_code
        == 403
    )
    assert client_b.delete(f"/api/campaigns/{mismatched_cid}").status_code == 403

    # Alice's campaign AND Bob's campaign remain completely intact on disk
    alice_saved = json.loads((alice_dir / "campaign.json").read_text(encoding="utf-8"))
    bob_saved = json.loads((bob_dir / "campaign.json").read_text(encoding="utf-8"))
    assert alice_saved["atmosphere"] == "Mist-shrouded harbor beneath an eclipse."
    assert bob_saved["atmosphere"] == "Mist-shrouded harbor beneath an eclipse."


def test_startup_migration_preserves_users_db_and_rejects_users_campaign_route(
    auth_env: Path, tmp_path: Path
) -> None:
    """Running startup migration must keep `_users.json` intact and never expose `_users` as a campaign."""
    from campaign_storage import migrate_campaigns_to_folders

    store = UserStore(auth_env)
    store.register_user("estezz", "secret123")
    assert (auth_env / "_users.json").is_file()

    # Simulate app startup migration running against saved_campaigns/
    migrate_campaigns_to_folders(
        legacy_logs_dir=tmp_path / "logs",
        campaigns_dir=auth_env,
        download_remote_images=False,
    )

    # `_users.json` must remain intact and user authentication must still succeed
    assert (auth_env / "_users.json").is_file()
    assert not (auth_env / "_users").exists()
    assert store.authenticate("estezz", "secret123") is not None

    client = main_module.app.test_client()
    login_resp = client.post("/api/auth/login", json={"username": "estezz", "password": "secret123"})
    assert login_resp.status_code == 200

    # `_users` must never show up in /api/campaigns or cause a 500 on /campaigns/_users
    list_resp = client.get("/api/campaigns")
    assert list_resp.status_code == 200
    assert all(c["id"] != "_users" for c in list_resp.get_json()["campaigns"])

    open_resp = client.get("/campaigns/_users")
    assert open_resp.status_code == 404


def test_publish_campaign_allows_any_user_to_play_with_isolated_state_and_protects_edits(
    auth_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Owners can publish/unpublish campaigns; any user can play published campaigns in isolation but never edit them."""
    monkeypatch.setenv("FLASK_DEBUG", "1")
    monkeypatch.setitem(main_module.app.config, "AUTOPLAY_ASYNC", False)

    store = UserStore(auth_env)
    store.register_user("Alice", "alice_secret")
    store.register_user("Bob", "bob_secret")

    cid = "campaign_pub_adventure"
    alice_camp_dir = auth_env / "users" / "alice" / cid
    (alice_camp_dir / "images").mkdir(parents=True)
    (alice_camp_dir / "images" / "cover_01.png").write_bytes(TINY_PNG)
    alice_data = _sample_campaign("Emerald Citadel", image_url=f"/campaigns/{cid}/images/cover_01.png")
    alice_data["owner"] = "alice"
    (alice_camp_dir / "campaign.json").write_text(json.dumps(alice_data), encoding="utf-8")

    client_a = main_module.app.test_client()
    client_b = main_module.app.test_client()
    assert client_a.post("/api/auth/login", json={"username": "alice", "password": "alice_secret"}).status_code == 200
    assert client_b.post("/api/auth/login", json={"username": "bob", "password": "bob_secret"}).status_code == 200

    # Initially unpublished: hidden from published list and blocked for Bob
    assert client_b.get("/api/campaigns/published").get_json()["campaigns"] == []
    assert client_b.get(f"/campaigns/{cid}/play").status_code == 404
    assert client_b.post(f"/api/campaigns/{cid}/play/start", json={"playerCharacterIndex": 0}).status_code == 403
    assert client_b.post(f"/api/campaigns/{cid}/publish", json={"published": True}).status_code == 403

    # Alice publishes her campaign
    pub_resp = client_a.post(f"/api/campaigns/{cid}/publish", json={"published": True})
    assert pub_resp.status_code == 200
    pub_json = pub_resp.get_json()
    assert pub_json["published"] is True
    assert pub_json["publishedBy"] == "Alice"

    # Listed in Alice's campaigns with published=True AND in /api/campaigns/published for Bob
    alice_list = client_a.get("/api/campaigns").get_json()["campaigns"]
    assert alice_list[0]["id"] == cid
    assert alice_list[0]["published"] is True

    pub_list = client_b.get("/api/campaigns/published").get_json()["campaigns"]
    assert len(pub_list) == 1
    assert pub_list[0]["id"] == cid
    assert pub_list[0]["publishedBy"] == "Alice"
    assert pub_list[0]["isOwner"] is False

    # Bob can open Play page, load Alice's campaign artwork, and play in his own isolated session
    play_page = client_b.get(f"/campaigns/{cid}/play")
    assert play_page.status_code == 200
    play_html = play_page.get_data(as_text=True)
    assert "Published by Alice" in play_html
    assert f'href="/campaigns/{cid}"' not in play_html  # No owner edit link for non-owner

    img_resp = client_b.get(f"/campaigns/{cid}/images/cover_01.png")
    assert img_resp.status_code == 200
    assert img_resp.data == TINY_PNG

    bob_start = client_b.post(f"/api/campaigns/{cid}/play/start", json={"playerCharacterIndex": 0})
    assert bob_start.status_code == 200
    bob_act = client_b.post(
        f"/api/campaigns/{cid}/play/action",
        json={"action": "I inspect the emerald gates."},
    )
    assert bob_act.status_code == 200
    assert len(bob_act.get_json()["playState"]["messages"]) == 3

    # Bob's play session is isolated to users/bob/<cid>/play_session.json; Alice's dir is untouched
    assert (auth_env / "users" / "bob" / cid / "play_session.json").is_file()
    assert not (alice_camp_dir / "play_session.json").exists()
    # And Bob's own editable /api/campaigns list still does not include Alice's campaign
    assert client_b.get("/api/campaigns").get_json()["campaigns"] == []

    # Bob can also run AI Auto-Play PDF on Alice's published campaign
    auto_start = client_b.post(f"/api/campaigns/{cid}/autoplay/start", json={"maxTurns": 2})
    assert auto_start.status_code == 202
    bob_job_id = auto_start.get_json()["job"]["jobId"]
    auto_pdf = client_b.get(f"/api/campaigns/{cid}/autoplay/{bob_job_id}/pdf")
    assert auto_pdf.status_code == 200
    assert auto_pdf.data.startswith(b"%PDF-")

    # Bob STILL cannot edit, unpublish, or delete Alice's published campaign
    assert client_b.post(f"/api/campaigns/{cid}/publish", json={"published": False}).status_code == 403
    assert client_b.post(f"/api/campaigns/{cid}/update-inputs", json={"partySize": 6}).status_code == 403
    assert client_b.delete(f"/api/campaigns/{cid}").status_code == 403
    assert (
        client_b.post(
            "/api/edit/campaign/manual",
            json={"elementID": "setup", "data": {"atmosphere": "Hijacked"}},
            headers={"X-Campaign-Id": cid},
        ).status_code
        == 403
    )

    # Alice unpublishes -> immediately removed from published directory & blocked for Bob again
    unpub_resp = client_a.post(f"/api/campaigns/{cid}/publish", json={"published": False})
    assert unpub_resp.status_code == 200
    assert unpub_resp.get_json()["published"] is False
    assert client_b.get("/api/campaigns/published").get_json()["campaigns"] == []
    assert client_b.get(f"/campaigns/{cid}/play").status_code == 404
    assert client_b.post(f"/api/campaigns/{cid}/play/start", json={"playerCharacterIndex": 0}).status_code == 403
