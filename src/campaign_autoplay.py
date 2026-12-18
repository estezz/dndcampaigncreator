"""In-memory AI campaign auto-play engine, background job manager, and Chronicle PDF renderer."""

from __future__ import annotations

import copy
import html
import json
import logging
import os
import random
import re
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional

from jinja2 import Environment, FileSystemLoader, select_autoescape
from pydantic import BaseModel, Field

from campaign_generator import safe_pdf_filename
from campaign_player import (
    _ability_modifier,
    _build_party_state,
    _extract_json_object,
    _parse_int,
    _strip_html,
    roll_dice_expression,
)
from campaign_storage import (
    LOCAL_IMAGE_URL_RE,
    localize_single_image_url,
    resolve_campaign_image_path,
)
from gemini_text_client import GeminiTextClient
from image_generation_interface import ImageGenerationInterface
from mock_image_client import MockImageClient
from mock_text_client import MockTextClient
from open5e_client import Open5eClient, get_open5e_client
from open5e_rule_engine import Open5eRuleEngine
from runware_image_client import RunwareImageClient
from text_generation_interface import TextGenerationInterface

logger = logging.getLogger(__name__)

AUTOPLAY_TURN_MARKER = (
    "You are autonomously simulating BOTH the Dungeon Master and the adventuring party "
    "playing through a D&D 5e campaign in memory."
)
AUTOPLAY_BATCH_MARKER = (
    "You are autonomously simulating BOTH the Dungeon Master and the adventuring party "
    "playing a sequence of D&D 5e session turns (roleplay, exploration, and battle) in memory."
)

MIN_TURNS_PER_HOUR = 2
MAX_TURNS_PER_HOUR = 5
DEFAULT_TURNS_PER_HOUR = 3
DEFAULT_HOURS_PER_SESSION = 3
DEFAULT_SESSIONS = 4
MAX_SESSIONS_PER_RUN = 12
MAX_HOURS_PER_SESSION = 8
MAX_TURNS_PER_AI_BATCH = 6

# Retained for explicit maxTurns overrides / backward compatibility
MIN_AUTOPLAY_TURNS = 2
MAX_AUTOPLAY_TURNS = 120
DEFAULT_AUTOPLAY_TURNS = 6
JOB_TTL_SECONDS = 45 * 60
MAX_RETAINED_JOBS = 24

VALID_TURN_TYPES = frozenset({"roleplay", "battle", "exploration"})


class AutoPlayCompanionMoment(BaseModel):
    """A brief in-character reaction or contribution from a party companion."""

    name: str = Field(description="Exact companion name from the party.")
    text: str = Field(description="One concise sentence of dialogue or tactical assistance.")


class AutoPlayHpChange(BaseModel):
    """Structured HP delta applied to a party member during this turn."""

    targetName: str = Field(description="Exact name of the affected party member.")
    delta: int = Field(description="Negative for damage, positive for healing.")
    reason: str = Field(default="", description="Short cause of the HP change.")


class AutoPlayTurnSchema(BaseModel):
    """Structured single turn produced during an in-memory AI campaign playthrough."""

    chapterTitle: str = Field(
        description="Evocative short title for this turn (e.g., 'Parley at the Lantern Inn' or 'Ambush at the Blighted Bridge')."
    )
    turnType: str = Field(
        default="roleplay",
        description="Category of this turn: 'roleplay', 'battle', or 'exploration'.",
    )
    heroSpeaker: str = Field(
        description="Exact name of the hero taking the lead action this turn."
    )
    heroAction: str = Field(
        description="One or two vivid sentences describing the hero/party's dialogue, tactic, or action this turn."
    )
    dmNarration: str = Field(
        description="Rich 1-3 paragraph Dungeon Master narration resolving the roleplay, exploration, or battle beat."
    )
    companionMoments: list[AutoPlayCompanionMoment] = Field(
        default_factory=list,
        description="1-2 brief in-character lines of dialogue or tactical assistance from companions.",
    )
    hpChanges: list[AutoPlayHpChange] = Field(
        default_factory=list,
        description="Optional HP damage or healing applied to party members during battle/hazards this turn.",
    )
    advanceToStepIndex: Optional[int] = Field(
        default=None,
        description="Optional 0-based Main Plot Step index reached by the end of this turn.",
    )
    nextCheckLabel: str = Field(
        default="",
        description="Optional D&D 5e check or save foreshadowed for the next turn.",
    )
    nextCheckAbility: str = Field(
        default="None",
        description="Ability for the next check: Str, Dex, Con, Int, Wis, Cha, or None.",
    )
    nextCheckDc: int = Field(default=0, description="DC for the next check if applicable, else 0.")
    sceneImagePrompt: str = Field(
        default="",
        description="Optional vivid 1-2 sentence visual illustration prompt for this scene.",
    )
    campaignCompleted: bool = Field(
        default=False,
        description="Set true when the campaign's climax has been resolved.",
    )
    epilogue: str = Field(
        default="",
        description="When campaignCompleted is true (or on the final turn of the final session), write a 1-2 paragraph epilogue.",
    )


class AutoPlayBatchSchema(BaseModel):
    """Structured batch of consecutive turns within a session returned in a single AI call."""

    turns: list[AutoPlayTurnSchema] = Field(
        description="Ordered list of turns matching the requested session turn slots exactly."
    )
    epilogue: str = Field(
        default="",
        description="Set on the final batch of the final session to summarize the victory and aftermath.",
    )


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ability_mod_for_pc(pc: dict[str, Any], ability: str) -> int:
    stats = pc.get("stats") or {}
    key_map = {
        "str": "Str",
        "dex": "Dex",
        "con": "Con",
        "int": "Int",
        "wis": "Wis",
        "cha": "Cha",
    }
    key = key_map.get((ability or "").strip().lower()[:3])
    if not key:
        return 0
    return _ability_modifier(stats.get(key, 10))


def _resolve_local_image_uri(
    raw_url: str | None,
    campaigns_dir: Path | str | None,
) -> str:
    """Rewrite a local `/campaigns/<id>/images/<file>` URL to a `file://` URI for WeasyPrint."""
    cleaned = str(raw_url or "").strip()
    if not cleaned or campaigns_dir is None:
        return cleaned
    match = LOCAL_IMAGE_URL_RE.match(cleaned)
    if not match:
        return cleaned
    local_file = resolve_campaign_image_path(
        campaigns_dir,
        match.group("campaign_id"),
        match.group("filename"),
    )
    if local_file is not None:
        return local_file.as_uri()
    return cleaned


def _resolve_campaign_sessions_and_hours(campaign_data: dict[str, Any]) -> tuple[int, int]:
    """Extract `(number_of_sessions, hours_per_session)` from campaign metadata with safe bounds."""
    orig = campaign_data.get("originalInputs")
    orig_dict = orig if isinstance(orig, dict) else {}

    raw_sessions = campaign_data.get("numberOfSessions")
    if raw_sessions is None:
        raw_sessions = orig_dict.get("numberOfSessions")
    sessions_count = _parse_int(raw_sessions, 0)
    if sessions_count <= 0:
        steps = [s for s in (campaign_data.get("mainPlotSteps") or []) if isinstance(s, dict)]
        sessions_count = len(steps) if steps else DEFAULT_SESSIONS
    sessions_count = max(1, min(MAX_SESSIONS_PER_RUN, sessions_count))

    raw_hours = campaign_data.get("numberOfHoursPerSession")
    if raw_hours is None:
        raw_hours = orig_dict.get("numberOfHoursPerSession")
    hours_per_session = _parse_int(raw_hours, 0)
    if hours_per_session <= 0:
        hours_per_session = DEFAULT_HOURS_PER_SESSION
    hours_per_session = max(1, min(MAX_HOURS_PER_SESSION, hours_per_session))

    return sessions_count, hours_per_session


