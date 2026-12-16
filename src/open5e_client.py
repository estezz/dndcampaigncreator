"""Open5e (https://open5e.com/) API client, normalizer, cache, and AI prompt grounding helpers."""

from __future__ import annotations

import logging
import os
import re
import time
from collections import OrderedDict
from typing import Any, Callable

import requests

logger = logging.getLogger(__name__)

OPEN5E_SITE_URL = "https://open5e.com/"
DEFAULT_OPEN5E_API_BASE = "https://api.open5e.com"
DEFAULT_TIMEOUT_SECONDS = 5.0
DEFAULT_CACHE_TTL_SECONDS = 600.0
DEFAULT_CACHE_MAX_SIZE = 256

VALID_CATEGORIES: tuple[str, ...] = (
    "spells",
    "monsters",
    "magicitems",
    "conditions",
    "sections",
    "classes",
    "races",
)

CATEGORY_LABELS: dict[str, str] = {
    "spells": "Spell",
    "monsters": "Monster",
    "magicitems": "Magic Item",
    "conditions": "Condition",
    "sections": "Rule",
    "classes": "Class",
    "races": "Race",
}

# Ordered (primary, fallback) Open5e REST paths per canonical category.
CATEGORY_ENDPOINTS: dict[str, tuple[str, ...]] = {
    "spells": ("/v1/spells/", "/v2/spells/"),
    "monsters": ("/v1/monsters/", "/v2/creatures/"),
    "magicitems": ("/v1/magicitems/", "/v2/magicitems/"),
    "conditions": ("/v1/conditions/", "/v2/conditions/"),
    "sections": ("/v1/sections/", "/v2/rules/"),
    "classes": ("/v1/classes/", "/v2/classes/"),
    "races": ("/v1/races/", "/v2/species/"),
}

CATEGORY_SITE_PATHS: dict[str, str] = {
    "spells": "spells",
    "monsters": "monsters",
    "magicitems": "magic-items",
    "conditions": "conditions",
    "sections": "sections",
    "classes": "classes",
    "races": "races",
}

