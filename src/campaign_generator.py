"""this module creates campaigns using a prompt and AI"""

import copy
import json
import os
import re
import html
import base64
import logging
from pathlib import Path
from jinja2 import Environment, FileSystemLoader, select_autoescape
from pydantic import BaseModel, Field, ValidationError, create_model
from gemini_text_client import GeminiTextClient
from campaign import (
    CampaignSchema,
    Campaign,
    ConsistencyReport,
    PlayerCharacter,
    PlayerCharacterBatch,
    PlotSubsection,
)
from replicate_image_client import ReplicateImageClient
from mock_text_client import MockTextClient
from mock_image_client import MockImageClient
from runware_image_client import RunwareImageClient
from campaign_storage import resolve_images_for_pdf, resolve_seed_image_for_ai_edit
from character_spells import (
    enforce_character_creation_spells,
    enforce_party_creation_spells,
    format_character_creation_spell_rules_for_prompt,
)
from open5e_client import Open5eClient, get_open5e_client
from wizard_spells import format_wizard_spells_for_prompt
import campaign_generator as campaign_generator_utils


logger = logging.getLogger(__name__)


class CampaignGenerator:
    """this class creates campaigns using a prompt and AI"""

    base_path = Path(__file__).parent
    templates_path = (base_path / "templates").resolve()

    EDITABLE_SECTIONS = {
        "setup": {
            "template": "setup.html",
            "label": "1. Setup & Background",
            "fields": ("setting", "history", "atmosphere", "setup"),
        },
        "start": {
            "template": "starting_point.html",
            "label": "2. Starting Point",
            "fields": ("startingPointImage",),
        },
        "hooks": {
            "template": "plot_hooks.html",
            "label": "3. Plot Hooks",
            "fields": ("plotHooks",),
        },
        "mainplot": {
            "template": "main_plot.html",
            "label": "4. Main Plot Steps",
            "fields": ("mainPlotSteps",),
        },
        "twists": {
            "template": "plot_twists.html",
            "label": "5. Plot Twists",
            "fields": ("generatedPlotTwists",),
        },
        "regional_map": {
            "template": "regional_map.html",
            "label": "6. Regional Map",
            "fields": ("mapImagePrompt",),
        },
        "npcs": {
            "template": "npcs.html",
            "label": "7. Main Characters",
            "fields": ("mainCharacters",),
        },
        "monsters": {
            "template": "monsters.html",
            "label": "8. Monsters",
            "fields": ("monsters",),
        },
        "rewards": {
            "template": "rewards.html",
            "label": "9. Rewards",
            "fields": ("rewardsList",),
        },
        "magicItems": {
            "template": "magic_items.html",
            "label": "10. Magic Items",
            "fields": ("generatedMagicItems",),
        },
        "player_characters": {
            "template": "player_character_sheets.html",
            "label": "11. Player Character Sheets",
            "fields": ("playerCharacters",),
        },
    }

    def __init__(self, open5e_client: Open5eClient | None = None):
        self.campaign = Campaign()
        self.open5e_client = open5e_client or get_open5e_client()

        if "FLASK_DEBUG" in os.environ and os.environ["FLASK_DEBUG"] == "1":
            self.image_client = MockImageClient()
            self.text_client = MockTextClient()
        else:
            self.image_client = RunwareImageClient()
            self.text_client = GeminiTextClient()

        # Set up the Jinja2 environment to load templates from the current directory
        self.main_campaign_template = "main_campaign_template.html"
        self.campaign_prompt_template = "campaign_prompt.j2"

        self.env = Environment(
            loader=FileSystemLoader(
                self.templates_path
            ),  # Assuming templates are in src/templates
            autoescape=select_autoescape(["html", "js", "j2"]),
        )

        # Load the templates
        self.campaign_template = self.env.get_template(self.campaign_prompt_template)
        self.html_template = self.env.get_template(self.main_campaign_template)

    @classmethod
    def render_campaign_html(cls, campaign_json: dict) -> str:
        """Render full campaign HTML directly from saved campaign JSON without invoking AI clients."""
        env = Environment(
            loader=FileSystemLoader(cls.templates_path),
            autoescape=select_autoescape(["html", "js", "j2"]),
        )
        html_template = env.get_template("main_campaign_template.html")
        return html.unescape(html_template.render(campaign_json))

    @classmethod
    def render_campaign_pdf(
        cls,
        campaign_json: dict,
        fetch_remote_images: bool = True,
        campaigns_dir: Path | str | None = None,
    ) -> bytes:
        """Render campaign JSON to a styled PDF document using WeasyPrint."""
        import weasyprint

        render_payload = (
            resolve_images_for_pdf(campaign_json, campaigns_dir)
            if campaigns_dir is not None
            else campaign_json
        )
        env = Environment(
            loader=FileSystemLoader(cls.templates_path),
            autoescape=select_autoescape(["html", "js", "j2"]),
        )
        pdf_template = env.get_template("campaign_pdf_template.html")
        rendered_html = html.unescape(pdf_template.render(render_payload))

        allowed_protocols = (
            ("http", "https", "data", "file")
            if fetch_remote_images
            else ("data", "file")
        )
        url_fetcher = weasyprint.URLFetcher(
            timeout=5,
            allowed_protocols=allowed_protocols,
            fail_on_errors=False,
        )

        return weasyprint.HTML(
            string=rendered_html,
            base_url=str(cls.base_path / "web"),
            url_fetcher=url_fetcher,
        ).write_pdf()

    def generate_campaign(self, parameter_dict):
        """this method uses AI and templates to create a DnD Campaign in HTML format"""

        prompt_context = dict(parameter_dict)
        normalized_difficulty = _normalize_choice(
            parameter_dict.get("campaignDifficulty"),
            CAMPAIGN_DIFFICULTY_OPTIONS,
            DEFAULT_CAMPAIGN_DIFFICULTY,
        )
        normalized_pace = _normalize_campaign_pace(
            parameter_dict.get("campaignPace"),
            DEFAULT_CAMPAIGN_PACE,
        )
        prompt_context["campaignDifficulty"] = normalized_difficulty
        prompt_context["campaignDifficultyGuidance"] = CAMPAIGN_DIFFICULTY_GUIDANCE[
            normalized_difficulty
        ]
        prompt_context["campaignPace"] = normalized_pace
        prompt_context["campaignPaceGuidance"] = CAMPAIGN_PACE_GUIDANCE[normalized_pace]
        prompt_level = _parse_positive_int(
            parameter_dict.get("characterLevel"), fallback=1, maximum=20
        ) or 1
        prompt_context.setdefault(
            "open5eRulesReference",
            self.open5e_client.format_rules_guidance_for_campaign_prompt(prompt_level),
        )
        prompt_context.setdefault(
            "characterSpellRulesReference",
            format_character_creation_spell_rules_for_prompt(prompt_level),
        )
        prompt_context.setdefault(
            "wizardSpellsReference", format_wizard_spells_for_prompt(prompt_level)
        )

        # Render the template with the provided data
        prompt = self.campaign_template.render(prompt_context)
        clean_prompt = prompt.replace("\n", " ")

        campaign_json_string = self.text_client.generate_text(
            prompt=clean_prompt, schema=CampaignSchema.model_json_schema()
        )
        clean_campaign_json = string_to_json(campaign_json_string)

        target_party_size = _parse_positive_int(
            parameter_dict.get("partySize"),
            fallback=_parse_positive_int(clean_campaign_json.get("partySize")),
            maximum=10,
        )
        target_level = _parse_positive_int(
            parameter_dict.get("characterLevel"),
            fallback=_parse_positive_int(clean_campaign_json.get("characterLevel"), fallback=1),
            maximum=20,
        )
        if target_party_size is not None:
            clean_campaign_json["partySize"] = target_party_size
            self._ensure_party_character_sheets(
                clean_campaign_json,
                party_size=target_party_size,
                character_level=target_level,
            )
        if target_level is not None:
            clean_campaign_json["characterLevel"] = target_level

        enforce_party_creation_spells(
            clean_campaign_json.get("playerCharacters") or [],
            open5e_client=self.open5e_client,
        )

        clean_campaign_json["originalInputs"] = normalize_campaign_inputs(
            parameter_dict, fallback_campaign=clean_campaign_json
        )

        self.campaign.json = clean_campaign_json
        # print(self.gemini_client.generate_text())
        self.add_images_to_json(self.campaign.json)

        ## Create HTML from the campaign JSON
        self.campaign.html = html.unescape(
            self.html_template.render(self.campaign.json)
        )
        logger.debug("returning campaign")

        return self.campaign

    def update_campaign_from_inputs(
        self,
        campaign_json: dict,
        parameter_dict: dict,
    ) -> Campaign:
        """Update an existing campaign in place when its starting inputs are modified."""
        if not isinstance(campaign_json, dict):
            raise ValueError("Existing campaign data must be a JSON object.")
        if not isinstance(parameter_dict, dict) or not parameter_dict:
            raise ValueError("Updated campaign inputs are required.")

        previous_inputs = extract_campaign_inputs(campaign_json)
        new_inputs = normalize_campaign_inputs(
            parameter_dict, fallback_campaign=campaign_json
        )

        changed_lines: list[str] = []
        label_map = (
            ("campaignSetting", "Campaign Setting"),
            ("partySize", "Party Size"),
            ("characterLevel", "Character Level"),
            ("numberOfSessions", "Number of Sessions"),
            ("numberOfHoursPerSession", "Hours Per Session"),
            ("campaignDifficulty", "Campaign Difficulty"),
            ("campaignPace", "Campaign Pace"),
            ("storyLine", "Story Line"),
        )
        for key, label in label_map:
            if str(previous_inputs.get(key, "")).strip() != str(new_inputs.get(key, "")).strip():
                changed_lines.append(
                    f"- {label}: '{previous_inputs.get(key, '')}' -> '{new_inputs.get(key, '')}'"
                )

        changes_summary = (
            "\n".join(changed_lines)
            if changed_lines
            else "- Refresh and harmonize the campaign with the provided starting inputs."
        )

        existing_image_urls = self._collect_existing_image_urls(campaign_json)
        existing_step_media: dict[int, list] = {}
        for idx, step in enumerate(campaign_json.get("mainPlotSteps") or []):
            if isinstance(step, dict) and isinstance(step.get("media"), list) and step["media"]:
                existing_step_media[idx] = copy.deepcopy(step["media"])

        campaign_for_prompt = copy.deepcopy(campaign_json)
        campaign_for_prompt.pop("originalInputs", None)

        updated_level = _parse_positive_int(
            new_inputs.get("characterLevel"), fallback=1, maximum=20
        ) or 1
        open5e_guidance = self.open5e_client.format_rules_guidance_for_campaign_prompt(
            updated_level, include_live_samples=False
        )
        spell_creation_guidance = format_character_creation_spell_rules_for_prompt(
            updated_level
        )

        difficulty_guidance = CAMPAIGN_DIFFICULTY_GUIDANCE[
            new_inputs["campaignDifficulty"]
        ]
        pace_guidance = CAMPAIGN_PACE_GUIDANCE[new_inputs["campaignPace"]]

        prompt_with_instructions = (
            f"{UPDATE_CAMPAIGN_INPUTS_MARKER}\n"
            f"Revised starting inputs:\n"
            f"- Campaign Setting: {new_inputs['campaignSetting']}\n"
            f"- Party Size: {new_inputs['partySize']} players\n"
            f"- Character Level: {new_inputs['characterLevel']}\n"
            f"- Number of Sessions: {new_inputs['numberOfSessions']}\n"
            f"- Hours Per Session: {new_inputs['numberOfHoursPerSession']}\n"
            f"- Campaign Difficulty: {new_inputs['campaignDifficulty']} ({difficulty_guidance})\n"
            f"- Campaign Pace: {new_inputs['campaignPace']} turns per hour ({pace_guidance})\n"
            f"- Story Line: {new_inputs['storyLine']}\n\n"
            f"Changes from previous inputs:\n{changes_summary}\n\n"
            f"{open5e_guidance}\n\n"
            f"{spell_creation_guidance}\n\n"
            "Instructions:\n"
            "1. Evolve this existing campaign in place so it reflects the revised starting inputs "
            "while preserving existing continuity, subsections, NPCs, and character identity wherever they still fit.\n"
            f"2. Ensure `playerCharacters` contains exactly {new_inputs['partySize']} distinct "
            f"level-{new_inputs['characterLevel']} characters and `partySize` is {new_inputs['partySize']}.\n"
            f"3. Ensure `mainPlotSteps` fits {new_inputs['numberOfSessions']} session(s) of "
            f"{new_inputs['numberOfHoursPerSession']} hour(s) each.\n"
            "4. Preserve existing image 'prompt' and 'url' values unless a visual element actually changed.\n"
            "5. Respond ONLY with valid JSON matching the CampaignSchema. Text should be HTML.\n\n"
            f"{json.dumps(campaign_for_prompt)}"
        )

        updated_json_string = self.text_client.generate_text(
            prompt=prompt_with_instructions,
            schema=CampaignSchema.model_json_schema(),
        )
        updated_campaign = string_to_json(updated_json_string)

        # Preserve any user-added plot step media that the model did not include
        for idx, step in enumerate(updated_campaign.get("mainPlotSteps") or []):
            if isinstance(step, dict) and idx in existing_step_media:
                if not isinstance(step.get("media"), list) or not step["media"]:
                    step["media"] = existing_step_media[idx]

        target_party_size = new_inputs["partySize"]
        target_level = new_inputs["characterLevel"]
        updated_campaign["partySize"] = target_party_size
        updated_campaign["characterLevel"] = target_level
        self._ensure_party_character_sheets(
            updated_campaign,
            party_size=target_party_size,
            character_level=target_level,
        )
        enforce_party_creation_spells(
            updated_campaign.get("playerCharacters") or [],
            open5e_client=self.open5e_client,
        )

        self._sync_section_images(updated_campaign, existing_image_urls)
        updated_campaign["originalInputs"] = new_inputs

        self.campaign.json = updated_campaign
        self.campaign.html = html.unescape(
            self.html_template.render(self.campaign.json)
        )
        return self.campaign

    def _ensure_party_character_sheets(
        self,
        campaign_json: dict,
        party_size: int,
        character_level: int | None = None,
        max_refill_attempts: int | None = None,
    ) -> None:
        """Ensure campaign_json['playerCharacters'] has exactly party_size distinct character sheets."""
        existing = campaign_json.get("playerCharacters")
        if not isinstance(existing, list):
            existing = []
            campaign_json["playerCharacters"] = existing

        if len(existing) > party_size:
            del existing[party_size:]
            return

        level = (
            character_level
            if isinstance(character_level, int) and character_level >= 1
            else _parse_positive_int(campaign_json.get("characterLevel"), fallback=1, maximum=20)
        )
        attempts = max_refill_attempts if max_refill_attempts is not None else max(2, party_size)

        for _ in range(attempts):
            missing_count = party_size - len(existing)
            if missing_count <= 0:
                break

            existing_summary = [
                f"{pc.get('name', 'Unnamed')} ({pc.get('race', '')} {pc.get('characterClass', '')})".strip()
                for pc in existing
                if isinstance(pc, dict)
            ]
            spell_creation_rules = format_character_creation_spell_rules_for_prompt(level or 1)
            wizard_ref = format_wizard_spells_for_prompt(level or 1)
            refill_prompt = (
                f"Generate exactly {missing_count} additional distinct D&D 5e player character sheet(s) "
                f"at level {level} for this campaign so the full party has {party_size} players.\n"
                f"Campaign title: {campaign_json.get('title', '')}\n"
                f"Campaign setting: {campaign_json.get('setting', '')}\n"
                f"Campaign setup: {campaign_json.get('setup', '')}\n"
                f"Existing party members (do NOT duplicate these names or roles; pick complementary classes): "
                f"{json.dumps(existing_summary)}\n"
                "Each character MUST include complete stats, skills, attacks, spells (if spellcaster), "
                "equipment, features, proficiencies, money, personality traits, and a detailed portrait image prompt.\n"
                f"{spell_creation_rules}\n"
                f"For any Wizard character, choose spells only from this official list:\n{wizard_ref}\n"
                f"Respond ONLY with valid JSON matching the PlayerCharacterBatch schema containing "
                f"exactly {missing_count} item(s) in 'playerCharacters'."
            )
            batch_schema = PlayerCharacterBatch.model_json_schema()
            if "properties" in batch_schema and "playerCharacters" in batch_schema["properties"]:
                batch_schema["properties"]["playerCharacters"]["minItems"] = missing_count
                batch_schema["properties"]["playerCharacters"]["maxItems"] = missing_count

            raw_batch = self.text_client.generate_text(
                prompt=refill_prompt,
                schema=batch_schema,
            )
            parsed_batch = PlayerCharacterBatch.model_validate(string_to_json(raw_batch))
            generated_chars = [pc.model_dump() for pc in parsed_batch.playerCharacters]
            if not generated_chars:
                break
            enforce_party_creation_spells(
                generated_chars,
                open5e_client=self.open5e_client,
            )
            existing.extend(generated_chars[:missing_count])

    def sync_party_character_sheets(
        self,
        campaign_json: dict,
        target_party_size: int | None = None,
    ) -> str:
        """Generate any missing player character sheets to match partySize while preserving existing ones."""
        resolved_size = _parse_positive_int(
            target_party_size,
            fallback=_parse_positive_int(campaign_json.get("partySize")),
            maximum=10,
        )
        if resolved_size is None:
            raise ValueError("A valid partySize between 1 and 10 is required.")

        merged_campaign = copy.deepcopy(campaign_json)
        merged_campaign["partySize"] = resolved_size
        existing_image_urls = self._collect_existing_image_urls(campaign_json)

        level = _parse_positive_int(
            merged_campaign.get("characterLevel"), fallback=1, maximum=20
        )
        self._ensure_party_character_sheets(
            merged_campaign,
            party_size=resolved_size,
            character_level=level,
        )

        self._sync_section_images(
            {"playerCharacters": merged_campaign.get("playerCharacters", [])},
            existing_image_urls,
        )

        self.campaign.json = merged_campaign
        return self.render_section_html("player_characters", self.campaign.json)

    def add_images_to_json(self, dictionary):
        """This uses the promt in the json to create an image
        then add the image to the json
        """

        # get all the image prompts and create images from the json
        images_prompts = []
        self.collect_images_prompts(dictionary, images_prompts)
        image_dict = self.image_client.generate_images(images_prompts)

        # add the images to the json
        self.add_images(dictionary, image_dict)
        return image_dict

    def collect_images_prompts(self, dictionary, images_prompts):
        """get all the image prompts from the json"""

        for key, value in dictionary.items():
            if ("Image" in key or "image" in key) and isinstance(value, dict):
                prompt_text = value.get("prompt", "")
                if prompt_text:
                    images_prompts.append(
                        {"prompt": prompt_text, "context": str(dictionary)}
                    )
            elif key == "media" and isinstance(value, list):
                for item in value:
                    if isinstance(item, dict) and item.get("prompt") and not item.get("url"):
                        images_prompts.append(
                            {"prompt": item["prompt"], "context": str(dictionary)}
                        )
            elif isinstance(value, dict):
                self.collect_images_prompts(
                    dictionary=value, images_prompts=images_prompts
                )
            elif isinstance(value, list):
                for item in value:
                    if isinstance(item, dict):
                        self.collect_images_prompts(
                            dictionary=item, images_prompts=images_prompts
                        )

    def add_images(self, dictionary, image_dict):
        """add images to campaign  json"""

        for key, value in dictionary.items():
            if ("Image" in key or "image" in key) and isinstance(value, dict):
                prompt_text = value.get("prompt", "")
                if prompt_text not in image_dict:
                    logger.error(f"prompt {prompt_text} not in image_dict")
                    value["url"] = ""
                    continue
                value["url"] = image_dict[prompt_text]
            elif key == "media" and isinstance(value, list):
                for item in value:
                    if isinstance(item, dict) and item.get("prompt") and not item.get("url"):
                        prompt_text = item["prompt"]
                        if prompt_text in image_dict:
                            item["url"] = image_dict[prompt_text]
                        else:
                            logger.error(f"prompt {prompt_text} not in image_dict")
            elif isinstance(value, dict):
                self.add_images(dictionary=value, image_dict=image_dict)
            elif isinstance(value, list):
                for item in value:
                    if isinstance(item, dict):
                        self.add_images(dictionary=item, image_dict=image_dict)

    def _collect_existing_image_urls(self, dictionary, url_map=None):
        """Collect a map of prompt -> non-empty url for all existing image and media objects."""
        if url_map is None:
            url_map = {}

        for key, value in dictionary.items():
            if ("Image" in key or "image" in key) and isinstance(value, dict):
                prompt_text = value.get("prompt")
                url_text = value.get("url")
                if prompt_text and url_text:
                    url_map[prompt_text] = url_text
            elif key == "media" and isinstance(value, list):
                for item in value:
                    if isinstance(item, dict):
                        prompt_text = item.get("prompt")
                        url_text = item.get("url")
                        if prompt_text and url_text:
                            url_map[prompt_text] = url_text
            elif isinstance(value, dict):
                self._collect_existing_image_urls(value, url_map)
            elif isinstance(value, list):
                for item in value:
                    if isinstance(item, dict):
                        self._collect_existing_image_urls(item, url_map)

        return url_map

    def _sync_section_images(self, section_data, existing_image_urls):
        """Preserve unchanged image URLs and regenerate only new or modified image prompts."""
        prompts_to_generate = []
        seen_prompts = set()
        image_targets = []

        def inspect_image_obj(img_obj, context_node):
            prompt_text = img_obj.get("prompt", "")
            if prompt_text and prompt_text in existing_image_urls:
                img_obj["url"] = existing_image_urls[prompt_text]
            elif prompt_text:
                image_targets.append(img_obj)
                if prompt_text not in seen_prompts:
                    seen_prompts.add(prompt_text)
                    prompts_to_generate.append(
                        {"prompt": prompt_text, "context": str(context_node)}
                    )

        def inspect_node(node):
            for key, value in node.items():
                if ("Image" in key or "image" in key) and isinstance(value, dict):
                    inspect_image_obj(value, node)
                elif key == "media" and isinstance(value, list):
                    for item in value:
                        if isinstance(item, dict):
                            inspect_image_obj(item, node)
                elif isinstance(value, dict):
                    inspect_node(value)
                elif isinstance(value, list):
                    for item in value:
                        if isinstance(item, dict):
                            inspect_node(item)

        inspect_node(section_data)

        if prompts_to_generate:
            generated_urls = self.image_client.generate_images(prompts_to_generate)
            for target in image_targets:
                prompt_text = target.get("prompt", "")
                if prompt_text in generated_urls:
                    target["url"] = generated_urls[prompt_text]
                else:
                    logger.error(f"prompt {prompt_text} not in generated_urls")
                    target["url"] = ""

    def edit_campaign_text(self, prompt, element_id, campaign_json):
        """Generate updated content for an allowlisted section, preserving unrelated sections and unchanged images."""
        if element_id not in self.EDITABLE_SECTIONS:
            raise ValueError(f"Unsupported section ID: {element_id}")

        section_config = self.EDITABLE_SECTIONS[element_id]
        template_name = section_config["template"]
        owned_fields = section_config["fields"]

        existing_image_urls = self._collect_existing_image_urls(campaign_json)

        fields_list = ", ".join(owned_fields)
        prompt_with_instructions = (
            f"Update ONLY the following fields in this D&D campaign JSON: {fields_list}.\n"
            f"Apply this user edit request: {prompt}\n"
            "Keep all other fields unchanged. Preserve existing image 'prompt' and 'url' values "
            "unless the user explicitly requests visual changes or adds new entities/scenes that require new images.\n"
            "Respond ONLY with valid JSON matching the schema.\n"
            f"{json.dumps(campaign_json)}"
        )

        campaign_json_string = self.text_client.generate_text(
            prompt=prompt_with_instructions,
            schema=CampaignSchema.model_json_schema(),
        )
        edited_json = string_to_json(campaign_json_string)

        merged_campaign = copy.deepcopy(campaign_json)
        updated_section_slice = {}
        for field in owned_fields:
            if field in edited_json:
                merged_campaign[field] = edited_json[field]
                updated_section_slice[field] = merged_campaign[field]

        self._sync_section_images(updated_section_slice, existing_image_urls)

        self.campaign.json = merged_campaign

        section_template = self.env.get_template(template_name)
        section_html = html.unescape(section_template.render(self.campaign.json))

        return section_html

    def add_plot_subsection(
        self,
        step_index: int,
        campaign_json: dict,
        mode: str = "manual",
        title: str | None = None,
        description: str | None = None,
        prompt: str | None = None,
    ) -> str:
        """Add a subsection to a specific Main Plot Step (manually or via AI) and render main_plot.html."""
        if isinstance(step_index, bool) or not isinstance(step_index, int):
            raise ValueError("step_index must be an integer.")

        main_plot_steps = campaign_json.get("mainPlotSteps")
        if not isinstance(main_plot_steps, list) or not (0 <= step_index < len(main_plot_steps)):
            raise ValueError(f"Main Plot Step index out of range: {step_index}")

        if mode not in ("manual", "ai"):
            raise ValueError(f"Unsupported subsection mode: {mode}")

        merged_campaign = copy.deepcopy(campaign_json)
        target_step = merged_campaign["mainPlotSteps"][step_index]

        if mode == "manual":
            if not isinstance(title, str) or not title.strip():
                raise ValueError("Subsection title is required.")
            if not isinstance(description, str) or not description.strip():
                raise ValueError("Subsection description is required.")
            new_subsection = {
                "title": _escape_angle_brackets(title.strip()),
                "description": _escape_angle_brackets(description.strip()),
            }
        else:
            if not isinstance(prompt, str) or not prompt.strip():
                raise ValueError("Subsection AI prompt is required.")
            clean_prompt = prompt.strip()
            existing_subsections = target_step.get("subsections")
            if not isinstance(existing_subsections, list):
                existing_subsections = []

            ai_prompt = (
                f"Add a new subsection to Main Plot Step {step_index + 1} "
                f"(\"{target_step.get('title', '')}\") in this D&D campaign.\n"
                f"Campaign title: {merged_campaign.get('title', '')}\n"
                f"Campaign setting: {merged_campaign.get('setting', '')}\n"
                f"Step description: {target_step.get('description', '')}\n"
                f"Existing subsections: {json.dumps(existing_subsections)}\n"
                f"User subsection request: {clean_prompt}\n"
                "Respond ONLY with valid JSON matching the PlotSubsection schema "
                "with 'title' and 'description' fields."
            )
            ai_response = self.text_client.generate_text(
                prompt=ai_prompt,
                schema=PlotSubsection.model_json_schema(),
            )
            parsed_subsection = PlotSubsection.model_validate(string_to_json(ai_response))
            if not parsed_subsection.title.strip() or not parsed_subsection.description.strip():
                raise ValueError("AI generated an empty subsection.")
            new_subsection = {
                "title": parsed_subsection.title.strip(),
                "description": parsed_subsection.description.strip(),
            }

        subsections = target_step.get("subsections")
        if not isinstance(subsections, list):
            subsections = []
            target_step["subsections"] = subsections
        subsections.append(new_subsection)

        self.campaign.json = merged_campaign
        section_template = self.env.get_template(self.EDITABLE_SECTIONS["mainplot"]["template"])
        section_html = html.unescape(section_template.render(self.campaign.json))

        return section_html

    def edit_plot_entry(
        self,
        step_index: int,
        campaign_json: dict,
        subsection_index: int | None = None,
        mode: str = "manual",
        title: str | None = None,
        description: str | None = None,
        prompt: str | None = None,
    ) -> str:
        """Edit an individual Main Plot Step or one of its subsections (manual or AI) and render main_plot.html."""
        if isinstance(step_index, bool) or not isinstance(step_index, int):
            raise ValueError("step_index must be an integer.")

        main_plot_steps = campaign_json.get("mainPlotSteps")
        if not isinstance(main_plot_steps, list) or not (0 <= step_index < len(main_plot_steps)):
            raise ValueError(f"Main Plot Step index out of range: {step_index}")

        if mode not in ("manual", "ai"):
            raise ValueError(f"Unsupported edit mode: {mode}")

        merged_campaign = copy.deepcopy(campaign_json)
        target_step = merged_campaign["mainPlotSteps"][step_index]

        if subsection_index is not None:
            if isinstance(subsection_index, bool) or not isinstance(subsection_index, int):
                raise ValueError("subsection_index must be an integer.")
            subsections = target_step.get("subsections")
            if not isinstance(subsections, list) or not (0 <= subsection_index < len(subsections)):
                raise ValueError(f"Subsection index out of range: {subsection_index}")
            target_entry = subsections[subsection_index]
        else:
            target_entry = target_step

        if mode == "manual":
            if not isinstance(title, str) or not title.strip():
                raise ValueError("Title is required.")
            if not isinstance(description, str) or not description.strip():
                raise ValueError("Description is required.")
            updated_title = _escape_angle_brackets(title.strip())
            updated_description = _escape_angle_brackets(description.strip())
        else:
            if not isinstance(prompt, str) or not prompt.strip():
                raise ValueError("AI edit prompt is required.")
            clean_prompt = prompt.strip()
            if subsection_index is None:
                ai_prompt = (
                    f"Edit Main Plot Step {step_index + 1} "
                    f"(\"{target_step.get('title', '')}\") in this D&D campaign.\n"
                    f"Campaign title: {merged_campaign.get('title', '')}\n"
                    f"Campaign setting: {merged_campaign.get('setting', '')}\n"
                    f"Current title: {target_step.get('title', '')}\n"
                    f"Current description: {target_step.get('description', '')}\n"
                    f"User edit request: {clean_prompt}\n"
                    "Respond ONLY with valid JSON containing updated 'title' and 'description' fields."
                )
            else:
                ai_prompt = (
                    f"Edit Subsection {subsection_index + 1} "
                    f"(\"{target_entry.get('title', '')}\") of Main Plot Step {step_index + 1} "
                    f"(\"{target_step.get('title', '')}\") in this D&D campaign.\n"
                    f"Campaign title: {merged_campaign.get('title', '')}\n"
                    f"Campaign setting: {merged_campaign.get('setting', '')}\n"
                    f"Parent step description: {target_step.get('description', '')}\n"
                    f"Current title: {target_entry.get('title', '')}\n"
                    f"Current description: {target_entry.get('description', '')}\n"
                    f"User edit request: {clean_prompt}\n"
                    "Respond ONLY with valid JSON containing updated 'title' and 'description' fields."
                )

            ai_response = self.text_client.generate_text(
                prompt=ai_prompt,
                schema=PlotSubsection.model_json_schema(),
            )
            parsed_entry = PlotSubsection.model_validate(string_to_json(ai_response))
            if not parsed_entry.title.strip() or not parsed_entry.description.strip():
                raise ValueError("AI generated an empty update.")
            updated_title = parsed_entry.title.strip()
            updated_description = parsed_entry.description.strip()

        target_entry["title"] = updated_title
        target_entry["description"] = updated_description

        self.campaign.json = merged_campaign
        section_template = self.env.get_template(self.EDITABLE_SECTIONS["mainplot"]["template"])
        section_html = html.unescape(section_template.render(self.campaign.json))

        return section_html

    def add_plot_media(
        self,
        step_index: int,
        campaign_json: dict,
        kind: str = "image",
        mode: str = "ai",
        title: str | None = None,
        description: str | None = None,
        prompt: str | None = None,
        url: str | None = None,
    ) -> str:
        """Add a scene image or battle/location map to a Main Plot Step (AI-generated or URL)."""
        if isinstance(step_index, bool) or not isinstance(step_index, int):
            raise ValueError("step_index must be an integer.")

        main_plot_steps = campaign_json.get("mainPlotSteps")
        if not isinstance(main_plot_steps, list) or not (0 <= step_index < len(main_plot_steps)):
            raise ValueError(f"Main Plot Step index out of range: {step_index}")

        if kind not in ("image", "map"):
            raise ValueError(f"Unsupported media kind: {kind}. Expected 'image' or 'map'.")

        if mode not in ("ai", "url"):
            raise ValueError(f"Unsupported media mode: {mode}. Expected 'ai' or 'url'.")

        merged_campaign = copy.deepcopy(campaign_json)
        target_step = merged_campaign["mainPlotSteps"][step_index]

        clean_title = _escape_angle_brackets(title.strip()) if isinstance(title, str) and title.strip() else ""
        clean_desc = (
            _escape_angle_brackets(description.strip())
            if isinstance(description, str) and description.strip()
            else ""
        )

        if mode == "url":
            if not isinstance(url, str) or not url.strip():
                raise ValueError("Image URL is required.")
            clean_url = url.strip()
            if not _is_safe_media_url(clean_url):
                raise ValueError("Image URL must start with http://, https://, or /.")
            media_entry = {
                "kind": kind,
                "title": clean_title or ("Battle Map" if kind == "map" else "Scene Image"),
                "url": clean_url,
                "description": clean_desc,
                "prompt": prompt.strip() if isinstance(prompt, str) else "",
            }
        else:
            if not isinstance(prompt, str) or not prompt.strip():
                raise ValueError("An image or map prompt is required.")
            user_prompt = prompt.strip()
            if kind == "map":
                gen_prompt = (
                    "Dungeons and Dragons top-down battle map, parchment grid overlay, "
                    f"detailed cartography: {user_prompt}"
                )
            else:
                gen_prompt = f"Dungeons and Dragons fantasy scene illustration: {user_prompt}"

            concise_context = (
                f"Campaign: {merged_campaign.get('title', '')}; "
                f"Setting: {merged_campaign.get('setting', '')}; "
                f"Plot Step: {target_step.get('title', '')}"
            )
            generated = self.image_client.generate_images(
                [{"prompt": gen_prompt, "context": concise_context}]
            )
            generated_url = generated.get(gen_prompt, "")
            if not generated_url:
                raise ValueError("Image service did not return a URL for the generated media.")

            media_entry = {
                "kind": kind,
                "title": clean_title or ("Battle Map" if kind == "map" else "Scene Image"),
                "url": generated_url,
                "description": clean_desc or _escape_angle_brackets(user_prompt),
                "prompt": gen_prompt,
            }

        media_list = target_step.get("media")
        if not isinstance(media_list, list):
            media_list = []
            target_step["media"] = media_list
        media_list.append(media_entry)

        self.campaign.json = merged_campaign
        return self.render_section_html("mainplot", self.campaign.json)

    @classmethod
    def remove_plot_media(
        cls,
        step_index: int,
        media_index: int,
        campaign_json: dict,
    ) -> tuple[dict, str]:
        """Remove a map or image from a Main Plot Step without invoking AI clients."""
        if isinstance(step_index, bool) or not isinstance(step_index, int):
            raise ValueError("step_index must be an integer.")
        if isinstance(media_index, bool) or not isinstance(media_index, int):
            raise ValueError("media_index must be an integer.")

        main_plot_steps = campaign_json.get("mainPlotSteps")
        if not isinstance(main_plot_steps, list) or not (0 <= step_index < len(main_plot_steps)):
            raise ValueError(f"Main Plot Step index out of range: {step_index}")

        merged_campaign = copy.deepcopy(campaign_json)
        media_list = merged_campaign["mainPlotSteps"][step_index].get("media")
        if not isinstance(media_list, list) or not (0 <= media_index < len(media_list)):
            raise ValueError(f"Media index out of range: {media_index}")

        media_list.pop(media_index)
        section_html = cls.render_section_html("mainplot", merged_campaign)
        return merged_campaign, section_html

    @classmethod
    def _build_partial_campaign_model(cls, target_fields: list[str]):
        """Build a dynamic Pydantic model containing only the targeted CampaignSchema fields."""
        field_definitions = {}
        for field_name in target_fields:
            if field_name in CampaignSchema.model_fields:
                field_info = CampaignSchema.model_fields[field_name]
                field_definitions[field_name] = (field_info.annotation, ...)
        return create_model("RectifiedCampaignSections", **field_definitions)

    @classmethod
    def _build_partial_campaign_schema(cls, target_fields: list[str]) -> dict:
        """Build a compact JSON schema containing only the targeted CampaignSchema fields."""
        return cls._build_partial_campaign_model(target_fields).model_json_schema()

    @classmethod
    def get_section_data(cls, element_id: str, campaign_json: dict) -> dict:
        """Return the owned field values for a canonical editable section."""
        if element_id not in cls.EDITABLE_SECTIONS:
            raise ValueError(f"Unsupported section ID: {element_id}")
        section_cfg = cls.EDITABLE_SECTIONS[element_id]
        data = {}
        for field_name in section_cfg["fields"]:
            if field_name in campaign_json:
                data[field_name] = copy.deepcopy(campaign_json[field_name])
        return {
            "elementID": element_id,
            "label": section_cfg["label"],
            "fields": list(section_cfg["fields"]),
            "data": data,
        }

    @classmethod
    def render_section_html(cls, element_id: str, campaign_json: dict) -> str:
        """Render a single canonical editable section template without initializing AI clients."""
        if element_id not in cls.EDITABLE_SECTIONS:
            raise ValueError(f"Unsupported section ID: {element_id}")
        env = Environment(
            loader=FileSystemLoader(cls.templates_path),
            autoescape=select_autoescape(["html", "js", "j2"]),
        )
        section_template = env.get_template(cls.EDITABLE_SECTIONS[element_id]["template"])
        return html.unescape(section_template.render(campaign_json))

    @classmethod
    def apply_manual_section_edit(
        cls,
        element_id: str,
        section_data: dict,
        campaign_json: dict,
    ) -> tuple[dict, str]:
        """Validate and merge manually edited section data into campaign JSON without AI calls."""
        if element_id not in cls.EDITABLE_SECTIONS:
            raise ValueError(f"Unsupported section ID: {element_id}")
        if not isinstance(section_data, dict):
            raise ValueError("Section data must be a JSON object.")

        owned_fields = list(cls.EDITABLE_SECTIONS[element_id]["fields"])
        sanitized_payload = {
            field_name: _strip_script_tags(section_data[field_name])
            for field_name in owned_fields
            if field_name in section_data
        }
        missing = [f for f in owned_fields if f not in sanitized_payload]
        if missing:
            raise ValueError(f"Missing required section field(s): {', '.join(missing)}")

        partial_model = cls._build_partial_campaign_model(owned_fields)
        try:
            validated = partial_model.model_validate(sanitized_payload).model_dump()
        except ValidationError as exc:
            first_error = exc.errors()[0]
            loc = ".".join(str(part) for part in first_error.get("loc", []))
            msg = first_error.get("msg", "Invalid value")
            raise ValueError(f"Invalid value for '{loc}': {msg}") from exc

        merged_campaign = copy.deepcopy(campaign_json)
        for field_name in owned_fields:
            merged_campaign[field_name] = validated[field_name]

        section_html = cls.render_section_html(element_id, merged_campaign)
        return merged_campaign, section_html

    def save_manual_section_edit(
        self,
        element_id: str,
        section_data: dict,
        campaign_json: dict,
        regenerate_images: bool = False,
    ) -> str:
        """Apply manual edits to any allowlisted section, optionally regenerating changed images."""
        existing_image_urls = self._collect_existing_image_urls(campaign_json)
        merged_campaign, section_html = self.apply_manual_section_edit(
            element_id=element_id,
            section_data=section_data,
            campaign_json=campaign_json,
        )

        if regenerate_images:
            owned_fields = self.EDITABLE_SECTIONS[element_id]["fields"]
            updated_slice = {
                field_name: merged_campaign[field_name]
                for field_name in owned_fields
                if field_name in merged_campaign
            }
            self._sync_section_images(updated_slice, existing_image_urls)
            section_html = self.render_section_html(element_id, merged_campaign)

        self.campaign.json = merged_campaign
        return section_html

    @classmethod
    def get_player_character_data(
        cls,
        character_index: int,
        campaign_json: dict,
    ) -> dict:
        """Return a deep copy of a single PlayerCharacter by index."""
        if isinstance(character_index, bool) or not isinstance(character_index, int):
            raise ValueError("character_index must be an integer.")

        characters = campaign_json.get("playerCharacters")
        if not isinstance(characters, list) or not (0 <= character_index < len(characters)):
            raise ValueError(f"Player character index out of range: {character_index}")

        return {
            "characterIndex": character_index,
            "character": copy.deepcopy(characters[character_index]),
        }

    @classmethod
    def apply_manual_player_character_edit(
        cls,
        character_index: int,
        character_data: dict,
        campaign_json: dict,
    ) -> tuple[dict, str]:
        """Validate and update a single PlayerCharacter manually without invoking AI clients."""
        if isinstance(character_index, bool) or not isinstance(character_index, int):
            raise ValueError("character_index must be an integer.")
        if not isinstance(character_data, dict):
            raise ValueError("Character data must be a JSON object.")

        characters = campaign_json.get("playerCharacters")
        if not isinstance(characters, list) or not (0 <= character_index < len(characters)):
            raise ValueError(f"Player character index out of range: {character_index}")

        sanitized = _strip_script_tags(character_data)
        try:
            validated_pc = PlayerCharacter.model_validate(sanitized).model_dump()
        except ValidationError as exc:
            first_error = exc.errors()[0]
            loc = ".".join(str(part) for part in first_error.get("loc", []))
            msg = first_error.get("msg", "Invalid value")
            raise ValueError(f"Invalid value for '{loc}': {msg}") from exc

        merged_campaign = copy.deepcopy(campaign_json)
        merged_campaign["playerCharacters"][character_index] = validated_pc
        section_html = cls.render_section_html("player_characters", merged_campaign)
        return merged_campaign, section_html

    def edit_player_character(
        self,
        character_index: int,
        campaign_json: dict,
        mode: str = "manual",
        character_data: dict | None = None,
        prompt: str | None = None,
        regenerate_image: bool = False,
    ) -> str:
        """Edit an individual PlayerCharacter (manual or AI) while leaving other party members untouched."""
        if isinstance(character_index, bool) or not isinstance(character_index, int):
            raise ValueError("character_index must be an integer.")

        characters = campaign_json.get("playerCharacters")
        if not isinstance(characters, list) or not (0 <= character_index < len(characters)):
            raise ValueError(f"Player character index out of range: {character_index}")

        if mode not in ("manual", "ai"):
            raise ValueError(f"Unsupported edit mode: {mode}. Expected 'manual' or 'ai'.")

        existing_image_urls = self._collect_existing_image_urls(campaign_json)

        if mode == "manual":
            merged_campaign, section_html = self.apply_manual_player_character_edit(
                character_index=character_index,
                character_data=character_data,
                campaign_json=campaign_json,
            )
            if regenerate_image:
                self._sync_section_images(
                    {"playerCharacter": merged_campaign["playerCharacters"][character_index]},
                    existing_image_urls,
                )
                section_html = self.render_section_html("player_characters", merged_campaign)
            self.campaign.json = merged_campaign
            return section_html

        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("AI edit prompt is required.")

        target_pc = characters[character_index]
        other_members = [
            f"{pc.get('name', 'Unnamed')} ({pc.get('characterClass', '')})"
            for idx, pc in enumerate(characters)
            if idx != character_index and isinstance(pc, dict)
        ]
        target_class_raw = str(target_pc.get("characterClass") or "")
        pc_level = _parse_positive_int(target_pc.get("level"), fallback=1, maximum=20) or 1
        class_spell_guidance = format_character_creation_spell_rules_for_prompt(
            pc_level,
            character_class=target_class_raw or None,
            stats=target_pc.get("stats") if isinstance(target_pc.get("stats"), dict) else None,
        )
        wizard_spell_guidance = ""
        if "wizard" in target_class_raw.lower() or "wizard" in prompt.lower():
            wizard_spell_guidance = (
                f"Official Wizard spells reference (use only legal Wizard spells for this character's level):\n"
                f"{format_wizard_spells_for_prompt(pc_level)}\n"
            )
        ai_prompt = (
            f"Edit Player Character {character_index + 1} "
            f"(\"{target_pc.get('name', '')}\") in this D&D 5e campaign.\n"
            f"Campaign title: {campaign_json.get('title', '')}\n"
            f"Campaign setting: {campaign_json.get('setting', '')}\n"
            f"Other party members (do NOT duplicate their names): {json.dumps(other_members)}\n"
            f"User character edit request: {prompt.strip()}\n"
            "Follow official D&D 5e rules and stats from Open5e (https://open5e.com/) for ability modifiers, "
            "proficiency bonus, armor class, hit points, and spell slots.\n"
            f"{class_spell_guidance}\n"
            f"{wizard_spell_guidance}"
            "Preserve the character's existing image 'prompt' and 'url' unless the user explicitly "
            "requests a visual/portrait change.\n"
            "Respond ONLY with valid JSON matching the PlayerCharacter schema.\n"
            f"{json.dumps(target_pc)}"
        )
        raw_response = self.text_client.generate_text(
            prompt=ai_prompt,
            schema=PlayerCharacter.model_json_schema(),
        )
        updated_pc = PlayerCharacter.model_validate(string_to_json(raw_response)).model_dump()
        enforce_character_creation_spells(updated_pc, open5e_client=self.open5e_client)

        merged_campaign = copy.deepcopy(campaign_json)
        merged_campaign["playerCharacters"][character_index] = updated_pc
        self._sync_section_images(
            {"playerCharacter": merged_campaign["playerCharacters"][character_index]},
            existing_image_urls,
        )

        self.campaign.json = merged_campaign
        return self.render_section_html("player_characters", self.campaign.json)

    def analyze_story_inconsistencies(
        self,
        campaign_json: dict,
        focus_note: str | None = None,
    ) -> dict:
        """Scan the campaign JSON across all sections and return a structured consistency report."""
        section_directory = ", ".join(
            f"{sec_id} ({cfg['label']})" for sec_id, cfg in self.EDITABLE_SECTIONS.items()
        )
        focus_line = (
            f"DM focus note (recent edits or areas to pay special attention to): {focus_note.strip()}\n"
            if isinstance(focus_note, str) and focus_note.strip()
            else ""
        )
        analysis_prompt = (
            "Analyze this D&D campaign JSON for story inconsistencies, contradictions, "
            "mismatched character/monster/location names, dangling plot hooks, conflicting "
            "timelines, or rewards/items/twists that no longer align with edited sections.\n"
            f"Valid canonical section IDs: {section_directory}.\n"
            f"{focus_line}"
            "If the campaign is internally consistent, return an empty 'inconsistencies' list "
            "and a brief confirmation in 'summary'.\n"
            "For every real inconsistency found, use ONLY the canonical section IDs listed above "
            "in 'affectedSections' (naming the sections that should be updated to match the "
            "edited/authoritative story).\n"
            "Respond ONLY with valid JSON matching the ConsistencyReport schema.\n"
            f"{json.dumps(campaign_json)}"
        )

        raw_response = self.text_client.generate_text(
            prompt=analysis_prompt,
            schema=ConsistencyReport.model_json_schema(),
        )
        report = ConsistencyReport.model_validate(string_to_json(raw_response))

        normalized_items = []
        for idx, item in enumerate(report.inconsistencies, start=1):
            valid_sections = []
            for sec_id in item.affectedSections:
                if sec_id in self.EDITABLE_SECTIONS and sec_id not in valid_sections:
                    valid_sections.append(sec_id)
            if not valid_sections:
                continue
            normalized_items.append(
                {
                    "id": item.id.strip() or f"inc_{idx}",
                    "severity": item.severity,
                    "title": item.title.strip(),
                    "description": item.description.strip(),
                    "affectedSections": valid_sections,
                    "affectedSectionLabels": [
                        self.EDITABLE_SECTIONS[sec_id]["label"] for sec_id in valid_sections
                    ],
                    "suggestedFix": item.suggestedFix.strip(),
                }
            )

        summary = report.summary.strip() or (
            f"Found {len(normalized_items)} potential story inconsistency item(s)."
            if normalized_items
            else "No story inconsistencies found across the campaign."
        )
        return {
            "summary": summary,
            "inconsistencies": normalized_items,
        }

    def rectify_story_inconsistencies(
        self,
        campaign_json: dict,
        inconsistencies: list[dict],
        guidance: str | None = None,
    ) -> dict:
        """Reconcile selected story inconsistencies across affected sections and return updated HTML."""
        if not isinstance(inconsistencies, list) or not inconsistencies:
            raise ValueError("At least one inconsistency must be selected to rectify.")

        target_section_ids: list[str] = []
        sanitized_issues: list[dict] = []
        for item in inconsistencies:
            if not isinstance(item, dict):
                continue
            raw_sections = item.get("affectedSections", [])
            valid_sections = [
                sec_id
                for sec_id in raw_sections
                if isinstance(sec_id, str) and sec_id in self.EDITABLE_SECTIONS
            ]
            if not valid_sections:
                continue
            for sec_id in valid_sections:
                if sec_id not in target_section_ids:
                    target_section_ids.append(sec_id)
            sanitized_issues.append(
                {
                    "title": str(item.get("title", "")).strip(),
                    "description": str(item.get("description", "")).strip(),
                    "affectedSections": valid_sections,
                    "suggestedFix": str(item.get("suggestedFix", "")).strip(),
                }
            )

        if not target_section_ids or not sanitized_issues:
            raise ValueError("Selected inconsistencies do not reference any valid campaign sections.")

        target_fields: list[str] = []
        for sec_id in target_section_ids:
            for field_name in self.EDITABLE_SECTIONS[sec_id]["fields"]:
                if field_name not in target_fields:
                    target_fields.append(field_name)

        existing_image_urls = self._collect_existing_image_urls(campaign_json)
        fields_list = ", ".join(target_fields)
        guidance_line = (
            f"Additional DM guidance: {guidance.strip()}\n"
            if isinstance(guidance, str) and guidance.strip()
            else ""
        )
        rectify_prompt = (
            f"Rectify the following story inconsistencies in this D&D campaign JSON by updating "
            f"ONLY these fields: {fields_list}.\n"
            f"Inconsistencies to resolve:\n{json.dumps(sanitized_issues)}\n"
            f"{guidance_line}"
            "Keep the rest of the story intact and preserve existing image 'prompt' and 'url' "
            "values unless a visual change is explicitly required to fix an inconsistency.\n"
            "Respond ONLY with valid JSON matching the schema.\n"
            f"{json.dumps(campaign_json)}"
        )

        partial_schema = self._build_partial_campaign_schema(target_fields)
        raw_response = self.text_client.generate_text(
            prompt=rectify_prompt,
            schema=partial_schema,
        )
        rectified_json = string_to_json(raw_response)

        merged_campaign = copy.deepcopy(campaign_json)
        updated_slice = {}
        for field_name in target_fields:
            if field_name in rectified_json:
                merged_campaign[field_name] = rectified_json[field_name]
                updated_slice[field_name] = merged_campaign[field_name]

        self._sync_section_images(updated_slice, existing_image_urls)
        self.campaign.json = merged_campaign

        updated_sections: dict[str, str] = {}
        for sec_id in target_section_ids:
            section_template = self.env.get_template(self.EDITABLE_SECTIONS[sec_id]["template"])
            updated_sections[sec_id] = html.unescape(section_template.render(self.campaign.json))

        labels = [self.EDITABLE_SECTIONS[sec_id]["label"] for sec_id in target_section_ids]
        summary = (
            f"Rectified {len(sanitized_issues)} inconsistency item(s) across "
            f"{len(target_section_ids)} section(s): {', '.join(labels)}."
        )
        return {
            "summary": summary,
            "updatedSections": updated_sections,
            "updatedSectionIds": target_section_ids,
            "updatedSectionLabels": labels,
        }

    def edit_campaign_image(
        self,
        campaign_json: dict,
        target_type: str,
        instruction: str,
        mode: str = "edit",
        strength: float = 0.65,
        item_index: int | None = None,
        step_index: int | None = None,
        media_index: int | None = None,
        aspect_ratio: str = "auto",
        campaigns_dir: Path | str | None = None,
    ) -> dict:
        """Use AI to refine a campaign image's prompt and generate an edited/regenerated image."""
        if not isinstance(campaign_json, dict):
            raise ValueError("Campaign data must be a JSON object.")
        if not isinstance(instruction, str) or not instruction.strip():
            raise ValueError("Please describe how you want the AI to edit this image.")
        if mode not in ("edit", "regenerate"):
            raise ValueError(f"Unsupported image edit mode: {mode}")

        normalized_aspect = (aspect_ratio or "auto").strip().lower()
        if normalized_aspect not in ("auto", "square", "landscape", "panoramic", "portrait"):
            raise ValueError(f"Unsupported aspect ratio: {aspect_ratio}")

        cleaned_instruction = instruction.strip()
        clamped_strength = max(0.25, min(0.95, float(strength)))
        merged = copy.deepcopy(campaign_json)

        section_id, target_dict, entity_label = self._resolve_image_target(
            merged,
            target_type=target_type,
            item_index=item_index,
            step_index=step_index,
            media_index=media_index,
        )

        current_url = str(target_dict.get("url") or "").strip()
        current_prompt = str(target_dict.get("prompt") or target_dict.get("description") or "").strip()
        current_description = str(target_dict.get("description") or "").strip()

        refine_prompt = (
            f"{IMAGE_EDIT_PROMPT_MARKER}\n"
            f"Campaign Title: {merged.get('title', '')}\n"
            f"Campaign Setting: {merged.get('setting', '')}\n"
            f"Image Subject: {entity_label}\n"
            f"Edit Mode: {'Edit existing image with clearly visible changes' if mode == 'edit' else 'Regenerate fresh image'}\n"
            f"Current Prompt: {current_prompt or '(none)'}\n"
            f"Current Description: {current_description or '(none)'}\n"
            f"User Visual Edit Request: {cleaned_instruction}\n\n"
            "Return ONLY valid JSON matching the schema with:\n"
            "- `prompt`: a vivid, concrete Dungeons & Dragons art prompt that prominently applies every change "
            "requested by the user (do not just repeat the old prompt).\n"
            "- `description`: a concise updated 1-2 sentence caption describing the edited image.\n"
        )

        raw_refined = self.text_client.generate_text(
            prompt=refine_prompt,
            schema=ImageEditPromptSchema.model_json_schema(),
        )
        refined = ImageEditPromptSchema.model_validate(string_to_json(raw_refined))
        new_prompt = refined.prompt.strip() or f"{current_prompt}. {cleaned_instruction}".strip(". ")
        new_description = refined.description.strip() or current_description or cleaned_instruction

        context_str = (
            f"Title: {merged.get('title', '')} Setting: {merged.get('setting', '')} "
            f"Subject: {entity_label}"
        )
        seed_image_for_edit = resolve_seed_image_for_ai_edit(current_url, campaigns_dir)
        if hasattr(self.image_client, "edit_image"):
            new_url = self.image_client.edit_image(
                prompt=new_prompt,
                context=context_str,
                seed_image_url=seed_image_for_edit or None,
                mode=mode,
                strength=clamped_strength,
                instruction=cleaned_instruction,
                aspect_ratio=normalized_aspect,
            )
        else:
            generated = self.image_client.generate_images(
                [{"prompt": new_prompt, "context": context_str, "aspectRatio": normalized_aspect}]
            )
            new_url = generated.get(new_prompt) or next(iter(generated.values()), "")

        if not new_url:
            raise ValueError("Image generation did not return an image URL.")

        target_dict["url"] = new_url
        target_dict["prompt"] = new_prompt
        target_dict["description"] = _escape_angle_brackets(new_description)

        self.campaign.json = merged
        section_template = self.env.get_template(self.EDITABLE_SECTIONS[section_id]["template"])
        section_html = html.unescape(section_template.render(self.campaign.json))

        return {
            "sectionId": section_id,
            "sectionHtml": section_html,
            "previousUrl": current_url,
            "image": {
                "url": target_dict["url"],
                "prompt": target_dict["prompt"],
                "description": target_dict["description"],
            },
        }

    @staticmethod
    def _resolve_image_target(
        campaign_json: dict,
        target_type: str,
        item_index: int | None = None,
        step_index: int | None = None,
        media_index: int | None = None,
    ) -> tuple[str, dict, str]:
        """Locate the mutable image dict, owning section ID, and human-readable label."""
        if target_type == "startingPoint":
            img = campaign_json.get("startingPointImage")
            if not isinstance(img, dict):
                img = {"description": "", "prompt": "", "url": ""}
                campaign_json["startingPointImage"] = img
            return "start", img, "Starting Point Scene"

        if target_type == "regionalMap":
            img = campaign_json.get("mapImagePrompt")
            if not isinstance(img, dict):
                img = {"description": "", "prompt": "", "url": ""}
                campaign_json["mapImagePrompt"] = img
            return "regional_map", img, "Regional Map"

        if target_type == "plotMedia":
            steps = campaign_json.get("mainPlotSteps")
            if (
                isinstance(step_index, bool)
                or not isinstance(step_index, int)
                or not isinstance(steps, list)
                or not (0 <= step_index < len(steps))
            ):
                raise ValueError(f"Main Plot Step index out of range: {step_index}")
            media_list = steps[step_index].get("media")
            if (
                isinstance(media_index, bool)
                or not isinstance(media_index, int)
                or not isinstance(media_list, list)
                or not (0 <= media_index < len(media_list))
            ):
                raise ValueError(f"Plot media index out of range: {media_index}")
            media_item = media_list[media_index]
            label = (
                media_item.get("title")
                or f"Step {step_index + 1} {'Map' if media_item.get('kind') == 'map' else 'Image'}"
            )
            return "mainplot", media_item, label

        list_targets = {
            "npc": ("npcs", "mainCharacters", "NPC"),
            "monster": ("monsters", "monsters", "Monster"),
            "reward": ("rewards", "rewardsList", "Reward"),
            "magicItem": ("magicItems", "generatedMagicItems", "Magic Item"),
            "playerCharacter": ("player_characters", "playerCharacters", "Player Character"),
        }
        if target_type not in list_targets:
            raise ValueError(f"Unsupported image target type: {target_type}")

        section_id, list_key, fallback_kind = list_targets[target_type]
        items = campaign_json.get(list_key)
        if (
            isinstance(item_index, bool)
            or not isinstance(item_index, int)
            or not isinstance(items, list)
            or not (0 <= item_index < len(items))
        ):
            raise ValueError(f"{fallback_kind} index out of range: {item_index}")

        entity = items[item_index]
        if not isinstance(entity.get("image"), dict):
            entity["image"] = {"description": "", "prompt": "", "url": ""}
        label = str(entity.get("name") or f"{fallback_kind} #{item_index + 1}")
        return section_id, entity["image"], label


