import io
import os

from minio import Minio

ENDPOINT = "https://s3.fr-par.scw.cloud"
BUCKET = "flanova-audio"

_storage = Minio(
    ENDPOINT.removeprefix("https://"),
    access_key=os.environ["SCW_ACCESS_KEY"],
    secret_key=os.environ["SCW_SECRET_KEY"],
    region="fr-par",
)


def store_audio(walk_id: str, audio: bytes) -> None:
    _storage.put_object(BUCKET, f"walks/{walk_id}", io.BytesIO(audio), len(audio), content_type="audio/mpeg")
