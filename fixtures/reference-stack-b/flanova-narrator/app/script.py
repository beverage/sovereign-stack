import os

from mistralai import Mistral

_client = Mistral(api_key=os.environ["MISTRAL_API_KEY"])

PROMPT = (
    "Write a two-minute narration for a walk past these places, in the order given. "
    "Say only what the tags support.\n\n{places}"
)


def narration_for(places: list[dict]) -> str:
    listing = "\n".join(f"- {p.get('name')}: {p}" for p in places)
    answer = _client.chat.complete(
        model="mistral-small-latest",
        messages=[{"role": "user", "content": PROMPT.format(places=listing)}],
    )
    return answer.choices[0].message.content