class ImageEditPromptSchema(BaseModel):
    """Structured prompt refinement returned by the AI text model for image editing."""

    prompt: str = Field(description="Detailed updated visual prompt for image generation/editing.")
    description: str = Field(description="Concise updated caption describing the edited image.")


IMAGE_EDIT_PROMPT_MARKER = (
    "Refine this D&D campaign image prompt based on the Dungeon Master's visual edit instruction."
)


SCRIPT_TAG_RE = re.compile(r"<\s*script\b[^>]*>.*?<\s*/\s*script\s*>", re.IGNORECASE | re.DOTALL)


def _strip_script_tags(value):
    """Recursively strip <script> tags from manually edited strings while preserving benign text/HTML."""
    if isinstance(value, str):
        return SCRIPT_TAG_RE.sub("", value)
    if isinstance(value, list):
        return [_strip_script_tags(item) for item in value]
    if isinstance(value, dict):
        return {k: _strip_script_tags(v) for k, v in value.items()}
    return value


def _parse_positive_int(
    raw_value,
    fallback: int | None = None,
    maximum: int | None = None,
) -> int | None:
    """Safely parse a positive integer (ignoring bools), returning fallback if invalid."""
    if isinstance(raw_value, bool) or raw_value is None:
        return fallback
    try:
        parsed = int(str(raw_value).strip())
    except (ValueError, TypeError):
        return fallback
    if parsed < 1:
        return fallback
    if maximum is not None and parsed > maximum:
        return maximum
    return parsed


