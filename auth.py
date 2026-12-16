"""
Authentication for the FastAPI backend (Month 4, stage 1).

How it will work once the frontend is connected:

1. A staff member signs in with Google in the Next.js app.
2. For every API request, the Next.js server creates a short-lived
   token (a JWT) that says "this request is from <email>", signed with
   BACKEND_JWT_SECRET, and sends it as:  Authorization: Bearer <token>
3. FastAPI checks the token here and gets the email from it. The email
   is never taken from the request body or the URL.

This module only provides the check (get_current_staff_email). It is not
attached to any endpoint yet.

Security rules:
- Only HS256 is accepted ("none", RS256, HS512 ... are rejected).
- The signature, expiry (exp), issued-at time (iat), issuer (iss) and
  audience (aud) are all checked, and exp, iat, sub, iss and aud must
  be present.
- Tokens may live at most TOKEN_LIFETIME_SECONDS (60 seconds).
- Tokens and secrets are never logged or returned in error messages.
- BACKEND_JWT_SECRET must be different from AUTH_SECRET (the secret
  Next.js uses for its own session cookie).
"""

import hmac
import logging
import math
import os
from dataclasses import dataclass, field

import jwt
from dotenv import load_dotenv
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from email_utils import normalize_email


load_dotenv()

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------
# Token rules (must match the Next.js side)
# ---------------------------------------------------------------

JWT_ALGORITHM = "HS256"
JWT_ISSUER = "support-triage-web"
JWT_AUDIENCE = "support-triage-api"

# Next.js creates a new token for every request, valid for 60 seconds
TOKEN_LIFETIME_SECONDS = 60

# Allowed difference between the clocks of the two servers
CLOCK_SKEW_SECONDS = 10

REQUIRED_CLAIMS = ["exp", "iat", "sub", "iss", "aud"]

# HS256 needs a secret of at least 32 bytes (256 bits)
MIN_SECRET_BYTES = 32

# A real token is a few hundred characters; reject anything huge early
MAX_TOKEN_LENGTH = 4096


# ---------------------------------------------------------------
# Errors and responses
# ---------------------------------------------------------------

class AuthConfigurationError(Exception):
    """The server's authentication settings are missing or invalid.

    Messages name the setting, never its value.
    """


class AuthenticationError(Exception):
    """The token is missing or invalid.

    `reason` is a short fixed word for the server log only; the client
    always gets the same generic 401 response.
    """

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def unauthorized() -> HTTPException:
    """Generic 401: the same answer for every kind of token problem."""

    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required.",
        headers={"WWW-Authenticate": "Bearer"},
    )


def forbidden() -> HTTPException:
    """403: a valid token, but the email is not an approved staff member."""

    return HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="Not authorized.",
    )


def not_configured() -> HTTPException:
    """500: the server itself is misconfigured (details are only logged)."""

    return HTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail="Authentication is not configured.",
    )


# ---------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------

@dataclass(frozen=True)
class AuthSettings:
    # repr=False: the secret never appears if the settings are printed
    jwt_secret: str = field(repr=False)
    staff_emails: frozenset


def parse_staff_emails(raw: str | None) -> frozenset:
    """
    STAFF_EMAILS is a comma-separated list of approved staff emails,
    e.g. "alice@example.com, bob@example.com". Emails are normalized
    (trimmed and lowercased) with the same rules as the rest of the API.
    """

    emails = set()

    for item in (raw or "").split(","):
        if not item.strip():
            continue

        try:
            emails.add(normalize_email(item))
        except ValueError:
            raise AuthConfigurationError(
                "STAFF_EMAILS contains an invalid email address."
            ) from None

    if not emails:
        raise AuthConfigurationError(
            "STAFF_EMAILS is missing or empty."
        )

    return frozenset(emails)


