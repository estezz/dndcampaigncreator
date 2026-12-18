"""This module mocks a text generation interface for offline/debug development."""

import html
import json
import re
from pathlib import Path
from text_generation_interface import TextGenerationInterface


EDIT_HEADER_RE = re.compile(
    r"Update ONLY the following fields in this D&D campaign JSON:\s*([^\n.]+)\."
)
EDIT_REQUEST_RE = re.compile(r"Apply this user edit request:\s*(.+)")
SUBSECTION_HEADER_RE = re.compile(
    r"Add a new subsection to Main Plot Step\s+(\d+)\s+\(\"([^\"]*)\"\)"
)
SUBSECTION_REQUEST_RE = re.compile(r"User subsection request:\s*(.+)")
PLOT_ENTRY_EDIT_RE = re.compile(
    r"Edit (?:Main Plot Step|Subsection)\s+\d+"
)
CURRENT_TITLE_RE = re.compile(r"^Current title:\s*(.*)$", re.MULTILINE)
CURRENT_DESC_RE = re.compile(r"^Current description:\s*(.*)$", re.MULTILINE)
PLOT_ENTRY_REQUEST_RE = re.compile(r"^User edit request:\s*(.+)$", re.MULTILINE)
CONSISTENCY_CHECK_MARKER = "Analyze this D&D campaign JSON for story inconsistencies"
CONSISTENCY_FOCUS_RE = re.compile(
    r"^DM focus note \(recent edits or areas to pay special attention to\):\s*(.+)$",
    re.MULTILINE,
)
RECTIFY_HEADER_RE = re.compile(
    r"Rectify the following story inconsistencies in this D&D campaign JSON by updating ONLY these fields:\s*([^\n.]+)\."
)
RECTIFY_GUIDANCE_RE = re.compile(r"^Additional DM guidance:\s*(.+)$", re.MULTILINE)
PARTY_REFILL_RE = re.compile(
    r"Generate exactly\s+(\d+)\s+additional distinct D&D 5e player character sheet\(s\)\s+at level\s+(\d+)"
)
PLAYER_CHARACTER_EDIT_RE = re.compile(
    r"Edit Player Character\s+\d+\s+\(\"([^\"]*)\"\)"
)
PLAYER_CHARACTER_REQUEST_RE = re.compile(r"^User character edit request:\s*(.+)$", re.MULTILINE)
PLAY_DM_MARKER = "You are the Dungeon Master running an interactive D&D 5e campaign session."
PLAY_DM_PLAYER_RE = re.compile(r"The human player controls ONLY ([^.]+)\.")
PLAY_DM_COMPANIONS_RE = re.compile(r"remaining party companions \(([^)]+)\)\.")
PLAY_DM_ACTION_RE = re.compile(r"^LATEST ACTION BY [^:]+:\s*(.+)$", re.MULTILINE)
PLAY_DM_CAMPAIGN_RE = re.compile(r"^CAMPAIGN:\s*(.+)$", re.MULTILINE)
AUTOPLAY_TURN_MARKER = (
    "You are autonomously simulating BOTH the Dungeon Master and the adventuring party "
    "playing through a D&D 5e campaign in memory."
)
AUTOPLAY_BATCH_MARKER = (
    "You are autonomously simulating BOTH the Dungeon Master and the adventuring party "
    "playing a sequence of D&D 5e session turns (roleplay, exploration, and battle) in memory."
)
AUTOPLAY_BATCH_SLOT_RE = re.compile(
    r"Slot\s+\d+\s+\|\s+Session\s+(\d+)\s+Hour\s+(\d+)\s+Turn\s+(\d+)\s+\(Overall\s+(\d+)/(\d+)\)\s+\|\s+"
    r"TYPE=([A-Z]+)\s+\|\s+Spotlight=([^|]+?)\s+\|\s+PlotStep=([^|]+?)\s+\|",
)
AUTOPLAY_HERO_RE = re.compile(r"^Spotlight Hero this turn:\s*(.+)$", re.MULTILINE)
AUTOPLAY_TURN_RE = re.compile(r"^Turn:\s*(\d+)\s+of\s+(\d+)$", re.MULTILINE)
AUTOPLAY_STEPS_RE = re.compile(r"^MAIN PLOT STEPS \(total (\d+)\):", re.MULTILINE)
AUTOPLAY_PARTY_MEMBER_RE = re.compile(r"^\s+-\s+([^(]+?)\s+\(", re.MULTILINE)
STORYLINE_BRAINSTORM_MARKER = (
    "You are a collaborative D&D 5e Story Architect helping a Dungeon Master "
    "craft the initial storyline for a new campaign."
)
STORYLINE_DM_MSG_RE = re.compile(r"^LATEST DM MESSAGE:\s*(.+)$", re.MULTILINE)
STORYLINE_SETTING_RE = re.compile(r"^- Setting:\s*(.+)$", re.MULTILINE)
STORYLINE_CURRENT_DRAFT_RE = re.compile(r"^- Current Story Line Draft:\s*(.+)$", re.MULTILINE)
UPDATE_CAMPAIGN_INPUTS_MARKER = (
    "Update this existing D&D 5e campaign in place based on revised starting inputs."
)
UPDATE_INPUT_SETTING_RE = re.compile(r"^- Campaign Setting:\s*(.+)$", re.MULTILINE)
UPDATE_INPUT_PARTY_RE = re.compile(r"^- Party Size:\s*(\d+)", re.MULTILINE)
UPDATE_INPUT_LEVEL_RE = re.compile(r"^- Character Level:\s*(\d+)", re.MULTILINE)
UPDATE_INPUT_SESSIONS_RE = re.compile(r"^- Number of Sessions:\s*(\d+)", re.MULTILINE)
UPDATE_INPUT_STORY_RE = re.compile(r"^- Story Line:\s*(.+)$", re.MULTILINE)
IMAGE_EDIT_PROMPT_MARKER = (
    "Refine this D&D campaign image prompt based on the Dungeon Master's visual edit instruction."
)
IMAGE_EDIT_CURRENT_PROMPT_RE = re.compile(r"^Current Prompt:\s*(.+)$", re.MULTILINE)
IMAGE_EDIT_REQUEST_RE = re.compile(r"^User Visual Edit Request:\s*(.+)$", re.MULTILINE)
IMAGE_EDIT_SUBJECT_RE = re.compile(r"^Image Subject:\s*(.+)$", re.MULTILINE)
IMAGE_CHANGE_KEYWORDS = ("image", "picture", "art", "visual", "portrait", "illustration", "redraw")

