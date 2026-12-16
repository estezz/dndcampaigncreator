"""Unit tests for cleaned-up Player Character Sheets (REQ-PCS-001 through REQ-PCS-006)."""

import copy
import json
import re
from pathlib import Path

import pytest
from jinja2 import Environment, FileSystemLoader, select_autoescape


RESOURCES_DIR = (Path(__file__).parent / ".." / "resources").resolve()
TEMPLATES_PATH = (Path(__file__).parent / ".." / ".." / "src" / "templates").resolve()


@pytest.fixture
def jinja_env():
    """Configure Jinja2 environment pointing at src/templates."""
    return Environment(
        loader=FileSystemLoader(TEMPLATES_PATH),
        autoescape=select_autoescape(["html", "js"]),
    )


@pytest.fixture
def wizard_data():
    """Load the Wizard sample character JSON."""
    return json.loads((RESOURCES_DIR / "character_wizard.json").read_text(encoding="utf-8"))


@pytest.fixture
def campaign_data():
    """Load the full sample campaign JSON (includes Fighter Garret with empty spells)."""
    return json.loads((RESOURCES_DIR / "campaign.json").read_text(encoding="utf-8"))


class TestPlayerCharacterSheetRendering:
    """Verify clean, well-defined structure and accurate 5e calculations on character sheets."""

    def test_identity_header_xp_pb_portrait_and_valid_html(self, jinja_env, wizard_data):
        rendered = jinja_env.get_template("player_character_sheets.html").render(wizard_data)

        assert '<div id="player_characters" class="section">' in rendered
        assert 'data-section-id="player_characters"' in rendered
        assert 'data-section-label="11. Player Character Sheets"' in rendered
        assert "<title>" not in rendered
        assert "&amp " not in rendered

        assert "Elandor Sunwhisper" in rendered
        assert "Wizard &bull; Level 3" in rendered
        assert "High Elf" in rendered
        assert "Sage" in rendered
        assert "Chaotic Good" in rendered
        # XP and PB come from character.stats
        assert '<span class="pc-label">Experience (XP)</span>' in rendered
        assert '<span class="pc-value">900</span>' in rendered
        assert '<span class="pc-label">Proficiency Bonus</span>' in rendered
        assert '<span class="pc-value">+2</span>' in rendered
        # Portrait renders with alt description
        assert 'src="https://example.com/images/elandor_wizard.png"' in rendered
        assert 'alt="A portrait of Elandor holding a glowing staff."' in rendered

    def test_ability_modifiers_use_dnd5e_floor_division_with_signs(self, jinja_env, wizard_data):
        custom = copy.deepcopy(wizard_data)
        # Test odd & even, positive, zero, and negative 5e modifiers:
        # 18 -> +4, 13 -> +1, 10 -> +0, 9 -> -1, 8 -> -1, 7 -> -2
        custom["playerCharacters"][0]["stats"].update(
            {"Str": 18, "Dex": 13, "Con": 10, "Int": 9, "Wis": 8, "Cha": 7}
        )

        rendered = jinja_env.get_template("player_character_sheets.html").render(custom)
        cards = re.findall(
            r'<span class="pc-ability-name"[^>]*>([^<]+)</span>\s*'
            r'<span class="pc-ability-mod">([^<]+)</span>\s*'
            r'<span class="pc-ability-score">([^<]+)</span>',
            rendered,
        )

        assert cards == [
            ("Strength", "+4", "18"),
            ("Dexterity", "+1", "13"),
            ("Constitution", "+0", "10"),
            ("Intelligence", "-1", "9"),
            ("Wisdom", "-1", "8"),
            ("Charisma", "-2", "7"),
        ]

    def test_skills_render_proficiency_indicator_name_attribute_and_description(
        self, jinja_env, wizard_data
    ):
        custom = copy.deepcopy(wizard_data)
        custom["playerCharacters"][0]["skills"].append(
            {
                "name": "Stealth",
                "proficiency": False,
                "description": "Move silently through shadows.",
                "attribute": "Dex",
            }
        )

        rendered = jinja_env.get_template("player_character_sheets.html").render(custom)

        assert 'class="pc-skill-prof is-proficient"' in rendered
        assert "&#9679;" in rendered  # Proficient filled circle
        assert "&#9675;" in rendered  # Non-proficient hollow circle
        assert "Arcana" in rendered
        assert "Stealth" in rendered
        assert "Move silently through shadows." in rendered

    def test_empty_spells_and_empty_proficiencies_render_clean_empty_states(
        self, jinja_env, campaign_data, wizard_data
    ):
        # Fighter Garret has spells = [] and Swim = 15
        fighter_html = jinja_env.get_template("player_character_sheets.html").render(campaign_data)
        assert "No spells prepared or known." in fighter_html
        assert "Swim 15 ft" in fighter_html
        assert "Longsword" in fighter_html
        assert "+5" in fighter_html

        # Wizard Elandor has proficienciesArmor = [] and proficienciesTools = []
        wizard_html = jinja_env.get_template("player_character_sheets.html").render(wizard_data)
        assert "<dt>Armor</dt>\n                                <dd>None</dd>" in wizard_html
        assert "<dt>Tools</dt>\n                                <dd>None</dd>" in wizard_html
        assert "Magic Missile" in wizard_html
        assert "Misty Step" in wizard_html

    def test_spellcaster_sheet_renders_full_width_grouped_spell_cards(
        self, jinja_env, wizard_data, campaign_data
    ):
        custom = copy.deepcopy(wizard_data)
        custom["playerCharacters"][0]["spells"] = [
            {"name": "Misty Step", "level": 2, "bonus": 0, "damage": 0, "description": "Teleport 30 ft."},
            {"name": "Fire Bolt", "level": 0, "bonus": 5, "damage": 10, "description": "Hurl a mote of fire."},
            {"name": "Magic Missile", "level": 1, "bonus": 0, "damage": 10, "description": "Three auto-hit darts."},
            {"name": "Shield", "level": 1, "bonus": 0, "damage": 0, "description": "+5 AC reaction."},
        ]
        rendered = jinja_env.get_template("player_character_sheets.html").render(custom)

        # Spellcasting is rendered full-width outside .pc-body-grid as level-grouped spell cards
        assert 'class="pc-section-card pc-spellcasting-card"' in rendered
        assert 'class="pc-spells-grid"' in rendered
        assert 'class="pc-spell-card"' in rendered
        assert "Cantrips (0 Level)" in rendered
        assert "1st-Level Spells" in rendered
        assert "2nd-Level Spells" in rendered
        assert "4 Total" in rendered
        assert "Cantrips: 1" in rendered
        assert "Leveled: 3" in rendered
        assert "Spell Atk: +5" in rendered
        assert "+5 Hit" in rendered
        assert "Dmg 10" in rendered
        # Cantrips appear before 1st-level, which appear before 2nd-level
        assert rendered.index("Cantrips (0 Level)") < rendered.index("1st-Level Spells") < rendered.index("2nd-Level Spells")

        # Non-spellcaster uses compact empty card
        fighter_html = jinja_env.get_template("player_character_sheets.html").render(campaign_data)
        assert "pc-spellcasting-empty" in fighter_html
        assert "No spells prepared or known." in fighter_html
        assert "pc-spell-slots-bar" not in fighter_html

    def test_printable_spell_slots_render_accurate_checkboxes_by_class_and_level(
        self, jinja_env, wizard_data
    ):
        # Level 3 Wizard (full caster): 4x 1st-level + 2x 2nd-level = 6 slot boxes
        wiz3 = copy.deepcopy(wizard_data)
        wiz3["playerCharacters"][0]["characterClass"] = "Wizard"
        wiz3["playerCharacters"][0]["level"] = 3
        wiz3_html = jinja_env.get_template("player_character_sheets.html").render(wiz3)
        assert 'class="pc-spell-slots-bar"' in wiz3_html
        assert 'data-slot-level="1"' in wiz3_html
        assert 'data-slot-level="2"' in wiz3_html
        assert 'data-slot-level="3"' not in wiz3_html
        assert wiz3_html.count('class="pc-slot-box"') == 6

        # Level 5 Paladin (half caster): 4x 1st-level + 2x 2nd-level = 6 slot boxes
        pal5 = copy.deepcopy(wizard_data)
        pal5["playerCharacters"][0]["characterClass"] = "Paladin"
        pal5["playerCharacters"][0]["level"] = 5
        pal5_html = jinja_env.get_template("player_character_sheets.html").render(pal5)
        assert 'data-slot-level="1"' in pal5_html
        assert 'data-slot-level="2"' in pal5_html
        assert 'data-slot-level="3"' not in pal5_html
        assert pal5_html.count('class="pc-slot-box"') == 6

        # Level 11 Warlock: 3x Pact (5th) + 1x Arcanum 6th = 4 slot boxes
        lock11 = copy.deepcopy(wizard_data)
        lock11["playerCharacters"][0]["characterClass"] = "Warlock"
        lock11["playerCharacters"][0]["level"] = 11
        lock11_html = jinja_env.get_template("player_character_sheets.html").render(lock11)
        assert "Pact (5th)" in lock11_html
        assert "Arcanum 6th" in lock11_html
        assert lock11_html.count('class="pc-slot-box"') == 4

        # Print CSS keeps checkboxes crisp & pencil-friendly
        css = (TEMPLATES_PATH / "campaign_style.css").read_text(encoding="utf-8")
        assert ".character-sheet .pc-slot-box" in css
        assert "width: 10pt;" in css

    def test_multiple_characters_render_as_separate_character_sheet_articles(
        self, jinja_env, wizard_data, campaign_data
    ):
        combined = {
            "playerCharacters": [
                wizard_data["playerCharacters"][0],
                campaign_data["playerCharacters"][0],
            ]
        }
        rendered = jinja_env.get_template("player_character_sheets.html").render(combined)

        assert rendered.count('<article class="sheet character-sheet">') == 2
        assert "Elandor Sunwhisper" in rendered
        assert "Garret Ironheart" in rendered

    def test_missing_portrait_url_omits_portrait_block(self, jinja_env, wizard_data):
        custom = copy.deepcopy(wizard_data)
        custom["playerCharacters"][0]["image"]["url"] = ""

        rendered = jinja_env.get_template("player_character_sheets.html").render(custom)
        assert 'class="pc-portrait"' not in rendered

    def test_character_sheet_css_is_scoped_and_free_of_undefined_variables(self):
        css = (TEMPLATES_PATH / "campaign_style.css").read_text(encoding="utf-8")

        assert "var(--f-hand)" not in css
        assert "var(--f-title)" not in css
        assert "var(--f-label)" not in css
        assert "var(--c-grey)" not in css
        assert "\nheader {" not in css
        assert ".sheet.character-sheet" in css
        assert ".character-sheet .pc-header" in css
        assert ".character-sheet .pc-abilities-bar" in css
        assert ".character-sheet .pc-body-grid" in css

    def test_standalone_preview_script_embeds_campaign_style_css(self):
        import importlib.util

        script_path = (Path(__file__).parent / ".." / "generate_pc_sheet.py").resolve()
        spec = importlib.util.spec_from_file_location("generate_pc_sheet", script_path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        module.main()

        output_html = (Path(__file__).parent / ".." / "player_character_output.html").read_text(
            encoding="utf-8"
        )
        assert "<style>" in output_html
        assert ".sheet.character-sheet" in output_html
        assert "Thorgar Ironfist" in output_html
        assert "+4" in output_html  # Str 18 -> +4
        assert "-1" in output_html  # Cha 8 -> -1
        assert "6500" in output_html  # stats.XP


class TestPartySizeCharacterGeneration:
    """Verify character sheets always match partySize on generation and sync."""

    def test_campaign_prompt_requires_exact_party_size_character_sheets(self, jinja_env):
        rendered_prompt = jinja_env.get_template("campaign_prompt.j2").render(
            {
                "campaignSetting": "Eberron",
                "partySize": 5,
                "characterLevel": 4,
                "numberOfSessions": 3,
                "numberOfHoursPerSession": 3,
                "storyLine": "Airship heist",
            }
        )
        assert "exactly 5 distinct" in rendered_prompt
        assert "playerCharacters" in rendered_prompt

    @pytest.mark.parametrize("party_size", [1, 3, 4, "5", 6])
    def test_generate_campaign_creates_character_sheet_for_each_player(
        self, monkeypatch, party_size
    ):
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from campaign_generator import CampaignGenerator

        expected = int(party_size)
        generator = CampaignGenerator()
        campaign = generator.generate_campaign(
            {
                "campaignSetting": "Forgotten Realms",
                "partySize": party_size,
                "characterLevel": 3,
                "numberOfSessions": 2,
                "numberOfHoursPerSession": 3,
                "storyLine": "The haunted keep",
            }
        )

        pcs = campaign.json["playerCharacters"]
        assert campaign.json["partySize"] == expected
        assert len(pcs) == expected
        # Every character has a distinct name and a rendered sheet article
        assert len({pc["name"] for pc in pcs}) == expected
        assert campaign.html.count('<article class="sheet character-sheet">') == expected
        # All character portraits were populated
        assert all(pc["image"]["url"] for pc in pcs)
        # Missing sheets button should NOT appear when full party is present
        assert 'class="sync-party-btn"' not in campaign.html

    def test_template_shows_sync_button_only_when_party_is_incomplete(
        self, jinja_env, campaign_data
    ):
        # campaign.json has partySize=4 and 1 playerCharacter
        incomplete_html = jinja_env.get_template("player_character_sheets.html").render(
            campaign_data
        )
        assert 'class="sync-party-btn"' in incomplete_html
        assert "Generate Missing Sheets (1/4)" in incomplete_html

        complete = copy.deepcopy(campaign_data)
        complete["partySize"] = 1
        complete_html = jinja_env.get_template("player_character_sheets.html").render(complete)
        assert 'class="sync-party-btn"' not in complete_html

    def test_sync_party_preserves_existing_characters_and_portraits(
        self, monkeypatch, campaign_data
    ):
        from unittest.mock import MagicMock

        monkeypatch.setenv("FLASK_DEBUG", "1")
        from campaign_generator import CampaignGenerator

        generator = CampaignGenerator()
        original_pc = campaign_data["playerCharacters"][0]
        original_url = original_pc["image"]["url"]

        generator.image_client = MagicMock()
        generator.image_client.generate_images.side_effect = lambda prompts: {
            p["prompt"]: f"https://cdn.example.com/pc_{idx}.jpg"
            for idx, p in enumerate(prompts)
        }

        rendered = generator.sync_party_character_sheets(campaign_data)

        pcs = generator.campaign.json["playerCharacters"]
        assert len(pcs) == 4
        # Original PC and its portrait URL are preserved untouched
        assert pcs[0]["name"] == original_pc["name"]
        assert pcs[0]["image"]["url"] == original_url
        # Image client called ONLY for the 3 newly generated characters
        called_prompts = generator.image_client.generate_images.call_args[0][0]
        assert len(called_prompts) == 3
        assert rendered.count('<article class="sheet character-sheet">') == 4
        assert 'class="sync-party-btn"' not in rendered

    def test_sync_party_api_validates_persists_and_returns_full_party_html(
        self, monkeypatch, tmp_path, campaign_data
    ):
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from main import app

        app.testing = True
        with app.test_client() as client:
            assert (
                client.post(
                    "/api/campaign/player-characters/sync", json={"partySize": 0}
                ).status_code
                == 400
            )
            assert (
                client.post(
                    "/api/campaign/player-characters/sync", json={"partySize": True}
                ).status_code
                == 400
            )
            assert (
                client.post("/api/campaign/player-characters/sync", json={}).status_code == 404
            )

            session_file = tmp_path / "campaign_party_sync.json"
            session_file.write_text(json.dumps(campaign_data), encoding="utf-8")
            with client.session_transaction() as sess:
                sess["campaign.id"] = str(session_file)

            resp = client.post("/api/campaign/player-characters/sync", json={})
            assert resp.status_code == 200
            body = resp.get_data(as_text=True)
            assert body.count('<article class="sheet character-sheet">') == 4

            persisted = json.loads(session_file.read_text(encoding="utf-8"))
            assert len(persisted["playerCharacters"]) == 4


class TestIndividualCharacterSheetEditing:
    """Verify independent manual and AI editing of each Player Character sheet."""

    def test_each_character_sheet_renders_independent_edit_button_and_modal_wiring(
        self, jinja_env, wizard_data, campaign_data
    ):
        combined = {
            "playerCharacters": [
                wizard_data["playerCharacters"][0],
                campaign_data["playerCharacters"][0],
            ]
        }
        rendered = jinja_env.get_template("player_character_sheets.html").render(combined)
        assert 'class="edit-character-btn" data-character-index="0"' in rendered
        assert 'class="edit-character-btn" data-character-index="1"' in rendered

        modal_html = jinja_env.get_template("modal.html").render()
        assert 'id="characterEditModal"' in modal_html
        assert 'data-character-edit-mode="manual"' in modal_html
        assert 'data-character-edit-mode="ai"' in modal_html
        assert 'id="manualCharacterFieldsContainer"' in modal_html

        js = jinja_env.get_template("campaign_javascript.js").render(campaign_data)
        assert 'closest(".edit-character-btn")' in js
        assert "/api/campaign/player-characters/" in js

    def test_manual_edit_single_character_preserves_other_party_members(
        self, wizard_data, campaign_data
    ):
        from campaign_generator import CampaignGenerator

        two_pc_campaign = copy.deepcopy(campaign_data)
        two_pc_campaign["playerCharacters"].append(copy.deepcopy(wizard_data["playerCharacters"][0]))

        # Edit ONLY index 1 (Elandor the Wizard)
        pc1 = CampaignGenerator.get_player_character_data(1, two_pc_campaign)["character"]
        pc1["name"] = "Elandor the Archmage"
        pc1["level"] = 5
        pc1["stats"]["Int"] = 18
        pc1["description"] = "Master of arcane lore.<script>alert(1)</script>"

        merged, rendered = CampaignGenerator.apply_manual_player_character_edit(
            character_index=1,
            character_data=pc1,
            campaign_json=two_pc_campaign,
        )

        # Character 0 (Garret) is completely untouched
        assert merged["playerCharacters"][0] == two_pc_campaign["playerCharacters"][0]
        assert merged["playerCharacters"][1]["name"] == "Elandor the Archmage"
        assert merged["playerCharacters"][1]["level"] == 5
        assert "<script>" not in rendered
        assert "Elandor the Archmage" in rendered
        assert "Garret Ironheart" in rendered
        assert "+4" in rendered  # Int 18 -> +4

    def test_ai_edit_single_character_preserves_unchanged_portrait_and_other_members(
        self, monkeypatch, wizard_data, campaign_data
    ):
        from unittest.mock import MagicMock

        monkeypatch.setenv("FLASK_DEBUG", "1")
        from campaign_generator import CampaignGenerator

        two_pc_campaign = copy.deepcopy(campaign_data)
        two_pc_campaign["playerCharacters"].append(copy.deepcopy(wizard_data["playerCharacters"][0]))
        original_pc0_url = two_pc_campaign["playerCharacters"][0]["image"]["url"]
        original_pc1_url = two_pc_campaign["playerCharacters"][1]["image"]["url"]

        gen = CampaignGenerator()
        gen.image_client = MagicMock()

        # 1. Text-only AI edit on character 1 must preserve both portraits
        rendered = gen.edit_player_character(
            character_index=1,
            campaign_json=two_pc_campaign,
            mode="ai",
            prompt="Give him a silver owl familiar",
        )
        gen.image_client.generate_images.assert_not_called()
        assert gen.campaign.json["playerCharacters"][0] == two_pc_campaign["playerCharacters"][0]
        assert gen.campaign.json["playerCharacters"][0]["image"]["url"] == original_pc0_url
        assert gen.campaign.json["playerCharacters"][1]["image"]["url"] == original_pc1_url
        assert "Give him a silver owl familiar" in rendered

        # 2. Visual AI edit on character 1 regenerates ONLY character 1's portrait
        gen.image_client.generate_images.side_effect = lambda prompts: {
            prompts[0]["prompt"]: "https://cdn.example.com/new_elandor.jpg"
        }
        gen.edit_player_character(
            character_index=1,
            campaign_json=gen.campaign.json,
            mode="ai",
            prompt="Redraw portrait with glowing starry cloak",
        )
        gen.image_client.generate_images.assert_called_once()
        assert gen.campaign.json["playerCharacters"][0]["image"]["url"] == original_pc0_url
        assert (
            gen.campaign.json["playerCharacters"][1]["image"]["url"]
            == "https://cdn.example.com/new_elandor.jpg"
        )

    def test_individual_character_api_endpoints_validate_and_persist(
        self, monkeypatch, tmp_path, wizard_data, campaign_data
    ):
        monkeypatch.setenv("FLASK_DEBUG", "1")
        from main import app

        two_pc_campaign = copy.deepcopy(campaign_data)
        two_pc_campaign["playerCharacters"].append(copy.deepcopy(wizard_data["playerCharacters"][0]))
        session_file = tmp_path / "campaign_indiv_pc.json"
        session_file.write_text(json.dumps(two_pc_campaign), encoding="utf-8")

        app.testing = True
        with app.test_client() as client:
            # Missing session -> 404
            assert client.get("/api/campaign/player-characters/0").status_code == 404
            assert (
                client.post(
                    "/api/campaign/player-characters/0/edit",
                    json={"mode": "ai", "prompt": "Change weapon"},
                ).status_code
                == 404
            )

            with client.session_transaction() as sess:
                sess["campaign.id"] = str(session_file)

            # Out-of-range index -> 400
            assert client.get("/api/campaign/player-characters/9").status_code == 400
            assert (
                client.post(
                    "/api/campaign/player-characters/0/edit",
                    json={"mode": "ai", "prompt": "   "},
                ).status_code
                == 400
            )

            # GET character 0 -> manual edit -> persists
            get_resp = client.get("/api/campaign/player-characters/0")
            assert get_resp.status_code == 200
            pc0 = get_resp.get_json()["character"]
            pc0["name"] = "Sir Garret the Bold"

            post_manual = client.post(
                "/api/campaign/player-characters/0/edit",
                json={"mode": "manual", "character": pc0, "regenerateImage": False},
            )
            assert post_manual.status_code == 200
            assert "Sir Garret the Bold" in post_manual.get_data(as_text=True)

            # AI edit character 1 -> preserves manual edit on character 0
            post_ai = client.post(
                "/api/campaign/player-characters/1/edit",
                json={"mode": "ai", "prompt": "Add an enchanted quill"},
            )
            assert post_ai.status_code == 200
            html_after = post_ai.get_data(as_text=True)
            assert "Sir Garret the Bold" in html_after
            assert "Add an enchanted quill" in html_after

            persisted = json.loads(session_file.read_text(encoding="utf-8"))
            assert persisted["playerCharacters"][0]["name"] == "Sir Garret the Bold"
            assert "Add an enchanted quill" in persisted["playerCharacters"][1]["description"]