# Compact, accurate 5e SRD fallback entries used in FLASK_DEBUG=1 or when Open5e is unreachable.
OFFLINE_SRD_FALLBACK: dict[str, list[dict[str, Any]]] = {
    "conditions": [
        {
            "slug": "blinded",
            "name": "Blinded",
            "desc": (
                "A blinded creature can't see and automatically fails any ability check that requires sight. "
                "Attack rolls against the creature have advantage, and the creature's attack rolls have disadvantage."
            ),
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "charmed",
            "name": "Charmed",
            "desc": (
                "A charmed creature can't attack the charmer or target the charmer with harmful abilities or magical effects. "
                "The charmer has advantage on any ability check to interact socially with the creature."
            ),
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "frightened",
            "name": "Frightened",
            "desc": (
                "A frightened creature has disadvantage on ability checks and attack rolls while the source of its fear is "
                "within line of sight. The creature can't willingly move closer to the source of its fear."
            ),
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "grappled",
            "name": "Grappled",
            "desc": (
                "A grappled creature's speed becomes 0, and it can't benefit from any bonus to its speed. "
                "The condition ends if the grappler is incapacitated or if an effect removes the grappled creature from reach."
            ),
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "invisible",
            "name": "Invisible",
            "desc": (
                "An invisible creature is impossible to see without the aid of magic or a special sense. "
                "Attack rolls against the creature have disadvantage, and the creature's attack rolls have advantage."
            ),
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "paralyzed",
            "name": "Paralyzed",
            "desc": (
                "A paralyzed creature is incapacitated and can't move or speak. It automatically fails Strength and Dexterity "
                "saving throws. Attack rolls against it have advantage, and any hit from within 5 feet is a critical hit."
            ),
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "poisoned",
            "name": "Poisoned",
            "desc": "A poisoned creature has disadvantage on attack rolls and ability checks.",
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "prone",
            "name": "Prone",
            "desc": (
                "A prone creature's only movement option is to crawl unless it stands up (using half its speed). "
                "The creature has disadvantage on attack rolls. Attacks against it have advantage if the attacker is within "
                "5 feet; otherwise the attack roll has disadvantage."
            ),
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "restrained",
            "name": "Restrained",
            "desc": (
                "A restrained creature's speed becomes 0. Attack rolls against the creature have advantage, its own attack "
                "rolls have disadvantage, and it has disadvantage on Dexterity saving throws."
            ),
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "stunned",
            "name": "Stunned",
            "desc": (
                "A stunned creature is incapacitated, can't move, and can speak only falteringly. It automatically fails "
                "Strength and Dexterity saving throws, and attack rolls against it have advantage."
            ),
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "unconscious",
            "name": "Unconscious",
            "desc": (
                "An unconscious creature is incapacitated, can't move or speak, is unaware of its surroundings, drops what "
                "it's holding, and falls prone. It auto-fails Str/Dex saves, attacks against it have advantage, and melee "
                "hits within 5 feet are automatic critical hits."
            ),
            "document__title": "5e Core Rules (SRD)",
        },
    ],
    "sections": [
        {
            "slug": "advantage-and-disadvantage",
            "name": "Advantage and Disadvantage",
            "desc": (
                "When you have advantage or disadvantage, roll a second d20. Use the higher roll for advantage or the lower "
                "roll for disadvantage. Multiple sources do not stack; if you have both advantage and disadvantage, they "
                "cancel out and you roll a single d20."
            ),
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "actions-in-combat",
            "name": "Actions in Combat",
            "desc": (
                "On your turn you can move up to your speed and take one action (Attack, Cast a Spell, Dash, Disengage, "
                "Dodge, Help, Hide, Ready, Search, or Use an Object), plus one bonus action if a feature grants one and "
                "one reaction per round."
            ),
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "opportunity-attacks",
            "name": "Opportunity Attacks",
            "desc": (
                "When a hostile creature you can see moves out of your reach, you can use your reaction to make one melee "
                "attack against it just before it leaves your reach. Taking the Disengage action avoids provoking opportunity attacks."
            ),
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "concentration",
            "name": "Concentration",
            "desc": (
                "Some spells require concentration to keep active. You can concentrate on only one spell at a time. "
                "Whenever you take damage while concentrating, make a Constitution saving throw with DC equal to 10 or "
                "half the damage taken, whichever is higher."
            ),
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "cover",
            "name": "Cover",
            "desc": (
                "Half cover grants +2 to AC and Dexterity saving throws. Three-quarters cover grants +5 to AC and Dexterity "
                "saving throws. A target with total cover can't be targeted directly by an attack or spell."
            ),
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "death-saving-throws",
            "name": "Death Saving Throws",
            "desc": (
                "When you start your turn at 0 hit points, roll a d20: 10 or higher is a success, 9 or lower is a failure. "
                "Three successes stabilize you; three failures mean death. Rolling a 1 counts as two failures; rolling a 20 "
                "restores 1 hit point."
            ),
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "resting",
            "name": "Short and Long Rests",
            "desc": (
                "A short rest lasts at least 1 hour, allowing characters to spend Hit Dice to regain HP. A long rest lasts "
                "at least 8 hours, restoring all lost HP, spell slots, and up to half your total Hit Dice."
            ),
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "spellcasting",
            "name": "Spellcasting Basics",
            "desc": (
                "Spell Save DC = 8 + proficiency bonus + spellcasting ability modifier. "
                "Spell Attack Modifier = proficiency bonus + spellcasting ability modifier. "
                "If you cast a spell with a bonus action, any other spell cast on the same turn must be a cantrip with a casting time of 1 action."
            ),
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "grappling-and-shoving",
            "name": "Grappling and Shoving",
            "desc": (
                "Use an attack from the Attack action to make a Strength (Athletics) check contested by the target's "
                "Strength (Athletics) or Dexterity (Acrobatics) check. On a win, the target is grappled, knocked prone, "
                "or pushed 5 feet away."
            ),
            "document__title": "5e Core Rules (SRD)",
        },
    ],
    "spells": [
        {
            "slug": "fireball",
            "name": "Fireball",
            "level_int": 3,
            "level": "3rd-level",
            "school": "Evocation",
            "casting_time": "1 action",
            "range": "150 feet",
            "components": "V, S, M (a tiny ball of bat guano and sulfur)",
            "duration": "Instantaneous",
            "concentration": "no",
            "dnd_class": "Sorcerer, Wizard",
            "desc": (
                "A bright streak flashes from your pointing finger to a point you choose within range and blossoms into an "
                "explosion of flame. Each creature in a 20-foot-radius sphere must make a Dexterity saving throw, taking "
                "8d6 fire damage on a failed save, or half as much on a successful one."
            ),
            "higher_level": "The damage increases by 1d6 for each slot level above 3rd.",
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "shield",
            "name": "Shield",
            "level_int": 1,
            "level": "1st-level",
            "school": "Abjuration",
            "casting_time": "1 reaction",
            "range": "Self",
            "components": "V, S",
            "duration": "1 round",
            "concentration": "no",
            "dnd_class": "Sorcerer, Wizard",
            "desc": (
                "An invisible barrier of magical force appears and protects you. Until the start of your next turn, you "
                "have a +5 bonus to AC, including against the triggering attack, and you take no damage from magic missile."
            ),
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "magic-missile",
            "name": "Magic Missile",
            "level_int": 1,
            "level": "1st-level",
            "school": "Evocation",
            "casting_time": "1 action",
            "range": "120 feet",
            "components": "V, S",
            "duration": "Instantaneous",
            "concentration": "no",
            "dnd_class": "Sorcerer, Wizard",
            "desc": (
                "You create three glowing darts of magical force. Each dart hits a creature of your choice that you can see "
                "within range, dealing 1d4 + 1 force damage. The darts all strike simultaneously."
            ),
            "higher_level": "The spell creates one more dart for each slot level above 1st.",
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "misty-step",
            "name": "Misty Step",
            "level_int": 2,
            "level": "2nd-level",
            "school": "Conjuration",
            "casting_time": "1 bonus action",
            "range": "Self",
            "components": "V",
            "duration": "Instantaneous",
            "concentration": "no",
            "dnd_class": "Sorcerer, Warlock, Wizard",
            "desc": "Briefly surrounded by silvery mist, you teleport up to 30 feet to an unoccupied space that you can see.",
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "cure-wounds",
            "name": "Cure Wounds",
            "level_int": 1,
            "level": "1st-level",
            "school": "Evocation",
            "casting_time": "1 action",
            "range": "Touch",
            "components": "V, S",
            "duration": "Instantaneous",
            "concentration": "no",
            "dnd_class": "Bard, Cleric, Druid, Paladin, Ranger",
            "desc": "A creature you touch regains hit points equal to 1d8 + your spellcasting ability modifier.",
            "higher_level": "Healing increases by 1d8 for each slot level above 1st.",
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "healing-word",
            "name": "Healing Word",
            "level_int": 1,
            "level": "1st-level",
            "school": "Evocation",
            "casting_time": "1 bonus action",
            "range": "60 feet",
            "components": "V",
            "duration": "Instantaneous",
            "concentration": "no",
            "dnd_class": "Bard, Cleric, Druid",
            "desc": "A creature of your choice that you can see within range regains hit points equal to 1d4 + your spellcasting ability modifier.",
            "higher_level": "Healing increases by 1d4 for each slot level above 1st.",
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "counterspell",
            "name": "Counterspell",
            "level_int": 3,
            "level": "3rd-level",
            "school": "Abjuration",
            "casting_time": "1 reaction",
            "range": "60 feet",
            "components": "S",
            "duration": "Instantaneous",
            "concentration": "no",
            "dnd_class": "Sorcerer, Warlock, Wizard",
            "desc": (
                "Attempt to interrupt a creature casting a spell within 60 feet. Spells of 3rd level or lower fail "
                "automatically; for higher-level spells, make a spellcasting ability check against DC 10 + the spell's level."
            ),
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "detect-magic",
            "name": "Detect Magic",
            "level_int": 1,
            "level": "1st-level",
            "school": "Divination",
            "casting_time": "1 action",
            "range": "Self",
            "components": "V, S",
            "duration": "Up to 10 minutes",
            "concentration": "yes",
            "ritual": "yes",
            "dnd_class": "Bard, Cleric, Druid, Paladin, Ranger, Sorcerer, Wizard",
            "desc": "For the duration, you sense the presence of magic within 30 feet and can use your action to learn its school.",
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "mage-hand",
            "name": "Mage Hand",
            "level_int": 0,
            "level": "Cantrip",
            "school": "Conjuration",
            "casting_time": "1 action",
            "range": "30 feet",
            "components": "V, S",
            "duration": "1 minute",
            "concentration": "no",
            "dnd_class": "Bard, Sorcerer, Warlock, Wizard",
            "desc": (
                "A spectral, floating hand appears at a point you choose within range. You can use it to manipulate objects, "
                "open unlocked doors, or stow items weighing up to 10 pounds."
            ),
            "document__title": "5e Core Rules (SRD)",
        },
    ],
    "monsters": [
        {
            "slug": "goblin",
            "name": "Goblin",
            "size": "Small",
            "type": "Humanoid (goblinoid)",
            "alignment": "Neutral Evil",
            "armor_class": 15,
            "hit_points": 7,
            "hit_dice": "2d6",
            "speed": {"walk": 30},
            "strength": 8,
            "dexterity": 14,
            "constitution": 10,
            "intelligence": 10,
            "wisdom": 8,
            "charisma": 8,
            "challenge_rating": "1/4",
            "special_abilities": [
                {"name": "Nimble Escape", "desc": "The goblin can take the Disengage or Hide action as a bonus action on each of its turns."}
            ],
            "actions": [
                {"name": "Scimitar", "desc": "Melee Weapon Attack: +4 to hit, reach 5 ft., one target. Hit: 5 (1d6 + 2) slashing damage."},
                {"name": "Shortbow", "desc": "Ranged Weapon Attack: +4 to hit, range 80/320 ft., one target. Hit: 5 (1d6 + 2) piercing damage."},
            ],
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "skeleton",
            "name": "Skeleton",
            "size": "Medium",
            "type": "Undead",
            "alignment": "Lawful Evil",
            "armor_class": 13,
            "hit_points": 13,
            "hit_dice": "2d8+4",
            "speed": {"walk": 30},
            "strength": 10,
            "dexterity": 14,
            "constitution": 15,
            "intelligence": 6,
            "wisdom": 8,
            "charisma": 5,
            "challenge_rating": "1/4",
            "actions": [
                {"name": "Shortsword", "desc": "Melee Weapon Attack: +4 to hit, reach 5 ft., one target. Hit: 5 (1d6 + 2) piercing damage."},
                {"name": "Shortbow", "desc": "Ranged Weapon Attack: +4 to hit, range 80/320 ft., one target. Hit: 5 (1d6 + 2) piercing damage."},
            ],
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "bandit",
            "name": "Bandit",
            "size": "Medium",
            "type": "Humanoid (any race)",
            "alignment": "Any non-lawful alignment",
            "armor_class": 12,
            "hit_points": 11,
            "hit_dice": "2d8+2",
            "speed": {"walk": 30},
            "strength": 11,
            "dexterity": 12,
            "constitution": 12,
            "intelligence": 10,
            "wisdom": 10,
            "charisma": 10,
            "challenge_rating": "1/8",
            "actions": [
                {"name": "Scimitar", "desc": "Melee Weapon Attack: +3 to hit, reach 5 ft., one target. Hit: 4 (1d6 + 1) slashing damage."},
                {"name": "Light Crossbow", "desc": "Ranged Weapon Attack: +3 to hit, range 80/320 ft., one target. Hit: 5 (1d8 + 1) piercing damage."},
            ],
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "wolf",
            "name": "Wolf",
            "size": "Medium",
            "type": "Beast",
            "alignment": "Unaligned",
            "armor_class": 13,
            "hit_points": 11,
            "hit_dice": "2d8+2",
            "speed": {"walk": 40},
            "strength": 12,
            "dexterity": 15,
            "constitution": 12,
            "intelligence": 3,
            "wisdom": 12,
            "charisma": 6,
            "challenge_rating": "1/4",
            "special_abilities": [
                {"name": "Pack Tactics", "desc": "The wolf has advantage on attack rolls if at least one ally is within 5 feet of the target."}
            ],
            "actions": [
                {"name": "Bite", "desc": "Melee Weapon Attack: +4 to hit, reach 5 ft., one target. Hit: 7 (2d4 + 2) piercing damage, DC 11 Str save or knocked prone."}
            ],
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "owlbear",
            "name": "Owlbear",
            "size": "Large",
            "type": "Monstrosity",
            "alignment": "Unaligned",
            "armor_class": 13,
            "hit_points": 59,
            "hit_dice": "7d10+21",
            "speed": {"walk": 40},
            "strength": 20,
            "dexterity": 12,
            "constitution": 17,
            "intelligence": 3,
            "wisdom": 12,
            "charisma": 7,
            "challenge_rating": "3",
            "actions": [
                {"name": "Multiattack", "desc": "The owlbear makes two attacks: one with its beak and one with its claws."},
                {"name": "Beak", "desc": "Melee Weapon Attack: +7 to hit, reach 5 ft., Hit: 10 (1d10 + 5) piercing damage."},
                {"name": "Claws", "desc": "Melee Weapon Attack: +7 to hit, reach 5 ft., Hit: 14 (2d8 + 5) slashing damage."},
            ],
            "document__title": "5e Core Rules (SRD)",
        },
    ],
    "magicitems": [
        {
            "slug": "bag-of-holding",
            "name": "Bag of Holding",
            "type": "Wondrous item",
            "rarity": "Uncommon",
            "requires_attunement": "",
            "desc": (
                "This bag has an interior space considerably larger than its outside dimensions, holding up to 500 pounds "
                "while always weighing 15 pounds regardless of its contents."
            ),
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "potion-of-healing",
            "name": "Potion of Healing",
            "type": "Potion",
            "rarity": "Common",
            "requires_attunement": "",
            "desc": "You regain 2d4 + 2 hit points when you drink this red shimmering potion as an action.",
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "cloak-of-protection",
            "name": "Cloak of Protection",
            "type": "Wondrous item",
            "rarity": "Uncommon",
            "requires_attunement": "requires attunement",
            "desc": "You gain a +1 bonus to AC and saving throws while you wear this cloak.",
            "document__title": "5e Core Rules (SRD)",
        },
    ],
    "classes": [
        {
            "slug": "fighter",
            "name": "Fighter",
            "hit_dice": "1d10",
            "prof_saving_throws": "Strength, Constitution",
            "prof_armor": "All armor, shields",
            "prof_weapons": "Simple weapons, martial weapons",
            "desc": "Masters of martial combat skilled with a variety of weapons and armor, featuring Fighting Style, Second Wind, and Action Surge.",
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "wizard",
            "name": "Wizard",
            "hit_dice": "1d6",
            "prof_saving_throws": "Intelligence, Wisdom",
            "prof_armor": "None",
            "prof_weapons": "Daggers, darts, slings, quarterstaffs, light crossbows",
            "desc": "Scholarly arcane spellcasters who prepare spells from a spellbook using Intelligence and recover slots via Arcane Recovery.",
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "rogue",
            "name": "Rogue",
            "hit_dice": "1d8",
            "prof_saving_throws": "Dexterity, Intelligence",
            "prof_armor": "Light armor",
            "prof_weapons": "Simple weapons, hand crossbows, longswords, rapiers, shortswords",
            "desc": "Agile specialists relying on Expertise, Sneak Attack, and Cunning Action to outmaneuver foes and bypass hazards.",
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "cleric",
            "name": "Cleric",
            "hit_dice": "1d8",
            "prof_saving_throws": "Wisdom, Charisma",
            "prof_armor": "Light armor, medium armor, shields",
            "prof_weapons": "Simple weapons",
            "desc": "Divine spellcasters wielding Wisdom-based magic, Channel Divinity, and domain features to heal allies and smite foes.",
            "document__title": "5e Core Rules (SRD)",
        },
    ],
    "races": [
        {
            "slug": "human",
            "name": "Human",
            "desc": "Versatile and ambitious folk; +1 to all ability scores, 30 ft. walking speed, Common plus one extra language.",
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "elf",
            "name": "Elf",
            "desc": "Graceful fey-touched folk; +2 Dexterity, Darkvision 60 ft., Keen Senses (Perception), Fey Ancestry, and Trance.",
            "document__title": "5e Core Rules (SRD)",
        },
        {
            "slug": "dwarf",
            "name": "Dwarf",
            "desc": "Resilient folk of stone and forge; +2 Constitution, Darkvision 60 ft., Dwarven Resilience (advantage vs poison and poison resistance), 25 ft. speed unaffected by heavy armor.",
            "document__title": "5e Core Rules (SRD)",
        },
    ],
}

