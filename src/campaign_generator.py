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
from pydantic import ValidationError, create_model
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

    def __init__(self):
        self.campaign = Campaign()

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
    ) -> bytes:
        """Render campaign JSON to a styled PDF document using WeasyPrint."""
        import weasyprint

        env = Environment(
            loader=FileSystemLoader(cls.templates_path),
            autoescape=select_autoescape(["html", "js", "j2"]),
        )
        pdf_template = env.get_template("campaign_pdf_template.html")
        rendered_html = html.unescape(pdf_template.render(campaign_json))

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

        # Render the template with the provided data
        prompt = self.campaign_template.render(parameter_dict)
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

        self.campaign.json = clean_campaign_json
        # print(self.gemini_client.generate_text())
        self.add_images_to_json(self.campaign.json)

        ## Create HTML from the campaign JSON
        self.campaign.html = html.unescape(
            self.html_template.render(self.campaign.json)
        )
        logger.debug("returning campaign")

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
        ai_prompt = (
            f"Edit Player Character {character_index + 1} "
            f"(\"{target_pc.get('name', '')}\") in this D&D 5e campaign.\n"
            f"Campaign title: {campaign_json.get('title', '')}\n"
            f"Campaign setting: {campaign_json.get('setting', '')}\n"
            f"Other party members (do NOT duplicate their names): {json.dumps(other_members)}\n"
            f"User character edit request: {prompt.strip()}\n"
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
