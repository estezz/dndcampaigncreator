import os
from pathlib import Path
from jinja2 import Environment, FileSystemLoader

import sys
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '../src')))


# Import the data classes from campaign.py
from campaign import (
    PlayerCharacter, Image, StatBlock, Skill, 
    Attack, Spell, Equipment, FeaturesAndTraits, Money
)

def main():
    # Setup Jinja environment pointing to the templates directory
    base_path = Path(__file__).parent
    template_dir = base_path / "../src/templates"
    env = Environment(loader=FileSystemLoader(str(template_dir)))
    
    # Load the specific template
    template = env.get_template("player_character_sheets.html")

    # Create dummy data using campaign.py models>
    pc = PlayerCharacter(
        name="Thorgar Ironfist",
        characterClass="Fighter",
        level=5,
        image=Image(
            url="https://placebeard.it/300/300",
            description="A stoic dwarf in heavy armor.",
            prompt="Dwarf fighter in plate armor"
        ),
        stats=StatBlock(
            AC=18, Initiative=1, HP=45, Speed=25, Swim=25,
            Str=18, Dex=12, Con=16, Int=10, Wis=13, Cha=8,
            CR=0, XP=6500, PB=3
        ),
        description="A burly dwarf who loves his hammer and his ale. He has a thick beard adorned with metal clasps.",
        background="Soldier",
        race="Mountain Dwarf",
        alignment="Lawful Neutral",
        personalityTraits="I'm always polite and respectful.",
        ideals="Responsibility. I do what I must and obey just authority.",
        bonds="I would lay down my life for the people I served with.",
        flaws="I have little respect for anyone who is not a proven warrior.",
        skills=[
            Skill(name="Athletics", proficiency=True, description="Physical strength.", attribute="Str"),
            Skill(name="Intimidation", proficiency=True, description="Scaring people.", attribute="Cha")
        ],
        attacks=[
            Attack(name="Warhammer", level=0, description="A heavy hammer.", bonus=7, damage=8)
        ],
        spells=[],
        equipment=[
            Equipment(name="Chain Mail", bonus=0, damage=0),
            Equipment(name="Shield", bonus=0, damage=0)
        ],
        features=[
            FeaturesAndTraits(name="Action Surge", description="Take one additional action on your turn."),
            FeaturesAndTraits(name="Second Wind", description="Regain 1d10 + 5 HP as a bonus action.")
        ],
        proficienciesArmor=["All armor", "Shields"],
        proficienciesWeapons=["Simple weapons", "Martial weapons"],
        proficienciesTools=["Smith's tools", "Brewer's supplies"],
        proficienciesLanguages=["Common", "Dwarvish"],
        money=Money(goldPieces=15, silverPieces=0, copperPieces=0)
    )

    # Wrap it in the context expected by the template (a list of playerCharacters)
    context = {"playerCharacters": [pc]}

    # Render template (Jinja can directly access Pydantic model attributes)
    rendered_content = template.render(context)
    css_content = (template_dir / "campaign_style.css").read_text(encoding="utf-8")

    # Since the template is designed as an {% include %} and lacks HTML boilerplate,
    # we wrap it here with campaign_style.css so it renders as a styled standalone page.
    final_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Character Sheet - {pc.name}</title>
    <style>
{css_content}
    </style>
</head>
<body style="background-color: #2b2b2b; margin: 0; padding: 40px;">
    {rendered_content}
</body>
</html>
"""

    output_file = base_path / "player_character_output.html"
    with open(output_file, "w", encoding="utf-8") as f:
        f.write(final_html)
        
    print(f"Generated standalone HTML page at: {output_file.resolve()}")

if __name__ == "__main__":
    main()
