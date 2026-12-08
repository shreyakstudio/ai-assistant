"""
Helpers for authentication tests.

Tests NEVER use real secrets or the real allowlist from .env: every test
sets BACKEND_JWT_SECRET and STAFF_EMAILS to the dummy values below.
"""

import base64
import hashlib
import hmac
import json
import os
import time
import warnings
from unittest.mock import patch

import jwt

import auth


# Dummy values used only by tests (not secrets)
TEST_JWT_SECRET = "test-only-backend-jwt-secret-not-a-real-secret-0123"
OTHER_SECRET = "a-different-dummy-secret-for-forged-tokens-456789"
TEST_STAFF_EMAILS = "alice@example.com, Bob@Example.COM"


def auth_environment(secret=TEST_JWT_SECRET, staff_emails=TEST_STAFF_EMAILS,
                     auth_secret=None):
    """
    Patch os.environ with controlled auth settings. AUTH_SECRET is
    removed unless given, so a real value from .env is never used.
    The whole environment is restored when the patch stops.
    """

    patcher = patch.dict(os.environ)
    patcher.start()

    for name in ("BACKEND_JWT_SECRET", "STAFF_EMAILS", "AUTH_SECRET"):
        os.environ.pop(name, None)

    if secret is not None:
        os.environ["BACKEND_JWT_SECRET"] = secret
    if staff_emails is not None:
        os.environ["STAFF_EMAILS"] = staff_emails
    if auth_secret is not None:
        os.environ["AUTH_SECRET"] = auth_secret

    return patcher


def make_token(sub="alice@example.com", *, secret=TEST_JWT_SECRET,
               algorithm=auth.JWT_ALGORITHM, issued_at=None,
               lifetime=auth.TOKEN_LIFETIME_SECONDS, issuer=auth.JWT_ISSUER,
               audience=auth.JWT_AUDIENCE, drop=(), extra=None):
    """Create a token like the Next.js server will, with optional changes."""

    issued_at = int(time.time()) if issued_at is None else issued_at

    claims = {
        "sub": sub,
        "iss": issuer,
        "aud": audience,
        "iat": issued_at,
        "exp": issued_at + lifetime,
    }
    claims.update(extra or {})

    for name in drop:
        claims.pop(name, None)

    with warnings.catch_warnings():
        # PyJWT warns about short keys for HS384/HS512 test tokens
        warnings.simplefilter("ignore")
        return jwt.encode(claims, secret, algorithm=algorithm)


def make_raw_token(claims, *, secret=TEST_JWT_SECRET):
    """
    Sign any JSON payload with HS256, byte for byte as given.

    Used for values that jwt.encode would not produce normally, such as
    NaN or Infinity (JSON extensions that Python's json module accepts).
    """

    def encode(data: bytes) -> bytes:
        return base64.urlsafe_b64encode(data).rstrip(b"=")

    header = encode(json.dumps({"alg": "HS256", "typ": "JWT"}).encode())
    payload = encode(json.dumps(claims, allow_nan=True).encode())
    signature = encode(hmac.new(
        secret.encode(), header + b"." + payload, hashlib.sha256
    ).digest())

    return (header + b"." + payload + b"." + signature).decode()


def valid_claims(sub="alice@example.com", issued_at=None):
    """Claims of a correct token, to be changed one at a time in tests."""

    issued_at = int(time.time()) if issued_at is None else issued_at

    return {
        "sub": sub,
        "iss": auth.JWT_ISSUER,
        "aud": auth.JWT_AUDIENCE,
        "iat": issued_at,
        "exp": issued_at + auth.TOKEN_LIFETIME_SECONDS,
    }


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


# Staff emails allowed in the API tests (test_triage, test_conversations,
# test_memory, test_grounding). carol@example.com is deliberately absent.
API_STAFF_EMAILS = (
    "alice@example.com, bob@example.com, mixed.case@example.com"
)


def staff_headers(email="alice@example.com"):
    """Headers with a real, freshly signed token for this email."""

    return bearer(make_token(email))


def start_api_auth(test_case):
    """
    Use the dummy auth settings for one API test. The real environment
    is restored automatically when the test ends.
    """

    patcher = auth_environment(staff_emails=API_STAFF_EMAILS)
    test_case.addCleanup(patcher.stop)

    # Each test starts with empty per-user rate limits and saved results
    import main

    main.reset_request_controls()
    test_case.addCleanup(main.reset_request_controls)
