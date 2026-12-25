"""HMAC-SHA256 webhook payload signer (lowercase hex digest)."""

import hashlib
import hmac


def sign_body(secret: str, raw_body: bytes | str) -> str:
    """Compute lowercase hex HMAC-SHA256 signature for raw webhook body bytes."""
    body_bytes = raw_body.encode("utf-8") if isinstance(raw_body, str) else raw_body
    return hmac.new(secret.encode("utf-8"), body_bytes, hashlib.sha256).hexdigest()


def verify_signature(secret: str, raw_body: bytes | str, signature_header: str | None) -> bool:
    """Constant-time verification of X-ResQ-Signature header."""
    if not signature_header:
        return False
    expected = sign_body(secret, raw_body)
    return hmac.compare_digest(signature_header.strip().lower(), expected.lower())
