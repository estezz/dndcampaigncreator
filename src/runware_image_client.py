import asyncio
import logging
import os
import random
import re
from runware import IImageInference, IInputs, Runware
from image_generation_interface import ImageGenerationInterface


logger = logging.getLogger(__name__)

ASPECT_RATIO_DIMENSIONS: dict[str, tuple[int, int]] = {
    "square": (1024, 1024),
    "landscape": (1344, 768),
    "panoramic": (1536, 512),
    "portrait": (768, 1344),
}

PANORAMIC_HINT_RE = re.compile(
    r"\b(ultra[- ]?wide|panoram(?:a|ic)|3\s*:\s*1|three\s+times\s+as\s+wide|banner)\b",
    re.IGNORECASE,
)
LANDSCAPE_HINT_RE = re.compile(
    r"\b(landscape|widescreen|wide\s+shot|wide\s+view|16\s*:\s*9|horizontal)\b",
    re.IGNORECASE,
)
PORTRAIT_HINT_RE = re.compile(
    r"\b(portrait\s+aspect|vertical|tall\s+aspect|9\s*:\s*16)\b",
    re.IGNORECASE,
)


def resolve_image_dimensions(
    prompt_text: str = "",
    aspect_ratio: str = "auto",
) -> tuple[int, int]:
    """Resolve Runware-compatible (width, height) multiples of 64 from explicit ratio or prompt hints."""
    normalized = (aspect_ratio or "auto").strip().lower()
    if normalized in ASPECT_RATIO_DIMENSIONS:
        return ASPECT_RATIO_DIMENSIONS[normalized]

    text = prompt_text or ""
    if PANORAMIC_HINT_RE.search(text):
        return ASPECT_RATIO_DIMENSIONS["panoramic"]
    if LANDSCAPE_HINT_RE.search(text):
        return ASPECT_RATIO_DIMENSIONS["landscape"]
    if PORTRAIT_HINT_RE.search(text):
        return ASPECT_RATIO_DIMENSIONS["portrait"]
    return ASPECT_RATIO_DIMENSIONS["square"]


