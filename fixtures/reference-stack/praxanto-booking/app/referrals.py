import io
import os
from datetime import timedelta
from urllib.parse import urlsplit

from minio import Minio

# Exoscale Simple Object Storage, in its Geneva zone: the referral letters patients attach to a booking.
SOS_ENDPOINT = "https://sos-ch-gva-2.exo.io"

_sos = Minio(
    urlsplit(SOS_ENDPOINT).netloc,
    access_key=os.environ["EXOSCALE_SOS_KEY"],
    secret_key=os.environ["EXOSCALE_SOS_SECRET"],
)
_bucket = os.environ["EXOSCALE_SOS_BUCKET"]


def store_referral(appointment_id: str, data: bytes, content_type: str) -> str:
    name = f"referrals/{appointment_id}"
    _sos.put_object(_bucket, name, io.BytesIO(data), len(data), content_type=content_type)
    return name


def referral_link(name: str) -> str:
    """A link the practice can open for fifteen minutes."""
    return _sos.presigned_get_object(_bucket, name, expires=timedelta(minutes=15))
