# pylint: disable=R0903
"""This module holds the state of the curently generated DnD Campaign"""

from typing import List, Literal
from pydantic import BaseModel, Field


class Image(BaseModel):
    """This class holds the state of an image"""

    url: str
    description: str
    prompt: str


class PlotHook(BaseModel):
    """This class represents the state of a Plot Hook"""

    title: str
    description: str = Field(description="HTML formatted description of the plot hook.")


class PlotSubsection(BaseModel):
    """This class holds the state of a subsection within a Main Plot Step"""

    title: str
    description: str


class PlotStepMedia(BaseModel):
    """Represents a scene image or battle/location map attached to a Main Plot Step."""

    kind: Literal["image", "map"] = "image"
    title: str = ""
    url: str = ""
    description: str = ""
    prompt: str = ""


class PlotStep(BaseModel):
    """This class holds the state of a Plot Step"""

    title: str
    description: str
    subsections: List[PlotSubsection] = Field(
        default_factory=list,
        description="Optional subsections detailing scenes, encounters, clues, or sub-steps within this plot step.",
    )
    media: List[PlotStepMedia] = Field(
        default_factory=list,
        description="Optional scene images and battle/location maps attached to this plot step.",
    )


class StatBlock(BaseModel):
    """This class holds the state of the states of a NPC or Monster"""

    AC: int
    Initiative: int
    HP: int
    Speed: int
    Swim: int
    Str: int
    Dex: int
    Con: int
    Int: int
    Wis: int
    Cha: int
    CR: int
    XP: int
    PB: int


class Character(BaseModel):
    """This class represents the traits  of a character"""

    name: str
    image: Image
    stats: StatBlock
    role: str
    goal: str
    quirk: str
    description: str


class Monster(BaseModel):
    """This class holds the traits of a Monster"""

    name: str
    image: Image
    stats: StatBlock
    Traits: str
    description: str


class Reward(BaseModel):
    """This class represents the state of a Reward"""

    name: str
    description: str = Field(description="HTML formatted description of the reward.")
    image: Image


class MagicItem(BaseModel):
    """This class represents a Magic Item"""

    name: str
    image: Image
    description: str = Field(
        description="HTML formatted description of the magic item."
    )


class PlotTwist(BaseModel):
    """This class holds the state of a Plot Twist"""

    title: str
    description: str = Field(
        description="HTML formatted description of the plot twist."
    )


class Skill(BaseModel):
    """This class holds the state of a Skill"""

    name: str
    proficiency: bool
    description: str
    attribute: str


class Spell(BaseModel):
    """This class holds the state of a Spell"""

    name: str
    level: int
    description: str
    bonus: int
    damage: int


class Attack(BaseModel):
    """This class holds the state of a Attack"""

    name: str
    level: int
    description: str
    bonus: int
    damage: int

class Equipment(BaseModel):
    """This class represents the equipment a character has"""
    name: str
    bonus: int
    damage: int

class Money(BaseModel):
    """This class holds the money of a character"""
    goldPieces: int
    silverPieces: int
    copperPieces: int

class FeaturesAndTraits(BaseModel):
    """This class holds the features and traits of a character"""
    name: str
    description: str

class PlayerCharacter(BaseModel):
    """This class represents the traits  of a character"""

    name: str
    characterClass: str
    level: int
    image: Image
    stats: StatBlock
    description: str
    background: str
    race: str
    alignment: str
    personalityTraits: str
    ideals: str
    bonds: str
    flaws: str
    skills: List[Skill]
    attacks: List[Attack]
    spells: List[Spell]
    equipment: List[Equipment]
    features: List[FeaturesAndTraits]
    proficienciesArmor: List[str]
    proficienciesWeapons: List[str]
    proficienciesTools: List[str]
    proficienciesLanguages: List[str]
    money: Money


class CampaignSchema(BaseModel):
    """This class brings together other state classes to form a full campaign as JSON Schema"""

    title: str
    setting: str
    partySize: int
    characterLevel: int
    history: str
    atmosphere: str
    setup: str
    startingPointImage: Image
    mapImagePrompt: Image
    plotHooks: List[PlotHook]
    mainPlotSteps: List[PlotStep]
    mainCharacters: List[Character]
    monsters: List[Monster]
    rewardsImagePrompt: Image
    rewardsList: List[Reward]
    generatedMagicItems: List[MagicItem]
    generatedPlotTwists: List[PlotTwist]
    playerCharacters: List[PlayerCharacter] = Field(
        description=(
            "Complete, distinct pre-generated D&D 5e player character sheets—one for each "
            "player in the party (the array length MUST equal partySize)."
        )
    )


class PlayerCharacterBatch(BaseModel):
    """Wrapper schema for generating additional pre-generated Player Characters."""

    playerCharacters: List[PlayerCharacter]





class StoryInconsistency(BaseModel):
    """Represents a single story or lore inconsistency detected across campaign sections."""

    id: str
    severity: Literal["high", "medium", "low"]
    title: str
    description: str
    affectedSections: List[str] = Field(
        description="Canonical editable section IDs that need updating to resolve this inconsistency."
    )
    suggestedFix: str


class ConsistencyReport(BaseModel):
    """Structured report of cross-section story inconsistencies in a campaign."""

    summary: str
    inconsistencies: List[StoryInconsistency] = Field(default_factory=list)


class Campaign:
    """This class brings togther the JSON, Images, and HTML that represents this Dnd Campaign"""

    json = {}
    images = []
    html = ""