def safe_pdf_filename(title: str | None) -> str:
    """Convert a campaign title into a safe downloadable .pdf filename."""
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", (title or "").strip()).strip("._-")
    return f"{cleaned or 'campaign'}.pdf"


def _is_safe_media_url(url: str) -> bool:
    """Allow only http(s) URLs or root-relative paths to prevent javascript:/data: injection."""
    lowered = url.strip().lower()
    return (
        lowered.startswith("https://")
        or lowered.startswith("http://")
        or (lowered.startswith("/") and not lowered.startswith("//"))
    )


def _escape_angle_brackets(text: str) -> str:
    """Neutralize raw HTML tags in plain-text manual entries without altering normal punctuation."""
    return text.replace("<", "&lt;").replace(">", "&gt;")


def string_to_json(input_string):
    """This method takes a JSON-ish string and cleans it up and loads it into a json object"""

    clean_string = input_string
    clean_string = clean_string.replace("\n", " ")
    clean_string = clean_string.replace("```json", "")
    clean_string = clean_string.replace("```", "")
    clean_json = {}

    clean_json = json.loads(clean_string)

    return clean_json


UPDATE_CAMPAIGN_INPUTS_MARKER = (
    "Update this existing D&D 5e campaign in place based on revised starting inputs."
)
_HTML_TAG_STRIP_RE = re.compile(r"<[^>]+>")