class RunwareImageClient(ImageGenerationInterface):

    model = "runware:400@4"

    def generate_images(self, prompts):
        """Generate one or more campaign images via Runware."""

        logger.debug("starting async_generate_images")

        image_dict = {}
        try:
            image_dict = asyncio.run(self.async_generate_images(prompts))
        except* ValueError as eg:
            logger.exception(eg)
            raise

        logger.debug("finished async_generate_images")
        logger.debug(image_dict)
        return image_dict

    async def async_generate_images(self, input_dict):
        api_key = os.environ["RUNWARE_API_KEY"]

        runware = Runware(api_key=api_key)
        await runware.connect()

        tasks = []
        for prompt_dict in input_dict:
            prompt = prompt_dict["prompt"]
            context = prompt_dict["context"]
            width, height = resolve_image_dimensions(
                prompt, aspect_ratio=str(prompt_dict.get("aspectRatio") or "auto")
            )

            final_prompt = (
                f"create a image from this prompt: {prompt} "
                f"in the dungeons and dragons world with context {context}"
            )

            request = IImageInference(
                positivePrompt=final_prompt[:999],
                model=self.model,
                outputType="URL",
                outputFormat="JPG",
                numberResults=1,
                width=width,
                height=height,
                seed=random.randint(1, 2_147_483_647),
            )
            tasks.append(runware.imageInference(requestImage=request))

        try:
            print("Generating...")
            results = await asyncio.gather(*tasks)

            image_dict = {}
            for index, result in enumerate(results):
                image_dict[input_dict[index]["prompt"]] = result[0].imageURL
            return image_dict
        finally:
            await runware.disconnect()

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
        """Edit an existing image with AI (FLUX.2 inputs.referenceImages / seedImage) or regenerate."""
        return asyncio.run(
            self.async_edit_image(
                prompt=prompt,
                context=context,
                seed_image_url=seed_image_url,
                mode=mode,
                strength=strength,
                instruction=instruction,
                aspect_ratio=aspect_ratio,
            )
        )

    async def async_edit_image(
        self,
        prompt: str,
        context: str,
        seed_image_url: str | None = None,
        mode: str = "edit",
        strength: float = 0.65,
        instruction: str = "",
        aspect_ratio: str = "auto",
    ) -> str:
        """Run AI image editing via Runware FLUX.2 inputs.referenceImages / seedImage with fallback."""
        api_key = os.environ["RUNWARE_API_KEY"]
        runware = Runware(api_key=api_key)
        await runware.connect()

        clamped_strength = max(0.25, min(0.95, float(strength)))
        cleaned_instruction = (instruction or "").strip()
        width, height = resolve_image_dimensions(
            f"{cleaned_instruction} {prompt}", aspect_ratio=aspect_ratio
        )
        fresh_seed = random.randint(1, 2_147_483_647)

        # If the user asks for a non-square aspect ratio change or Bold strength (>= 0.80),
        # generate freely at the requested dimensions rather than anchoring to the old framing.
        aspect_changed = (width, height) != ASPECT_RATIO_DIMENSIONS["square"]
        use_seed_anchor = (
            mode == "edit"
            and isinstance(seed_image_url, str)
            and seed_image_url.startswith(("http://", "https://"))
            and clamped_strength < 0.80
            and not aspect_changed
        )

        if cleaned_instruction:
            edit_prompt = (
                f"Edit image 1 by applying this exact visual change: {cleaned_instruction}. "
                f"Updated scene: {prompt}. Dungeons and Dragons fantasy art style."
            )[:999]
            fresh_prompt = (
                f"{cleaned_instruction}. {prompt}. "
                f"Dungeons and Dragons fantasy art style. Context: {context}"
            )[:999]
        else:
            edit_prompt = (
                f"Edit image 1: {prompt}. Dungeons and Dragons fantasy art style."
            )[:999]
            fresh_prompt = (
                f"{prompt}. Dungeons and Dragons fantasy art style. Context: {context}"
            )[:999]

        logger.info(
            "Runware edit_image mode=%s anchor=%s dims=%dx%d strength=%.2f",
            mode,
            use_seed_anchor,
            width,
            height,
            clamped_strength,
        )

        try:
            if use_seed_anchor:
                # 1. FLUX.2 native editing uses inputs.referenceImages with explicit "image 1" directive
                try:
                    flux2_request = IImageInference(
                        positivePrompt=edit_prompt,
                        model=self.model,
                        outputType="URL",
                        outputFormat="JPG",
                        numberResults=1,
                        width=width,
                        height=height,
                        seed=fresh_seed,
                        inputs=IInputs(referenceImages=[seed_image_url]),
                    )
                    results = await runware.imageInference(requestImage=flux2_request)
                    if results and results[0].imageURL and results[0].imageURL != seed_image_url:
                        logger.info("Runware FLUX.2 inputs.referenceImages edit succeeded: %s", results[0].imageURL)
                        return results[0].imageURL
                except Exception as exc:
                    logger.warning(
                        "Runware inputs.referenceImages edit failed (%s); trying seedImage fallback.",
                        exc,
                    )

                # 2. Classic image-to-image seedImage + strength
                try:
                    seed_request = IImageInference(
                        positivePrompt=fresh_prompt,
                        model=self.model,
                        outputType="URL",
                        outputFormat="JPG",
                        numberResults=1,
                        width=width,
                        height=height,
                        seed=fresh_seed,
                        seedImage=seed_image_url,
                        strength=clamped_strength,
                    )
                    results = await runware.imageInference(requestImage=seed_request)
                    if results and results[0].imageURL and results[0].imageURL != seed_image_url:
                        logger.info("Runware seedImage edit succeeded: %s", results[0].imageURL)
                        return results[0].imageURL
                except Exception as exc:
                    logger.warning(
                        "Runware seedImage edit failed (%s); falling back to fresh generation.",
                        exc,
                    )

            # 3. Fresh generation at target dimensions with random seed
            fresh_request = IImageInference(
                positivePrompt=fresh_prompt,
                model=self.model,
                outputType="URL",
                outputFormat="JPG",
                numberResults=1,
                width=width,
                height=height,
                seed=fresh_seed,
            )
            results = await runware.imageInference(requestImage=fresh_request)
            if not results or not results[0].imageURL:
                raise RuntimeError("Runware did not return an edited image URL.")
            logger.info("Runware fresh image generation succeeded: %s", results[0].imageURL)
            return results[0].imageURL
        finally:
            await runware.disconnect()
