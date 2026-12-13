"""Interactive campaign play engine: AI Dungeon Master + persistent tabletop state."""

from __future__ import annotations

import json
import logging
import os
import random
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel, Field

from gemini_text_client import GeminiTextClient
from mock_text_client import MockTextClient
from text_generation_interface import TextGenerationInterface

logger = logging.getLogger(__name__)

PLAY_DM_MARKER = "You are the Dungeon Master running an interactive D&D 5e campaign session."
DICE_EXPR_RE = re.compile(
    r"^\s*(?P<count>\d{0,2})d(?P<sides>\d{1,3})\s*(?:(?P<sign>[+-])\s*(?P<mod>\d{1,3}))?\s*$",
    re.IGNORECASE,
)
HTML_TAG_RE = re.compile(r"<[^>]+>")


class CompanionAction(BaseModel):
    """A brief in-character action or line of dialogue from an AI-controlled companion."""

    name: str = Field(description="Companion character name from the party.")
    text: str = Field(description="One or two sentences describing what the companion says or does.")


class RequestedCheck(BaseModel):
    """An optional D&D 5e check, saving throw, or attack roll requested from the player."""

    label: str = Field(description="Short roll label, e.g. 'Perception Check' or 'Dexterity Save'.")
    ability: str = Field(
        default="None",
        description="Ability governing the roll: Str, Dex, Con, Int, Wis, Cha, or None.",
    )
    dc: int = Field(default=0, description="Difficulty Class if applicable, else 0.")
    dice: str = Field(default="1d20", description="Dice expression to roll, usually 1d20.")
    reason: str = Field(default="", description="Brief explanation of what is at stake.")


class HpChange(BaseModel):
    """Structured HP delta to apply to a party member or combatant."""

    targetName: str = Field(description="Exact name of the affected party member or monster.")
    delta: int = Field(description="Negative for damage, positive for healing.")
    reason: str = Field(default="", description="Brief cause of the HP change.")


class DmTurnSchema(BaseModel):
    """Structured Dungeon Master response returned by the AI text model."""

    narration: str = Field(
        description="Rich second-person DM narration addressing the player character (2-4 concise paragraphs)."
    )
    companionActions: list[CompanionAction] = Field(
        default_factory=list,
        description="Brief reactions or assistance from 1-2 AI-controlled party companions.",
    )
    suggestedActions: list[str] = Field(
        default_factory=list,
        description="3 concise actionable choices the player can take next.",
    )
    requestedCheck: Optional[RequestedCheck] = Field(
        default=None,
        description="Set only if the scene or player's intent calls for a dice roll.",
    )
    hpChanges: list[HpChange] = Field(
        default_factory=list,
        description="Optional HP changes caused by traps, combat hits, or healing in this turn.",
    )
    advanceToStepIndex: Optional[int] = Field(
        default=None,
        description="Optional 0-based Main Plot Step index if the story clearly advanced to a new step.",
    )
    triggerEncounterMonsters: list[str] = Field(
        default_factory=list,
        description="Optional exact monster names from the campaign if combat breaks out.",
    )


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _strip_html(raw: Any) -> str:
    if not isinstance(raw, str):
        return ""
    cleaned = HTML_TAG_RE.sub(" ", raw)
    return re.sub(r"\s+", " ", cleaned).strip()


def _ability_modifier(score: Any) -> int:
    try:
        numeric = int(score)
    except (TypeError, ValueError):
        return 0
    return (numeric - 10) // 2


def _parse_int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        match = re.search(r"-?\d+", value)
        if match:
            return int(match.group(0))
    return default


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    """Parse JSON from model output, tolerating fenced markdown blocks."""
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
        raise ValueError("Expected JSON object from AI Dungeon Master.")
    return parsed


