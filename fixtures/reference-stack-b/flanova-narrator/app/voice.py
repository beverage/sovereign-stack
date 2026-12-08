import os

import httpx

API = os.environ["GRADIUM_API_URL"]
KEY = os.environ["GRADIUM_API_KEY"]


def speak(text: str) -> bytes:
    """Sends the narration to the text-to-speech service and returns the audio."""
    response = httpx.post(f"{API}/tts", headers={"x-api-key": KEY}, json={"text": text}, timeout=120)
    response.raise_for_status()
    return response.content
