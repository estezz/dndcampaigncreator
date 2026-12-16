"""Unit tests for the Open5e (https://open5e.com/) D&D 5e rules integration."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest

SRC_DIR = str(Path(__file__).resolve().parents[2] / "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

import main as flask_main  # noqa: E402
from campaign_generator import CampaignGenerator  # noqa: E402
from campaign_player import CampaignPlayEngine  # noqa: E402
from open5e_client import (  # noqa: E402
    OPEN5E_SITE_URL,
    Open5eClient,
    normalize_open5e_entry,
    proficiency_bonus_for_level,
)


class _FakeHttpResponse:
    """Minimal requests.Response stub for deterministic offline Open5e tests."""

    def __init__(self, status_code: int, payload: dict[str, Any]) -> None:
        self.status_code = status_code
        self._payload = payload

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self) -> dict[str, Any]:
        return self._payload


def test_proficiency_bonus_for_level() -> None:
    assert proficiency_bonus_for_level(1) == 2
    assert proficiency_bonus_for_level(4) == 2
    assert proficiency_bonus_for_level(5) == 3
    assert proficiency_bonus_for_level(9) == 4
    assert proficiency_bonus_for_level(13) == 5
    assert proficiency_bonus_for_level(17) == 6
    assert proficiency_bonus_for_level(20) == 6


def test_normalize_open5e_entry_supports_v1_and_v2_shapes() -> None:
    v2_spell = normalize_open5e_entry(
        "spells",
        {
            "key": "fireball",
            "name": "Fireball",
            "level": 3,
            "school": {"name": "Evocation", "key": "evocation"},
            "casting_time": "1 action",
            "range_text": "150 feet",
            "verbal": True,
            "somatic": True,
            "material": True,
            "duration": "Instantaneous",
            "requires_concentration": False,
            "classes": [{"name": "Wizard"}, {"name": "Sorcerer"}],
            "desc": "A bright streak flashes from your pointing finger.",
            "higher_level": "Damage increases by 1d6 per slot level above 3rd.",
            "document": {"name": "System Reference Document 5.2"},
        },
    )
    assert v2_spell["category"] == "spells"
    assert v2_spell["name"] == "Fireball"
    assert v2_spell["url"] == "https://open5e.com/spells/fireball"
    assert v2_spell["details"]["level"] == 3
    assert v2_spell["details"]["school"] == "Evocation"
    assert v2_spell["details"]["components"] == "V, S, M"
    assert "Wizard" in v2_spell["details"]["classes"]
    assert v2_spell["document"] == "System Reference Document 5.2"

    v1_monster = normalize_open5e_entry(
        "monsters",
        {
            "slug": "goblin",
            "name": "Goblin",
            "size": "Small",
            "type": "Humanoid",
            "alignment": "Neutral Evil",
            "armor_class": 15,
            "hit_points": 7,
            "dexterity": 14,
            "speed": {"walk": 30},
            "challenge_rating": "1/4",
            "actions": [{"name": "Scimitar", "desc": "+4 to hit, 1d6+2 slashing."}],
            "document__title": "5e Core Rules",
        },
    )
    assert v1_monster["url"] == "https://open5e.com/monsters/goblin"
    assert v1_monster["details"]["ac"] == 15
    assert v1_monster["details"]["hp"] == 7
    assert v1_monster["details"]["initiativeMod"] == 2
    assert "CR 1/4" in v1_monster["summary"]
    assert "Scimitar" in v1_monster["description"]


def test_open5e_client_live_query_caching_and_v2_fallback() -> None:
    calls: list[tuple[str, dict[str, Any]]] = []

    def fake_get(url: str, params: dict[str, Any], headers: dict[str, str], timeout: float) -> _FakeHttpResponse:
        calls.append((url, dict(params)))
        if "/v1/spells/" in url:
            return _FakeHttpResponse(404, {})
        return _FakeHttpResponse(
            200,
            {
                "results": [
                    {
                        "key": "magic-missile",
                        "name": "Magic Missile",
                        "level": 1,
                        "school": {"name": "Evocation"},
                        "casting_time": "1 action",
                        "range_text": "120 feet",
                        "desc": "Three glowing darts of magical force.",
                        "document": {"name": "Open5e SRD"},
                    }
                ]
            },
        )

    client = Open5eClient(allow_network=True, http_get=fake_get)
    first = client.query_category("spells", query="magic missile", limit=5)
    assert first["source"] == "open5e"
    assert first["attributionUrl"] == OPEN5E_SITE_URL
    assert first["count"] == 1
    assert first["results"][0]["name"] == "Magic Missile"
    # Tried v1 (404), then succeeded on v2
    assert len(calls) == 2
    assert calls[0][0].endswith("/v1/spells/")
    assert calls[1][0].endswith("/v2/spells/")

    # Second identical call must be served from cache without additional HTTP requests
    second = client.query_category("spells", query="magic missile", limit=5)
    assert second == first
    assert len(calls) == 2


def test_open5e_client_graceful_fallback_on_network_error() -> None:
    def failing_get(*_args: Any, **_kwargs: Any) -> Any:
        raise TimeoutError("Simulated Open5e timeout")

    client = Open5eClient(allow_network=True, http_get=failing_get)
    resp = client.query_category("conditions", query="poisoned", limit=5)
    assert resp["source"] == "open5e-offline-fallback"
    assert resp["count"] == 1
    assert resp["results"][0]["name"] == "Poisoned"
    assert "disadvantage on attack rolls" in resp["results"][0]["description"].lower()


def test_open5e_client_invalid_category_raises() -> None:
    client = Open5eClient(allow_network=False)
    with pytest.raises(ValueError, match="Unsupported Open5e category"):
        client.query_category("invalid_cat")


def test_open5e_client_cross_category_search_ranks_exact_match_first() -> None:
    client = Open5eClient(allow_network=False)
    res = client.search(query="Fireball", category="all", limit=6)
    assert res["count"] >= 1
    assert res["results"][0]["name"] == "Fireball"
    assert res["results"][0]["category"] == "spells"


def test_build_dm_rules_context_extracts_conditions_spells_and_rules() -> None:
    client = Open5eClient(allow_network=False)
    context = client.build_dm_rules_context(
        action_text="I cast Fireball while maintaining concentration and move away to avoid an opportunity attack.",
        active_conditions=["Poisoned"],
        known_spells=["Fireball", "Shield"],
        max_items=4,
    )
    assert "https://open5e.com/" in context
    assert "Poisoned" in context
    assert "Fireball" in context
    assert "Concentration" in context or "Opportunity Attacks" in context


def test_campaign_generation_prompt_includes_open5e_rules_reference(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLASK_DEBUG", "1")
    captured_prompts: list[str] = []
    generator = CampaignGenerator(open5e_client=Open5eClient(allow_network=False))
    original_generate_text = generator.text_client.generate_text

    def spy_generate_text(prompt: str, schema: Any = None) -> str:
        captured_prompts.append(prompt)
        return original_generate_text(prompt=prompt, schema=schema)

    monkeypatch.setattr(generator.text_client, "generate_text", spy_generate_text)
    generator.generate_campaign(
        {
            "campaignSetting": "Clockwork Harbor",
            "partySize": "3",
            "characterLevel": "5",
            "numberOfSessions": "2",
            "numberOfHoursPerSession": "3",
            "storyLine": "Uncover the sunken brass vault.",
        }
    )
    assert captured_prompts
    first_prompt = captured_prompts[0]
    assert "https://open5e.com/" in first_prompt
    assert "Proficiency Bonus of +3" in first_prompt


def test_play_dm_prompt_includes_open5e_rules_context(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLASK_DEBUG", "1")
    captured_prompts: list[str] = []

    engine = CampaignPlayEngine(tmp_path, open5e_client=Open5eClient(allow_network=False))
    orig_gen = engine.text_client.generate_text

    def spy_gen(prompt: str, schema: Any = None) -> str:
        captured_prompts.append(prompt)
        return orig_gen(prompt=prompt, schema=schema)

    monkeypatch.setattr(engine.text_client, "generate_text", spy_gen)

    campaign_data = {
        "title": "Ember Crypt",
        "setting": "Volcanic Ruin",
        "atmosphere": "Tense",
        "setup": "Enter the crypt.",
        "startingPointImage": {"description": "Obsidian doors"},
        "mainPlotSteps": [{"title": "Enter Crypt", "description": "Explore the first hall."}],
        "mainCharacters": [],
        "monsters": [],
        "plotHooks": [],
        "generatedPlotTwists": [],
        "playerCharacters": [
            {
                "name": "Elara",
                "characterClass": "Wizard",
                "race": "Elf",
                "level": 5,
                "stats": {"Str": 8, "Dex": 14, "Con": 12, "Int": 18, "Wis": 12, "Cha": 10, "HP": 32, "AC": 13, "PB": 3},
                "spells": [{"name": "Fireball", "level": 3}],
                "attacks": [],
            }
        ],
    }

    engine.start_session("camp_test", campaign_data, player_character_index=0)
    engine.update_tabletop("camp_test", campaign_data, "toggleCondition", {"memberIndex": 0, "condition": "Poisoned"})
    engine.take_turn("camp_test", campaign_data, "I cast Fireball while keeping concentration!")

    assert len(captured_prompts) >= 2
    action_prompt = captured_prompts[-1]
    assert "https://open5e.com/" in action_prompt
    assert "Poisoned" in action_prompt
    assert "Fireball" in action_prompt


def test_flask_open5e_routes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLASK_DEBUG", "1")
    client = flask_main.app.test_client()

    search_resp = client.get("/api/rules/open5e/search?q=goblin&category=all&limit=5")
    assert search_resp.status_code == 200
    search_data = search_resp.get_json()
    assert search_data["attributionUrl"] == OPEN5E_SITE_URL
    assert search_data["count"] >= 1
    assert any(item["name"] == "Goblin" for item in search_data["results"])

    cat_resp = client.get("/api/rules/open5e/spells?level=3&limit=5")
    assert cat_resp.status_code == 200
    cat_data = cat_resp.get_json()
    assert cat_data["category"] == "spells"
    assert all(item["details"]["level"] == 3 for item in cat_data["results"])

    bad_cat = client.get("/api/rules/open5e/not_a_category")
    assert bad_cat.status_code == 400
    assert "Unsupported Open5e category" in bad_cat.get_json()["error"]

    bad_search_cat = client.get("/api/rules/open5e/search?category=bogus")
    assert bad_search_cat.status_code == 400

    bad_limit = client.get("/api/rules/open5e/spells?limit=999")
    assert bad_limit.status_code == 400


def test_open5e_ui_markup_present_in_play_and_campaign_views() -> None:
    root = Path(__file__).resolve().parents[2]
    play_html = (root / "src" / "templates" / "play_campaign.html").read_text(encoding="utf-8")
    play_js = (root / "src" / "web" / "play.js").read_text(encoding="utf-8")
    campaign_html = (root / "src" / "templates" / "campaign_html_template.html").read_text(encoding="utf-8")
    modal_html = (root / "src" / "templates" / "modal.html").read_text(encoding="utf-8")
    campaign_js = (root / "src" / "templates" / "campaign_javascript.js").read_text(encoding="utf-8")
    campaign_css = (root / "src" / "templates" / "campaign_style.css").read_text(encoding="utf-8")

    assert 'id="open5eSearchForm"' in play_html
    assert "https://open5e.com/" in play_html
    assert "/api/rules/open5e/search" in play_js
    assert "+ Add to Combat" in play_js

    assert 'id="rules-lookup-button"' in campaign_html
    assert 'id="rulesLookupModal"' in modal_html
    assert "/api/rules/open5e/search" in campaign_js
    assert "#rules-lookup-button" in campaign_css
