import os

import httpx

BEDROCK = "https://bedrock-runtime.eu-west-3.amazonaws.com"
MODEL = "eu.anthropic.claude-sonnet"


def complete(prompt: str) -> str:
    response = httpx.post(
        f"{BEDROCK}/model/{MODEL}/converse",
        headers={"authorization": f"Bearer {os.environ['AWS_BEARER_TOKEN_BEDROCK']}"},
        json={"messages": [{"role": "user", "content": [{"text": prompt}]}], "inferenceConfig": {"maxTokens": 50}},
        timeout=30,
    )
    response.raise_for_status()
    return response.json()["output"]["message"]["content"][0]["text"]