def load_auth_settings(environ=None) -> AuthSettings:
    """Read and validate BACKEND_JWT_SECRET and STAFF_EMAILS."""

    environ = os.environ if environ is None else environ

    secret = environ.get("BACKEND_JWT_SECRET") or ""

    if not secret.strip():
        raise AuthConfigurationError("BACKEND_JWT_SECRET is missing.")

    if len(secret.encode("utf-8")) < MIN_SECRET_BYTES:
        raise AuthConfigurationError(
            f"BACKEND_JWT_SECRET must be at least {MIN_SECRET_BYTES} bytes."
        )

    # The two secrets protect different things and must not be shared
    auth_secret = environ.get("AUTH_SECRET")

    if auth_secret and hmac.compare_digest(
        secret.encode("utf-8"), auth_secret.encode("utf-8")
    ):
        raise AuthConfigurationError(
            "BACKEND_JWT_SECRET must be different from AUTH_SECRET."
        )

    return AuthSettings(
        jwt_secret=secret,
        staff_emails=parse_staff_emails(environ.get("STAFF_EMAILS")),
    )


def get_auth_settings() -> AuthSettings:
    """
    FastAPI dependency. Settings are read on every request, so the
    allowlist in use is always the current one (a removed email is
    rejected even if its token was issued earlier).
    """

    try:
        return load_auth_settings()
    except AuthConfigurationError as error:
        logger.error("Authentication configuration error: %s", error)
        raise not_configured() from None


# ---------------------------------------------------------------
# Token verification
# ---------------------------------------------------------------

def numeric_date(claims: dict, name: str) -> int | float:
    """
    Return the exp or iat claim if it is a real, finite number of
    seconds. Strings (even "1700000000"), booleans, NaN and infinity are
    rejected. The value itself is never logged.
    """

    value = claims.get(name)

    # bool is a kind of int in Python, so it must be excluded first
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise AuthenticationError(f"invalid_{name}")

    try:
        finite = math.isfinite(value)
    except OverflowError:  # an integer too large to be a date
        finite = False

    if not finite:
        raise AuthenticationError(f"invalid_{name}")

    return value


def verify_token(token: str, settings: AuthSettings) -> str:
    """
    Check a token and return the normalized email it was issued for.
    Raises AuthenticationError if anything is wrong.
    """

    if not token or len(token) > MAX_TOKEN_LENGTH:
        raise AuthenticationError("malformed")

    try:
        claims = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[JWT_ALGORITHM],
            audience=JWT_AUDIENCE,
            issuer=JWT_ISSUER,
            leeway=CLOCK_SKEW_SECONDS,
            options={"require": REQUIRED_CLAIMS},
        )
    except jwt.ExpiredSignatureError:
        raise AuthenticationError("expired") from None
    except jwt.InvalidTokenError as error:
        # Only the error type is kept: never the token itself
        raise AuthenticationError(type(error).__name__) from None

    # PyJWT accepts some values it can convert (e.g. "1700000000" as a
    # string) but returns them unchanged, so check exp and iat ourselves
    # before doing any arithmetic with them.
    issued_at = numeric_date(claims, "iat")
    expires_at = numeric_date(claims, "exp")

    # Reject tokens that live too long (or not at all)
    lifetime = expires_at - issued_at

    if lifetime <= 0 or lifetime > TOKEN_LIFETIME_SECONDS:
        raise AuthenticationError("lifetime")

    try:
        return normalize_email(claims["sub"])
    except (ValueError, AttributeError):
        raise AuthenticationError("invalid_subject") from None


bearer_scheme = HTTPBearer(auto_error=False)


def get_current_staff_email(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    settings: AuthSettings = Depends(get_auth_settings),
) -> str:
    """
    FastAPI dependency: the email of the signed-in staff member.

    - No token, a malformed, forged or expired token -> 401
    - A valid token for an email not in STAFF_EMAILS -> 403
    """

    if credentials is None:
        logger.warning("Authentication failed: missing bearer token.")
        raise unauthorized()

    try:
        email = verify_token(credentials.credentials, settings)
    except AuthenticationError as error:
        logger.warning("Authentication failed: %s.", error.reason)
        raise unauthorized() from None

    if email not in settings.staff_emails:
        logger.warning("Authorization failed: email is not in STAFF_EMAILS.")
        raise forbidden()

    return email