def roll_dice_expression(
    expression: str,
    advantage: str = "normal",
    label: str = "",
    bonus_override: int | None = None,
    rng: random.Random | None = None,
) -> dict[str, Any]:
    """Safely evaluate a standard D&D dice expression (e.g., 1d20+5, 2d6+3)."""
    if not isinstance(expression, str) or not expression.strip():
        raise ValueError("Dice expression is required.")

    match = DICE_EXPR_RE.match(expression)
    if not match:
        raise ValueError(
            f"Unsupported dice expression '{expression}'. Use format like '1d20+3' or '2d6'."
        )

    count = int(match.group("count")) if match.group("count") else 1
    sides = int(match.group("sides"))
    if count < 1 or count > 20:
        raise ValueError("Dice count must be between 1 and 20.")
    if sides < 2 or sides > 100:
        raise ValueError("Dice sides must be between 2 and 100.")

    mod = 0
    if match.group("mod"):
        mod = int(match.group("mod"))
        if match.group("sign") == "-":
            mod = -mod
    if bonus_override is not None:
        mod += bonus_override

    adv_mode = advantage if advantage in ("normal", "advantage", "disadvantage") else "normal"
    roller = rng or random

    dropped: list[int] = []
    if count == 1 and sides == 20 and adv_mode in ("advantage", "disadvantage"):
        r1 = roller.randint(1, 20)
        r2 = roller.randint(1, 20)
        if adv_mode == "advantage":
            kept = max(r1, r2)
            dropped = [min(r1, r2)]
        else:
            kept = min(r1, r2)
            dropped = [max(r1, r2)]
        rolls = [kept]
    else:
        rolls = [roller.randint(1, sides) for _ in range(count)]

    total = sum(rolls) + mod
    is_nat20 = count == 1 and sides == 20 and rolls[0] == 20
    is_nat1 = count == 1 and sides == 20 and rolls[0] == 1

    normalized_expr = f"{count}d{sides}"
    if mod > 0:
        normalized_expr += f"+{mod}"
    elif mod < 0:
        normalized_expr += f"{mod}"

    return {
        "id": uuid.uuid4().hex[:10],
        "expression": normalized_expr,
        "label": label.strip() or normalized_expr,
        "advantage": adv_mode,
        "rolls": rolls,
        "dropped": dropped,
        "modifier": mod,
        "total": total,
        "isNat20": is_nat20,
        "isNat1": is_nat1,
        "timestamp": _now_iso(),
    }


def _build_party_state(
    campaign_data: dict[str, Any],
    player_index: int,
) -> list[dict[str, Any]]:
    """Create initial live HP/AC/condition entries for all player characters."""
    pcs = campaign_data.get("playerCharacters") or []
    party_state: list[dict[str, Any]] = []
    for idx, pc in enumerate(pcs):
        if not isinstance(pc, dict):
            continue
        stats = pc.get("stats") or {}
        max_hp = max(1, _parse_int(stats.get("HP"), 12))
        ac = max(1, _parse_int(stats.get("AC"), 10))
        init_mod = _parse_int(stats.get("Initiative"), _ability_modifier(stats.get("Dex", 10)))
        party_state.append(
            {
                "index": idx,
                "name": str(pc.get("name") or f"Hero {idx + 1}"),
                "characterClass": str(pc.get("characterClass") or "Adventurer"),
                "race": str(pc.get("race") or "Human"),
                "level": max(1, _parse_int(pc.get("level"), 1)),
                "role": "player" if idx == player_index else "companion",
                "hp": max_hp,
                "maxHp": max_hp,
                "ac": ac,
                "initiativeMod": init_mod,
                "conditions": [],
                "imageUrl": str((pc.get("image") or {}).get("url") or ""),
            }
        )
    return party_state


