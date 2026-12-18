"""Interactive AI Story Architect for collaboratively crafting the initial campaign storyline."""

from __future__ import annotations

import json
import os
import re
from typing import Any, Optional

from pydantic import BaseModel, Field

from gemini_text_client import GeminiTextClient
from mock_text_client import MockTextClient
from text_generation_interface import TextGenerationInterface

STORYLINE_BRAINSTORM_MARKER = (
    "You are a collaborative D&D 5e Story Architect helping a Dungeon Master "
    "craft the initial storyline for a new campaign."
)


class StorylineBrainstormSchema(BaseModel):
    """Structured response returned by the AI Story Architect on each turn."""

    reply: str = Field(
        description=(
            "Helpful, concise conversational response (2-5 sentences) collaborating with the DM, "
            "incorporating their ideas and optionally asking 1-2 focused questions to refine tone, "
            "villain, stakes, or twists."
        )
    )
    draftStoryLine: str = Field(
        description=(
            "A polished, cohesive, ready-to-use initial campaign storyline paragraph (3-6 sentences) "
            "incorporating everything agreed upon so far. Must be plain text with no HTML tags."
        )
    )
    suggestedFollowUps: list[str] = Field(
        default_factory=list,
        description="3 short, clickable follow-up directions or answers the DM can pick next.",
    )
    suggestedSetting: Optional[str] = Field(
        default=None,
        description=(
            "Optional concise campaign setting name/description ONLY if the DM asked to change or "
            "flesh out the setting; otherwise null."
        ),
    )


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    """Extract a JSON object from model output, tolerating fenced markdown blocks."""
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end != -1 and end >= start:
        cleaned = cleaned[start : end + 1]
    parsed = json.loads(cleaned)
    if not isinstance(parsed, dict):
        raise ValueError("Expected JSON object from Storyline Assistant.")
    return parsed


def _sanitize_history(history: Any, max_messages: int = 12) -> list[dict[str, str]]:
    """Normalize conversation history into clean role/content pairs."""
    if not isinstance(history, list):
        return []
    normalized: list[dict[str, str]] = []
    for item in history[-max_messages:]:
        if not isinstance(item, dict):
            continue
        role = item.get("role")
        content = item.get("content")
        if role not in ("user", "assistant") or not isinstance(content, str):
            continue
        trimmed = content.strip()
        if trimmed:
            normalized.append({"role": role, "content": trimmed})
    return normalized


class StorylineAssistant:
    """Runs multi-turn AI brainstorming sessions to create and refine an initial story line."""

    def __init__(self, text_client: TextGenerationInterface | None = None) -> None:
        if text_client is not None:
            self.text_client = text_client
        else:
            debug_mode = os.environ.get("FLASK_DEBUG") == "1"
            self.text_client = MockTextClient() if debug_mode else GeminiTextClient()

    def brainstorm(
        self,
        user_message: str,
        history: list[dict[str, Any]] | None = None,
        context: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Process one interactive brainstorming turn and return the AI reply + updated draft."""
        cleaned_message = (user_message or "").strip()
        if not cleaned_message:
            raise ValueError("Please enter a message or idea to brainstorm with the AI.")

        ctx = context if isinstance(context, dict) else {}
        setting = str(ctx.get("campaignSetting") or "Forgotten Realms").strip()
        party_size = str(ctx.get("partySize") or "4").strip()
        level = str(ctx.get("characterLevel") or "2").strip()
        sessions = str(ctx.get("numberOfSessions") or "4").strip()
        hours = str(ctx.get("numberOfHoursPerSession") or "3").strip()
        difficulty = str(ctx.get("campaignDifficulty") or "Medium").strip()
        pace = str(ctx.get("campaignPace") or "3").strip()
        current_storyline = str(ctx.get("currentStoryLine") or "").strip()
        current_draft = str(ctx.get("currentDraft") or "").strip()
        campaign_title = str(ctx.get("campaignTitle") or "").strip()
        is_existing_campaign = bool(ctx.get("isExistingCampaign"))

        clean_history = _sanitize_history(history)
        history_lines = [
            f"{'DM' if entry['role'] == 'user' else 'AI ARCHITECT'}: {entry['content']}"
            for entry in clean_history
        ]
        history_block = "\n".join(history_lines) if history_lines else "(Conversation starting now)"

        draft_context = current_draft or current_storyline or "(None yet)"
        campaign_line = (
            f"- Existing Campaign Being Refined: {campaign_title or 'Active Campaign'}\n"
            if is_existing_campaign
            else ""
        )
        refine_instruction = (
            "Preserve the core identity and any manual edits in the Current Story Line Draft unless the DM "
            "explicitly asks to replace them. "
            if is_existing_campaign or current_draft
            else ""
        )

        prompt = (
            f"{STORYLINE_BRAINSTORM_MARKER}\n"
            f"Respond ONLY with valid JSON matching the provided schema.\n\n"
            f"CAMPAIGN PARAMETERS:\n"
            f"{campaign_line}"
            f"- Setting: {setting}\n"
            f"- Party Size: {party_size} players at Level {level}\n"
            f"- Scope: {sessions} sessions ({hours} hours each)\n"
            f"- Campaign Difficulty: {difficulty}\n"
            f"- Campaign Pace: {pace} turns per hour\n"
            f"- Current Story Line Draft: {draft_context}\n\n"
            f"CONVERSATION SO FAR:\n{history_block}\n\n"
            f"LATEST DM MESSAGE: {cleaned_message}\n\n"
            f"INSTRUCTIONS:\n"
            f"1. In `reply`, respond warmly and concisely as a creative D&D co-writer. Build on the DM's "
            f"latest input, suggest concrete twists/hooks/villains tailored to a level-{level} {sessions}-session arc, "
            f"and ask 1-2 short follow-up questions if helpful.\n"
            f"2. In `draftStoryLine`, ALWAYS provide a complete, evocative, plain-text paragraph (3-6 sentences) "
            f"that can be dropped straight into the Campaign Generator's 'Story Line' field. {refine_instruction}\n"
            f"3. In `suggestedFollowUps`, provide 3 short, specific next-step prompts the DM can click to steer "
            f"the story further.\n"
            f"4. Set `suggestedSetting` ONLY if the DM requested a new or refined setting; otherwise null.\n"
        )

        raw_response = self.text_client.generate_text(
            prompt=prompt,
            schema=StorylineBrainstormSchema.model_json_schema(),
        )
        parsed = _extract_json_object(raw_response)
        validated = StorylineBrainstormSchema.model_validate(parsed)

        result = validated.model_dump()
        result["suggestedFollowUps"] = [
            item.strip() for item in result.get("suggestedFollowUps", []) if item.strip()
        ][:4]
        if result.get("suggestedSetting") is not None:
            cleaned_setting = result["suggestedSetting"].strip()
            result["suggestedSetting"] = cleaned_setting or None
        return result
