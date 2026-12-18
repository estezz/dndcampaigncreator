"""this module tests the campaign generator"""

import os
from pathlib import Path
from unittest.mock import patch
from json import JSONDecodeError
import pytest
from moto import mock_aws
from campaign_generator import CampaignGenerator, string_to_json
from campaign import Campaign
import src.campaign_generator as campaign_generator_utils


@pytest.fixture
def set_test_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """set the test environment"""
    monkeypatch.setenv("FLASK_DEBUG", "1")
    

@mock_aws
class TestCampaignGenerator:
    """test the campaign generator"""

    def test_generate_campaign(self, set_test_env: None) -> None:
        """test the generate_campaign method"""

        generator = CampaignGenerator()

        parameter_dict = {
            "campaignSetting": "Forgotten Realms",
            "partySize": 4,
            "characterLevel": 5,
            "numberOfSessions": 2,
            "numberOfHoursPerSession": 4,
            "storyLine": "The beer has been poisoned",
        }

        # Act
        campaign = generator.generate_campaign(parameter_dict)

        # Assert
        original_inputs = campaign.json["originalInputs"]
        assert original_inputs["campaignSetting"] == parameter_dict["campaignSetting"]
        assert original_inputs["partySize"] == parameter_dict["partySize"]
        assert original_inputs["characterLevel"] == parameter_dict["characterLevel"]
        assert original_inputs["numberOfSessions"] == parameter_dict["numberOfSessions"]
        assert (
            original_inputs["numberOfHoursPerSession"]
            == parameter_dict["numberOfHoursPerSession"]
        )
        assert original_inputs["storyLine"] == parameter_dict["storyLine"]
        assert original_inputs["campaignDifficulty"] == "Medium"
        assert original_inputs["campaignPace"] == 3
        assert campaign.json["partySize"] == parameter_dict["partySize"]
        assert campaign.json["characterLevel"] == parameter_dict["characterLevel"]
        assert len(campaign.json["playerCharacters"]) == parameter_dict["partySize"]
        assert isinstance(campaign.html, str) and campaign.json["title"] in campaign.html

    def test_generate_campaign_includes_difficulty_and_pace_in_prompt_and_inputs(
        self,
        set_test_env: None,
    ) -> None:
        """Verify difficulty and pace (turns/hr) dropdown values normalize and reach the AI prompt."""
        generator = CampaignGenerator()
        captured_prompts: list[str] = []
        original_generate_text = generator.text_client.generate_text

        def _capture_generate_text(prompt: str, schema: dict | None = None) -> str:
            captured_prompts.append(prompt)
            return original_generate_text(prompt=prompt, schema=schema)

        generator.text_client.generate_text = _capture_generate_text  # type: ignore[method-assign]

        parameter_dict = {
            "campaignSetting": "Ravenloft",
            "partySize": 4,
            "characterLevel": 3,
            "numberOfSessions": 3,
            "numberOfHoursPerSession": 3,
            "campaignDifficulty": "deadly",
            "campaignPace": "5",
            "storyLine": "Escape the mist-shrouded fortress before dawn.",
        }

        campaign = generator.generate_campaign(parameter_dict)

        assert campaign.json["originalInputs"]["campaignDifficulty"] == "Deadly"
        assert campaign.json["originalInputs"]["campaignPace"] == 5
        assert captured_prompts
        assert "Campaign difficulty: Deadly" in captured_prompts[0]
        assert "Campaign pace: 5 turns per hour" in captured_prompts[0]

        normalized_legacy = campaign_generator_utils.normalize_campaign_inputs(
            {"campaignPace": "slow"}
        )
        assert normalized_legacy["campaignPace"] == 2

        normalized_invalid = campaign_generator_utils.normalize_campaign_inputs(
            {"campaignDifficulty": "invalid", "campaignPace": "99"}
        )
        assert normalized_invalid["campaignDifficulty"] == "Medium"
        assert normalized_invalid["campaignPace"] == 3

    def test_string_to_json_with_json(self):
        """test the string_to_json method"""
        # Arrange
        input_string = """```json 
        {"key": "value"}
        ``` """
        expected_json = {"key": "value"}

        # Act
        result = string_to_json(input_string)

        # Assert
        assert result == expected_json

    def test_string_to_json_no_json(self):
        """test the string_to_json method with no non JSON string"""
        with pytest.raises(JSONDecodeError) as execinfo:
            # Arrange
            input_string = "this is not json"

            # Act
            string_to_json(input_string)

            # Assert
            assert "Expecting value" in str(execinfo.value)

    def test_replace_value(self):
        """test the replace_value method"""

        campaign = {
            "image_prompt": "pretty_image1",
            "key2": "value2",
            "steps": {"image_prompt": "pretty_image2"},
        }

        with_images = {
            "image_prompt": "foundIt",
            "key2": "value2",
            "steps": {"image_prompt": "foundIt"},
        }
        campaign_generator_utils.replace_item(campaign, "image_prompt", "foundIt")

        assert campaign == with_images