CAMPAIGN_DIFFICULTY_OPTIONS: tuple[str, ...] = (
    "Story",
    "Easy",
    "Medium",
    "Hard",
    "Deadly",
)
DEFAULT_CAMPAIGN_DIFFICULTY = "Medium"
CAMPAIGN_DIFFICULTY_GUIDANCE: dict[str, str] = {
    "Story": (
        "Forgiving encounters with low lethality, generous narrative opportunities, "
        "and emphasis on story and character moments over punishing combat math."
    ),
    "Easy": (
        "Approachable encounters slightly below standard 5e challenge rating, "
        "leaving plenty of room for creative solutions and recovery."
    ),
    "Medium": (
        "Standard balanced D&D 5e challenge with a mix of manageable skirmishes "
        "and dramatic boss encounters appropriate for the party's level."
    ),
    "Hard": (
        "Tactical, demanding encounters with smart enemies, hazardous terrain, "
        "resource pressure, and genuine risk of character unconsciousness."
    ),
    "Deadly": (
        "Unforgiving, high-lethality encounters requiring clever tactics, "
        "preparation, and retreat options, where mistakes carry severe consequences."
    ),
}

CAMPAIGN_PACE_OPTIONS: tuple[int, ...] = (2, 3, 4, 5)
DEFAULT_CAMPAIGN_PACE: int = 3
_LEGACY_PACE_TO_TURNS_PER_HOUR: dict[str, int] = {
    "slow": 2,
    "balanced": 3,
    "fast": 4,
    "relentless": 5,
}
CAMPAIGN_PACE_GUIDANCE: dict[int, str] = {
    2: (
        "Slow, deliberate pace (~2 turns per hour) with unhurried exploration, "
        "deep roleplay, layered mysteries, and generous downtime between story beats."
    ),
    3: (
        "Balanced pace (~3 turns per hour) blending roleplay, investigation, "
        "exploration, and combat evenly across each session."
    ),
    4: (
        "Fast pace (~4 turns per hour) with brisk story momentum, tight scene "
        "transitions, frequent action, and rapid plot progression."
    ),
    5: (
        "Relentless pace (~5 turns per hour) driven by high-tempo urgency, "
        "ticking clocks, escalating threats, and back-to-back encounters."
    ),
}