MOCK_PARTY_ARCHETYPES = [
    ("Lyra Dawnweaver", "Cleric", "Hill Dwarf", "Acolyte", "Lawful Good", 16, 18, 12, 10, 14, 10, 16, 12),
    ("Elandor Sunwhisper", "Wizard", "High Elf", "Sage", "Chaotic Good", 12, 14, 8, 14, 14, 16, 12, 10),
    ("Talia Quickstep", "Rogue", "Lightfoot Halfling", "Urchin", "Chaotic Neutral", 14, 16, 8, 16, 12, 12, 12, 14),
    ("Kaelen Thornbow", "Ranger", "Wood Elf", "Outlander", "Neutral Good", 14, 20, 12, 16, 14, 10, 14, 10),
    ("Bramwell Goldshield", "Paladin", "Dragonborn", "Noble", "Lawful Good", 17, 22, 16, 10, 14, 10, 12, 15),
    ("Vexia Duskborn", "Warlock", "Tiefling", "Charlatan", "Chaotic Neutral", 13, 16, 8, 14, 13, 12, 10, 16),
    ("Pippin Songspire", "Bard", "Forest Gnome", "Entertainer", "Chaotic Good", 13, 16, 8, 14, 12, 12, 10, 16),
    ("Rowan Mossheart", "Druid", "Firbolg", "Hermit", "Neutral", 14, 18, 12, 12, 14, 10, 16, 10),
    ("Torvald Stonefist", "Barbarian", "Half-Orc", "Outlander", "Chaotic Good", 15, 26, 16, 14, 16, 8, 10, 10),
    ("Sera Ironveil", "Fighter", "Human", "Soldier", "Lawful Neutral", 17, 22, 16, 12, 15, 10, 12, 11),
]