# Rule keyword triggers for grounding Play Campaign DM turns.
DM_RULE_TRIGGERS: tuple[tuple[str, str, str], ...] = (
    (r"\bconcentrat(?:e|ing|ion)\b", "sections", "concentration"),
    (r"\bopportunity attack\b|\bdisengage\b", "sections", "opportunity attack"),
    (r"\bdeath sav(?:e|ing)\b|\b0 hp\b|\bunconscious\b", "sections", "death saving"),
    (r"\bshort rest\b|\blong rest\b|\bmake camp\b", "sections", "resting"),
    (r"\bhalf cover\b|\bthree-quarters cover\b|\btotal cover\b|\btake cover\b", "sections", "cover"),
    (r"\bgrapple\b|\bshove\b", "sections", "grappling"),
    (r"\badvantage\b|\bdisadvantage\b", "sections", "advantage"),
)


def proficiency_bonus_for_level(character_level: int) -> int:
    """Return the official D&D 5e proficiency bonus (+2 to +6) for levels 1-20."""
    clamped = max(1, min(20, int(character_level)))
    return 2 + (clamped - 1) // 4


def _extract_name(value: Any) -> str:
    """Extract a readable string from either a plain string or Open5e v2 nested dict/list."""
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        return str(value.get("name") or value.get("title") or value.get("key") or "").strip()
    if isinstance(value, list):
        parts = [_extract_name(item) for item in value]
        return ", ".join(p for p in parts if p)
    return str(value).strip()


