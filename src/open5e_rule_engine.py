"""Deterministic D&D 5e SRD Rule Engine powered by Open5e for interactive campaign play."""

from __future__ import annotations

import logging
import random
import re
from typing import Any

from character_spells import detect_spellcasting_profile
from open5e_client import OPEN5E_SITE_URL, Open5eClient, get_open5e_client

logger = logging.getLogger(__name__)

# Official 5e SRD / Open5e class Hit Die sizes.
CLASS_HIT_DICE: dict[str, int] = {
    "barbarian": 12,
    "bard": 8,
    "cleric": 8,
    "druid": 8,
    "fighter": 10,
    "monk": 8,
    "paladin": 10,
    "ranger": 10,
    "rogue": 8,
    "sorcerer": 6,
    "warlock": 8,
    "wizard": 6,
}

# Official 5e SRD condition mechanical rules (https://open5e.com/conditions).
CONDITION_MECHANICS: dict[str, dict[str, Any]] = {
    "blinded": {
        "disadvantageOn": ("attack",),
        "slug": "blinded",
        "summary": "Attack rolls have disadvantage; attacks against you have advantage.",
    },
    "frightened": {
        "disadvantageOn": ("attack", "check"),
        "slug": "frightened",
        "summary": "Disadvantage on ability checks and attack rolls while the source of fear is in sight.",
    },
    "incapacitated": {
        "blocksActions": True,
        "slug": "incapacitated",
        "summary": "Cannot take actions or reactions.",
    },
    "invisible": {
        "advantageOn": ("attack",),
        "slug": "invisible",
        "summary": "Attack rolls have advantage; attacks against you have disadvantage.",
    },
    "paralyzed": {
        "blocksActions": True,
        "autoFailSaves": ("str", "dex"),
        "slug": "paralyzed",
        "summary": "Incapacitated; automatically fails Strength and Dexterity saving throws.",
    },
    "petrified": {
        "blocksActions": True,
        "autoFailSaves": ("str", "dex"),
        "slug": "petrified",
        "summary": "Incapacitated; automatically fails Strength and Dexterity saving throws.",
    },
    "poisoned": {
        "disadvantageOn": ("attack", "check"),
        "slug": "poisoned",
        "summary": "Disadvantage on attack rolls and ability checks.",
    },
    "prone": {
        "disadvantageOn": ("attack",),
        "slug": "prone",
        "summary": "Disadvantage on attack rolls; standing costs half movement.",
    },
    "restrained": {
        "disadvantageOn": ("attack", "dex_save"),
        "slug": "restrained",
        "summary": "Speed is 0; disadvantage on attack rolls and Dexterity saving throws.",
    },
    "stunned": {
        "blocksActions": True,
        "autoFailSaves": ("str", "dex"),
        "slug": "stunned",
        "summary": "Incapacitated; automatically fails Strength and Dexterity saving throws.",
    },
    "unconscious": {
        "blocksActions": True,
        "autoFailSaves": ("str", "dex"),
        "slug": "unconscious",
        "summary": "Incapacitated, drops held items, falls prone; automatically fails STR and DEX saves.",
    },
    "exhaustion": {
        "disadvantageOn": ("check",),
        "slug": "exhaustion",
        "summary": "Disadvantage on ability checks (Level 1+ exhaustion).",
    },
}

CAST_SPELL_RE = re.compile(
    r"\b(?:cast|casts|casting|channel|channels)\s+(?:the\s+spell\s+)?['\"]?"
    r"([A-Za-z][A-Za-z'\- ]{1,38}?)['\"]?"
    r"(?=\s+(?:at|on|upon|against|toward|towards|into|to|with|using|as|for)\b|[.!?,;]|$)",
    re.IGNORECASE,
)

ATTACK_INTENT_RE = re.compile(
    r"\b(attack|strike|slash|stab|shoot|fire\s+at|swing|hit|smite|cleave|thrust|lunge|punch|kick)\b",
    re.IGNORECASE,
)


def _ability_mod(score: Any) -> int:
    try:
        return (int(score) - 10) // 2
    except (TypeError, ValueError):
        return 0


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


def hit_die_for_class(character_class: str) -> int:
    """Return the 5e SRD Hit Die size (e.g., 6, 8, 10, 12) for a character class."""
    lowered = (character_class or "").strip().lower()
    for cls_name, die_size in CLASS_HIT_DICE.items():
        if cls_name in lowered:
            return die_size
    return 8


