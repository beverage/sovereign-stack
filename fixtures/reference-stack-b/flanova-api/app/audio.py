AUDIO = "https://flanova-audio.s3.fr-par.scw.cloud"


def audio_url(walk_id: str) -> str:
    """Where the narrator stored the audio of a walk."""
    return f"{AUDIO}/walks/{walk_id}"
