"""Tests for HMAC-SHA256 webhook signer."""

import hashlib
import hmac

from app.delivery.signer import sign_body, verify_signature


def test_sign_body_deterministic_hex_and_utf8():
    body = '{"title":"बाढ़ अलर्ट"}'.encode()
    sig1 = sign_body("sec-1", body)
    sig2 = sign_body("sec-1", body)
    assert sig1 == sig2
    assert len(sig1) == 64
    assert sig1 == sig1.lower()
    expected = hmac.new(b"sec-1", body, hashlib.sha256).hexdigest()
    assert hmac.compare_digest(sig1, expected)
    assert sign_body("sec-2", body) != sig1
    assert verify_signature("sec-1", body, sig1) is True
    assert verify_signature("sec-2", body, sig1) is False
    assert verify_signature("sec-1", body, None) is False