def _resolve_planned_session_count(campaign_data: dict[str, Any], total_turns: int) -> int:
    """Determine how many tabletop sessions to organize a fixed-turn playthrough into (1..total_turns)."""
    sessions_count, _hours = _resolve_campaign_sessions_and_hours(campaign_data)
    return max(1, min(total_turns, sessions_count))


def _build_turn_session_schedule(total_turns: int, session_count: int) -> list[tuple[int, int]]:
    """Map each 1-based overall turn index to `(session_number, turn_in_session)` evenly."""
    clamped_sessions = max(1, min(total_turns, session_count))
    base_per_session = total_turns // clamped_sessions
    remainder = total_turns % clamped_sessions
    schedule: list[tuple[int, int]] = []
    for sess_idx in range(1, clamped_sessions + 1):
        turns_in_this_session = base_per_session + (1 if sess_idx <= remainder else 0)
        for sess_turn_idx in range(1, turns_in_this_session + 1):
            schedule.append((sess_idx, sess_turn_idx))
    return schedule


def _choose_turns_for_hour(
    turns_per_hour: int | None,
    session_idx: int,
    total_sessions: int,
    hour_idx: int,
    hours_per_session: int,
    rng: random.Random | None,
) -> int:
    """Pick 2-5 turns for a specific hour of play (fixed if turns_per_hour given, else dynamic 2-5)."""
    if turns_per_hour is not None:
        return max(MIN_TURNS_PER_HOUR, min(MAX_TURNS_PER_HOUR, turns_per_hour))

    roller = rng or random
    # Slight natural pacing bias: climax hours lean 3-5 turns, opening/middle hours 2-4 turns
    is_final_hour_of_campaign = session_idx == total_sessions and hour_idx == hours_per_session
    if is_final_hour_of_campaign:
        return roller.randint(3, MAX_TURNS_PER_HOUR)
    if hour_idx == hours_per_session:
        return roller.randint(3, 4)
    return roller.randint(MIN_TURNS_PER_HOUR, MAX_TURNS_PER_HOUR)


def _assign_turn_types_for_session(
    turn_count: int,
    is_final_session: bool,
) -> list[str]:
    """Build a lively mix of roleplay, exploration, and battle beats across a session's turns.

    Guarantees at least one 'roleplay' turn and one 'battle' turn whenever turn_count >= 2.
    """
    if turn_count <= 0:
        return []
    if turn_count == 1:
        return ["battle" if is_final_session else "roleplay"]
    if turn_count == 2:
        return ["roleplay", "battle"]

    # Rich tabletop rhythm: roleplay opener -> exploration/roleplay/battle cycles -> dramatic battle/climax
    cycle = ["roleplay", "exploration", "battle", "roleplay", "battle"]
    types: list[str] = ["roleplay"]
    for idx in range(1, turn_count - 1):
        types.append(cycle[idx % len(cycle)])
    # End every session on a decisive battle (or climactic battle on the final session)
    types.append("battle")

    # Double-check both roleplay and battle are present
    if "roleplay" not in types:
        types[0] = "roleplay"
    if "battle" not in types:
        types[-1] = "battle"
    return types