def _normalize_campaign_pace(raw_value: object, fallback: int = DEFAULT_CAMPAIGN_PACE) -> int:
    """Normalize campaign pace to an integer in turns per hour (2-5)."""
    if raw_value is None or isinstance(raw_value, bool):
        return fallback
    if isinstance(raw_value, int):
        return raw_value if raw_value in CAMPAIGN_PACE_OPTIONS else fallback
    cleaned = str(raw_value).strip().lower()
    if not cleaned:
        return fallback
    if cleaned in _LEGACY_PACE_TO_TURNS_PER_HOUR:
        return _LEGACY_PACE_TO_TURNS_PER_HOUR[cleaned]
    try:
        parsed = int(cleaned)
    except ValueError:
        return fallback
    return parsed if parsed in CAMPAIGN_PACE_OPTIONS else fallback


def _normalize_choice(
    raw_value: object,
    allowed: tuple[str, ...],
    fallback: str,
) -> str:
    """Return a canonical option from `allowed` matching `raw_value` case-insensitively."""
    if raw_value is None:
        return fallback
    cleaned = str(raw_value).strip()
    if not cleaned:
        return fallback
    lookup = {option.lower(): option for option in allowed}
    return lookup.get(cleaned.lower(), fallback)


def _plain_text(raw: object) -> str:
    if not isinstance(raw, str):
        return ""
    return re.sub(r"\s+", " ", _HTML_TAG_STRIP_RE.sub(" ", raw)).strip()