def _extract_description(raw: dict[str, Any]) -> str:
    """Extract description text across Open5e v1 and v2 payload shapes."""
    for field in ("desc", "description", "text"):
        val = raw.get(field)
        if isinstance(val, str) and val.strip():
            return val.strip()
    descriptions = raw.get("descriptions")
    if isinstance(descriptions, list) and descriptions:
        chunks = [
            str(entry.get("desc") or entry.get("description") or "").strip()
            for entry in descriptions
            if isinstance(entry, dict)
        ]
        joined = "\n\n".join(c for c in chunks if c)
        if joined:
            return joined
    return ""


def _parse_int_safe(value: Any, default: int | None = None) -> int | None:
    if isinstance(value, bool) or value is None:
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return int(value)
    if isinstance(value, str):
        match = re.search(r"-?\d+", value)
        if match:
            return int(match.group(0))
    return default


def _format_speed(speed_val: Any) -> str:
    if isinstance(speed_val, dict):
        parts: list[str] = []
        for mode, dist in speed_val.items():
            if dist is None or dist is False:
                continue
            if mode == "walk":
                parts.insert(0, f"{dist} ft.")
            elif mode == "hover" and dist is True:
                parts.append("hover")
            else:
                parts.append(f"{mode} {dist} ft.")
        return ", ".join(parts)
    if isinstance(speed_val, (int, float)):
        return f"{int(speed_val)} ft."
    if isinstance(speed_val, str):
        return speed_val.strip()
    return ""