def _build_full_playthrough_plan(
    campaign_data: dict[str, Any],
    turns_per_hour: int | None = None,
    max_turns: int | None = None,
    rng: random.Random | None = None,
) -> tuple[list[dict[str, Any]], int, int]:
    """Create the ordered turn-by-turn plan `(slots, session_count, total_hours)`.

    Each slot dict specifies:
      - `turnNumber` (1-based overall)
      - `sessionNumber` (1-based)
      - `sessionTurnNumber` (1-based within session)
      - `hourNumber` (1-based hour within session)
      - `hourTurnNumber` (1-based turn within that hour)
      - `turnsInHour` (2..5 when using hour-based pacing)
      - `turnType` ('roleplay' | 'battle' | 'exploration')
      - `targetStepIndex` (0-based plot step target)
    """
    steps = [s for s in (campaign_data.get("mainPlotSteps") or []) if isinstance(s, dict)]
    session_count, hours_per_session = _resolve_campaign_sessions_and_hours(campaign_data)

    slots: list[dict[str, Any]] = []

    if max_turns is not None:
        # Explicit turn-count override mode (used by callers/tests that request exact N turns)
        eff_sessions = max(1, min(max_turns, session_count))
        schedule = _build_turn_session_schedule(max_turns, eff_sessions)
        by_session: dict[int, list[int]] = {}
        for overall_idx, (s_num, _s_turn) in enumerate(schedule, start=1):
            by_session.setdefault(s_num, []).append(overall_idx)

        total_hours = 0
        overall_counter = 0
        for s_num in sorted(by_session.keys()):
            sess_turn_count = len(by_session[s_num])
            eff_hours = max(1, min(hours_per_session, (sess_turn_count + MIN_TURNS_PER_HOUR - 1) // MIN_TURNS_PER_HOUR))
            total_hours += eff_hours
            hour_schedule = _build_turn_session_schedule(sess_turn_count, eff_hours)
            turn_types = _assign_turn_types_for_session(
                sess_turn_count, is_final_session=(s_num == eff_sessions)
            )
            counts_per_hour: dict[int, int] = {}
            for h_num, _ht in hour_schedule:
                counts_per_hour[h_num] = counts_per_hour.get(h_num, 0) + 1

            for s_turn_idx, ((h_num, h_turn_idx), t_type) in enumerate(
                zip(hour_schedule, turn_types), start=1
            ):
                overall_counter += 1
                slots.append(
                    {
                        "turnNumber": overall_counter,
                        "sessionNumber": s_num,
                        "sessionTurnNumber": s_turn_idx,
                        "hourNumber": h_num,
                        "hourTurnNumber": h_turn_idx,
                        "turnsInHour": counts_per_hour[h_num],
                        "turnType": t_type,
                    }
                )
        final_session_count = eff_sessions
    else:
        # Standard hour-based mode: every hour of every session has 2-5 turns!
        total_hours = session_count * hours_per_session
        overall_counter = 0
        for s_num in range(1, session_count + 1):
            hour_counts: list[int] = [
                _choose_turns_for_hour(
                    turns_per_hour=turns_per_hour,
                    session_idx=s_num,
                    total_sessions=session_count,
                    hour_idx=h_num,
                    hours_per_session=hours_per_session,
                    rng=rng,
                )
                for h_num in range(1, hours_per_session + 1)
            ]
            sess_total_turns = sum(hour_counts)
            turn_types = _assign_turn_types_for_session(
                sess_total_turns, is_final_session=(s_num == session_count)
            )
            s_turn_idx = 0
            for h_num, h_count in enumerate(hour_counts, start=1):
                for h_turn_idx in range(1, h_count + 1):
                    s_turn_idx += 1
                    overall_counter += 1
                    slots.append(
                        {
                            "turnNumber": overall_counter,
                            "sessionNumber": s_num,
                            "sessionTurnNumber": s_turn_idx,
                            "hourNumber": h_num,
                            "hourTurnNumber": h_turn_idx,
                            "turnsInHour": h_count,
                            "turnType": turn_types[s_turn_idx - 1],
                        }
                    )
        final_session_count = session_count

    # Assign smooth plot-step pacing targets across all slots
    total_slots = len(slots)
    for idx, slot in enumerate(slots):
        if steps:
            step_idx = min(len(steps) - 1, int((idx / max(1, total_slots)) * len(steps)))
            if idx == total_slots - 1:
                step_idx = len(steps) - 1
            slot["targetStepIndex"] = step_idx
            slot["stepTitle"] = str(steps[step_idx].get("title") or f"Step {step_idx + 1}")
        else:
            slot["targetStepIndex"] = 0
            slot["stepTitle"] = "Adventure Arc"

    return slots, final_session_count, total_hours


def _group_turns_into_sessions(
    chapters: list[dict[str, Any]],
    planned_sessions: int | None = None,
) -> list[dict[str, Any]]:
    """Group played turns into ordered sessions with per-session turn numbering, hours, and breakdowns."""
    if not chapters:
        return []

    has_explicit_sessions = all(
        isinstance(ch.get("sessionNumber"), int) and ch["sessionNumber"] >= 1
        for ch in chapters
    )
    grouped: dict[int, list[dict[str, Any]]] = {}

    if has_explicit_sessions:
        for ch in chapters:
            s_num = int(ch["sessionNumber"])
            grouped.setdefault(s_num, []).append(ch)
    else:
        sess_count = max(
            1, min(len(chapters), planned_sessions or max(1, (len(chapters) + 1) // 2))
        )
        schedule = _build_turn_session_schedule(len(chapters), sess_count)
        for ch, (s_num, s_turn) in zip(chapters, schedule):
            ch["sessionNumber"] = s_num
            ch["sessionTurnNumber"] = s_turn
            grouped.setdefault(s_num, []).append(ch)

    sessions: list[dict[str, Any]] = []
    for ordered_idx, raw_sess_num in enumerate(sorted(grouped.keys()), start=1):
        turns = grouped[raw_sess_num]
        plot_arcs: list[str] = []
        roll_count = 0
        roleplay_count = 0
        battle_count = 0
        exploration_count = 0
        hours_seen: set[int] = set()

        for local_turn_idx, turn in enumerate(turns, start=1):
            turn["sessionNumber"] = ordered_idx
            turn["sessionTurnNumber"] = local_turn_idx
            h_num = _parse_int(turn.get("hourNumber"), 1)
            if h_num < 1:
                h_num = 1
            turn["hourNumber"] = h_num
            hours_seen.add(h_num)

            t_type = str(turn.get("turnType") or "roleplay").strip().lower()
            if t_type not in VALID_TURN_TYPES:
                t_type = "roleplay"
            turn["turnType"] = t_type
            if t_type == "battle":
                battle_count += 1
            elif t_type == "exploration":
                exploration_count += 1
            else:
                roleplay_count += 1

            step_lbl = str(turn.get("stepTitle") or "").strip()
            if step_lbl and step_lbl not in plot_arcs:
                plot_arcs.append(step_lbl)
            if turn.get("roll") or turn.get("rollSummary"):
                roll_count += 1

        if plot_arcs:
            session_title = " & ".join(plot_arcs[:2])
        else:
            first_ch_title = str(turns[0].get("chapterTitle") or "").strip()
            session_title = first_ch_title or f"Adventure Session {ordered_idx}"

        sessions.append(
            {
                "sessionNumber": ordered_idx,
                "sessionTitle": session_title,
                "plotArcs": plot_arcs,
                "hourCount": max(1, len(hours_seen)),
                "turnCount": len(turns),
                "rollCount": roll_count,
                "roleplayCount": roleplay_count,
                "battleCount": battle_count,
                "explorationCount": exploration_count,
                "turns": turns,
            }
        )

    return sessions


def _summarize_campaign_brief(
    campaign_data: dict[str, Any],
    party_state: list[dict[str, Any]],
    current_step_idx: int,
    completed_steps: list[int],
) -> str:
    """Build a focused campaign brief for the autonomous AI playthrough."""
    steps = campaign_data.get("mainPlotSteps") or []
    step_lines: list[str] = []
    for idx, step in enumerate(steps):
        if not isinstance(step, dict):
            continue
        tags: list[str] = []
        if idx == current_step_idx:
            tags.append("CURRENT")
        if idx in completed_steps:
            tags.append("COMPLETED")
        tag_str = f" [{' | '.join(tags)}]" if tags else ""
        desc = _strip_html(step.get("description", ""))
        step_lines.append(f"  Step {idx}: {step.get('title', 'Untitled')}{tag_str} — {desc}")

    npcs = campaign_data.get("mainCharacters") or []
    npc_lines = [
        f"  - {n.get('name', 'NPC')} ({n.get('role', 'NPC')}): {_strip_html(n.get('description', ''))}"
        for n in npcs
        if isinstance(n, dict)
    ]

    monsters = campaign_data.get("monsters") or []
    monster_lines = [
        f"  - {m.get('name', 'Monster')} (AC {(m.get('stats') or {}).get('AC', 12)}, "
        f"HP {(m.get('stats') or {}).get('HP', 15)}, CR {(m.get('stats') or {}).get('CR', '?')})"
        for m in monsters
        if isinstance(m, dict)
    ]

    twists = campaign_data.get("generatedPlotTwists") or []
    twist_lines = [
        f"  - {t.get('title', '')}: {_strip_html(t.get('description', ''))}"
        for t in twists
        if isinstance(t, dict)
    ]

    party_lines = [
        f"  - {m['name']} ({m['race']} {m['characterClass']} Lvl {m['level']}) "
        f"HP {m['hp']}/{m['maxHp']}, AC {m['ac']}"
        for m in party_state
    ]

    return (
        f"CAMPAIGN: {campaign_data.get('title', 'Untitled Campaign')}\n"
        f"SETTING: {_strip_html(campaign_data.get('setting', ''))}\n"
        f"ATMOSPHERE: {_strip_html(campaign_data.get('atmosphere', ''))}\n"
        f"SETUP: {_strip_html(campaign_data.get('setup', ''))}\n"
        f"STARTING POINT: {_strip_html((campaign_data.get('startingPointImage') or {}).get('description', ''))}\n\n"
        f"MAIN PLOT STEPS (total {len(steps)}):\n" + ("\n".join(step_lines) or "  None") + "\n\n"
        f"KEY NPCS (use for Roleplay turns):\n" + ("\n".join(npc_lines) or "  None") + "\n\n"
        f"MONSTERS (use for Battle turns):\n" + ("\n".join(monster_lines) or "  None") + "\n\n"
        f"PLOT TWISTS:\n" + ("\n".join(twist_lines) or "  None") + "\n\n"
        f"PARTY STATUS:\n" + ("\n".join(party_lines) or "  None") + "\n"
    )


class CampaignAutoPlayer:
    """Autonomously plays a D&D 5e campaign in memory and binds the result into a Chronicle PDF."""

    templates_path = (Path(__file__).parent / "templates").resolve()

    def __init__(
        self,
        campaigns_dir: Path | str | None = None,
        text_client: TextGenerationInterface | None = None,
        image_client: ImageGenerationInterface | None = None,
        open5e_client: Open5eClient | None = None,
        rng: random.Random | None = None,
    ) -> None:
        self.campaigns_dir = Path(campaigns_dir).resolve() if campaigns_dir is not None else None
        self.open5e_client = open5e_client or get_open5e_client()
        self.rule_engine = Open5eRuleEngine(self.open5e_client)
        self.rng = rng

        debug_mode = os.environ.get("FLASK_DEBUG") == "1"
        in_test_env = "pytest" in sys.modules or "PYTEST_CURRENT_TEST" in os.environ

        if text_client is not None:
            self.text_client = text_client
        else:
            self.text_client = MockTextClient() if debug_mode else GeminiTextClient()

        if image_client is not None:
            self.image_client = image_client
        else:
            self.image_client = (
                MockImageClient() if (debug_mode or in_test_env) else RunwareImageClient()
            )

    def _roll_for_slot(
        self,
        slot: dict[str, Any],
        spotlight_member: dict[str, Any],
        spotlight_pc: dict[str, Any],
        monsters: list[dict[str, Any]],
        is_final_turn: bool,
    ) -> tuple[dict[str, Any], str]:
        """Roll a real D&D 5e check or combat attack tailored to roleplay, battle, or exploration."""
        t_type = slot["turnType"]
        pb = max(2, _parse_int((spotlight_pc.get("stats") or {}).get("PB"), 2))

        if t_type == "battle":
            monster = monsters[(slot["turnNumber"] - 1) % len(monsters)] if monsters else {}
            m_name = str(monster.get("name") or "Hostile Foe")
            m_ac = max(11, min(19, _parse_int((monster.get("stats") or {}).get("AC"), 13)))
            best_atk_mod = max(
                _ability_mod_for_pc(spotlight_pc, "Str"),
                _ability_mod_for_pc(spotlight_pc, "Dex"),
                _ability_mod_for_pc(spotlight_pc, "Int"),
            )
            roll_obj = roll_dice_expression(
                "1d20",
                label=f"Attack vs {m_name}",
                bonus_override=best_atk_mod + pb,
                rng=self.rng,
            )
            roll_obj["dc"] = m_ac
            roll_obj["targetAc"] = m_ac
            hit = True if roll_obj["isNat20"] else (False if roll_obj["isNat1"] else roll_obj["total"] >= m_ac)
            roll_obj["passed"] = hit
            dmg_note = ""
            if hit:
                dmg_expr = "2d8" if roll_obj["isNat20"] else "1d8"
                dmg_roll = roll_dice_expression(
                    dmg_expr,
                    label="Damage",
                    bonus_override=max(1, best_atk_mod),
                    rng=self.rng,
                )
                roll_obj["damage"] = dmg_roll["total"]
                dmg_note = f" — {dmg_roll['total']} dmg!"
            outcome = "CRITICAL HIT" if roll_obj["isNat20"] else ("HIT" if hit else ("CRITICAL MISS" if roll_obj["isNat1"] else "MISS"))
            summary = (
                f"{spotlight_member['name']} rolled {roll_obj['label']}: "
                f"{roll_obj['expression']} -> {roll_obj['rolls']} = {roll_obj['total']} "
                f"vs AC {m_ac} [{outcome}]{dmg_note}"
            )
            return roll_obj, summary

        if t_type == "roleplay":
            rp_checks = (
                ("Persuasion Check", "Cha", 12),
                ("Insight Check", "Wis", 12),
                ("Intimidation Check", "Cha", 13),
                ("Deception Check", "Cha", 13),
            )
            label, ability, dc = rp_checks[(slot["turnNumber"] - 1) % len(rp_checks)]
            mod = _ability_mod_for_pc(spotlight_pc, ability) + pb
            roll_obj = roll_dice_expression(
                "1d20",
                label=label,
                bonus_override=mod,
                rng=self.rng,
            )
            roll_obj["dc"] = dc
            passed = True if roll_obj["isNat20"] else (False if roll_obj["isNat1"] else roll_obj["total"] >= dc)
            roll_obj["passed"] = passed
            outcome = "SUCCESS" if passed else "COMPLICATION"
            nat_str = " (NATURAL 20!)" if roll_obj["isNat20"] else (" (NATURAL 1!)" if roll_obj["isNat1"] else "")
            summary = (
                f"{spotlight_member['name']} rolled {label}: "
                f"{roll_obj['expression']} -> {roll_obj['rolls']} = {roll_obj['total']} "
                f"vs DC {dc} [{outcome}]{nat_str}"
            )
            return roll_obj, summary

        # Exploration turn
        exp_checks = (
            ("Perception Check", "Wis", 12),
            ("Investigation Check", "Int", 12),
            ("Stealth Check", "Dex", 13),
            ("Survival Check", "Wis", 12),
        )
        label, ability, dc = exp_checks[(slot["turnNumber"] - 1) % len(exp_checks)]
        if is_final_turn:
            dc = 14
        mod = _ability_mod_for_pc(spotlight_pc, ability) + pb
        roll_obj = roll_dice_expression(
            "1d20",
            label=label,
            bonus_override=mod,
            rng=self.rng,
        )
        roll_obj["dc"] = dc
        passed = True if roll_obj["isNat20"] else (False if roll_obj["isNat1"] else roll_obj["total"] >= dc)
        roll_obj["passed"] = passed
        outcome = "SUCCESS" if passed else "FAILURE"
        nat_str = " (NATURAL 20!)" if roll_obj["isNat20"] else (" (NATURAL 1!)" if roll_obj["isNat1"] else "")
        summary = (
            f"{spotlight_member['name']} rolled {label}: "
            f"{roll_obj['expression']} -> {roll_obj['rolls']} = {roll_obj['total']} "
            f"vs DC {dc} [{outcome}]{nat_str}"
        )
        return roll_obj, summary

    def play_campaign_in_memory(
        self,
        campaign_id: str,
        campaign_data: dict[str, Any],
        max_turns: int | None = None,
        turns_per_hour: int | None = None,
        include_scene_images: bool = False,
        on_progress: Callable[[str, int, int, int], None] | None = None,
    ) -> dict[str, Any]:
        """Simulate a complete multi-session playthrough in memory (2-5 turns/hour with roleplay & battle)."""
        steps = [s for s in (campaign_data.get("mainPlotSteps") or []) if isinstance(s, dict)]
        pcs = [p for p in (campaign_data.get("playerCharacters") or []) if isinstance(p, dict)]
        monsters = [m for m in (campaign_data.get("monsters") or []) if isinstance(m, dict)]

        if turns_per_hour is not None:
            if isinstance(turns_per_hour, bool) or not isinstance(turns_per_hour, int):
                raise ValueError("turnsPerHour must be an integer between 2 and 5.")
            if turns_per_hour < MIN_TURNS_PER_HOUR or turns_per_hour > MAX_TURNS_PER_HOUR:
                raise ValueError(
                    f"turnsPerHour must be between {MIN_TURNS_PER_HOUR} and {MAX_TURNS_PER_HOUR}."
                )

        if max_turns is not None:
            if isinstance(max_turns, bool) or not isinstance(max_turns, int):
                raise ValueError("maxTurns must be an integer.")
            if max_turns < MIN_AUTOPLAY_TURNS or max_turns > MAX_AUTOPLAY_TURNS:
                raise ValueError(
                    f"maxTurns must be between {MIN_AUTOPLAY_TURNS} and {MAX_AUTOPLAY_TURNS}."
                )

        plan_slots, planned_sessions, total_hours = _build_full_playthrough_plan(
            campaign_data=campaign_data,
            turns_per_hour=turns_per_hour,
            max_turns=max_turns,
            rng=self.rng,
        )
        total_turns = len(plan_slots)

        party_state = _build_party_state(campaign_data, player_index=0) if pcs else [
            {
                "index": 0,
                "name": "The Adventuring Party",
                "characterClass": "Adventurers",
                "race": "Mixed",
                "level": max(1, _parse_int(campaign_data.get("characterLevel"), 2)),
                "role": "player",
                "hp": 20,
                "maxHp": 20,
                "ac": 14,
                "initiativeMod": 1,
                "conditions": [],
                "imageUrl": "",
            }
        ]

        current_step_idx = 0
        completed_steps: list[int] = []
        chapters: list[dict[str, Any]] = []
        prior_summaries: list[str] = []
        total_rolls = 0
        nat20_count = 0
        nat1_count = 0
        epilogue_text = ""

        if on_progress:
            on_progress(
                f"Assembling party for {planned_sessions} session(s) ({total_hours} hrs, {total_turns} turns)…",
                5,
                0,
                total_turns,
            )

        # Group planned slots by session, then chunk each session into fast AI batches (up to MAX_TURNS_PER_AI_BATCH)
        session_batches: list[list[dict[str, Any]]] = []
        for s_num in range(1, planned_sessions + 1):
            sess_slots = [sl for sl in plan_slots if sl["sessionNumber"] == s_num]
            for start in range(0, len(sess_slots), MAX_TURNS_PER_AI_BATCH):
                session_batches.append(sess_slots[start : start + MAX_TURNS_PER_AI_BATCH])

        turns_done = 0
        for batch_idx, batch_slots in enumerate(session_batches):
            is_final_batch = batch_idx == len(session_batches) - 1
            s_num = batch_slots[0]["sessionNumber"]
            first_hr = batch_slots[0]["hourNumber"]
            last_hr = batch_slots[-1]["hourNumber"]
            hr_label = f"Hour {first_hr}" if first_hr == last_hr else f"Hours {first_hr}–{last_hr}"

            if on_progress:
                pct = 8 + int((turns_done / max(1, total_turns)) * 72)
                on_progress(
                    f"AI playing Session {s_num} of {planned_sessions} ({hr_label}, "
                    f"Turns {batch_slots[0]['sessionTurnNumber']}–{batch_slots[-1]['sessionTurnNumber']})…",
                    pct,
                    turns_done,
                    total_turns,
                )

            # Pre-roll real 5e dice for every turn in this batch
            prepared_slots: list[dict[str, Any]] = []
            for slot in batch_slots:
                spotlight_idx = (slot["turnNumber"] - 1) % len(party_state)
                spotlight_member = party_state[spotlight_idx]
                spotlight_pc = pcs[spotlight_idx] if spotlight_idx < len(pcs) else {}
                is_final_turn = slot["turnNumber"] == total_turns

                roll_obj, roll_summary = self._roll_for_slot(
                    slot=slot,
                    spotlight_member=spotlight_member,
                    spotlight_pc=spotlight_pc,
                    monsters=monsters,
                    is_final_turn=is_final_turn,
                )
                total_rolls += 1
                if roll_obj.get("isNat20"):
                    nat20_count += 1
                if roll_obj.get("isNat1"):
                    nat1_count += 1

                prepared_slots.append(
                    {
                        "slot": slot,
                        "spotlightMember": spotlight_member,
                        "roll": roll_obj,
                        "rollSummary": roll_summary,
                    }
                )

            batch_result = self._invoke_autoplay_batch(
                campaign_data=campaign_data,
                party_state=party_state,
                current_step_idx=current_step_idx,
                completed_steps=completed_steps,
                prior_summaries=prior_summaries,
                prepared_slots=prepared_slots,
                session_num=s_num,
                total_sessions=planned_sessions,
                total_turns=total_turns,
                is_final_batch=is_final_batch,
            )

            ai_turns = list(batch_result.turns)
            # Pad gracefully if model returned fewer items than requested
            while len(ai_turns) < len(prepared_slots):
                missing_prep = prepared_slots[len(ai_turns)]
                mslot = missing_prep["slot"]
                mhero = missing_prep["spotlightMember"]["name"]
                ai_turns.append(
                    AutoPlayTurnSchema(
                        chapterTitle=f"{mslot['turnType'].title()}: {mslot['stepTitle']}",
                        turnType=mslot["turnType"],
                        heroSpeaker=mhero,
                        heroAction=f"{mhero} presses forward during {mslot['stepTitle']}.",
                        dmNarration=(
                            f"The party handles the {mslot['turnType']} beat with determination. "
                            f"{missing_prep['rollSummary']}."
                        ),
                    )
                )

            if batch_result.epilogue.strip():
                epilogue_text = batch_result.epilogue.strip()

            for prep, turn_res in zip(prepared_slots, ai_turns):
                slot = prep["slot"]
                turn_num = slot["turnNumber"]
                spotlight_member = prep["spotlightMember"]
                step_title = slot["stepTitle"]
                target_step_idx = slot["targetStepIndex"]

                # Apply HP deltas cleanly in memory
                applied_hp_changes: list[dict[str, Any]] = []
                for chg in turn_res.hpChanges:
                    target_lower = chg.targetName.strip().lower()
                    if not target_lower or chg.delta == 0:
                        continue
                    for member in party_state:
                        if member["name"].lower() == target_lower:
                            prev_hp = _parse_int(member.get("hp"), 0)
                            member["hp"] = max(0, min(member["maxHp"], prev_hp + chg.delta))
                            applied_hp_changes.append(
                                {
                                    "targetName": member["name"],
                                    "delta": chg.delta,
                                    "reason": chg.reason,
                                    "hpAfter": member["hp"],
                                    "maxHp": member["maxHp"],
                                }
                            )
                            break

                # Advance plot step progression
                next_step = turn_res.advanceToStepIndex
                if next_step is not None and 0 <= next_step < len(steps) and next_step > current_step_idx:
                    for done_idx in range(current_step_idx, next_step):
                        if done_idx not in completed_steps:
                            completed_steps.append(done_idx)
                    current_step_idx = next_step
                elif target_step_idx > current_step_idx:
                    for done_idx in range(current_step_idx, target_step_idx):
                        if done_idx not in completed_steps:
                            completed_steps.append(done_idx)
                    current_step_idx = target_step_idx

                # Optional scene image generation (generated when requested)
                scene_image: dict[str, str] | None = None
                if include_scene_images and self.image_client is not None:
                    # Generate per-turn for compact runs (<= 10 turns) or 1 keyframe per hour for long runs
                    should_illustrate = total_turns <= 10 or slot["hourTurnNumber"] == 1
                    if should_illustrate:
                        scene_image = self._generate_chapter_image(
                            campaign_id=campaign_id,
                            campaign_data=campaign_data,
                            turn_num=turn_num,
                            chapter_title=turn_res.chapterTitle,
                            prompt_hint=turn_res.sceneImagePrompt or turn_res.dmNarration[:220],
                        )

                turn_type = (turn_res.turnType or slot["turnType"]).strip().lower()
                if turn_type not in VALID_TURN_TYPES:
                    turn_type = slot["turnType"]

                chapter_entry: dict[str, Any] = {
                    "turnNumber": turn_num,
                    "sessionNumber": slot["sessionNumber"],
                    "sessionTurnNumber": slot["sessionTurnNumber"],
                    "hourNumber": slot["hourNumber"],
                    "hourTurnNumber": slot["hourTurnNumber"],
                    "turnType": turn_type,
                    "chapterTitle": turn_res.chapterTitle.strip()
                    or f"Turn {slot['sessionTurnNumber']}: {step_title}",
                    "stepTitle": step_title,
                    "heroSpeaker": turn_res.heroSpeaker.strip() or spotlight_member["name"],
                    "heroAction": turn_res.heroAction.strip(),
                    "dmNarration": turn_res.dmNarration.strip(),
                    "dmParagraphs": [
                        p.strip()
                        for p in re.split(r"\n+", turn_res.dmNarration.strip())
                        if p.strip()
                    ],
                    "companionMoments": [c.model_dump() for c in turn_res.companionMoments],
                    "hpChanges": applied_hp_changes,
                    "roll": prep["roll"],
                    "rollSummary": prep["rollSummary"],
                    "sceneImage": scene_image,
                }
                chapters.append(chapter_entry)
                turns_done += 1

                if turn_res.epilogue.strip():
                    epilogue_text = turn_res.epilogue.strip()

            # Compact running summary per batch for prompt continuity
            last_entry = chapters[-1]
            prior_summaries.append(
                f"Session {s_num} ({hr_label}, {len(batch_slots)} turns): "
                f"Ended with [{last_entry['turnType'].upper()}] {last_entry['chapterTitle']} — "
                f"{last_entry['dmNarration'][:190]}"
            )

            # Between sessions, simulate a Long Rest recovery so multi-session campaigns stay viable
            if not is_final_batch:
                next_s_num = session_batches[batch_idx + 1][0]["sessionNumber"]
                if next_s_num > s_num:
                    for member in party_state:
                        if _parse_int(member.get("hp"), 0) > 0:
                            member["hp"] = member["maxHp"]
                        else:
                            member["hp"] = max(1, member["maxHp"] // 2)

        if steps and current_step_idx not in completed_steps:
            completed_steps.append(current_step_idx)

        if not epilogue_text:
            surviving = [m["name"] for m in party_state if _parse_int(m.get("hp"), 0) > 0]
            names_str = ", ".join(surviving) if surviving else "the heroes"
            epilogue_text = (
                f"As the dust settles over {campaign_data.get('title', 'the realm')}, "
                f"{names_str} emerge victorious from the trials recorded across {planned_sessions} "
                f"sessions of adventure. Tales of their courage will echo across "
                f"{_strip_html(campaign_data.get('setting', '')) or 'the land'} for years to come."
            )

        completed_steps = sorted(set(completed_steps))
        surviving_count = sum(1 for m in party_state if _parse_int(m.get("hp"), 0) > 0)
        sessions = _group_turns_into_sessions(chapters, planned_sessions=planned_sessions)

        roleplay_turns = sum(s["roleplayCount"] for s in sessions)
        battle_turns = sum(s["battleCount"] for s in sessions)
        exploration_turns = sum(s["explorationCount"] for s in sessions)
        total_hours_played = sum(s["hourCount"] for s in sessions)

        chronicle: dict[str, Any] = {
            "campaignId": campaign_id,
            "title": str(campaign_data.get("title") or "Untitled Campaign"),
            "setting": _strip_html(campaign_data.get("setting", "")),
            "atmosphere": _strip_html(campaign_data.get("atmosphere", "")),
            "setup": _strip_html(campaign_data.get("setup", "")),
            "startingPointImage": copy.deepcopy(campaign_data.get("startingPointImage") or {}),
            "mapImagePrompt": copy.deepcopy(campaign_data.get("mapImagePrompt") or {}),
            "partyFinalState": party_state,
            "sessions": sessions,
            "chapters": chapters,
            "epilogue": epilogue_text,
            "epilogueParagraphs": [
                p.strip() for p in re.split(r"\n+", epilogue_text) if p.strip()
            ],
            "stats": {
                "sessionsPlayed": len(sessions),
                "totalHours": total_hours_played,
                "turnsPlayed": len(chapters),
                "roleplayTurns": roleplay_turns,
                "battleTurns": battle_turns,
                "explorationTurns": exploration_turns,
                "totalPlotSteps": len(steps),
                "completedPlotSteps": len(completed_steps),
                "totalRolls": total_rolls,
                "nat20Count": nat20_count,
                "nat1Count": nat1_count,
                "partySize": len(party_state),
                "survivingParty": surviving_count,
            },
            "generatedAt": _now_iso(),
        }
        return chronicle

    def _invoke_autoplay_batch(
        self,
        campaign_data: dict[str, Any],
        party_state: list[dict[str, Any]],
        current_step_idx: int,
        completed_steps: list[int],
        prior_summaries: list[str],
        prepared_slots: list[dict[str, Any]],
        session_num: int,
        total_sessions: int,
        total_turns: int,
        is_final_batch: bool,
    ) -> AutoPlayBatchSchema:
        brief = _summarize_campaign_brief(
            campaign_data=campaign_data,
            party_state=party_state,
            current_step_idx=current_step_idx,
            completed_steps=completed_steps,
        )
        history_block = "\n".join(f"  - {s}" for s in prior_summaries[-6:]) or "  (Opening session)"

        slot_lines: list[str] = []
        for idx, prep in enumerate(prepared_slots, start=1):
            sl = prep["slot"]
            hero_name = prep["spotlightMember"]["name"]
            t_type = sl["turnType"]
            guidance = (
                "Rich in-character ROLEPLAY dialogue with NPCs or party banter, character motivations, and dramatic tension."
                if t_type == "roleplay"
                else (
                    "Tactical D&D 5e BATTLE turn with spells, weapon clashes, positioning, monster counterattacks, and realistic HP deltas."
                    if t_type == "battle"
                    else "Atmospheric EXPLORATION turn with clues, traps, puzzles, or travel discoveries."
                )
            )
            slot_lines.append(
                f"  Slot {idx} | Session {sl['sessionNumber']} Hour {sl['hourNumber']} "
                f"Turn {sl['sessionTurnNumber']} (Overall {sl['turnNumber']}/{total_turns}) | "
                f"TYPE={t_type.upper()} | Spotlight={hero_name} | PlotStep={sl['stepTitle']} | "
                f"Roll={prep['rollSummary']} | Direction: {guidance}"
            )

        finale_instruction = (
            "THIS IS THE FINAL BATCH OF THE FINAL SESSION. Make the last turn a memorable climax "
            "resolving the campaign's central threat, set campaignCompleted=true on the final turn, "
            "and populate epilogue with a 1-2 paragraph aftermath."
            if is_final_batch
            else (
                f"Advance Session {session_num} of {total_sessions} briskly through these planned "
                f"roleplay, exploration, and battle beats while preserving continuity."
            )
        )

        prompt = (
            f"{AUTOPLAY_BATCH_MARKER}\n"
            f"Session: {session_num} of {total_sessions}\n"
            f"Requested Turn Count in this batch: {len(prepared_slots)}\n"
            f"{finale_instruction}\n"
            f"Return ONLY valid JSON matching AutoPlayBatchSchema with EXACTLY {len(prepared_slots)} "
            f"item(s) in `turns`, preserving each slot's TYPE (roleplay/battle/exploration), Spotlight hero, "
            f"and dice roll outcome.\n\n"
            f"{brief}\n"
            f"STORY SO FAR:\n{history_block}\n\n"
            f"PLANNED TURN SLOTS TO NARRATE:\n" + "\n".join(slot_lines) + "\n"
        )

        raw = self.text_client.generate_text(
            prompt=prompt,
            schema=AutoPlayBatchSchema.model_json_schema(),
        )
        parsed = _extract_json_object(raw)
        if "turns" not in parsed and "dmNarration" in parsed:
            # Graceful fallback if a custom mock/test returns a single AutoPlayTurnSchema
            single = AutoPlayTurnSchema.model_validate(parsed)
            return AutoPlayBatchSchema(turns=[single], epilogue=single.epilogue)
        return AutoPlayBatchSchema.model_validate(parsed)

    def _generate_chapter_image(
        self,
        campaign_id: str,
        campaign_data: dict[str, Any],
        turn_num: int,
        chapter_title: str,
        prompt_hint: str,
    ) -> dict[str, str] | None:
        if self.image_client is None:
            return None
        clean_prompt = _strip_html(prompt_hint).strip() or f"Fantasy D&D scene: {chapter_title}"
        context_str = (
            f"Campaign: {campaign_data.get('title', 'D&D Adventure')}. "
            f"Setting: {_strip_html(campaign_data.get('setting', ''))}. "
            f"Detailed D&D 5e fantasy painting, no text or labels."
        )
        try:
            generated = self.image_client.generate_images(
                [
                    {
                        "prompt": clean_prompt,
                        "context": context_str,
                        "aspectRatio": "landscape",
                    }
                ]
            )
        except Exception as exc:  # noqa: BLE001 - never fail playthrough on image error
            logger.warning("Auto-play scene image failed for %s turn %s: %s", campaign_id, turn_num, exc)
            return None

        raw_url = ""
        if isinstance(generated, dict):
            candidate = generated.get(clean_prompt)
            if isinstance(candidate, str) and candidate.strip():
                raw_url = candidate.strip()
            else:
                for val in generated.values():
                    if isinstance(val, str) and val.strip():
                        raw_url = val.strip()
                        break
        if not raw_url:
            return None

        final_url = raw_url
        if self.campaigns_dir is not None and campaign_id:
            final_url = localize_single_image_url(
                raw_url=raw_url,
                campaigns_dir=self.campaigns_dir,
                campaign_id=campaign_id,
                prefix=f"autoplay_ch_{turn_num}",
            )
        return {
            "url": final_url,
            "prompt": clean_prompt,
            "caption": chapter_title,
        }

    @classmethod
    def render_chronicle_html(
        cls,
        chronicle: dict[str, Any],
        campaigns_dir: Path | str | None = None,
    ) -> str:
        """Render an in-memory AI playthrough chronicle into session-organized printable HTML."""
        payload = copy.deepcopy(chronicle)
        if not payload.get("sessions") and payload.get("chapters"):
            payload["sessions"] = _group_turns_into_sessions(payload["chapters"])
        stats = payload.setdefault("stats", {})
        sessions_list = payload.get("sessions") or []
        stats.setdefault("sessionsPlayed", len(sessions_list))
        stats.setdefault("totalHours", sum(s.get("hourCount", 1) for s in sessions_list))
        stats.setdefault("roleplayTurns", sum(s.get("roleplayCount", 0) for s in sessions_list))
        stats.setdefault("battleTurns", sum(s.get("battleCount", 0) for s in sessions_list))

        # Resolve local campaign image URLs to file:// URIs so WeasyPrint embeds them offline
        if isinstance(payload.get("startingPointImage"), dict):
            payload["startingPointImage"]["url"] = _resolve_local_image_uri(
                payload["startingPointImage"].get("url"), campaigns_dir
            )
        if isinstance(payload.get("mapImagePrompt"), dict):
            payload["mapImagePrompt"]["url"] = _resolve_local_image_uri(
                payload["mapImagePrompt"].get("url"), campaigns_dir
            )
        for member in payload.get("partyFinalState") or []:
            if isinstance(member, dict) and member.get("imageUrl"):
                member["imageUrl"] = _resolve_local_image_uri(member.get("imageUrl"), campaigns_dir)
        for chapter in payload.get("chapters") or []:
            if isinstance(chapter, dict) and isinstance(chapter.get("sceneImage"), dict):
                chapter["sceneImage"]["url"] = _resolve_local_image_uri(
                    chapter["sceneImage"].get("url"), campaigns_dir
                )
        for session_obj in sessions_list:
            if not isinstance(session_obj, dict):
                continue
            for turn in session_obj.get("turns") or []:
                if isinstance(turn, dict) and isinstance(turn.get("sceneImage"), dict):
                    turn["sceneImage"]["url"] = _resolve_local_image_uri(
                        turn["sceneImage"].get("url"), campaigns_dir
                    )

        env = Environment(
            loader=FileSystemLoader(cls.templates_path),
            autoescape=select_autoescape(["html", "js", "j2"]),
        )
        return html.unescape(
            env.get_template("autoplay_pdf_template.html").render(payload)
        )

    @classmethod
    def render_chronicle_pdf(
        cls,
        chronicle: dict[str, Any],
        fetch_remote_images: bool = True,
        campaigns_dir: Path | str | None = None,
    ) -> bytes:
        """Render an in-memory AI playthrough chronicle into a styled printable PDF via WeasyPrint."""
        import weasyprint

        rendered_html = cls.render_chronicle_html(chronicle, campaigns_dir=campaigns_dir)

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
            base_url=str(cls.templates_path.parent / "web"),
            url_fetcher=url_fetcher,
        ).write_pdf()


class AutoPlayJobManager:
    """Thread-safe in-memory manager for background AI playthrough & Chronicle PDF jobs."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, dict[str, Any]] = {}

    def _prune_locked(self) -> None:
        now = time.monotonic()
        expired = [
            jid
            for jid, rec in self._jobs.items()
            if rec.get("status") in ("completed", "failed")
            and (now - float(rec.get("updatedMono", now))) > JOB_TTL_SECONDS
        ]
        for jid in expired:
            self._jobs.pop(jid, None)

        if len(self._jobs) > MAX_RETAINED_JOBS:
            ordered = sorted(
                self._jobs.items(),
                key=lambda kv: float(kv[1].get("createdMono", 0.0)),
            )
            for jid, rec in ordered:
                if len(self._jobs) <= MAX_RETAINED_JOBS:
                    break
                if rec.get("status") in ("completed", "failed"):
                    self._jobs.pop(jid, None)

    def start_job(
        self,
        campaign_id: str,
        campaign_data: dict[str, Any],
        campaigns_dir: Path | str,
        owner: str | None = None,
        max_turns: int | None = None,
        turns_per_hour: int | None = None,
        include_scene_images: bool = False,
        fetch_remote_images: bool = True,
        text_client: TextGenerationInterface | None = None,
        image_client: ImageGenerationInterface | None = None,
        run_async: bool = True,
    ) -> dict[str, Any]:
        """Create and launch a background in-memory AI playthrough + PDF export job."""
        if turns_per_hour is not None:
            if isinstance(turns_per_hour, bool) or not isinstance(turns_per_hour, int):
                raise ValueError("turnsPerHour must be an integer between 2 and 5.")
            if turns_per_hour < MIN_TURNS_PER_HOUR or turns_per_hour > MAX_TURNS_PER_HOUR:
                raise ValueError(
                    f"turnsPerHour must be between {MIN_TURNS_PER_HOUR} and {MAX_TURNS_PER_HOUR}."
                )

        if max_turns is not None:
            if isinstance(max_turns, bool) or not isinstance(max_turns, int):
                raise ValueError("maxTurns must be an integer.")
            if max_turns < MIN_AUTOPLAY_TURNS or max_turns > MAX_AUTOPLAY_TURNS:
                raise ValueError(
                    f"maxTurns must be between {MIN_AUTOPLAY_TURNS} and {MAX_AUTOPLAY_TURNS}."
                )

        sessions_count, hours_per_session = _resolve_campaign_sessions_and_hours(campaign_data)
        est_turns = (
            max_turns
            if max_turns is not None
            else sessions_count * hours_per_session * (turns_per_hour or DEFAULT_TURNS_PER_HOUR)
        )

        job_id = uuid.uuid4().hex[:12]
        now_mono = time.monotonic()
        title = str(campaign_data.get("title") or campaign_id)
        base_filename = safe_pdf_filename(f"{title} - AI Playthrough Chronicle")

        job_record: dict[str, Any] = {
            "jobId": job_id,
            "campaignId": campaign_id,
            "campaignTitle": title,
            "owner": (owner or "").strip().lower(),
            "status": "queued",
            "stage": "Preparing the AI Dungeon Master & party in memory…",
            "percent": 2,
            "currentTurn": 0,
            "totalTurns": est_turns,
            "pdfReady": False,
            "pdfFilename": base_filename,
            "pdfBytes": None,
            "summary": None,
            "error": None,
            "createdAt": _now_iso(),
            "updatedAt": _now_iso(),
            "createdMono": now_mono,
            "updatedMono": now_mono,
        }

        with self._lock:
            self._prune_locked()
            self._jobs[job_id] = job_record
            snapshot = self._serialize_locked(job_record)

        campaign_copy = copy.deepcopy(campaign_data)
        campaigns_dir_path = Path(campaigns_dir).resolve()

        def _worker() -> None:
            try:
                self._update(
                    job_id,
                    status="playing",
                    stage="Starting multi-session AI playthrough in memory…",
                    percent=5,
                )
                player = CampaignAutoPlayer(
                    campaigns_dir=campaigns_dir_path,
                    text_client=text_client,
                    image_client=image_client,
                )

                def _on_progress(stage_text: str, pct: int, turn_num: int, total: int) -> None:
                    self._update(
                        job_id,
                        status="playing",
                        stage=stage_text,
                        percent=max(5, min(82, pct)),
                        currentTurn=turn_num,
                        totalTurns=total,
                    )

                chronicle = player.play_campaign_in_memory(
                    campaign_id=campaign_id,
                    campaign_data=campaign_copy,
                    max_turns=max_turns,
                    turns_per_hour=turns_per_hour,
                    include_scene_images=include_scene_images,
                    on_progress=_on_progress,
                )

                self._update(
                    job_id,
                    status="rendering_pdf",
                    stage="Binding the Session-by-Session Chronicle PDF tome…",
                    percent=88,
                    currentTurn=chronicle["stats"]["turnsPlayed"],
                    totalTurns=chronicle["stats"]["turnsPlayed"],
                )

                pdf_bytes = CampaignAutoPlayer.render_chronicle_pdf(
                    chronicle,
                    fetch_remote_images=fetch_remote_images,
                    campaigns_dir=campaigns_dir_path,
                )

                epilogue_preview = str(chronicle.get("epilogue") or "").strip()
                if len(epilogue_preview) > 360:
                    epilogue_preview = epilogue_preview[:357].rsplit(" ", 1)[0] + "…"

                summary = {
                    "title": chronicle["title"],
                    "stats": chronicle["stats"],
                    "epiloguePreview": epilogue_preview,
                    "chapterTitles": [c["chapterTitle"] for c in chronicle.get("chapters") or []],
                }
                self._update(
                    job_id,
                    status="completed",
                    stage="Adventure Chronicle PDF is ready to download!",
                    percent=100,
                    pdfReady=True,
                    pdfBytes=pdf_bytes,
                    summary=summary,
                )
            except Exception as exc:  # noqa: BLE001 - capture worker errors cleanly for polling UI
                logger.exception("Auto-play job %s failed for %s: %s", job_id, campaign_id, exc)
                self._update(
                    job_id,
                    status="failed",
                    stage="The adventure chronicle could not be completed.",
                    error=str(exc) or "An unexpected error occurred during AI playthrough.",
                )

        if run_async:
            thread = threading.Thread(
                target=_worker,
                name=f"autoplay-{job_id}",
                daemon=True,
            )
            thread.start()
        else:
            _worker()
            with self._lock:
                snapshot = self._serialize_locked(self._jobs[job_id])

        return snapshot

    def _update(self, job_id: str, **fields: Any) -> None:
        with self._lock:
            rec = self._jobs.get(job_id)
            if rec is None:
                return
            rec.update(fields)
            rec["updatedAt"] = _now_iso()
            rec["updatedMono"] = time.monotonic()

    @staticmethod
    def _serialize_locked(rec: dict[str, Any]) -> dict[str, Any]:
        cid = rec["campaignId"]
        jid = rec["jobId"]
        return {
            "jobId": jid,
            "campaignId": cid,
            "campaignTitle": rec["campaignTitle"],
            "status": rec["status"],
            "stage": rec["stage"],
            "percent": rec["percent"],
            "currentTurn": rec["currentTurn"],
            "totalTurns": rec["totalTurns"],
            "pdfReady": bool(rec["pdfReady"]),
            "pdfFilename": rec["pdfFilename"],
            "downloadUrl": (
                f"/api/campaigns/{cid}/autoplay/{jid}/pdf" if rec["pdfReady"] else None
            ),
            "summary": rec["summary"],
            "error": rec["error"],
            "createdAt": rec["createdAt"],
            "updatedAt": rec["updatedAt"],
        }

    def _get_authorized_record_locked(
        self,
        job_id: str,
        campaign_id: str,
        owner: str | None = None,
    ) -> dict[str, Any] | None:
        rec = self._jobs.get(job_id)
        if rec is None or rec.get("campaignId") != campaign_id:
            return None
        req_owner = (owner or "").strip().lower()
        rec_owner = rec.get("owner") or ""
        if rec_owner and req_owner != rec_owner:
            return None
        return rec

    def get_status(
        self,
        job_id: str,
        campaign_id: str,
        owner: str | None = None,
    ) -> dict[str, Any] | None:
        with self._lock:
            self._prune_locked()
            rec = self._get_authorized_record_locked(job_id, campaign_id, owner)
            if rec is None:
                return None
            return self._serialize_locked(rec)

    def get_pdf(
        self,
        job_id: str,
        campaign_id: str,
        owner: str | None = None,
    ) -> tuple[bytes | None, str | None, str]:
        """Return `(pdf_bytes, filename, status)` for an authorized job, or `(None, None, 'missing')`."""
        with self._lock:
            self._prune_locked()
            rec = self._get_authorized_record_locked(job_id, campaign_id, owner)
            if rec is None:
                return None, None, "missing"
            if not rec.get("pdfReady") or not rec.get("pdfBytes"):
                return None, rec.get("pdfFilename"), str(rec.get("status") or "playing")
            return rec["pdfBytes"], rec["pdfFilename"], "completed"
