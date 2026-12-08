import os

import httpx

GATEWAY = os.environ["MODEL_GATEWAY_URL"]
KEY = os.environ["MODEL_GATEWAY_KEY"]
MODEL = "claude-sonnet"


def complete(prompt: str) -> str:
    response = httpx.post(
        f"{GATEWAY}/v1/messages",
        headers={"authorization": f"Bearer {KEY}"},
        json={"model": MODEL, "max_tokens": 50, "messages": [{"role": "user", "content": prompt}]},
        timeout=30,
    )
    response.raise_for_status()
    return response.json()["content"][0]["text"]
