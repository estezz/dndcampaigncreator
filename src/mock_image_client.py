"""This module is a local version of the ReplicateClientInterface"""

import hashlib
from image_generation_interface import ImageGenerationInterface


class MockImageClient(ImageGenerationInterface):
    """ This is a mock of the ReplicateClientInterface that returns static data for testing"""

    def generate_images(self, prompts):
        """ This method returns static image data for testing"""

        image_dict = {}
        for item in prompts:
            prompt_key = item["prompt"] if isinstance(item, dict) else item
            image_dict[prompt_key] = "https://picsum.photos/200/300"

        return image_dict

    def edit_image(
        self,
        prompt: str,
        context: str,
        seed_image_url: str | None = None,
        mode: str = "edit",
        strength: float = 0.65,
        instruction: str = "",
        aspect_ratio: str = "auto",
    ) -> str:
        """Return a deterministic distinct mock URL reflecting the edited prompt."""
        digest = hashlib.sha256(
            f"{mode}|{strength:.2f}|{aspect_ratio}|{instruction}|{seed_image_url or ''}|{prompt}|{context}".encode(
                "utf-8"
            )
        ).hexdigest()[:10]
        return f"https://picsum.photos/seed/{digest}/512/512"
    
        
 