def build_character_rule_resources(pc: dict[str, Any]) -> dict[str, Any]:
    """Build initial live 5e SRD play resources (spell slots, hit dice, death saves) for a character."""
    char_class = str(pc.get("characterClass") or "Adventurer")
    level = max(1, min(20, _parse_int(pc.get("level"), 1)))
    stats = pc.get("stats") or {}

    profile = detect_spellcasting_profile(
        character_class=char_class,
        level=level,
        stats=stats,
        open5e_client=None,
    )

    spell_slots: dict[str, dict[str, int]] = {}
    pact_slots: dict[str, int] | None = None
    progression = profile.get("progressionType")
    pact_slot_level = profile.get("pactSlotLevel")

    if progression == "pact" and pact_slot_level:
        pact_lvl = max(1, _parse_int(pact_slot_level, 1))
        raw_slots = profile.get("spellSlots") or {}
        pact_count = _parse_int(raw_slots.get(pact_lvl, raw_slots.get(str(pact_lvl), 0)), 0)
        if pact_count > 0:
            pact_slots = {"level": pact_lvl, "max": pact_count, "used": 0}
    else:
        for lvl_key, count in (profile.get("spellSlots") or {}).items():
            lvl_str = str(lvl_key)
            max_count = max(0, _parse_int(count, 0))
            if max_count > 0:
                spell_slots[lvl_str] = {"max": max_count, "used": 0}

    die_size = hit_die_for_class(char_class)
    return {
        "spellSlots": spell_slots,
        "pactSlots": pact_slots,
        "spellSaveDC": profile.get("spellSaveDc"),
        "spellAttackBonus": profile.get("spellAttackBonus"),
        "spellcastingAbility": profile.get("spellcastingAbility"),
        "hitDice": {"die": die_size, "max": level, "remaining": level},
        "concentration": None,
        "deathSaves": {"successes": 0, "failures": 0, "stable": False},
    }


def ensure_party_rule_state(
    play_state: dict[str, Any],
    campaign_data: dict[str, Any],
) -> None:
    """Hydrate missing Open5e rule engine resource fields on legacy saved play sessions."""
    pcs = campaign_data.get("playerCharacters") or []
    for member in play_state.get("partyState") or []:
        if not isinstance(member, dict):
            continue
        idx = _parse_int(member.get("index"), -1)
        pc = pcs[idx] if 0 <= idx < len(pcs) and isinstance(pcs[idx], dict) else {}
        if "spellSlots" not in member or "hitDice" not in member or "deathSaves" not in member:
            defaults = build_character_rule_resources(pc)
            for key, val in defaults.items():
                member.setdefault(key, val)


def _classify_roll_kind(label: str) -> tuple[str, str | None]:
    """Classify a d20 roll label into ('attack' | 'save' | 'check' | 'death_save', ability_short)."""
    low = (label or "").strip().lower()
    if "death" in low and "save" in low:
        return "death_save", None

    ability: str | None = None
    for short, full in (
        ("str", "strength"),
        ("dex", "dexterity"),
        ("con", "constitution"),
        ("int", "intelligence"),
        ("wis", "wisdom"),
        ("cha", "charisma"),
    ):
        if re.search(rf"\b({short}|{full})\b", low):
            ability = short
            break

    if "concentration" in low:
        return "save", "con"
    if "save" in low or "saving throw" in low:
        return "save", ability
    if any(word in low for word in ("attack", "strike", "shoot", "slash", "stab", "cast ")):
        return "attack", ability
    return "check", ability