def _build_site_url(category: str, slug: str) -> str:
    path = CATEGORY_SITE_PATHS.get(category, "")
    clean_slug = slug.strip().strip("/")
    if not path:
        return OPEN5E_SITE_URL
    if category == "conditions" or not clean_slug:
        return f"{OPEN5E_SITE_URL}{path}"
    return f"{OPEN5E_SITE_URL}{path}/{clean_slug}"


def normalize_open5e_entry(category: str, raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize an Open5e v1 or v2 JSON record into a clean unified structure."""
    name = str(raw.get("name") or raw.get("title") or "Untitled").strip()
    slug = str(raw.get("slug") or raw.get("key") or re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-"))
    document = (
        str(raw.get("document__title") or "").strip()
        or _extract_name(raw.get("document"))
        or "Open5e 5e SRD"
    )
    description = _extract_description(raw)

    entry: dict[str, Any] = {
        "category": category,
        "categoryLabel": CATEGORY_LABELS.get(category, category.title()),
        "name": name,
        "slug": slug,
        "document": document,
        "url": _build_site_url(category, slug),
        "description": description,
        "summary": "",
        "details": {},
    }

    if category == "spells":
        level_num = _parse_int_safe(raw.get("level_int"))
        if level_num is None:
            level_num = _parse_int_safe(raw.get("level"), default=0)
        level_label = "Cantrip" if level_num == 0 else f"Level {level_num}"
        school = _extract_name(raw.get("school"))
        casting_time = str(raw.get("casting_time") or "").strip()
        spell_range = str(raw.get("range_text") or raw.get("range") or "").strip()
        duration = str(raw.get("duration") or "").strip()
        components = str(raw.get("components") or "").strip()
        if not components:
            comp_flags = [
                flag
                for flag, key in (("V", "verbal"), ("S", "somatic"), ("M", "material"))
                if raw.get(key)
            ]
            components = ", ".join(comp_flags)
        classes = str(raw.get("dnd_class") or "").strip() or _extract_name(raw.get("classes"))
        conc_raw = raw.get("requires_concentration", raw.get("concentration"))
        concentration = (
            conc_raw is True
            or (isinstance(conc_raw, str) and conc_raw.strip().lower() in ("yes", "true", "1"))
        )
        ritual_raw = raw.get("ritual")
        ritual = (
            ritual_raw is True
            or (isinstance(ritual_raw, str) and ritual_raw.strip().lower() in ("yes", "true", "1"))
        )
        higher_level = str(raw.get("higher_level") or "").strip()

        summary_bits = [bit for bit in (level_label, school, casting_time, spell_range) if bit]
        entry["summary"] = " • ".join(summary_bits)
        entry["details"] = {
            "level": level_num,
            "levelLabel": level_label,
            "school": school,
            "castingTime": casting_time,
            "range": spell_range,
            "components": components,
            "duration": duration,
            "concentration": concentration,
            "ritual": ritual,
            "classes": classes,
            "higherLevel": higher_level,
        }

    elif category == "monsters":
        size = _extract_name(raw.get("size"))
        m_type = _extract_name(raw.get("type"))
        alignment = str(raw.get("alignment") or "").strip()
        ac = _parse_int_safe(raw.get("armor_class"), default=10)
        hp = _parse_int_safe(raw.get("hit_points"), default=10)
        hit_dice = str(raw.get("hit_dice") or "").strip()
        cr = str(raw.get("challenge_rating") or raw.get("challenge_rating_text") or raw.get("challenge_rating_decimal") or "?").strip()
        speed = _format_speed(raw.get("speed"))
        dex = _parse_int_safe(raw.get("dexterity"), default=10) or 10
        init_mod = (dex - 10) // 2

        actions_list: list[dict[str, str]] = []
        for act in raw.get("actions") or []:
            if isinstance(act, dict) and act.get("name"):
                actions_list.append(
                    {"name": str(act["name"]).strip(), "desc": str(act.get("desc") or "").strip()}
                )
        traits_list: list[dict[str, str]] = []
        for tr in raw.get("special_abilities") or raw.get("traits") or []:
            if isinstance(tr, dict) and tr.get("name"):
                traits_list.append(
                    {"name": str(tr["name"]).strip(), "desc": str(tr.get("desc") or "").strip()}
                )

        if not description:
            parts: list[str] = []
            if size or m_type:
                parts.append(f"{size} {m_type}".strip() + (f", {alignment}" if alignment else ""))
            for tr in traits_list[:3]:
                parts.append(f"{tr['name']}: {tr['desc']}")
            for act in actions_list[:4]:
                parts.append(f"{act['name']}: {act['desc']}")
            entry["description"] = "\n".join(p for p in parts if p)

        summary_bits = [f"CR {cr}", f"AC {ac}", f"HP {hp}"]
        if speed:
            summary_bits.append(f"Speed {speed}")
        entry["summary"] = " • ".join(summary_bits)
        entry["details"] = {
            "size": size,
            "type": m_type,
            "alignment": alignment,
            "ac": ac,
            "hp": hp,
            "hitDice": hit_dice,
            "cr": cr,
            "speed": speed,
            "initiativeMod": init_mod,
            "stats": {
                "Str": _parse_int_safe(raw.get("strength"), 10),
                "Dex": dex,
                "Con": _parse_int_safe(raw.get("constitution"), 10),
                "Int": _parse_int_safe(raw.get("intelligence"), 10),
                "Wis": _parse_int_safe(raw.get("wisdom"), 10),
                "Cha": _parse_int_safe(raw.get("charisma"), 10),
            },
            "traits": traits_list,
            "actions": actions_list,
        }

    elif category == "magicitems":
        item_type = _extract_name(raw.get("type") or raw.get("category"))
        rarity = _extract_name(raw.get("rarity"))
        attunement = str(raw.get("requires_attunement") or "").strip()
        summary_bits = [bit for bit in (item_type, rarity, attunement) if bit]
        entry["summary"] = " • ".join(summary_bits)
        entry["details"] = {
            "type": item_type,
            "rarity": rarity,
            "requiresAttunement": attunement,
        }

    elif category == "classes":
        hit_dice = str(raw.get("hit_dice") or "").strip()
        saves = str(raw.get("prof_saving_throws") or "").strip()
        armor = str(raw.get("prof_armor") or "").strip()
        weapons = str(raw.get("prof_weapons") or "").strip()
        summary_bits = [bit for bit in (f"Hit Die {hit_dice}" if hit_dice else "", f"Saves: {saves}" if saves else "") if bit]
        entry["summary"] = " • ".join(summary_bits) or "5e Character Class"
        entry["details"] = {
            "hitDice": hit_dice,
            "savingThrows": saves,
            "armor": armor,
            "weapons": weapons,
        }

    elif category == "conditions":
        entry["summary"] = "5e Status Condition"

    elif category == "sections":
        parent = str(raw.get("parent") or "").strip()
        entry["summary"] = parent or "5e Core Rule"

    elif category == "races":
        entry["summary"] = "5e Playable Race / Species"

    return entry


class Open5eClient:
    """Cached, timeout-safe client for the Open5e D&D 5e SRD API (https://open5e.com/)."""

    def __init__(
        self,
        base_url: str | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        cache_ttl_seconds: float = DEFAULT_CACHE_TTL_SECONDS,
        cache_max_size: int = DEFAULT_CACHE_MAX_SIZE,
        allow_network: bool | None = None,
        http_get: Callable[..., Any] | None = None,
    ) -> None:
        configured_url = base_url or os.environ.get("OPEN5E_API_BASE_URL") or DEFAULT_OPEN5E_API_BASE
        self.base_url = configured_url.rstrip("/")
        self.timeout = max(0.5, float(timeout))
        self.cache_ttl_seconds = max(0.0, float(cache_ttl_seconds))
        self.cache_max_size = max(1, int(cache_max_size))
        self._explicit_allow_network = allow_network
        self._http_get = http_get or requests.get
        self._cache: OrderedDict[str, tuple[float, dict[str, Any]]] = OrderedDict()

    @property
    def network_enabled(self) -> bool:
        """Return True when live HTTP calls to Open5e should be attempted."""
        if self._explicit_allow_network is not None:
            return self._explicit_allow_network
        if os.environ.get("OPEN5E_OFFLINE", "").strip().lower() in ("1", "true", "yes", "on"):
            return False
        return os.environ.get("FLASK_DEBUG", "0") != "1"

    def clear_cache(self) -> None:
        """Clear the in-memory response cache."""
        self._cache.clear()

    def _cache_get(self, key: str) -> dict[str, Any] | None:
        cached = self._cache.get(key)
        if cached is None:
            return None
        expires_at, payload = cached
        if time.monotonic() > expires_at:
            self._cache.pop(key, None)
            return None
        self._cache.move_to_end(key)
        return payload

    def _cache_set(self, key: str, payload: dict[str, Any]) -> None:
        if self.cache_ttl_seconds <= 0:
            return
        self._cache[key] = (time.monotonic() + self.cache_ttl_seconds, payload)
        self._cache.move_to_end(key)
        while len(self._cache) > self.cache_max_size:
            self._cache.popitem(last=False)

    def _fallback_query(
        self,
        category: str,
        query: str = "",
        limit: int = 8,
        level: int | None = None,
        cr: str | None = None,
    ) -> list[dict[str, Any]]:
        """Query the bundled 5e SRD offline fallback catalog."""
        raw_items = OFFLINE_SRD_FALLBACK.get(category, [])
        q_lower = query.strip().lower()
        cr_lower = cr.strip().lower() if isinstance(cr, str) and cr.strip() else None

        matched: list[dict[str, Any]] = []
        for raw in raw_items:
            normalized = normalize_open5e_entry(category, raw)
            if level is not None and category == "spells":
                if normalized["details"].get("level") != level:
                    continue
            if cr_lower is not None and category == "monsters":
                if str(normalized["details"].get("cr", "")).lower() != cr_lower:
                    continue
            if q_lower:
                haystack = " ".join(
                    [
                        normalized["name"],
                        normalized["summary"],
                        normalized["description"],
                        str(normalized["details"]),
                    ]
                ).lower()
                if q_lower not in haystack:
                    continue
            matched.append(normalized)
            if len(matched) >= limit:
                break
        return matched

    def query_category(
        self,
        category: str,
        query: str = "",
        limit: int = 8,
        level: int | None = None,
        cr: str | None = None,
    ) -> dict[str, Any]:
        """Fetch normalized entries from a specific Open5e category with caching & fallback."""
        clean_cat = category.strip().lower()
        if clean_cat not in VALID_CATEGORIES:
            raise ValueError(
                f"Unsupported Open5e category '{category}'. "
                f"Choose from: {', '.join(VALID_CATEGORIES)}."
            )

        clamped_limit = max(1, min(25, int(limit)))
        clean_query = query.strip() if isinstance(query, str) else ""
        clean_cr = cr.strip() if isinstance(cr, str) and cr.strip() else None
        cache_key = f"{clean_cat}|{clean_query.lower()}|{clamped_limit}|{level}|{clean_cr}"

        cached = self._cache_get(cache_key)
        if cached is not None:
            return cached

        if not self.network_enabled:
            fallback_results = self._fallback_query(
                clean_cat, query=clean_query, limit=clamped_limit, level=level, cr=clean_cr
            )
            payload = {
                "category": clean_cat,
                "query": clean_query,
                "count": len(fallback_results),
                "source": "open5e-offline-fallback",
                "attribution": "Open5e (5e SRD Offline Reference)",
                "attributionUrl": OPEN5E_SITE_URL,
                "results": fallback_results,
            }
            self._cache_set(cache_key, payload)
            return payload

        params: dict[str, Any] = {"limit": clamped_limit}
        if clean_query:
            params["search"] = clean_query
        if level is not None and clean_cat == "spells":
            params["level_int"] = int(level)
        if clean_cr is not None and clean_cat == "monsters":
            params["challenge_rating"] = clean_cr

        last_error: Exception | None = None
        for endpoint in CATEGORY_ENDPOINTS[clean_cat]:
            url = f"{self.base_url}{endpoint}"
            try:
                response = self._http_get(
                    url,
                    params=params,
                    headers={"Accept": "application/json", "User-Agent": "DnDCampaignCreator/1.0"},
                    timeout=self.timeout,
                )
                if response.status_code == 404:
                    continue
                response.raise_for_status()
                body = response.json()
                raw_results = body.get("results") if isinstance(body, dict) else []
                if not isinstance(raw_results, list):
                    raw_results = []
                normalized = [
                    normalize_open5e_entry(clean_cat, item)
                    for item in raw_results[:clamped_limit]
                    if isinstance(item, dict)
                ]
                payload = {
                    "category": clean_cat,
                    "query": clean_query,
                    "count": len(normalized),
                    "source": "open5e",
                    "attribution": "Open5e",
                    "attributionUrl": OPEN5E_SITE_URL,
                    "results": normalized,
                }
                self._cache_set(cache_key, payload)
                return payload
            except Exception as exc:  # noqa: BLE001 - network/JSON errors must cleanly fall back
                last_error = exc
                logger.warning("Open5e request failed for %s: %s", url, exc)

        logger.info(
            "Using offline 5e SRD fallback for Open5e category '%s' (last error: %s)",
            clean_cat,
            last_error,
        )
        fallback_results = self._fallback_query(
            clean_cat, query=clean_query, limit=clamped_limit, level=level, cr=clean_cr
        )
        return {
            "category": clean_cat,
            "query": clean_query,
            "count": len(fallback_results),
            "source": "open5e-offline-fallback",
            "attribution": "Open5e (5e SRD Offline Fallback)",
            "attributionUrl": OPEN5E_SITE_URL,
            "results": fallback_results,
        }

    def search(
        self,
        query: str = "",
        category: str = "all",
        limit: int = 8,
    ) -> dict[str, Any]:
        """Search Open5e within a single category or across core 5e categories."""
        clean_cat = (category or "all").strip().lower()
        clean_query = query.strip() if isinstance(query, str) else ""
        clamped_limit = max(1, min(25, int(limit)))

        if clean_cat != "all":
            return self.query_category(clean_cat, query=clean_query, limit=clamped_limit)

        # Cross-category search: prioritize rules, spells, monsters, conditions, and magic items.
        search_categories = ("sections", "spells", "monsters", "conditions", "magicitems")
        per_cat_limit = max(2, min(4, clamped_limit))
        combined: list[dict[str, Any]] = []
        sources_seen: set[str] = set()

        for cat in search_categories:
            res = self.query_category(cat, query=clean_query, limit=per_cat_limit)
            sources_seen.add(res.get("source", "open5e-offline-fallback"))
            combined.extend(res.get("results") or [])

        # Rank exact/prefix name matches first when a query is present.
        if clean_query:
            q_low = clean_query.lower()

            def _rank(item: dict[str, Any]) -> tuple[int, str]:
                name_low = item.get("name", "").lower()
                if name_low == q_low:
                    return (0, name_low)
                if name_low.startswith(q_low):
                    return (1, name_low)
                if q_low in name_low:
                    return (2, name_low)
                return (3, name_low)

            combined.sort(key=_rank)

        trimmed = combined[:clamped_limit]
        is_live = "open5e" in sources_seen
        return {
            "category": "all",
            "query": clean_query,
            "count": len(trimmed),
            "source": "open5e" if is_live else "open5e-offline-fallback",
            "attribution": "Open5e" if is_live else "Open5e (5e SRD Offline Fallback)",
            "attributionUrl": OPEN5E_SITE_URL,
            "results": trimmed,
        }

    def format_rules_guidance_for_campaign_prompt(
        self,
        character_level: int = 1,
        include_live_samples: bool = True,
    ) -> str:
        """Build a concise D&D 5e SRD (Open5e) rules reference block for campaign generation prompts."""
        lvl = max(1, min(20, int(character_level)))
        prof = proficiency_bonus_for_level(lvl)
        suggested_cr = "1/4" if lvl == 1 else str(max(1, min(20, lvl)))

        lines = [
            "D&D 5e Rules & Reference Standard (Open5e — https://open5e.com/):",
            f"- Follow official D&D 5e SRD rules as documented on Open5e (https://open5e.com/).",
            f"- Level {lvl} characters have a Proficiency Bonus of +{prof}.",
            f"- Spell Save DC = 8 + {prof} + spellcasting ability modifier; Spell Attack = +{prof} + spellcasting ability modifier.",
            f"- Ability modifier = floor((score - 10) / 2). List a single final Armor Class integer per monster and character.",
            f"- Balance monster stats, hit points, and Challenge Ratings (around CR {suggested_cr}) to match a level-{lvl} party.",
        ]

        if include_live_samples and self.network_enabled:
            try:
                monsters_resp = self.query_category("monsters", cr=suggested_cr, limit=3)
                monsters = monsters_resp.get("results") or []
                if monsters:
                    samples = ", ".join(
                        f"{m['name']} (CR {m['details'].get('cr', '?')}, AC {m['details'].get('ac', '?')}, HP {m['details'].get('hp', '?')})"
                        for m in monsters
                    )
                    lines.append(f"- Reference Open5e SRD Monsters at CR {suggested_cr}: {samples}.")
            except Exception as exc:  # noqa: BLE001 - never block campaign generation
                logger.debug("Skipping optional Open5e monster sample: %s", exc)

        return "\n".join(lines)

    def build_dm_rules_context(
        self,
        action_text: str = "",
        active_conditions: list[str] | None = None,
        known_spells: list[str] | None = None,
        max_items: int = 4,
    ) -> str:
        """Collect concise Open5e 5e rule/condition/spell notes relevant to the current Play turn."""
        snippets: list[str] = []
        seen_keys: set[tuple[str, str]] = set()
        lower_action = (action_text or "").lower()

        def _append_entry(entry: dict[str, Any]) -> None:
            key = (entry.get("category", ""), entry.get("slug", entry.get("name", "")))
            if key in seen_keys or len(snippets) >= max_items:
                return
            seen_keys.add(key)
            desc = re.sub(r"\s+", " ", entry.get("description") or "").strip()
            if len(desc) > 260:
                desc = desc[:257].rstrip() + "..."
            summary = f" [{entry['summary']}]" if entry.get("summary") else ""
            snippets.append(f"- {entry['categoryLabel']}: {entry['name']}{summary} — {desc}")

        # 1. Active conditions on party members or mentioned in the action
        cond_names: list[str] = []
        for cond in active_conditions or []:
            if isinstance(cond, str) and cond.strip():
                cond_names.append(cond.strip())
        for known_cond in (
            "blinded",
            "charmed",
            "frightened",
            "grappled",
            "invisible",
            "paralyzed",
            "poisoned",
            "prone",
            "restrained",
            "stunned",
            "unconscious",
        ):
            if re.search(rf"\b{known_cond}\b", lower_action) and known_cond not in [c.lower() for c in cond_names]:
                cond_names.append(known_cond)

        for cond_name in cond_names:
            if len(snippets) >= max_items:
                break
            resp = self.query_category("conditions", query=cond_name, limit=1)
            for item in resp.get("results") or []:
                _append_entry(item)

        # 2. Spells known by the player that are referenced in their action
        for spell_name in known_spells or []:
            if len(snippets) >= max_items:
                break
            clean_spell = str(spell_name or "").strip()
            if clean_spell and clean_spell.lower() in lower_action:
                resp = self.query_category("spells", query=clean_spell, limit=1)
                for item in resp.get("results") or []:
                    _append_entry(item)

        # 3. Core combat/rule mechanics triggered by phrasing in the action
        for pattern, cat, search_term in DM_RULE_TRIGGERS:
            if len(snippets) >= max_items:
                break
            if re.search(pattern, lower_action):
                resp = self.query_category(cat, query=search_term, limit=1)
                for item in resp.get("results") or []:
                    _append_entry(item)

        if not snippets:
            return ""

        return (
            "OPEN5E D&D 5E RULES REFERENCE (https://open5e.com/ — follow accurately):\n"
            + "\n".join(snippets)
        )


_default_client = Open5eClient()


def get_open5e_client() -> Open5eClient:
    """Return the shared default Open5eClient instance."""
    return _default_client