def normalize_campaign_inputs(
    parameter_dict: dict | None,
    fallback_campaign: dict | None = None,
) -> dict:
    """Normalize campaign starting inputs into a consistent, typed dictionary."""
    params = parameter_dict if isinstance(parameter_dict, dict) else {}
    fallback = fallback_campaign if isinstance(fallback_campaign, dict) else {}
    existing_orig = (
        fallback.get("originalInputs")
        if isinstance(fallback.get("originalInputs"), dict)
        else {}
    )

    setting = str(
        params.get("campaignSetting")
        or existing_orig.get("campaignSetting")
        or fallback.get("setting")
        or "Forgotten Realms"
    ).strip()

    pcs = fallback.get("playerCharacters") if isinstance(fallback.get("playerCharacters"), list) else []
    fallback_party = _parse_positive_int(
        existing_orig.get("partySize"),
        fallback=_parse_positive_int(
            fallback.get("partySize"),
            fallback=len(pcs) if pcs else 4,
            maximum=10,
        ),
        maximum=10,
    )
    party_size = _parse_positive_int(params.get("partySize"), fallback=fallback_party or 4, maximum=10) or 4

    first_pc_level = (
        pcs[0].get("level") if pcs and isinstance(pcs[0], dict) else None
    )
    fallback_level = _parse_positive_int(
        existing_orig.get("characterLevel"),
        fallback=_parse_positive_int(
            fallback.get("characterLevel"),
            fallback=_parse_positive_int(first_pc_level, fallback=2, maximum=20),
            maximum=20,
        ),
        maximum=20,
    )
    character_level = (
        _parse_positive_int(params.get("characterLevel"), fallback=fallback_level or 2, maximum=20)
        or 2
    )

    steps = fallback.get("mainPlotSteps") if isinstance(fallback.get("mainPlotSteps"), list) else []
    fallback_sessions = _parse_positive_int(
        existing_orig.get("numberOfSessions"),
        fallback=len(steps) if steps else 4,
        maximum=50,
    )
    sessions = (
        _parse_positive_int(params.get("numberOfSessions"), fallback=fallback_sessions or 4, maximum=50)
        or 4
    )

    fallback_hours = _parse_positive_int(
        existing_orig.get("numberOfHoursPerSession"),
        fallback=3,
        maximum=24,
    )
    hours = (
        _parse_positive_int(
            params.get("numberOfHoursPerSession"), fallback=fallback_hours or 3, maximum=24
        )
        or 3
    )

    story_line = str(
        params.get("storyLine")
        or existing_orig.get("storyLine")
        or _plain_text(fallback.get("setup"))
        or _plain_text(fallback.get("history"))
        or ""
    ).strip()

    fallback_difficulty = _normalize_choice(
        existing_orig.get("campaignDifficulty"),
        CAMPAIGN_DIFFICULTY_OPTIONS,
        DEFAULT_CAMPAIGN_DIFFICULTY,
    )
    difficulty = _normalize_choice(
        params.get("campaignDifficulty"),
        CAMPAIGN_DIFFICULTY_OPTIONS,
        fallback_difficulty,
    )

    fallback_pace = _normalize_campaign_pace(
        existing_orig.get("campaignPace"),
        DEFAULT_CAMPAIGN_PACE,
    )
    pace = _normalize_campaign_pace(
        params.get("campaignPace"),
        fallback_pace,
    )

    return {
        "campaignSetting": setting,
        "partySize": party_size,
        "characterLevel": character_level,
        "numberOfSessions": sessions,
        "numberOfHoursPerSession": hours,
        "campaignDifficulty": difficulty,
        "campaignPace": pace,
        "storyLine": story_line,
    }


def extract_campaign_inputs(campaign_json: dict) -> dict:
    """Return the stored or derived starting inputs for a saved campaign."""
    return normalize_campaign_inputs(None, fallback_campaign=campaign_json)


def replace_item(obj, key, replace_value):
    """This method finds a key in a dictionary and replaces
    the value with the supplied replace_value"""
    for k, v in obj.items():

        if isinstance(v, dict):
            obj[k] = replace_item(v, key, replace_value)
    if key in obj:
        obj[key] = replace_value
    return obj


def file_to_base64_string(filename):
    """
    Reads a file into memory and returns its content as a Base64-encoded string.
    """
    try:
        # Step 1 & 2: Open file in binary mode and read bytes
        with open(filename, "rb") as file_in:
            file_content_bytes = file_in.read()

        # Step 3: Encode the bytes into Base64 format (results in bytes again)
        encoded_content_bytes = base64.b64encode(file_content_bytes)

        # Step 4: Decode the Base64 bytes into a standard ASCII string
        base64_string = encoded_content_bytes.decode("ascii")

        return base64_string

    except FileNotFoundError:
        return f"Error: The file '{filename}' was not found."