class Open5eRuleEngine:
    """Deterministic D&D 5e SRD rule adjudicator backed by Open5e."""

    def __init__(self, open5e_client: Open5eClient | None = None) -> None:
        self.open5e = open5e_client or get_open5e_client()

    def evaluate_roll_modifiers(
        self,
        member: dict[str, Any] | None,
        label: str,
        requested_advantage: str = "normal",
    ) -> dict[str, Any]:
        """Resolve effective 5e advantage/disadvantage and auto-fail rules from active conditions."""
        req_mode = (
            requested_advantage
            if requested_advantage in ("normal", "advantage", "disadvantage")
            else "normal"
        )
        if not isinstance(member, dict):
            return {
                "effectiveAdvantage": req_mode,
                "ruleNotes": [],
                "autoFailReason": None,
                "rollKind": "check",
                "ability": None,
            }

        roll_kind, ability = _classify_roll_kind(label)
        conditions = [
            str(c).strip() for c in (member.get("conditions") or []) if isinstance(c, str) and c.strip()
        ]
        adv_sources: list[str] = []
        disadv_sources: list[str] = []
        notes: list[str] = []
        auto_fail_reason: str | None = None

        if req_mode == "advantage":
            adv_sources.append("Player roll mode")
        elif req_mode == "disadvantage":
            disadv_sources.append("Player roll mode")

        for cond in conditions:
            mech = CONDITION_MECHANICS.get(cond.lower())
            if not mech:
                continue
            if roll_kind == "save" and ability in (mech.get("autoFailSaves") or ()):
                auto_fail_reason = (
                    f"{cond} condition: automatically fails {ability.upper()} saving throws "
                    f"(Open5e 5e SRD)."
                )
                notes.append(auto_fail_reason)

            adv_on = mech.get("advantageOn") or ()
            disadv_on = mech.get("disadvantageOn") or ()

            if roll_kind in adv_on:
                adv_sources.append(f"{cond} condition")
            if roll_kind in disadv_on:
                disadv_sources.append(f"{cond} condition")
            if roll_kind == "save" and ability == "dex" and "dex_save" in disadv_on:
                disadv_sources.append(f"{cond} condition")

        if adv_sources and disadv_sources:
            effective = "normal"
            notes.append(
                f"5e Advantage/Disadvantage cancellation: {', '.join(adv_sources)} vs "
                f"{', '.join(disadv_sources)} -> normal roll."
            )
        elif adv_sources:
            effective = "advantage"
            cond_adv = [s for s in adv_sources if s != "Player roll mode"]
            if cond_adv:
                notes.append(f"Open5e Rule: Advantage granted by {', '.join(cond_adv)}.")
        elif disadv_sources:
            effective = "disadvantage"
            cond_disadv = [s for s in disadv_sources if s != "Player roll mode"]
            if cond_disadv:
                notes.append(f"Open5e Rule: Disadvantage imposed by {', '.join(cond_disadv)}.")
        else:
            effective = "normal"

        return {
            "effectiveAdvantage": effective,
            "ruleNotes": notes,
            "autoFailReason": auto_fail_reason,
            "rollKind": roll_kind,
            "ability": ability,
        }

    def lookup_spell(self, spell_name: str) -> dict[str, Any] | None:
        """Look up a spell via Open5e `/v1/spells/` and return structured spell mechanics."""
        clean = (spell_name or "").strip()
        if not clean:
            return None
        try:
            resp = self.open5e.query_category("spells", query=clean, limit=5)
        except Exception as exc:  # noqa: BLE001 - never break gameplay
            logger.debug("Open5e spell lookup failed for %s: %s", clean, exc)
            return None

        results = resp.get("results") or []
        lower_target = clean.lower()
        exact = next(
            (r for r in results if str(r.get("name") or "").strip().lower() == lower_target),
            None,
        )
        chosen = exact or (results[0] if results else None)
        if not chosen:
            return None
        chosen_name = str(chosen.get("name") or "").strip()
        # Avoid false matches on unrelated spells when using fuzzy search
        if lower_target not in chosen_name.lower() and chosen_name.lower() not in lower_target:
            return None

        details = chosen.get("details") or {}
        raw_lvl = details.get("level")
        level_int = 0
        if isinstance(raw_lvl, int):
            level_int = raw_lvl
        elif isinstance(raw_lvl, str):
            if "cantrip" in raw_lvl.lower():
                level_int = 0
            else:
                level_int = _parse_int(raw_lvl, 0)

        conc_raw = str(details.get("concentration") or "").strip().lower()
        requires_conc = conc_raw in ("yes", "true", "1")
        ritual_raw = str(details.get("ritual") or "").strip().lower()
        is_ritual = ritual_raw in ("yes", "true", "1")

        return {
            "name": chosen_name,
            "level": max(0, min(9, level_int)),
            "school": str(details.get("school") or ""),
            "castingTime": str(details.get("castingTime") or "1 action"),
            "range": str(details.get("range") or ""),
            "duration": str(details.get("duration") or ""),
            "concentration": requires_conc,
            "ritual": is_ritual,
            "description": str(chosen.get("description") or ""),
            "url": str(chosen.get("url") or f"{OPEN5E_SITE_URL}spells"),
            "source": str(resp.get("source") or "open5e"),
        }

    def lookup_monster(self, monster_name: str) -> dict[str, Any] | None:
        """Query Open5e `/v1/monsters/` to hydrate a combatant stat block when missing from campaign."""
        clean = (monster_name or "").strip()
        if not clean:
            return None
        try:
            resp = self.open5e.query_category("monsters", query=clean, limit=5)
        except Exception as exc:  # noqa: BLE001
            logger.debug("Open5e monster lookup failed for %s: %s", clean, exc)
            return None

        results = resp.get("results") or []
        lower_target = clean.lower()
        exact = next(
            (r for r in results if str(r.get("name") or "").strip().lower() == lower_target),
            None,
        )
        chosen = exact or (results[0] if results else None)
        if not chosen:
            return None
        chosen_name = str(chosen.get("name") or "").strip()
        if lower_target not in chosen_name.lower() and chosen_name.lower() not in lower_target:
            return None

        details = chosen.get("details") or {}
        dex_score = _parse_int(details.get("dex"), 10)
        return {
            "name": chosen_name,
            "stats": {
                "AC": max(1, _parse_int(details.get("ac"), 12)),
                "HP": max(1, _parse_int(details.get("hp"), 15)),
                "Dex": dex_score,
                "Initiative": _ability_mod(dex_score),
                "CR": details.get("cr", "?"),
            },
            "open5eUrl": str(chosen.get("url") or f"{OPEN5E_SITE_URL}monsters"),
        }

    def _detect_cast_spell(
        self,
        action_text: str,
        player_pc: dict[str, Any],
    ) -> tuple[str, dict[str, Any] | None] | None:
        """Detect if the player's action casts a known spell or explicitly names a spell."""
        text = (action_text or "").strip()
        if not text:
            return None
        lower_text = text.lower()

        # 1. Check spells listed on the player's character sheet first (longest name first)
        sheet_spells = [
            s for s in (player_pc.get("spells") or []) if isinstance(s, dict) and s.get("name")
        ]
        sheet_spells.sort(key=lambda s: len(str(s.get("name") or "")), reverse=True)
        for sp in sheet_spells:
            sp_name = str(sp.get("name") or "").strip()
            if not sp_name:
                continue
            if re.search(rf"\b{re.escape(sp_name.lower())}\b", lower_text):
                # Require casting intent OR direct spell name invocation
                if re.search(
                    r"\b(cast|casts|casting|use|uses|channel|unleash|invoke|fire|heal|bless|hurl)\b",
                    lower_text,
                ) or lower_text.startswith(sp_name.lower()):
                    return sp_name, sp

        # 2. Check explicit "I cast <Spell Name>" phrasing even if not on sheet
        match = CAST_SPELL_RE.search(text)
        if match:
            candidate = match.group(1).strip()
            if candidate:
                return candidate, None
        return None

    def _expend_spell_slot(
        self,
        member: dict[str, Any],
        spell_level: int,
    ) -> tuple[bool, str]:
        """Try to expend the lowest legal spell slot (or Warlock pact slot) for `spell_level`."""
        slots = member.get("spellSlots") or {}
        for lvl in range(spell_level, 10):
            slot_entry = slots.get(str(lvl))
            if isinstance(slot_entry, dict):
                max_s = _parse_int(slot_entry.get("max"), 0)
                used_s = _parse_int(slot_entry.get("used"), 0)
                if used_s < max_s:
                    slot_entry["used"] = used_s + 1
                    remaining = max_s - slot_entry["used"]
                    upcast = f" (upcast at level {lvl})" if lvl > spell_level else ""
                    return (
                        True,
                        f"Expended level-{lvl} spell slot{upcast} ({remaining}/{max_s} remaining).",
                    )

        pact = member.get("pactSlots")
        if isinstance(pact, dict):
            pact_lvl = _parse_int(pact.get("level"), 0)
            pact_max = _parse_int(pact.get("max"), 0)
            pact_used = _parse_int(pact.get("used"), 0)
            if pact_lvl >= spell_level and pact_used < pact_max:
                pact["used"] = pact_used + 1
                remaining = pact_max - pact["used"]
                return (
                    True,
                    f"Expended level-{pact_lvl} Pact Magic slot ({remaining}/{pact_max} remaining).",
                )

        return (
            False,
            f"No level-{spell_level} or higher spell slots remaining (Long Rest or Short Rest for Warlocks required).",
        )

    def _find_attack_target(
        self,
        play_state: dict[str, Any],
        action_text: str,
    ) -> dict[str, Any] | None:
        """Identify the active enemy combatant targeted by a player's attack."""
        combat = play_state.get("combat") or {}
        if not combat.get("active"):
            return None
        enemies = [
            c
            for c in (combat.get("combatants") or [])
            if c.get("type") not in ("player", "companion", "ally") and _parse_int(c.get("hp"), 0) > 0
        ]
        if not enemies:
            return None

        lower_action = (action_text or "").lower()
        for enemy in enemies:
            name = str(enemy.get("name") or "").lower()
            base = str(enemy.get("baseName") or "").lower()
            if (name and name in lower_action) or (base and base in lower_action):
                return enemy
        return enemies[0]

    def adjudicate_player_turn(
        self,
        play_state: dict[str, Any],
        campaign_data: dict[str, Any],
        action_text: str,
        roll_result: dict[str, Any] | None,
        pending_check: dict[str, Any] | None,
    ) -> list[dict[str, Any]]:
        """Deterministically evaluate Open5e 5e mechanics for the player's turn before DM narration."""
        ensure_party_rule_state(play_state, campaign_data)
        events: list[dict[str, Any]] = []

        party = play_state.get("partyState") or []
        player_idx = _parse_int(play_state.get("playerCharacterIndex"), 0)
        member = party[player_idx] if 0 <= player_idx < len(party) else None
        pcs = campaign_data.get("playerCharacters") or []
        player_pc = pcs[player_idx] if 0 <= player_idx < len(pcs) else {}

        if member is None:
            return events

        # 1. Check active incapacitating conditions / 0 HP Death Saving Throw
        conditions = [str(c).strip() for c in (member.get("conditions") or []) if str(c).strip()]
        blocking_conds = [
            c for c in conditions if CONDITION_MECHANICS.get(c.lower(), {}).get("blocksActions")
        ]
        if _parse_int(member.get("hp"), 1) <= 0:
            if isinstance(roll_result, dict) and "total" in roll_result:
                death_event = self.apply_death_save_roll(member, roll_result)
                events.append(death_event)
                return events
            events.append(
                {
                    "type": "condition",
                    "outcome": "RESTRICTED",
                    "summary": (
                        f"{member['name']} is at 0 HP (Unconscious) and cannot take normal actions — "
                        f"must make a Death Saving Throw (1d20, DC 10) on their turn."
                    ),
                    "rule": "5e SRD: Dropping to 0 Hit Points / Death Saving Throws",
                    "sourceUrl": f"{OPEN5E_SITE_URL}conditions/unconscious",
                }
            )
            return events

        if blocking_conds:
            events.append(
                {
                    "type": "condition",
                    "outcome": "RESTRICTED",
                    "summary": (
                        f"{member['name']} is {', '.join(blocking_conds)} and cannot take actions "
                        f"or reactions until the condition ends."
                    ),
                    "rule": f"Open5e 5e Condition: {blocking_conds[0]}",
                    "sourceUrl": f"{OPEN5E_SITE_URL}conditions/{blocking_conds[0].lower()}",
                }
            )

        # 2. Resolve pending check / saving throw against DC (including Concentration checks)
        if isinstance(pending_check, dict) and pending_check.get("label"):
            dc = _parse_int(pending_check.get("dc"), 0)
            check_label = str(pending_check.get("label") or "Check")
            ability_hint = str(pending_check.get("ability") or "")
            mod_eval = self.evaluate_roll_modifiers(
                member,
                f"{check_label} {ability_hint}",
                requested_advantage="normal",
            )
            if mod_eval["autoFailReason"]:
                events.append(
                    {
                        "type": "check",
                        "outcome": "AUTO-FAIL",
                        "summary": f"{check_label}: AUTOMATIC FAILURE — {mod_eval['autoFailReason']}",
                        "rule": "Open5e 5e Saving Throw Rule",
                        "sourceUrl": f"{OPEN5E_SITE_URL}conditions",
                    }
                )
            elif isinstance(roll_result, dict) and "total" in roll_result and dc > 0:
                total = _parse_int(roll_result.get("total"), 0)
                succeeded = total >= dc
                margin = total - dc
                margin_txt = f"+{margin}" if margin >= 0 else str(margin)
                outcome = "SUCCESS" if succeeded else "FAILURE"
                extra = ""
                if roll_result.get("isNat20"):
                    extra = " (Natural 20!)"
                elif roll_result.get("isNat1"):
                    extra = " (Natural 1!)"
                events.append(
                    {
                        "type": "check",
                        "outcome": outcome,
                        "summary": f"{check_label}: Rolled {total} vs DC {dc} -> {outcome} ({margin_txt}){extra}.",
                        "rule": "Open5e 5e Ability Checks & Saving Throws",
                        "sourceUrl": f"{OPEN5E_SITE_URL}sections/using-ability-scores",
                    }
                )
                # Drop concentration automatically if a Concentration save fails
                if "concentration" in check_label.lower() and not succeeded and member.get("concentration"):
                    lost_spell = member["concentration"].get("spell", "active spell")
                    member["concentration"] = None
                    events.append(
                        {
                            "type": "concentration",
                            "outcome": "BROKEN",
                            "summary": f"Concentration broken! {lost_spell} ends immediately.",
                            "rule": "Open5e 5e Concentration Rule",
                            "sourceUrl": f"{OPEN5E_SITE_URL}sections/spellcasting",
                        }
                    )

        # 3. Detect spellcasting -> Open5e spell lookup + slot expenditure + concentration tracking
        detected_spell = self._detect_cast_spell(action_text, player_pc)
        if detected_spell is not None:
            raw_spell_name, sheet_spell = detected_spell
            open5e_spell = self.lookup_spell(raw_spell_name)
            spell_name = (
                open5e_spell["name"]
                if open5e_spell
                else (str(sheet_spell.get("name")) if sheet_spell else raw_spell_name)
            )
            spell_level = (
                open5e_spell["level"]
                if open5e_spell
                else max(0, _parse_int((sheet_spell or {}).get("level"), 0))
            )
            school = (open5e_spell or {}).get("school") or ""
            requires_conc = bool((open5e_spell or {}).get("concentration", False))
            spell_url = (open5e_spell or {}).get("url") or f"{OPEN5E_SITE_URL}spells"

            # Only enforce slots if it's either a known Open5e spell or on the character's sheet
            if open5e_spell is not None or sheet_spell is not None:
                if spell_level == 0:
                    events.append(
                        {
                            "type": "spell",
                            "outcome": "CAST",
                            "summary": (
                                f"Cast Cantrip: {spell_name}"
                                + (f" ({school})" if school else "")
                                + " — no spell slot expended."
                            ),
                            "rule": "Open5e 5e Cantrip Rule",
                            "sourceUrl": spell_url,
                        }
                    )
                else:
                    ok, slot_msg = self._expend_spell_slot(member, spell_level)
                    if ok:
                        events.append(
                            {
                                "type": "spell",
                                "outcome": "CAST",
                                "summary": (
                                    f"Cast Level-{spell_level} Spell: {spell_name}"
                                    + (f" ({school})" if school else "")
                                    + f" — {slot_msg}"
                                ),
                                "rule": "Open5e 5e Spell Slots",
                                "sourceUrl": spell_url,
                            }
                        )
                    else:
                        events.append(
                            {
                                "type": "spell",
                                "outcome": "BLOCKED",
                                "summary": f"Cannot cast {spell_name} (Level {spell_level}): {slot_msg}",
                                "rule": "Open5e 5e Spell Slots",
                                "sourceUrl": spell_url,
                            }
                        )
                        requires_conc = False

                if requires_conc:
                    prev_conc = member.get("concentration")
                    if isinstance(prev_conc, dict) and prev_conc.get("spell"):
                        events.append(
                            {
                                "type": "concentration",
                                "outcome": "REPLACED",
                                "summary": (
                                    f"Concentration shifted from {prev_conc['spell']} to {spell_name} "
                                    f"({prev_conc['spell']} ends immediately)."
                                ),
                                "rule": "Open5e 5e Concentration (One Spell at a Time)",
                                "sourceUrl": f"{OPEN5E_SITE_URL}sections/spellcasting",
                            }
                        )
                    else:
                        events.append(
                            {
                                "type": "concentration",
                                "outcome": "ACTIVE",
                                "summary": f"Now concentrating on {spell_name}.",
                                "rule": "Open5e 5e Concentration",
                                "sourceUrl": f"{OPEN5E_SITE_URL}sections/spellcasting",
                            }
                        )
                    member["concentration"] = {"spell": spell_name, "url": spell_url}

        # 4. Resolve Attack Roll against Active Enemy AC
        if isinstance(roll_result, dict) and "total" in roll_result:
            roll_label = str(roll_result.get("label") or "")
            is_attack = (
                _classify_roll_kind(roll_label)[0] == "attack"
                or bool(ATTACK_INTENT_RE.search(action_text or ""))
            )
            # Don't treat a pending ability check / save roll as an attack roll
            if is_attack and not (isinstance(pending_check, dict) and _parse_int(pending_check.get("dc"), 0) > 0):
                target = self._find_attack_target(play_state, action_text)
                if target is not None:
                    target_ac = max(1, _parse_int(target.get("ac"), 10))
                    total = _parse_int(roll_result.get("total"), 0)
                    if roll_result.get("isNat20"):
                        outcome = "CRITICAL HIT"
                        summary = (
                            f"Attack vs {target['name']} (AC {target_ac}): NATURAL 20 -> CRITICAL HIT! "
                            f"(Roll damage dice twice per 5e SRD.)"
                        )
                    elif roll_result.get("isNat1"):
                        outcome = "CRITICAL MISS"
                        summary = (
                            f"Attack vs {target['name']} (AC {target_ac}): NATURAL 1 -> AUTOMATIC MISS!"
                        )
                    elif total >= target_ac:
                        outcome = "HIT"
                        summary = f"Attack vs {target['name']} (AC {target_ac}): Rolled {total} -> HIT!"
                    else:
                        outcome = "MISS"
                        summary = f"Attack vs {target['name']} (AC {target_ac}): Rolled {total} -> MISS."
                    events.append(
                        {
                            "type": "attack",
                            "outcome": outcome,
                            "summary": summary,
                            "rule": "Open5e 5e Combat: Making an Attack",
                            "sourceUrl": f"{OPEN5E_SITE_URL}sections/combat",
                        }
                    )

        # 5. Surface any condition roll notes that affected the roll
        if isinstance(roll_result, dict):
            for note in roll_result.get("ruleNotes") or []:
                if isinstance(note, str) and note.strip():
                    events.append(
                        {
                            "type": "condition",
                            "outcome": "MODIFIER",
                            "summary": note.strip(),
                            "rule": "Open5e 5e Condition Modifier",
                            "sourceUrl": f"{OPEN5E_SITE_URL}conditions",
                        }
                    )

        return events

    def apply_hp_rule_consequences(
        self,
        play_state: dict[str, Any],
        member: dict[str, Any],
        hp_delta: int,
        previous_hp: int,
    ) -> list[dict[str, Any]]:
        """Enforce 5e SRD 0-HP Unconscious, healing recovery, and Concentration DC checks."""
        events: list[dict[str, Any]] = []
        new_hp = _parse_int(member.get("hp"), 0)
        conds = list(member.get("conditions") or [])
        has_unconscious = any(c.lower() == "unconscious" for c in conds)

        # Dropping to 0 HP -> Unconscious + lose concentration
        if new_hp <= 0 and previous_hp > 0:
            if not has_unconscious:
                conds.append("Unconscious")
                member["conditions"] = conds
            member["deathSaves"] = {"successes": 0, "failures": 0, "stable": False}
            conc = member.get("concentration")
            conc_note = ""
            if isinstance(conc, dict) and conc.get("spell"):
                conc_note = f" Lost concentration on {conc['spell']}."
                member["concentration"] = None
            events.append(
                {
                    "type": "hp_zero",
                    "outcome": "UNCONSCIOUS",
                    "summary": (
                        f"{member['name']} dropped to 0 HP and falls Unconscious!{conc_note} "
                        f"Death Saving Throws begin."
                    ),
                    "rule": "Open5e 5e: Dropping to 0 Hit Points",
                    "sourceUrl": f"{OPEN5E_SITE_URL}conditions/unconscious",
                }
            )
            return events

        # Healed from 0 HP -> Regains consciousness and resets death saves
        if previous_hp <= 0 and new_hp > 0:
            member["conditions"] = [c for c in conds if c.lower() != "unconscious"]
            member["deathSaves"] = {"successes": 0, "failures": 0, "stable": False}
            events.append(
                {
                    "type": "hp_recover",
                    "outcome": "CONSCIOUS",
                    "summary": f"{member['name']} regains consciousness with {new_hp} HP (Death Saves reset).",
                    "rule": "Open5e 5e: Healing at 0 Hit Points",
                    "sourceUrl": f"{OPEN5E_SITE_URL}sections/combat",
                }
            )
            return events

        # Taking damage while concentrating -> CON save DC max(10, damage // 2)
        if hp_delta < 0 and new_hp > 0:
            conc = member.get("concentration")
            if isinstance(conc, dict) and conc.get("spell"):
                dmg = abs(hp_delta)
                conc_dc = max(10, dmg // 2)
                spell_name = conc["spell"]
                events.append(
                    {
                        "type": "concentration",
                        "outcome": "SAVE_REQUIRED",
                        "summary": (
                            f"{member['name']} took {dmg} damage while concentrating on {spell_name} — "
                            f"Constitution Saving Throw DC {conc_dc} required!"
                        ),
                        "rule": "Open5e 5e: Concentration Check (DC = max(10, dmg/2))",
                        "sourceUrl": f"{OPEN5E_SITE_URL}sections/spellcasting",
                    }
                )
                if member.get("role") == "player" and not play_state.get("pendingCheck"):
                    play_state["pendingCheck"] = {
                        "label": f"Concentration Save ({spell_name})",
                        "ability": "Con",
                        "dc": conc_dc,
                        "dice": "1d20",
                        "reason": f"Maintain concentration on {spell_name} after taking {dmg} damage.",
                    }

        return events

    def apply_death_save_roll(
        self,
        member: dict[str, Any],
        roll_result: dict[str, Any],
    ) -> dict[str, Any]:
        """Apply a 5e SRD Death Saving Throw (1d20, DC 10) to a character at 0 HP."""
        ds = member.setdefault("deathSaves", {"successes": 0, "failures": 0, "stable": False})
        rolls = roll_result.get("rolls") or []
        raw_d20 = _parse_int(rolls[0], _parse_int(roll_result.get("total"), 10)) if rolls else _parse_int(roll_result.get("total"), 10)

        if raw_d20 == 20 or roll_result.get("isNat20"):
            member["hp"] = 1
            member["conditions"] = [
                c for c in (member.get("conditions") or []) if str(c).lower() != "unconscious"
            ]
            member["deathSaves"] = {"successes": 0, "failures": 0, "stable": False}
            return {
                "type": "death_save",
                "outcome": "REGAINED_1_HP",
                "summary": (
                    f"{member['name']} rolled a NATURAL 20 on their Death Save and regains 1 HP "
                    f"(conscious)!"
                ),
                "rule": "Open5e 5e: Death Saving Throws (Nat 20)",
                "sourceUrl": f"{OPEN5E_SITE_URL}sections/combat",
            }

        if raw_d20 == 1 or roll_result.get("isNat1"):
            ds["failures"] = min(3, _parse_int(ds.get("failures"), 0) + 2)
            outcome = "DEAD" if ds["failures"] >= 3 else "TWO_FAILURES"
            extra = f" {member['name']} has perished!" if outcome == "DEAD" else ""
            return {
                "type": "death_save",
                "outcome": outcome,
                "summary": (
                    f"{member['name']} rolled a NATURAL 1 on their Death Save (2 failures — "
                    f"{ds['successes']}✓ / {ds['failures']}✗).{extra}"
                ),
                "rule": "Open5e 5e: Death Saving Throws (Nat 1)",
                "sourceUrl": f"{OPEN5E_SITE_URL}sections/combat",
            }

        if raw_d20 >= 10:
            ds["successes"] = min(3, _parse_int(ds.get("successes"), 0) + 1)
            if ds["successes"] >= 3:
                ds["stable"] = True
                return {
                    "type": "death_save",
                    "outcome": "STABILIZED",
                    "summary": (
                        f"{member['name']} rolled {raw_d20} (Success 3/3) and is now STABILIZED at 0 HP!"
                    ),
                    "rule": "Open5e 5e: Death Saving Throws (Stabilized)",
                    "sourceUrl": f"{OPEN5E_SITE_URL}sections/combat",
                }
            return {
                "type": "death_save",
                "outcome": "SUCCESS",
                "summary": (
                    f"{member['name']} rolled {raw_d20} on Death Save -> SUCCESS "
                    f"({ds['successes']}✓ / {ds['failures']}✗)."
                ),
                "rule": "Open5e 5e: Death Saving Throws",
                "sourceUrl": f"{OPEN5E_SITE_URL}sections/combat",
            }

        ds["failures"] = min(3, _parse_int(ds.get("failures"), 0) + 1)
        outcome = "DEAD" if ds["failures"] >= 3 else "FAILURE"
        extra = f" {member['name']} has perished!" if outcome == "DEAD" else ""
        return {
            "type": "death_save",
            "outcome": outcome,
            "summary": (
                f"{member['name']} rolled {raw_d20} on Death Save -> FAILURE "
                f"({ds['successes']}✓ / {ds['failures']}✗).{extra}"
            ),
            "rule": "Open5e 5e: Death Saving Throws",
            "sourceUrl": f"{OPEN5E_SITE_URL}sections/combat",
        }

    def apply_short_rest(
        self,
        member: dict[str, Any],
        pc: dict[str, Any],
        spend_hit_die: bool = True,
        rng: random.Random | None = None,
    ) -> dict[str, Any]:
        """Apply a 5e SRD Short Rest (spend 1 Hit Die + CON mod; recharge Warlock Pact Magic)."""
        roller = rng or random
        notes: list[str] = []

        if spend_hit_die:
            hd = member.setdefault(
                "hitDice",
                {
                    "die": hit_die_for_class(str(member.get("characterClass") or "")),
                    "max": max(1, _parse_int(member.get("level"), 1)),
                    "remaining": max(1, _parse_int(member.get("level"), 1)),
                },
            )
            remaining = _parse_int(hd.get("remaining"), 0)
            die_size = max(6, _parse_int(hd.get("die"), 8))
            con_mod = _ability_mod((pc.get("stats") or {}).get("Con", 10))
            if remaining > 0 and _parse_int(member.get("hp"), 0) < _parse_int(member.get("maxHp"), 1):
                roll_val = roller.randint(1, die_size)
                healed = max(1, roll_val + con_mod)
                prev_hp = _parse_int(member.get("hp"), 0)
                member["hp"] = min(_parse_int(member.get("maxHp"), 1), prev_hp + healed)
                hd["remaining"] = remaining - 1
                actual = member["hp"] - prev_hp
                notes.append(
                    f"Spent 1d{die_size} ({roll_val}{con_mod:+d}) -> healed {actual} HP "
                    f"({hd['remaining']}/{hd['max']} Hit Dice left)."
                )
            elif remaining <= 0:
                notes.append("No Hit Dice remaining to spend.")
            else:
                notes.append("Already at full HP (no Hit Die spent).")

        pact = member.get("pactSlots")
        if isinstance(pact, dict) and _parse_int(pact.get("used"), 0) > 0:
            pact["used"] = 0
            notes.append(f"Recharged all {pact['max']} Pact Magic slots (level {pact['level']}).")

        return {
            "type": "rest",
            "outcome": "SHORT_REST",
            "summary": f"{member['name']} completes a Short Rest. " + " ".join(notes),
            "rule": "Open5e 5e: Short Rest",
            "sourceUrl": f"{OPEN5E_SITE_URL}sections/adventuring",
        }

    def apply_long_rest(self, play_state: dict[str, Any]) -> dict[str, Any]:
        """Apply a 5e SRD Long Rest to the party (full HP, all spell slots, half Hit Dice)."""
        for member in play_state.get("partyState") or []:
            if not isinstance(member, dict):
                continue
            member["hp"] = _parse_int(member.get("maxHp"), member.get("hp", 10))
            member["conditions"] = [
                c for c in (member.get("conditions") or []) if str(c).lower() != "unconscious"
            ]
            member["concentration"] = None
            member["deathSaves"] = {"successes": 0, "failures": 0, "stable": False}
            for slot_entry in (member.get("spellSlots") or {}).values():
                if isinstance(slot_entry, dict):
                    slot_entry["used"] = 0
            pact = member.get("pactSlots")
            if isinstance(pact, dict):
                pact["used"] = 0
            hd = member.get("hitDice")
            if isinstance(hd, dict):
                max_hd = max(1, _parse_int(hd.get("max"), 1))
                recover = max(1, max_hd // 2)
                hd["remaining"] = min(max_hd, _parse_int(hd.get("remaining"), 0) + recover)

        # Sync restored party HP into combat tracker if active
        for comb in (play_state.get("combat") or {}).get("combatants") or []:
            p_idx = comb.get("partyIndex")
            if p_idx is not None and 0 <= p_idx < len(play_state.get("partyState") or []):
                comb["hp"] = play_state["partyState"][p_idx]["hp"]

        return {
            "type": "rest",
            "outcome": "LONG_REST",
            "summary": (
                "The party completes a Long Rest: all HP, Spell Slots, and Pact Magic slots restored, "
                "and up to half of spent Hit Dice recovered."
            ),
            "rule": "Open5e 5e: Long Rest",
            "sourceUrl": f"{OPEN5E_SITE_URL}sections/adventuring",
        }

    @staticmethod
    def format_rulings_for_dm_prompt(events: list[dict[str, Any]]) -> str:
        """Format deterministic rule engine outcomes as binding instructions for the AI DM."""
        if not events:
            return ""
        lines = [
            "BINDING OPEN5E 5E RULE ENGINE RULINGS FOR THIS TURN "
            "(you MUST obey these exact mechanical outcomes in your narration):"
        ]
        for ev in events:
            outcome = ev.get("outcome", "")
            summary = ev.get("summary", "")
            rule = ev.get("rule", "")
            lines.append(f"- [{outcome}] {summary} ({rule})")
        return "\n".join(lines)
