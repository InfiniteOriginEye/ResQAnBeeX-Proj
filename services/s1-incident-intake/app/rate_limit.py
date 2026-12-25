"""In-process rate limiter configured with slowapi."""

from slowapi import Limiter
from slowapi.util import get_remote_address


def create_limiter() -> Limiter:
    # Per-process in-memory limiter; switch to Redis storage_uri if S1 is horizontally scaled.
    # key_style="endpoint" groups parameterized routes (e.g. /dlq/{entry_id}/replay) in one bucket.
    return Limiter(key_func=get_remote_address, key_style="endpoint")


limiter = create_limiter()
