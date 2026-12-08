import functools
import os

from langfuse import Langfuse

LANGFUSE_HOST = "https://cloud.langfuse.com"

_client = Langfuse(
    public_key=os.environ["LANGFUSE_PUBLIC_KEY"],
    secret_key=os.environ["LANGFUSE_SECRET_KEY"],
    host=LANGFUSE_HOST,
)


def traced(name: str):
    """Records each call and its answer, so a wrong suggestion can be looked at afterwards."""
    def wrap(fn):
        @functools.wraps(fn)
        def inner(*args, **kwargs):
            with _client.start_as_current_span(name=name) as span:
                result = fn(*args, **kwargs)
                span.update(output=result)
                return result
        return inner
    return wrap
