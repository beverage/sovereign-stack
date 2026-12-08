import os

from . import bedrock_route, gateway_route


def complete(prompt: str) -> str:
    """One model, two ways to reach it. The route is a setting, not a fallback."""
    if os.environ.get("MODEL_ROUTE", "gateway") == "direct":
        return bedrock_route.complete(prompt)
    return gateway_route.complete(prompt)