def _summarize_campaign_for_dm(
    campaign_data: dict[str, Any],
    play_state: dict[str, Any],
) -> str:
    """Build a focused, token-efficient campaign brief for the AI Dungeon Master."""
    steps = campaign_data.get("mainPlotSteps") or []
    current_idx = max(0, min(play_state.get("currentStepIndex", 0), max(0, len(steps) - 1)))

    steps_lines: list[str] = []
    for idx, step in enumerate(steps):
        if not isinstance(step, dict):
            continue
        marker = " [CURRENT]" if idx == current_idx else ""
        done_marker = " [COMPLETED]" if idx in (play_state.get("completedSteps") or []) else ""
        desc = _strip_html(step.get("description", ""))
        steps_lines.append(f"  Step {idx}: {step.get('title', 'Untitled')}{marker}{done_marker} — {desc}")
        for sub_idx, sub in enumerate(step.get("subsections") or []):
            if not isinstance(sub, dict):
                continue
            sub_desc = _strip_html(sub.get("description", ""))
            steps_lines.append(f"    Sub {idx}.{sub_idx}: {sub.get('title', '')} — {sub_desc}")

    npcs = campaign_data.get("mainCharacters") or []
    npc_lines = [
        f"  - {n.get('name', 'NPC')} ({n.get('role', 'NPC')}): {_strip_html(n.get('description', ''))} "
        f"[Goal: {n.get('goal', '')}; Quirk: {n.get('quirk', '')}]"
        for n in npcs
        if isinstance(n, dict)
    ]

    monsters = campaign_data.get("monsters") or []
    monster_lines = [
        f"  - {m.get('name', 'Monster')} (AC {(m.get('stats') or {}).get('AC', 12)}, "
        f"HP {(m.get('stats') or {}).get('HP', 15)}, CR {(m.get('stats') or {}).get('CR', '?')}): "
        f"{_strip_html(m.get('description', ''))}"
        for m in monsters
        if isinstance(m, dict)
    ]

    hooks = campaign_data.get("plotHooks") or []
    hook_lines = [
        f"  - {h.get('title', '')}: {_strip_html(h.get('description', ''))}"
        for h in hooks
        if isinstance(h, dict)
    ]

    twists = campaign_data.get("generatedPlotTwists") or []
    twist_lines = [
        f"  - {t.get('title', '')}: {_strip_html(t.get('description', ''))}"
        for t in twists
        if isinstance(t, dict)
    ]

    player_idx = play_state.get("playerCharacterIndex", 0)
    pcs = campaign_data.get("playerCharacters") or []
    player_pc = pcs[player_idx] if 0 <= player_idx < len(pcs) else {}
    player_stats = player_pc.get("stats") or {}

    party_lines: list[str] = []
    for member in play_state.get("partyState") or []:
        role_tag = "PLAYER (controlled by human)" if member.get("role") == "player" else "AI COMPANION"
        conds = ", ".join(member.get("conditions") or []) or "None"
        party_lines.append(
            f"  - {member['name']} ({member['race']} {member['characterClass']} Lvl {member['level']}) "
            f"[{role_tag}] HP {member['hp']}/{member['maxHp']}, AC {member['ac']}, Conditions: {conds}"
        )

    player_attacks = ", ".join(
        f"{a.get('name')} (+{a.get('bonus', 0)}, dmg {a.get('damage', 0)})"
        for a in (player_pc.get("attacks") or [])
        if isinstance(a, dict)
    ) or "None"
    player_spells = ", ".join(
        f"{s.get('name')} (lvl {s.get('level', 0)})"
        for s in (player_pc.get("spells") or [])
        if isinstance(s, dict)
    ) or "None"

    combat = play_state.get("combat") or {}
    combat_summary = "Not in combat."
    if combat.get("active"):
        c_lines = []
        for c_idx, comb in enumerate(combat.get("combatants") or []):
            turn_tag = " <-- ACTIVE TURN" if c_idx == combat.get("turnIndex", 0) else ""
            c_lines.append(
                f"    * {comb['name']} ({comb['type']}) Init {comb['initiative']}, "
                f"HP {comb['hp']}/{comb['maxHp']}, AC {comb['ac']}{turn_tag}"
            )
        combat_summary = f"Active Combat — Round {combat.get('round', 1)}:\n" + "\n".join(c_lines)

    return (
        f"CAMPAIGN: {campaign_data.get('title', 'Untitled Campaign')}\n"
        f"SETTING: {_strip_html(campaign_data.get('setting', ''))}\n"
        f"ATMOSPHERE: {_strip_html(campaign_data.get('atmosphere', ''))}\n"
        f"SETUP: {_strip_html(campaign_data.get('setup', ''))}\n"
        f"STARTING POINT: {_strip_html((campaign_data.get('startingPointImage') or {}).get('description', ''))}\n\n"
        f"PLOT HOOKS:\n" + ("\n".join(hook_lines) or "  None") + "\n\n"
        f"MAIN PLOT STEPS:\n" + ("\n".join(steps_lines) or "  None") + "\n\n"
        f"KEY NPCS:\n" + ("\n".join(npc_lines) or "  None") + "\n\n"
        f"CAMPAIGN MONSTERS:\n" + ("\n".join(monster_lines) or "  None") + "\n\n"
        f"PLOT TWISTS (keep secret until dramatically earned):\n"
        + ("\n".join(twist_lines) or "  None")
        + "\n\n"
        f"PARTY STATUS:\n" + ("\n".join(party_lines) or "  None") + "\n\n"
        f"PLAYER CHARACTER DETAILS ({player_pc.get('name', 'Hero')}):\n"
        f"  Stats: STR {player_stats.get('Str', 10)}, DEX {player_stats.get('Dex', 10)}, "
        f"CON {player_stats.get('Con', 10)}, INT {player_stats.get('Int', 10)}, "
        f"WIS {player_stats.get('Wis', 10)}, CHA {player_stats.get('Cha', 10)}, "
        f"PB +{player_stats.get('PB', 2)}\n"
        f"  Attacks: {player_attacks}\n"
        f"  Spells: {player_spells}\n"
        f"  Personality: {player_pc.get('personalityTraits', '')}\n\n"
        f"COMBAT STATUS:\n{combat_summary}\n"
    )