class MockTextClient(TextGenerationInterface):
    """This class mocks a text generation interface."""

    def generate_text(self, prompt, schema=None):
        """Return static campaign JSON for generation, or simulate section/consistency edits offline."""
        if isinstance(prompt, str) and IMAGE_EDIT_PROMPT_MARKER in prompt:
            return json.dumps(self._simulate_image_edit_prompt(prompt))

        if isinstance(prompt, str) and UPDATE_CAMPAIGN_INPUTS_MARKER in prompt:
            updated = self._simulate_update_campaign_inputs(prompt)
            if updated is not None:
                return json.dumps(updated)

        if isinstance(prompt, str) and STORYLINE_BRAINSTORM_MARKER in prompt:
            return json.dumps(self._simulate_storyline_brainstorm(prompt))

        if isinstance(prompt, str) and AUTOPLAY_BATCH_MARKER in prompt:
            return json.dumps(self._simulate_autoplay_batch(prompt))

        if isinstance(prompt, str) and AUTOPLAY_TURN_MARKER in prompt:
            return json.dumps(self._simulate_autoplay_turn(prompt))

        if isinstance(prompt, str) and PLAY_DM_MARKER in prompt:
            return json.dumps(self._simulate_play_dm_turn(prompt))

        if isinstance(prompt, str) and PARTY_REFILL_RE.search(prompt):
            return json.dumps(self._simulate_party_refill(prompt))

        if isinstance(prompt, str) and PLAYER_CHARACTER_EDIT_RE.search(prompt):
            pc_json = self._simulate_player_character_edit(prompt)
            if pc_json is not None:
                return json.dumps(pc_json)

        if isinstance(prompt, str) and CONSISTENCY_CHECK_MARKER in prompt:
            return json.dumps(self._simulate_consistency_check(prompt))

        if isinstance(prompt, str) and RECTIFY_HEADER_RE.search(prompt):
            rectified_json = self._simulate_rectify(prompt)
            if rectified_json is not None:
                return json.dumps(rectified_json)

        if isinstance(prompt, str) and SUBSECTION_HEADER_RE.search(prompt):
            subsection_json = self._simulate_subsection(prompt)
            if subsection_json is not None:
                return json.dumps(subsection_json)

        if isinstance(prompt, str) and PLOT_ENTRY_EDIT_RE.search(prompt):
            entry_json = self._simulate_plot_entry_edit(prompt)
            if entry_json is not None:
                return json.dumps(entry_json)

        if isinstance(prompt, str) and EDIT_HEADER_RE.search(prompt):
            edited_json = self._simulate_edit(prompt)
            if edited_json is not None:
                return json.dumps(edited_json)

        base_path = Path(__file__).parent
        campaign_static_file = (base_path / "../test/resources/campaign.json").resolve()
        with open(file=campaign_static_file, mode="r", encoding="utf-8") as f:
            return f.read()

    def _simulate_party_refill(self, prompt: str) -> dict:
        """Generate mock complementary player character sheets to match the requested partySize."""
        match = PARTY_REFILL_RE.search(prompt)
        count = int(match.group(1)) if match else 1
        level = int(match.group(2)) if match else 1
        pb = 2 + (max(level - 1, 0) // 4)
        lowered_prompt = prompt.lower()

        selected = [
            arch for arch in MOCK_PARTY_ARCHETYPES if arch[1].lower() not in lowered_prompt
        ]
        if len(selected) < count:
            selected.extend(
                arch for arch in MOCK_PARTY_ARCHETYPES if arch not in selected
            )

        characters = []
        for idx in range(count):
            (
                name,
                char_class,
                race,
                background,
                alignment,
                ac,
                base_hp,
                str_s,
                dex_s,
                con_s,
                int_s,
                wis_s,
                cha_s,
            ) = selected[idx % len(selected)]
            hp = base_hp + max(level - 1, 0) * 6
            is_caster = char_class in ("Cleric", "Wizard", "Warlock", "Bard", "Druid")
            characters.append(
                {
                    "name": name,
                    "characterClass": char_class,
                    "level": level,
                    "image": {
                        "url": "",
                        "description": f"Portrait of {name}, a {race} {char_class}.",
                        "prompt": f"Fantasy character portrait of {name}, {race} {char_class}, detailed art",
                    },
                    "stats": {
                        "AC": ac,
                        "Initiative": (dex_s - 10) // 2,
                        "HP": hp,
                        "Speed": 30,
                        "Swim": 0,
                        "Str": str_s,
                        "Dex": dex_s,
                        "Con": con_s,
                        "Int": int_s,
                        "Wis": wis_s,
                        "Cha": cha_s,
                        "CR": 0,
                        "XP": max(level - 1, 0) * 300,
                        "PB": pb,
                    },
                    "description": f"A resourceful {race} {char_class} ready to brave the campaign's dangers.",
                    "background": background,
                    "race": race,
                    "alignment": alignment,
                    "personalityTraits": "Always keeps an eye on allies and looks for clever solutions.",
                    "ideals": "Teamwork. We survive only by watching each other's backs.",
                    "bonds": "Sworn to see this quest through for the sake of the realm.",
                    "flaws": "Sometimes underestimates quiet threats.",
                    "skills": [
                        {
                            "name": "Perception",
                            "proficiency": True,
                            "description": "Notice hidden threats and subtle clues.",
                            "attribute": "Wis",
                        }
                    ],
                    "attacks": [
                        {
                            "name": "Signature Weapon",
                            "level": 0,
                            "description": "Reliable primary combat strike.",
                            "bonus": pb + 2,
                            "damage": 7,
                        }
                    ],
                    "spells": (
                        [
                            {
                                "name": "Guiding Bolt" if char_class == "Cleric" else "Arcane Bolt",
                                "level": 1,
                                "description": "A flash of radiant or arcane energy strikes a target.",
                                "bonus": pb + 3,
                                "damage": 10,
                            }
                        ]
                        if is_caster
                        else []
                    ),
                    "equipment": [
                        {"name": "Adventurer's Pack", "bonus": 0, "damage": 0},
                        {"name": "Class Gear", "bonus": 0, "damage": 0},
                    ],
                    "features": [
                        {
                            "name": f"{char_class} Training",
                            "description": f"Core level-{level} {char_class} combat and exploration abilities.",
                        }
                    ],
                    "proficienciesArmor": ["Light Armor"] if not is_caster else [],
                    "proficienciesWeapons": ["Simple Weapons"],
                    "proficienciesTools": [],
                    "proficienciesLanguages": ["Common"],
                    "money": {"goldPieces": 15, "silverPieces": 5, "copperPieces": 0},
                }
            )
        return {"playerCharacters": characters}

    def _simulate_player_character_edit(self, prompt: str) -> dict | None:
        """Parse an individual PlayerCharacter AI edit prompt and return a visible mock update."""
        request_match = PLAYER_CHARACTER_REQUEST_RE.search(prompt)
        json_start = prompt.rfind("\n{")
        if not request_match or json_start == -1:
            return None

        try:
            pc_data = json.loads(prompt[json_start + 1 :])
        except json.JSONDecodeError:
            return None

        if not isinstance(pc_data, dict):
            return None

        user_request = request_match.group(1).strip()
        safe_request = html.escape(user_request)
        pc_data["description"] = (
            f"{pc_data.get('description', '')} [Mock Character Edit: {safe_request}]".strip()
        )
        wants_new_image = any(kw in user_request.lower() for kw in IMAGE_CHANGE_KEYWORDS)
        if wants_new_image and isinstance(pc_data.get("image"), dict):
            pc_data["image"]["prompt"] = (
                f"{pc_data['image'].get('prompt', '')} — updated: {user_request}".strip()
            )
        return pc_data

    def _simulate_consistency_check(self, prompt: str) -> dict:
        """Simulate cross-section story consistency analysis offline."""
        focus_match = CONSISTENCY_FOCUS_RE.search(prompt)
        focus_note = focus_match.group(1).strip() if focus_match else ""
        json_start = prompt.rfind("\n{")
        campaign_raw = prompt[json_start + 1 :] if json_start != -1 else ""

        if "[Rectified:" in campaign_raw and not focus_note:
            return {
                "summary": "All campaign sections are now consistent with no remaining contradictions.",
                "inconsistencies": [],
            }

        context_note = (
            f"Align details with your note: {focus_note}"
            if focus_note
            else "Recent section edits may be out of sync with related story hooks and twists."
        )
        return {
            "summary": "Detected 2 potential story inconsistencies across campaign sections (Mock AI).",
            "inconsistencies": [
                {
                    "id": "inc_1",
                    "severity": "high",
                    "title": "Plot Hooks Out of Sync with Story Updates",
                    "description": f"{context_note} Plot Hooks still reference earlier setup details.",
                    "affectedSections": ["hooks"],
                    "suggestedFix": "Update Plot Hooks so clues and NPC motives match the latest campaign edits.",
                },
                {
                    "id": "inc_2",
                    "severity": "medium",
                    "title": "Plot Twists Need Reconciliation",
                    "description": "The Plot Twists reveal should reflect the latest changes in Setup and Main Plot Steps.",
                    "affectedSections": ["twists"],
                    "suggestedFix": "Revise the Plot Twists section so the final reveal remains coherent.",
                },
            ],
        }

    def _simulate_rectify(self, prompt: str) -> dict | None:
        """Simulate rectifying story inconsistencies across the targeted fields offline."""
        header_match = RECTIFY_HEADER_RE.search(prompt)
        json_start = prompt.rfind("\n{")
        if not header_match or json_start == -1:
            return None

        try:
            campaign_data = json.loads(prompt[json_start + 1 :])
        except json.JSONDecodeError:
            return None

        target_fields = [f.strip() for f in header_match.group(1).split(",") if f.strip()]
        guidance_match = RECTIFY_GUIDANCE_RE.search(prompt)
        note = html.escape(guidance_match.group(1).strip()) if guidance_match else "Aligned with edited story"
        tag = f"[Rectified: {note}]"

        result = {}
        for field in target_fields:
            if field not in campaign_data:
                continue
            value = campaign_data[field]
            if field == "setup" and isinstance(value, str):
                result[field] = f"{value} <em>{tag}</em>".strip()
            elif field in ("setting", "history", "atmosphere") and isinstance(value, str):
                result[field] = value
            elif field in ("plotHooks", "generatedPlotTwists") and isinstance(value, list):
                updated_list = json.loads(json.dumps(value))
                if updated_list:
                    desc = updated_list[0].get("description", "")
                    updated_list[0]["description"] = f"{desc} <p><em>{tag}</em></p>".strip()
                result[field] = updated_list
            elif field == "mainPlotSteps" and isinstance(value, list):
                updated_list = json.loads(json.dumps(value))
                if updated_list:
                    desc = updated_list[0].get("description", "")
                    updated_list[0]["description"] = f"{desc} {tag}".strip()
                result[field] = updated_list
            elif field in ("mainCharacters", "monsters", "playerCharacters") and isinstance(
                value, list
            ):
                updated_list = json.loads(json.dumps(value))
                if updated_list:
                    desc = updated_list[0].get("description", "")
                    updated_list[0]["description"] = f"{desc} {tag}".strip()
                result[field] = updated_list
            elif field in ("rewardsList", "generatedMagicItems") and isinstance(value, list):
                updated_list = json.loads(json.dumps(value))
                if updated_list:
                    desc = updated_list[0].get("description", "")
                    updated_list[0]["description"] = f"{desc} <p><em>{tag}</em></p>".strip()
                result[field] = updated_list
            elif field in ("startingPointImage", "mapImagePrompt") and isinstance(value, dict):
                updated_img = json.loads(json.dumps(value))
                desc = updated_img.get("description", "")
                updated_img["description"] = f"{desc} {tag}".strip()
                result[field] = updated_img
            else:
                result[field] = value

        return result

    def _simulate_subsection(self, prompt: str) -> dict | None:
        """Parse an AI subsection prompt and return a visible mock PlotSubsection."""
        header_match = SUBSECTION_HEADER_RE.search(prompt)
        request_match = SUBSECTION_REQUEST_RE.search(prompt)
        if not header_match or not request_match:
            return None

        step_title = header_match.group(2).strip() or f"Step {header_match.group(1)}"
        user_request = request_match.group(1).strip()
        safe_request = html.escape(user_request)
        return {
            "title": f"{step_title} — Subsection (Mock AI)",
            "description": safe_request,
        }

    def _simulate_plot_entry_edit(self, prompt: str) -> dict | None:
        """Parse an AI plot step/subsection edit prompt and return a visible mock update."""
        title_match = CURRENT_TITLE_RE.search(prompt)
        desc_match = CURRENT_DESC_RE.search(prompt)
        request_match = PLOT_ENTRY_REQUEST_RE.search(prompt)
        if not request_match:
            return None

        current_title = title_match.group(1).strip() if title_match else "Updated Plot Entry"
        current_desc = desc_match.group(1).strip() if desc_match else ""
        safe_request = html.escape(request_match.group(1).strip())
        updated_title = (
            current_title
            if "(Mock AI Edit)" in current_title
            else f"{current_title} (Mock AI Edit)"
        )
        updated_desc = (
            f"{current_desc} [Mock AI Edit: {safe_request}]".strip()
            if current_desc
            else safe_request
        )
        return {
            "title": updated_title,
            "description": updated_desc,
        }

    def _simulate_edit(self, prompt):
        """Parse an edit prompt from CampaignGenerator and apply visible mock changes."""
        fields_match = EDIT_HEADER_RE.search(prompt)
        request_match = EDIT_REQUEST_RE.search(prompt)
        json_start = prompt.find("{")

        if not fields_match or not request_match or json_start == -1:
            return None

        try:
            campaign_data = json.loads(prompt[json_start:])
        except json.JSONDecodeError:
            return None

        target_fields = [f.strip() for f in fields_match.group(1).split(",") if f.strip()]
        user_request = request_match.group(1).strip()
        safe_request = html.escape(user_request)
        wants_new_image = any(kw in user_request.lower() for kw in IMAGE_CHANGE_KEYWORDS)

        if "setup" in target_fields:
            existing_setup = campaign_data.get("setup", "")
            campaign_data["setup"] = (
                f"{existing_setup} <em>[Mock Edit: {safe_request}]</em>".strip()
            )
        if "startingPointImage" in target_fields and isinstance(
            campaign_data.get("startingPointImage"), dict
        ):
            img = campaign_data["startingPointImage"]
            img["description"] = f"{img.get('description', '')} [Mock Edit: {safe_request}]".strip()
            if wants_new_image:
                img["prompt"] = f"{img.get('prompt', '')} — updated: {user_request}".strip()
        if "plotHooks" in target_fields and isinstance(campaign_data.get("plotHooks"), list):
            campaign_data["plotHooks"].insert(
                0,
                {
                    "title": "Updated Plot Hook (Mock Edit)",
                    "description": f"<p>{safe_request}</p>",
                },
            )
        if "mainPlotSteps" in target_fields and isinstance(
            campaign_data.get("mainPlotSteps"), list
        ):
            lowered_request = user_request.lower()
            if (
                campaign_data["mainPlotSteps"]
                and ("subsection" in lowered_request or "sub-section" in lowered_request)
            ):
                first_step = campaign_data["mainPlotSteps"][0]
                if not isinstance(first_step.get("subsections"), list):
                    first_step["subsections"] = []
                first_step["subsections"].append(
                    {
                        "title": "New Plot Subsection (Mock Edit)",
                        "description": safe_request,
                    }
                )
            else:
                campaign_data["mainPlotSteps"].insert(
                    0,
                    {
                        "title": "Updated Plot Step (Mock Edit)",
                        "description": safe_request,
                    },
                )
        if "generatedPlotTwists" in target_fields and isinstance(
            campaign_data.get("generatedPlotTwists"), list
        ):
            campaign_data["generatedPlotTwists"].insert(
                0,
                {
                    "title": "Updated Plot Twist (Mock Edit)",
                    "description": f"<p>{safe_request}</p>",
                },
            )
        if "mapImagePrompt" in target_fields and isinstance(
            campaign_data.get("mapImagePrompt"), dict
        ):
            img = campaign_data["mapImagePrompt"]
            img["description"] = f"{img.get('description', '')} [Mock Edit: {safe_request}]".strip()
            if wants_new_image:
                img["prompt"] = f"{img.get('prompt', '')} — updated: {user_request}".strip()
        if "mainCharacters" in target_fields and campaign_data.get("mainCharacters"):
            npc = campaign_data["mainCharacters"][0]
            npc["goal"] = f"{npc.get('goal', '')} [Mock Edit: {safe_request}]".strip()
            if wants_new_image and isinstance(npc.get("image"), dict):
                npc["image"]["prompt"] = (
                    f"{npc['image'].get('prompt', '')} — updated: {user_request}".strip()
                )
        if "monsters" in target_fields and campaign_data.get("monsters"):
            monster = campaign_data["monsters"][0]
            monster["description"] = (
                f"{monster.get('description', '')} [Mock Edit: {safe_request}]".strip()
            )
            if wants_new_image and isinstance(monster.get("image"), dict):
                monster["image"]["prompt"] = (
                    f"{monster['image'].get('prompt', '')} — updated: {user_request}".strip()
                )
        if "rewardsList" in target_fields and campaign_data.get("rewardsList"):
            reward = campaign_data["rewardsList"][0]
            reward["description"] = (
                f"{reward.get('description', '')} <p><em>[Mock Edit: {safe_request}]</em></p>"
            ).strip()
            if wants_new_image and isinstance(reward.get("image"), dict):
                reward["image"]["prompt"] = (
                    f"{reward['image'].get('prompt', '')} — updated: {user_request}".strip()
                )
        if "generatedMagicItems" in target_fields and campaign_data.get("generatedMagicItems"):
            item = campaign_data["generatedMagicItems"][0]
            item["description"] = (
                f"{item.get('description', '')} <p><em>[Mock Edit: {safe_request}]</em></p>"
            ).strip()
            if wants_new_image and isinstance(item.get("image"), dict):
                item["image"]["prompt"] = (
                    f"{item['image'].get('prompt', '')} — updated: {user_request}".strip()
                )
        if "playerCharacters" in target_fields and campaign_data.get("playerCharacters"):
            pc = campaign_data["playerCharacters"][0]
            pc["description"] = (
                f"{pc.get('description', '')} [Mock Edit: {safe_request}]".strip()
            )
            if wants_new_image and isinstance(pc.get("image"), dict):
                pc["image"]["prompt"] = (
                    f"{pc['image'].get('prompt', '')} — updated: {user_request}".strip()
                )

        return campaign_data

    def _simulate_autoplay_batch(self, prompt: str) -> dict:
        """Simulate a batch of session turns (roleplay, exploration, battle) offline."""
        camp_match = PLAY_DM_CAMPAIGN_RE.search(prompt)
        campaign_title = camp_match.group(1).strip() if camp_match else "the campaign"
        party_names = [m.group(1).strip() for m in AUTOPLAY_PARTY_MEMBER_RE.finditer(prompt)]
        is_final_batch = "THIS IS THE FINAL BATCH OF THE FINAL SESSION." in prompt

        slot_matches = list(AUTOPLAY_BATCH_SLOT_RE.finditer(prompt))
        turns: list[dict] = []
        epilogue = ""

        for idx, match in enumerate(slot_matches):
            sess_num = int(match.group(1))
            hour_num = int(match.group(2))
            sess_turn = int(match.group(3))
            overall_turn = int(match.group(4))
            total_turns = int(match.group(5))
            turn_type = match.group(6).strip().lower()
            hero_name = match.group(7).strip()
            step_title = match.group(8).strip()

            other_heroes = [n for n in party_names if n.lower() != hero_name.lower()]
            companions = []
            if other_heroes:
                ally = other_heroes[(overall_turn - 1) % len(other_heroes)]
                if turn_type == "roleplay":
                    companions.append(
                        {
                            "name": ally,
                            "text": f"leans in beside {hero_name} with a quiet warning: \"Watch their eyes — they know more than they admit.\"",
                        }
                    )
                elif turn_type == "battle":
                    companions.append(
                        {
                            "name": ally,
                            "text": f"holds the flank for {hero_name} and calls out an opening in the enemy's guard!",
                        }
                    )
                else:
                    companions.append(
                        {
                            "name": ally,
                            "text": f"raises a lantern higher to illuminate the markings {hero_name} just uncovered.",
                        }
                    )

            is_last_turn = is_final_batch and (idx == len(slot_matches) - 1)
            hp_changes: list[dict] = []

            if is_last_turn:
                epilogue = (
                    f"After {sess_num} unforgettable sessions of roleplay, discovery, and hard-fought "
                    f"battle in {campaign_title}, {hero_name} and their companions emerge triumphant. "
                    f"The realm breathes free once more, and bards already compose ballads of their deeds."
                )
                turns.append(
                    {
                        "chapterTitle": f"Climactic Battle: {step_title}",
                        "turnType": "battle",
                        "heroSpeaker": hero_name,
                        "heroAction": (
                            f"{hero_name} rallies the entire party for a decisive final assault to end the threat!"
                        ),
                        "dmNarration": (
                            f"Sparks and arcane thunder tear through the chamber as {hero_name} strikes true. "
                            f"The adversary's final ward shatters, breaking the dark hold over {campaign_title}.\n\n"
                            f"Exhausted yet unbroken, the heroes lower their weapons as dawn light spills across the battlefield."
                        ),
                        "companionMoments": companions,
                        "hpChanges": [],
                        "advanceToStepIndex": None,
                        "nextCheckLabel": "",
                        "nextCheckAbility": "None",
                        "nextCheckDc": 0,
                        "sceneImagePrompt": (
                            f"Triumphant fantasy battle climax in {campaign_title} with {hero_name} victorious at dawn."
                        ),
                        "campaignCompleted": True,
                        "epilogue": epilogue,
                    }
                )
                continue

            if turn_type == "battle":
                if overall_turn % 2 == 0:
                    hp_changes.append(
                        {"targetName": hero_name, "delta": -3, "reason": "Enemy counter-slash"}
                    )
                turns.append(
                    {
                        "chapterTitle": f"Skirmish at {step_title} (Hr {hour_num})",
                        "turnType": "battle",
                        "heroSpeaker": hero_name,
                        "heroAction": (
                            f"{hero_name} charges into the fray during {step_title}, pressing the tactical advantage with steel and spell."
                        ),
                        "dmNarration": (
                            f"Steel rings against dark armor as combat erupts in Session {sess_num}, Hour {hour_num}. "
                            f"{hero_name} weaves past a lunging foe and lands a fierce blow that forces the enemy line back.\n\n"
                            f"The clash echoes across the terrain while the party coordinates tightly to hold momentum."
                        ),
                        "companionMoments": companions,
                        "hpChanges": hp_changes,
                        "advanceToStepIndex": None,
                        "nextCheckLabel": "",
                        "nextCheckAbility": "None",
                        "nextCheckDc": 0,
                        "sceneImagePrompt": (
                            f"Dynamic D&D battle scene in {campaign_title} during {step_title} with {hero_name} in combat."
                        ),
                        "campaignCompleted": False,
                        "epilogue": "",
                    }
                )
            elif turn_type == "roleplay":
                turns.append(
                    {
                        "chapterTitle": f"Parley & Counsel: {step_title} (Hr {hour_num})",
                        "turnType": "roleplay",
                        "heroSpeaker": hero_name,
                        "heroAction": (
                            f"{hero_name} speaks earnestly with key locals and companions, weighing loyalties and uncovering hidden motives."
                        ),
                        "dmNarration": (
                            f"Over flickering candlelight in Session {sess_num}, Hour {hour_num}, {hero_name} guides "
                            f"a tense conversation that reveals fresh intrigue behind {step_title}. Voices drop to whispers "
                            f"as long-kept secrets surface.\n\n"
                            f"Shared conviction hardens the party's resolve before they step back into danger."
                        ),
                        "companionMoments": companions,
                        "hpChanges": [],
                        "advanceToStepIndex": None,
                        "nextCheckLabel": "",
                        "nextCheckAbility": "None",
                        "nextCheckDc": 0,
                        "sceneImagePrompt": (
                            f"Atmospheric D&D roleplay scene in {campaign_title} with {hero_name} speaking by torchlight."
                        ),
                        "campaignCompleted": False,
                        "epilogue": "",
                    }
                )
            else:
                turns.append(
                    {
                        "chapterTitle": f"Scouting {step_title} (Hr {hour_num})",
                        "turnType": "exploration",
                        "heroSpeaker": hero_name,
                        "heroAction": (
                            f"{hero_name} scouts the shadowed route through {step_title}, inspecting ancient clues and hazards."
                        ),
                        "dmNarration": (
                            f"During Session {sess_num}, Hour {hour_num}, {hero_name} spots subtle tracks and weathered "
                            f"runes marking the enemy's passage. Careful reconnaissance spares the party from a hidden snare.\n\n"
                            f"With a clearer view of the path ahead, the companions move deeper into the adventure."
                        ),
                        "companionMoments": companions,
                        "hpChanges": [],
                        "advanceToStepIndex": None,
                        "nextCheckLabel": "",
                        "nextCheckAbility": "None",
                        "nextCheckDc": 0,
                        "sceneImagePrompt": (
                            f"Moody D&D exploration scene in {campaign_title} as {hero_name} investigates ancient ruins."
                        ),
                        "campaignCompleted": False,
                        "epilogue": "",
                    }
                )

        return {"turns": turns, "epilogue": epilogue}

    def _simulate_autoplay_turn(self, prompt: str) -> dict:
        """Simulate a structured autonomous AI playthrough chapter offline."""
        hero_match = AUTOPLAY_HERO_RE.search(prompt)
        hero_name = hero_match.group(1).strip() if hero_match else "Adventurer"

        turn_match = AUTOPLAY_TURN_RE.search(prompt)
        turn_num = int(turn_match.group(1)) if turn_match else 1
        total_turns = int(turn_match.group(2)) if turn_match else 4

        camp_match = PLAY_DM_CAMPAIGN_RE.search(prompt)
        campaign_title = camp_match.group(1).strip() if camp_match else "the campaign"

        steps_match = AUTOPLAY_STEPS_RE.search(prompt)
        total_steps = int(steps_match.group(1)) if steps_match else 3

        party_names = [m.group(1).strip() for m in AUTOPLAY_PARTY_MEMBER_RE.finditer(prompt)]
        other_heroes = [n for n in party_names if n.lower() != hero_name.lower()]
        companion_moments = []
        if other_heroes:
            companion_moments.append(
                {
                    "name": other_heroes[0],
                    "text": f"flanks beside {hero_name}, keeping watch for hidden perils.",
                }
            )

        is_final = turn_num >= total_turns
        next_step = (
            min(total_steps - 1, int((turn_num / max(1, total_turns)) * total_steps))
            if total_steps > 0
            else None
        )

        if is_final:
            return {
                "chapterTitle": f"Chapter {turn_num}: The Final Reckoning",
                "heroSpeaker": hero_name,
                "heroAction": (
                    f"{hero_name} rallies the party and delivers the decisive blow to shatter the dark threat."
                ),
                "dmNarration": (
                    f"With steel flashing and arcane fire roaring across the chamber, {hero_name} breaks "
                    f"through the enemy's final defense. The shadowy force threatening {campaign_title} "
                    f"collapses in a blinding surge of dispersing mist.\n\n"
                    f"Silence settles over the battlefield as the heroes catch their breath, knowing the "
                    f"realm has been pulled back from the brink."
                ),
                "companionMoments": companion_moments,
                "hpChanges": [],
                "advanceToStepIndex": next_step,
                "nextCheckLabel": "",
                "nextCheckAbility": "None",
                "nextCheckDc": 0,
                "sceneImagePrompt": (
                    f"Triumphant fantasy battle finale in {campaign_title} with {hero_name} victorious "
                    f"as dark storm clouds break into golden dawn."
                ),
                "campaignCompleted": True,
                "epilogue": (
                    f"Following their triumph in {campaign_title}, {hero_name} and their steadfast companions "
                    f"return as celebrated saviors. Though scars remain from the ordeal, songs of their "
                    f"courage now echo across every tavern and citadel in the realm."
                ),
            }

        hp_changes = []
        if turn_num == 2:
            hp_changes.append(
                {"targetName": hero_name, "delta": -3, "reason": "Glancing trap dart"}
            )

        return {
            "chapterTitle": f"Chapter {turn_num}: Pressing Deeper into the Mystery",
            "heroSpeaker": hero_name,
            "heroAction": (
                f"{hero_name} scouts the shadowed passage and uncovers a crucial lead tied to {campaign_title}."
            ),
            "dmNarration": (
                f"Torchlight flickers across weathered stonework as {hero_name} leads the party forward. "
                f"Ancient markings and fresh tracks confirm the adversary passed this way only hours ago.\n\n"
                f"Pooling their keen instincts, the party deciphers the danger ahead and presses onward "
                f"toward the heart of the conflict."
            ),
            "companionMoments": companion_moments,
            "hpChanges": hp_changes,
            "advanceToStepIndex": next_step,
            "nextCheckLabel": "Perception Check" if turn_num % 2 == 1 else "Athletics Check",
            "nextCheckAbility": "Wis" if turn_num % 2 == 1 else "Str",
            "nextCheckDc": 12,
            "sceneImagePrompt": (
                f"Moody D&D fantasy scene in {campaign_title} as {hero_name} and party navigate "
                f"torchlit ruins during Chapter {turn_num}."
            ),
            "campaignCompleted": False,
            "epilogue": "",
        }

    def _simulate_play_dm_turn(self, prompt: str) -> dict:
        """Simulate a structured Dungeon Master response for offline play/testing."""
        player_match = PLAY_DM_PLAYER_RE.search(prompt)
        player_name = player_match.group(1).strip() if player_match else "Adventurer"

        campaign_match = PLAY_DM_CAMPAIGN_RE.search(prompt)
        campaign_title = campaign_match.group(1).strip() if campaign_match else "the campaign"

        comp_match = PLAY_DM_COMPANIONS_RE.search(prompt)
        raw_comps = comp_match.group(1).strip() if comp_match else ""
        companions = [
            c.strip()
            for c in raw_comps.split(",")
            if c.strip() and "none (" not in c.lower()
        ]
        companion_actions = []
        if companions:
            companion_actions.append(
                {
                    "name": companions[0],
                    "text": f"glances over at {player_name} and readies their gear. \"Lead the way — I've got your back.\"",
                }
            )

        action_match = PLAY_DM_ACTION_RE.search(prompt)
        if not action_match:
            return {
                "narration": (
                    f"A chill breeze sweeps across the threshold as {campaign_title} begins. "
                    f"You stand alongside your party, taking in the shadowed surroundings and the urgent whispers "
                    f"of trouble ahead. The path into the first step of the adventure lies open before you, {player_name}."
                ),
                "companionActions": companion_actions,
                "suggestedActions": [
                    "Survey the area closely for tracks or hidden clues",
                    "Speak with the nearest local to gather rumors",
                    "Press forward cautiously with weapon drawn",
                ],
                "requestedCheck": None,
                "hpChanges": [],
                "advanceToStepIndex": None,
                "triggerEncounterMonsters": [],
                "sceneImagePrompt": (
                    f"Wide fantasy illustration of {player_name} and their adventuring party standing "
                    f"at the misty threshold of {campaign_title}, dramatic twilight lighting, atmospheric "
                    f"shadows and torchlight along an ancient path."
                ),
            }

        latest_action = action_match.group(1).strip()
        lower_action = latest_action.lower()
        requested_check = None
        if any(word in lower_action for word in ("search", "inspect", "look", "survey", "investigate", "track")):
            requested_check = {
                "label": "Perception Check",
                "ability": "Wis",
                "dc": 12,
                "dice": "1d20",
                "reason": "Spot subtle clues hidden in the shadows.",
            }

        return {
            "narration": (
                f"You act decisively: {latest_action}. The scene shifts around you as dust settles "
                f"and faint signs of the coming danger reveal themselves. Your companions brace themselves "
                f"and wait to see how you press the advantage."
            ),
            "companionActions": companion_actions,
            "suggestedActions": [
                "Follow the newly discovered lead deeper into the area",
                "Coordinate a tactical plan with your companions",
                "Prepare for a potential ambush",
            ],
            "requestedCheck": requested_check,
            "hpChanges": [],
            "advanceToStepIndex": None,
            "triggerEncounterMonsters": [],
            "sceneImagePrompt": (
                f"Cinematic D&D fantasy scene in {campaign_title} as {player_name} acts: "
                f"{latest_action[:140]}. Dramatic lighting, party companions alert in the background, "
                f"rich environmental detail."
            ),
        }

    def _simulate_storyline_brainstorm(self, prompt: str) -> dict:
        """Simulate an interactive AI Story Architect turn offline."""
        msg_match = STORYLINE_DM_MSG_RE.search(prompt)
        user_msg = msg_match.group(1).strip() if msg_match else "a dark mystery"
        setting_match = STORYLINE_SETTING_RE.search(prompt)
        setting = setting_match.group(1).strip() if setting_match else "Forgotten Realms"
        draft_match = STORYLINE_CURRENT_DRAFT_RE.search(prompt)
        existing_draft = draft_match.group(1).strip() if draft_match else ""
        if existing_draft.lower() == "(none yet)":
            existing_draft = ""

        suggested_setting = None
        if any(word in user_msg.lower() for word in ("setting", "world", "city", "island", "airship", "underdark")):
            suggested_setting = f"{setting} — Frontier of {user_msg[:40].strip()}"

        if existing_draft:
            draft = (
                f"{existing_draft.rstrip('.')} — now reshaped to weave in {user_msg}. "
                f"As tensions escalate across {setting}, the heroes must uncover hidden clues, "
                f"forge uneasy alliances, and confront the rising threat before time runs out."
            )
        else:
            draft = (
                f"Set across {setting}, the party is drawn together by an urgent crisis centered around "
                f"{user_msg}. What begins as a localized disturbance quickly unravels into a deeper conspiracy "
                f"tied to an ancient rival faction and a looming deadline. To save the region, the heroes must "
                f"uncover hidden clues, forge uneasy alliances, and confront the mastermind before the final ritual succeeds."
            )
        return {
            "reply": (
                f"Love that direction! Weaving '{user_msg}' into {setting} gives the party immediate stakes "
                f"and room for memorable twists. I've updated the draft storyline below — would you like to "
                f"lean into a shadowy political villain, a ticking magical catastrophe, or a personal tie to the party?"
            ),
            "draftStoryLine": draft,
            "suggestedFollowUps": [
                "Make the villain a trusted local ally in disguise",
                "Add a ticking clock before a planar eclipse",
                "Keep the tone darker with gothic horror elements",
            ],
            "suggestedSetting": suggested_setting,
        }

    def _simulate_update_campaign_inputs(self, prompt: str) -> dict | None:
        """Simulate updating an existing campaign in place when starting inputs change."""
        json_start = prompt.find("{")
        if json_start == -1:
            return None
        try:
            campaign_data = json.loads(prompt[json_start:])
        except json.JSONDecodeError:
            return None
        if not isinstance(campaign_data, dict):
            return None

        setting_match = UPDATE_INPUT_SETTING_RE.search(prompt)
        if setting_match:
            campaign_data["setting"] = setting_match.group(1).strip()

        party_match = UPDATE_INPUT_PARTY_RE.search(prompt)
        if party_match:
            campaign_data["partySize"] = int(party_match.group(1))

        level_match = UPDATE_INPUT_LEVEL_RE.search(prompt)
        if level_match:
            new_level = int(level_match.group(1))
            campaign_data["characterLevel"] = new_level
            for pc in campaign_data.get("playerCharacters") or []:
                if isinstance(pc, dict):
                    pc["level"] = new_level

        story_match = UPDATE_INPUT_STORY_RE.search(prompt)
        if story_match:
            new_story = html.escape(story_match.group(1).strip())
            campaign_data["setup"] = f"<p>{new_story}</p>"

        sessions_match = UPDATE_INPUT_SESSIONS_RE.search(prompt)
        if sessions_match:
            target_sessions = max(1, int(sessions_match.group(1)))
            steps = campaign_data.get("mainPlotSteps")
            if isinstance(steps, list):
                if len(steps) > target_sessions:
                    del steps[target_sessions:]
                while len(steps) < target_sessions:
                    step_num = len(steps) + 1
                    steps.append(
                        {
                            "title": f"Session {step_num}: Escalating Threat",
                            "description": (
                                f"<p>The party confronts the next stage of the crisis in "
                                f"{html.escape(str(campaign_data.get('setting', 'the realm')))}.</p>"
                            ),
                            "subsections": [],
                        }
                    )

        return campaign_data

    def _simulate_image_edit_prompt(self, prompt: str) -> dict:
        """Simulate AI image prompt refinement for offline/debug image editing."""
        curr_match = IMAGE_EDIT_CURRENT_PROMPT_RE.search(prompt)
        req_match = IMAGE_EDIT_REQUEST_RE.search(prompt)
        subj_match = IMAGE_EDIT_SUBJECT_RE.search(prompt)
        curr_prompt = curr_match.group(1).strip() if curr_match else ""
        if curr_prompt == "(none)":
            curr_prompt = ""
        user_req = req_match.group(1).strip() if req_match else "enhanced lighting"
        subject = subj_match.group(1).strip() if subj_match else "Campaign scene"
        combined_prompt = (
            f"{curr_prompt} — edited with {user_req}" if curr_prompt else f"{subject}: {user_req}"
        )
        return {
            "prompt": combined_prompt,
            "description": f"{subject} ({user_req})",
        }