def _format_recent_history(messages: list[dict[str, Any]], max_items: int = 12) -> str:
    """Serialize the most recent chat messages into a compact dialogue transcript."""
    recent = messages[-max_items:]
    lines: list[str] = []
    for msg in recent:
        role = msg.get("role", "dm")
        speaker = msg.get("speaker", "DM")
        content = str(msg.get("content", "")).strip()
        roll_summary = msg.get("rollSummary")
        if roll_summary:
            content = f"{content} [Roll: {roll_summary}]"
        lines.append(f"[{role.upper()} - {speaker}]: {content}")
        for comp in msg.get("companionLines") or []:
            lines.append(f"  [COMPANION - {comp.get('name', 'Ally')}]: {comp.get('text', '')}")
    return "\n".join(lines) or "(Session just beginning)"


class CampaignPlayEngine:
    """Coordinates AI Dungeon Master turns and persistent tabletop play state."""

    def __init__(
        self,
        campaigns_dir: Path | str,
        text_client: TextGenerationInterface | None = None,
    ) -> None:
        self.campaigns_dir = Path(campaigns_dir).resolve()
        self.sessions_dir = self.campaigns_dir / "play_sessions"
        self.sessions_dir.mkdir(parents=True, exist_ok=True)

        if text_client is not None:
            self.text_client = text_client
        else:
            debug_mode = os.environ.get("FLASK_DEBUG") == "1"
            self.text_client = MockTextClient() if debug_mode else GeminiTextClient()

    def session_path(self, campaign_id: str) -> Path:
        return self.sessions_dir / f"{campaign_id}.json"

    def load_session(self, campaign_id: str) -> dict[str, Any] | None:
        path = self.session_path(campaign_id)
        if not path.is_file():
            return None
        with open(file=path, mode="r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else None

    def save_session(self, campaign_id: str, play_state: dict[str, Any]) -> None:
        play_state["updatedAt"] = _now_iso()
        path = self.session_path(campaign_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(file=path, mode="w", encoding="utf-8") as fh:
            json.dump(play_state, fh, indent=2)

    def delete_session(self, campaign_id: str) -> None:
        path = self.session_path(campaign_id)
        if path.is_file():
            path.unlink()

    def start_session(
        self,
        campaign_id: str,
        campaign_data: dict[str, Any],
        player_character_index: int = 0,
    ) -> dict[str, Any]:
        """Initialize a fresh play session for the chosen character and generate the opening scene."""
        pcs = campaign_data.get("playerCharacters") or []
        if not pcs:
            raise ValueError("Campaign has no player characters to play.")
        if player_character_index < 0 or player_character_index >= len(pcs):
            raise ValueError(
                f"playerCharacterIndex {player_character_index} out of range (0..{len(pcs) - 1})."
            )

        party_state = _build_party_state(campaign_data, player_character_index)
        player_name = party_state[player_character_index]["name"]
        now = _now_iso()

        play_state: dict[str, Any] = {
            "campaignId": campaign_id,
            "playerCharacterIndex": player_character_index,
            "playerCharacterName": player_name,
            "currentStepIndex": 0,
            "completedSteps": [],
            "completedSubsections": {},
            "partyState": party_state,
            "combat": {
                "active": False,
                "round": 1,
                "turnIndex": 0,
                "combatants": [],
            },
            "pendingCheck": None,
            "diceHistory": [],
            "messages": [],
            "sessionNotes": "",
            "startedAt": now,
            "updatedAt": now,
        }

        dm_turn = self._invoke_dm(
            campaign_data=campaign_data,
            play_state=play_state,
            player_action=None,
            roll_result=None,
            is_opening=True,
        )
        self._apply_dm_turn(play_state, campaign_data, dm_turn)
        self.save_session(campaign_id, play_state)
        return play_state

    def take_turn(
        self,
        campaign_id: str,
        campaign_data: dict[str, Any],
        action_text: str,
        roll_result: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Process a player action (and optional dice roll), get AI DM response, and persist."""
        play_state = self.load_session(campaign_id)
        if play_state is None:
            raise ValueError("No active play session found for this campaign. Start one first.")

        cleaned_action = (action_text or "").strip()
        if not cleaned_action and not roll_result:
            raise ValueError("Please describe an action or submit a dice roll.")

        roll_summary: str | None = None
        if isinstance(roll_result, dict) and "total" in roll_result:
            expr = roll_result.get("expression", "1d20")
            lbl = roll_result.get("label", expr)
            total = roll_result.get("total")
            rolls = roll_result.get("rolls", [])
            nat_tag = ""
            if roll_result.get("isNat20"):
                nat_tag = " (NATURAL 20!)"
            elif roll_result.get("isNat1"):
                nat_tag = " (NATURAL 1!)"
            roll_summary = f"{lbl}: {expr} -> {rolls} = {total}{nat_tag}"

        if not cleaned_action and roll_summary:
            cleaned_action = f"Rolls {roll_summary}"

        player_msg = {
            "id": uuid.uuid4().hex[:10],
            "role": "player",
            "speaker": play_state.get("playerCharacterName", "Player"),
            "content": cleaned_action,
            "companionLines": [],
            "suggestedActions": [],
            "rollSummary": roll_summary,
            "timestamp": _now_iso(),
        }
        play_state.setdefault("messages", []).append(player_msg)
        # Clear pending check once the player responds with a roll or new action
        play_state["pendingCheck"] = None

        dm_turn = self._invoke_dm(
            campaign_data=campaign_data,
            play_state=play_state,
            player_action=cleaned_action,
            roll_result=roll_summary,
            is_opening=False,
        )
        self._apply_dm_turn(play_state, campaign_data, dm_turn)
        self.save_session(campaign_id, play_state)
        return play_state

    def record_roll(
        self,
        campaign_id: str,
        expression: str,
        advantage: str = "normal",
        label: str = "",
        bonus_override: int | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any] | None]:
        """Roll dice and record the result in the campaign's play session if one exists."""
        result = roll_dice_expression(
            expression=expression,
            advantage=advantage,
            label=label,
            bonus_override=bonus_override,
        )
        play_state = self.load_session(campaign_id)
        if play_state is not None:
            history = play_state.setdefault("diceHistory", [])
            history.insert(0, result)
            del history[40:]
            self.save_session(campaign_id, play_state)
        return result, play_state

    def update_tabletop(
        self,
        campaign_id: str,
        campaign_data: dict[str, Any],
        action: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        """Apply a live tabletop tool action (combat, HP, conditions, plot progress, notes)."""
        play_state = self.load_session(campaign_id)
        if play_state is None:
            raise ValueError("No active play session found for this campaign. Start one first.")

        if action == "setCurrentStep":
            steps = campaign_data.get("mainPlotSteps") or []
            step_idx = _parse_int(payload.get("stepIndex"), -1)
            if step_idx < 0 or step_idx >= len(steps):
                raise ValueError("Invalid stepIndex.")
            play_state["currentStepIndex"] = step_idx

        elif action == "toggleStepComplete":
            steps = campaign_data.get("mainPlotSteps") or []
            step_idx = _parse_int(payload.get("stepIndex"), -1)
            if step_idx < 0 or step_idx >= len(steps):
                raise ValueError("Invalid stepIndex.")
            completed = set(play_state.get("completedSteps") or [])
            if step_idx in completed:
                completed.remove(step_idx)
            else:
                completed.add(step_idx)
            play_state["completedSteps"] = sorted(completed)

        elif action == "toggleSubsectionComplete":
            step_idx = _parse_int(payload.get("stepIndex"), -1)
            sub_idx = _parse_int(payload.get("subsectionIndex"), -1)
            steps = campaign_data.get("mainPlotSteps") or []
            if step_idx < 0 or step_idx >= len(steps):
                raise ValueError("Invalid stepIndex.")
            subs = (steps[step_idx] or {}).get("subsections") or []
            if sub_idx < 0 or sub_idx >= len(subs):
                raise ValueError("Invalid subsectionIndex.")
            comp_map = play_state.setdefault("completedSubsections", {})
            key = str(step_idx)
            done = set(comp_map.get(key) or [])
            if sub_idx in done:
                done.remove(sub_idx)
            else:
                done.add(sub_idx)
            comp_map[key] = sorted(done)

        elif action == "updatePartyHp":
            member_idx = _parse_int(payload.get("memberIndex"), -1)
            party = play_state.get("partyState") or []
            if member_idx < 0 or member_idx >= len(party):
                raise ValueError("Invalid memberIndex.")
            member = party[member_idx]
            if "hp" in payload and payload["hp"] is not None:
                new_hp = _parse_int(payload["hp"], member["hp"])
            else:
                delta = _parse_int(payload.get("delta"), 0)
                new_hp = member["hp"] + delta
            member["hp"] = max(0, min(member["maxHp"], new_hp))
            # Sync into active combatant if present
            for comb in (play_state.get("combat") or {}).get("combatants") or []:
                if comb.get("partyIndex") == member_idx:
                    comb["hp"] = member["hp"]

        elif action == "toggleCondition":
            member_idx = _parse_int(payload.get("memberIndex"), -1)
            condition = str(payload.get("condition") or "").strip()
            party = play_state.get("partyState") or []
            if member_idx < 0 or member_idx >= len(party):
                raise ValueError("Invalid memberIndex.")
            if not condition:
                raise ValueError("Condition name is required.")
            conds = list(party[member_idx].get("conditions") or [])
            if condition in conds:
                conds.remove(condition)
            else:
                conds.append(condition)
            party[member_idx]["conditions"] = conds

        elif action == "combatAddMonster":
            monster_idx = _parse_int(payload.get("monsterIndex"), -1)
            monsters = campaign_data.get("monsters") or []
            if monster_idx < 0 or monster_idx >= len(monsters):
                raise ValueError("Invalid monsterIndex.")
            self._add_monster_to_combat(play_state, monsters[monster_idx])

        elif action == "combatAddCustom":
            name = str(payload.get("name") or "").strip()
            if not name:
                raise ValueError("Combatant name is required.")
            hp = max(1, _parse_int(payload.get("hp"), 15))
            ac = max(1, _parse_int(payload.get("ac"), 12))
            init_mod = _parse_int(payload.get("initiativeMod"), 0)
            comb_type = payload.get("type") if payload.get("type") in ("monster", "npc", "ally") else "monster"
            combat = play_state.setdefault(
                "combat", {"active": False, "round": 1, "turnIndex": 0, "combatants": []}
            )
            combat["combatants"].append(
                {
                    "id": uuid.uuid4().hex[:8],
                    "name": name,
                    "type": comb_type,
                    "hp": hp,
                    "maxHp": hp,
                    "ac": ac,
                    "initiativeMod": init_mod,
                    "initiative": random.randint(1, 20) + init_mod,
                }
            )

        elif action == "combatStart":
            self._start_combat_and_roll_initiative(play_state)

        elif action == "combatNextTurn":
            combat = play_state.get("combat") or {}
            combatants = combat.get("combatants") or []
            if not combat.get("active") or not combatants:
                raise ValueError("Combat is not active.")
            next_idx = (combat.get("turnIndex", 0) + 1) % len(combatants)
            if next_idx == 0:
                combat["round"] = combat.get("round", 1) + 1
            combat["turnIndex"] = next_idx

        elif action == "combatUpdateHp":
            comb_id = str(payload.get("combatantId") or "")
            combat = play_state.get("combat") or {}
            target = next(
                (c for c in (combat.get("combatants") or []) if c.get("id") == comb_id),
                None,
            )
            if target is None:
                raise ValueError("Combatant not found.")
            if "hp" in payload and payload["hp"] is not None:
                new_hp = _parse_int(payload["hp"], target["hp"])
            else:
                delta = _parse_int(payload.get("delta"), 0)
                new_hp = target["hp"] + delta
            target["hp"] = max(0, min(target["maxHp"], new_hp))
            if target.get("partyIndex") is not None:
                p_idx = target["partyIndex"]
                party = play_state.get("partyState") or []
                if 0 <= p_idx < len(party):
                    party[p_idx]["hp"] = target["hp"]

        elif action == "combatRemoveCombatant":
            comb_id = str(payload.get("combatantId") or "")
            combat = play_state.get("combat") or {}
            combatants = combat.get("combatants") or []
            new_list = [c for c in combatants if c.get("id") != comb_id]
            combat["combatants"] = new_list
            if combat.get("turnIndex", 0) >= len(new_list):
                combat["turnIndex"] = 0

        elif action == "combatEnd":
            play_state["combat"] = {
                "active": False,
                "round": 1,
                "turnIndex": 0,
                "combatants": [],
            }

        elif action == "updateNotes":
            play_state["sessionNotes"] = str(payload.get("notes") or "")

        else:
            raise ValueError(f"Unsupported tabletop action '{action}'.")

        self.save_session(campaign_id, play_state)
        return play_state

    def _add_monster_to_combat(
        self,
        play_state: dict[str, Any],
        monster: dict[str, Any],
    ) -> None:
        stats = monster.get("stats") or {}
        base_name = str(monster.get("name") or "Monster")
        combat = play_state.setdefault(
            "combat", {"active": False, "round": 1, "turnIndex": 0, "combatants": []}
        )
        existing_same = sum(
            1 for c in combat["combatants"] if c.get("baseName") == base_name
        )
        display_name = f"{base_name} #{existing_same + 1}" if existing_same > 0 else base_name
        max_hp = max(1, _parse_int(stats.get("HP"), 15))
        ac = max(1, _parse_int(stats.get("AC"), 12))
        init_mod = _parse_int(stats.get("Initiative"), _ability_modifier(stats.get("Dex", 10)))
        combat["combatants"].append(
            {
                "id": uuid.uuid4().hex[:8],
                "baseName": base_name,
                "name": display_name,
                "type": "monster",
                "hp": max_hp,
                "maxHp": max_hp,
                "ac": ac,
                "initiativeMod": init_mod,
                "initiative": random.randint(1, 20) + init_mod,
            }
        )

    def _start_combat_and_roll_initiative(self, play_state: dict[str, Any]) -> None:
        combat = play_state.setdefault(
            "combat", {"active": False, "round": 1, "turnIndex": 0, "combatants": []}
        )
        existing_party_indices = {
            c.get("partyIndex") for c in combat["combatants"] if c.get("partyIndex") is not None
        }
        for member in play_state.get("partyState") or []:
            if member["index"] not in existing_party_indices:
                combat["combatants"].append(
                    {
                        "id": f"pc_{member['index']}",
                        "partyIndex": member["index"],
                        "name": member["name"],
                        "type": member["role"],
                        "hp": member["hp"],
                        "maxHp": member["maxHp"],
                        "ac": member["ac"],
                        "initiativeMod": member["initiativeMod"],
                        "initiative": 0,
                    }
                )
        for comb in combat["combatants"]:
            mod = _parse_int(comb.get("initiativeMod"), 0)
            comb["initiative"] = random.randint(1, 20) + mod

        combat["combatants"].sort(
            key=lambda c: (c.get("initiative", 0), c.get("initiativeMod", 0)),
            reverse=True,
        )
        combat["active"] = True
        combat["round"] = 1
        combat["turnIndex"] = 0

    def _invoke_dm(
        self,
        campaign_data: dict[str, Any],
        play_state: dict[str, Any],
        player_action: str | None,
        roll_result: str | None,
        is_opening: bool,
    ) -> DmTurnSchema:
        brief = _summarize_campaign_for_dm(campaign_data, play_state)
        player_name = play_state.get("playerCharacterName", "Hero")
        companions = [
            m["name"]
            for m in (play_state.get("partyState") or [])
            if m.get("role") == "companion"
        ]
        companions_str = ", ".join(companions) if companions else "none (solo adventurer)"

        if is_opening:
            turn_directive = (
                f"TASK: Begin the adventure! Introduce the starting location, mood, and immediate "
                f"hook from Step 0 of the campaign, addressing {player_name} in second person ('you'). "
                f"Include brief opening reactions from 1-2 AI companions ({companions_str}) so the party "
                f"feels alive, and offer 3 engaging suggestedActions for {player_name} to choose from."
            )
        else:
            history = _format_recent_history(play_state.get("messages") or [])
            roll_note = f"\nPLAYER DICE ROLL THIS TURN: {roll_result}" if roll_result else ""
            turn_directive = (
                f"RECENT ADVENTURE LOG:\n{history}\n\n"
                f"LATEST ACTION BY {player_name}: {player_action}{roll_note}\n\n"
                f"TASK: Respond as the Dungeon Master. Narrate the outcome vividly in second person ('you'), "
                f"respecting D&D 5e rules and any dice roll result provided. Have 1-2 AI companions "
                f"({companions_str}) react or assist naturally without stealing the spotlight. "
                f"If a new uncertain action requires a roll, populate requestedCheck. If damage or healing "
                f"occurred, populate hpChanges with exact character/monster names. If combat starts with "
                f"campaign monsters, list their exact names in triggerEncounterMonsters. Provide 3 concise "
                f"suggestedActions for what {player_name} can do next."
            )

        prompt = (
            f"{PLAY_DM_MARKER}\n"
            f"The human player controls ONLY {player_name}. You control the world, NPCs, monsters, "
            f"and the remaining party companions ({companions_str}).\n"
            f"Stay faithful to the campaign's lore, locations, NPCs, plot steps, and tone. "
            f"Return ONLY valid JSON matching the schema.\n\n"
            f"{brief}\n\n"
            f"{turn_directive}\n"
        )

        raw_response = self.text_client.generate_text(
            prompt=prompt,
            schema=DmTurnSchema.model_json_schema(),
        )
        parsed = _extract_json_object(raw_response)
        return DmTurnSchema.model_validate(parsed)

    def _apply_dm_turn(
        self,
        play_state: dict[str, Any],
        campaign_data: dict[str, Any],
        dm_turn: DmTurnSchema,
    ) -> None:
        # Apply structured HP changes
        party = play_state.get("partyState") or []
        combat = play_state.get("combat") or {}
        combatants = combat.get("combatants") or []
        for change in dm_turn.hpChanges:
            target_lower = change.targetName.strip().lower()
            if not target_lower or change.delta == 0:
                continue
            for member in party:
                if member["name"].lower() == target_lower:
                    member["hp"] = max(0, min(member["maxHp"], member["hp"] + change.delta))
                    for comb in combatants:
                        if comb.get("partyIndex") == member["index"]:
                            comb["hp"] = member["hp"]
                    break
            else:
                for comb in combatants:
                    if comb["name"].lower() == target_lower or (
                        comb.get("baseName", "").lower() == target_lower
                    ):
                        comb["hp"] = max(0, min(comb["maxHp"], comb["hp"] + change.delta))
                        break

        # Advance plot step if requested and valid
        steps = campaign_data.get("mainPlotSteps") or []
        if (
            dm_turn.advanceToStepIndex is not None
            and 0 <= dm_turn.advanceToStepIndex < len(steps)
            and dm_turn.advanceToStepIndex != play_state.get("currentStepIndex")
        ):
            prev_step = play_state.get("currentStepIndex", 0)
            if dm_turn.advanceToStepIndex > prev_step:
                completed = set(play_state.get("completedSteps") or [])
                completed.add(prev_step)
                play_state["completedSteps"] = sorted(completed)
            play_state["currentStepIndex"] = dm_turn.advanceToStepIndex

        # Auto-stage triggered encounter monsters if combat isn't already running with them
        if dm_turn.triggerEncounterMonsters:
            monsters_by_name = {
                str(m.get("name", "")).strip().lower(): m
                for m in (campaign_data.get("monsters") or [])
                if isinstance(m, dict)
            }
            existing_bases = {
                str(c.get("baseName", c.get("name", ""))).strip().lower()
                for c in combatants
            }
            added_any = False
            for m_name in dm_turn.triggerEncounterMonsters:
                matched = monsters_by_name.get(m_name.strip().lower())
                if matched and m_name.strip().lower() not in existing_bases:
                    self._add_monster_to_combat(play_state, matched)
                    existing_bases.add(m_name.strip().lower())
                    added_any = True
            if added_any and not play_state["combat"].get("active"):
                self._start_combat_and_roll_initiative(play_state)

        # Store pending check if requested
        if dm_turn.requestedCheck and dm_turn.requestedCheck.label.strip():
            play_state["pendingCheck"] = dm_turn.requestedCheck.model_dump()
        else:
            play_state["pendingCheck"] = None

        dm_msg = {
            "id": uuid.uuid4().hex[:10],
            "role": "dm",
            "speaker": "Dungeon Master",
            "content": dm_turn.narration.strip(),
            "companionLines": [c.model_dump() for c in dm_turn.companionActions],
            "suggestedActions": [s.strip() for s in dm_turn.suggestedActions if s.strip()][:4],
            "requestedCheck": play_state["pendingCheck"],
            "hpChanges": [h.model_dump() for h in dm_turn.hpChanges],
            "rollSummary": None,
            "timestamp": _now_iso(),
        }
        play_state.setdefault("messages", []).append(dm_msg)
