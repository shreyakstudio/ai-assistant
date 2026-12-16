"""
Tests for the FastAPI authentication foundation (auth.py).

The dependency is tested on a small test-only FastAPI app, because it is
not attached to the real endpoints yet. No database, no Groq and no real
secrets are used: tests/auth_helpers.py sets dummy values.
"""

import base64
import json
import logging
import os
import sys
import time
import unittest

import jwt
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import auth  # noqa: E402
from auth_helpers import (  # noqa: E402
    OTHER_SECRET,
    TEST_JWT_SECRET,
    auth_environment,
    bearer,
    make_raw_token,
    make_token,
    valid_claims,
)


def build_test_app():
    """A tiny app with one endpoint protected by the dependency."""

    app = FastAPI()

    @app.get("/whoami")
    def whoami(email: str = Depends(auth.get_current_staff_email)):
        return {"email": email}

    return app


class AuthTestCase(unittest.TestCase):
    """Runs every test with the dummy secret and a controlled allowlist."""

    staff_emails = "alice@example.com, Bob@Example.COM"

    def setUp(self):
        self.env = auth_environment(staff_emails=self.staff_emails)
        self.client = TestClient(build_test_app())

    def tearDown(self):
        self.env.stop()

    def get(self, headers=None):
        return self.client.get("/whoami", headers=headers or {})

    def assert_unauthorized(self, response):
        """Every token problem gets the same generic 401 answer."""

        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.json(), {"detail": "Authentication required."})
        self.assertEqual(response.headers.get("www-authenticate"), "Bearer")

    def assert_rejected(self, token):
        self.assert_unauthorized(self.get(bearer(token)))


class ValidTokenTests(AuthTestCase):

    def test_1_valid_token_returns_the_email(self):
        response = self.get(bearer(make_token("alice@example.com")))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"email": "alice@example.com"})

    def test_email_in_sub_is_normalized(self):
        response = self.get(bearer(make_token("  BOB@example.com ")))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"email": "bob@example.com"})

    def test_small_clock_difference_is_tolerated(self):
        # Issued a few seconds "in the future" by a slightly fast clock
        future = make_token(issued_at=int(time.time()) + 5)
        self.assertEqual(self.get(bearer(future)).status_code, 200)

        # Expired 5 seconds ago: within the 10-second tolerance
        just_expired = make_token(issued_at=int(time.time()) - 65)
        self.assertEqual(self.get(bearer(just_expired)).status_code, 200)


class MissingAndMalformedTokenTests(AuthTestCase):

    def test_2_missing_token(self):
        self.assert_unauthorized(self.get())

    def test_wrong_authorization_scheme(self):
        token = make_token()
        self.assert_unauthorized(self.get({"Authorization": f"Basic {token}"}))
        self.assert_unauthorized(self.get({"Authorization": token}))
        self.assert_unauthorized(self.get({"Authorization": "Bearer "}))

    def test_3_malformed_token(self):
        for token in ["not-a-token", "a.b.c", "....", "eyJhbGciOi.x.y",
                      "x" * (auth.MAX_TOKEN_LENGTH + 1)]:
            with self.subTest(token=token[:20]):
                self.assert_rejected(token)


class ForgedTokenTests(AuthTestCase):

    def test_4_wrong_signing_secret(self):
        self.assert_rejected(make_token(secret=OTHER_SECRET))

    def test_5_modified_payload(self):
        # Change the email inside a valid token but keep its signature
        header, payload, signature = make_token("alice@example.com").split(".")

        claims = json.loads(base64.urlsafe_b64decode(payload + "=="))
        claims["sub"] = "bob@example.com"   # also an allowed email
        new_payload = base64.urlsafe_b64encode(
            json.dumps(claims).encode()
        ).decode().rstrip("=")

        self.assert_rejected(f"{header}.{new_payload}.{signature}")

    def test_11_unsupported_algorithms(self):
        for algorithm in ["HS384", "HS512"]:
            with self.subTest(algorithm=algorithm):
                # Signed with the correct secret, but not with HS256
                self.assert_rejected(make_token(algorithm=algorithm))

    def test_11_unsigned_token_alg_none(self):
        token = jwt.encode(
            {
                "sub": "alice@example.com",
                "iss": auth.JWT_ISSUER,
                "aud": auth.JWT_AUDIENCE,
                "iat": int(time.time()),
                "exp": int(time.time()) + 60,
            },
            None,
            algorithm="none",
        )
        self.assert_rejected(token)


class TimeClaimTests(AuthTestCase):

    def test_6_expired_token(self):
        # Expired 60 seconds ago: well beyond the clock tolerance
        self.assert_rejected(make_token(issued_at=int(time.time()) - 120))

    def test_7_issued_in_the_future(self):
        self.assert_rejected(make_token(issued_at=int(time.time()) + 120))

    def test_lifetime_longer_than_60_seconds_is_rejected(self):
        self.assert_rejected(make_token(lifetime=3600))
        self.assert_rejected(make_token(lifetime=61))

    def test_zero_or_negative_lifetime_is_rejected(self):
        self.assert_rejected(make_token(lifetime=0))
        self.assert_rejected(make_token(lifetime=-5))

    def test_non_numeric_time_claims_are_rejected(self):
        self.assert_rejected(make_token(extra={"iat": "now"}))
        self.assert_rejected(make_token(extra={"exp": "later"}))


class TimeClaimTypeTests(AuthTestCase):
    """
    Regression tests: exp and iat must be real, finite numbers.

    PyJWT accepts numeric strings such as "1700000000" for exp and iat
    but returns them as strings. Before the fix, `exp - iat` then raised
    a TypeError (a 500 error) instead of a clean 401.
    """

    def bad_time_values(self):
        now = int(time.time())

        return {
            "iat numeric string": {"iat": str(now)},
            "exp numeric string": {"exp": str(now + 60)},
            "both numeric strings": {"iat": str(now), "exp": str(now + 60)},
            "iat float string": {"iat": f"{now}.0"},
            "iat true": {"iat": True},
            "iat false": {"iat": False},
            "exp true": {"exp": True},
            "exp false": {"exp": False},
            "iat NaN": {"iat": float("nan")},
            "exp NaN": {"exp": float("nan")},
            "iat +infinity": {"iat": float("inf")},
            "iat -infinity": {"iat": float("-inf")},
            "exp +infinity": {"exp": float("inf")},
            "exp -infinity": {"exp": float("-inf")},
            "iat null": {"iat": None},
            "exp list": {"exp": [now + 60]},
        }

    def test_invalid_time_values_get_the_generic_401(self):
        for label, change in self.bad_time_values().items():
            with self.subTest(label):
                claims = {**valid_claims(), **change}
                self.assert_rejected(make_raw_token(claims))

    def test_invalid_time_values_raise_authentication_error(self):
        # verify_token itself must raise AuthenticationError, never a
        # TypeError or any other unexpected exception
        settings = auth.load_auth_settings()

        for label, change in self.bad_time_values().items():
            with self.subTest(label):
                token = make_raw_token({**valid_claims(), **change})

                with self.assertRaises(auth.AuthenticationError):
                    auth.verify_token(token, settings)

    def test_numeric_date_check_itself(self):
        # Tested directly, because PyJWT or the lifetime limit would also
        # reject some of these values later; this check must not rely on it.
        for name in ["iat", "exp"]:
            for value in [True, False, "1700000000", "1700000000.0", None,
                          float("nan"), float("inf"), float("-inf"),
                          10 ** 400, [1700000000], {"t": 1}]:
                with self.subTest(claim=name, value=repr(value)[:20]):
                    with self.assertRaises(auth.AuthenticationError) as caught:
                        auth.numeric_date({name: value}, name)

                    # The reason names the claim, never its value
                    self.assertEqual(caught.exception.reason, f"invalid_{name}")

            self.assertEqual(auth.numeric_date({name: 1700000000}, name),
                             1700000000)
            self.assertEqual(auth.numeric_date({name: 1700000000.5}, name),
                             1700000000.5)

        with self.assertRaises(auth.AuthenticationError):
            auth.numeric_date({}, "exp")

    def test_too_large_integer_time_is_rejected(self):
        claims = {**valid_claims(), "exp": 10 ** 400}
        self.assert_rejected(make_raw_token(claims))

    def test_finite_decimal_times_are_still_accepted(self):
        # NumericDate may have a fractional part (RFC 7519)
        now = time.time()
        claims = {**valid_claims(), "iat": now, "exp": now + 30.5}

        response = self.get(bearer(make_raw_token(claims)))
        self.assertEqual(response.status_code, 200)

    def test_claim_values_are_not_logged(self):
        now = int(time.time())
        tokens = [
            make_raw_token({**valid_claims(), "iat": str(now)}),
            make_raw_token({**valid_claims(), "exp": float("nan")}),
            make_raw_token({**valid_claims(), "iat": True}),
        ]

        with self.assertLogs("auth", level="WARNING") as logs:
            for token in tokens:
                self.get(bearer(token))

        log_text = "\n".join(logs.output)

        for token in tokens:
            self.assertNotIn(token, log_text)
        for secret_or_claim in [TEST_JWT_SECRET, str(now), "alice@example.com",
                                "NaN", "True", auth.JWT_ISSUER]:
            self.assertNotIn(secret_or_claim, log_text)


class ClaimTests(AuthTestCase):

    def test_8_missing_required_claims(self):
        for claim in ["exp", "iat", "sub", "iss", "aud"]:
            with self.subTest(missing=claim):
                self.assert_rejected(make_token(drop=[claim]))

    def test_9_wrong_issuer(self):
        self.assert_rejected(make_token(issuer="someone-else"))

    def test_10_wrong_audience(self):
        self.assert_rejected(make_token(audience="another-api"))
        self.assert_rejected(make_token(audience=["another-api"]))

    def test_12_invalid_email_in_sub(self):
        for sub in ["not-an-email", "", "   ", "a b@example.com",
                    "alice@example", "@example.com",
                    "a" * 320 + "@example.com", 12345, ["alice@example.com"]]:
            with self.subTest(sub=str(sub)[:30]):
                self.assert_rejected(make_token(sub=sub))


class AllowlistTests(AuthTestCase):

    def test_13_valid_token_for_unapproved_email_is_forbidden(self):
        response = self.get(bearer(make_token("carol@example.com")))

        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json(), {"detail": "Not authorized."})

    def test_14_email_removed_after_token_was_issued(self):
        token = make_token("bob@example.com")
        self.assertEqual(self.get(bearer(token)).status_code, 200)

        # Bob is removed from the allowlist while his token is still valid
        os.environ["STAFF_EMAILS"] = "alice@example.com"

        response = self.get(bearer(token))
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json(), {"detail": "Not authorized."})


class NoLeakTests(AuthTestCase):

    def test_tokens_are_not_logged_or_returned(self):
        forged = make_token(secret=OTHER_SECRET)
        expired = make_token(issued_at=int(time.time()) - 120)

        with self.assertLogs("auth", level="WARNING") as logs:
            for token in [forged, expired, "not-a-token"]:
                response = self.get(bearer(token))
                self.assertNotIn(token, response.text)

        log_text = "\n".join(logs.output)

        for token in [forged, expired, "not-a-token"]:
            self.assertNotIn(token, log_text)
        self.assertNotIn(TEST_JWT_SECRET, log_text)
        self.assertNotIn(OTHER_SECRET, log_text)

    def test_all_token_problems_get_identical_responses(self):
        bodies = {
            self.get(bearer(token)).text
            for token in [
                make_token(secret=OTHER_SECRET),
                make_token(issued_at=int(time.time()) - 120),
                make_token(issuer="someone-else"),
                make_token(sub="not-an-email"),
                "not-a-token",
            ]
        }
        self.assertEqual(bodies, {'{"detail":"Authentication required."}'})


class ConfigurationTests(unittest.TestCase):
    """BACKEND_JWT_SECRET and STAFF_EMAILS validation."""

    def run_with(self, **settings):
        env = auth_environment(**settings)
        try:
            with self.assertLogs("auth", level="ERROR") as logs:
                response = TestClient(build_test_app()).get(
                    "/whoami", headers=bearer(make_token())
                )
        finally:
            env.stop()
        return response, "\n".join(logs.output)

    def assert_not_configured(self, response):
        self.assertEqual(response.status_code, 500)
        self.assertEqual(
            response.json(), {"detail": "Authentication is not configured."}
        )

    def test_missing_secret(self):
        response, log = self.run_with(secret=None)
        self.assert_not_configured(response)
        self.assertIn("BACKEND_JWT_SECRET is missing", log)

    def test_secret_too_short(self):
        response, log = self.run_with(secret="short-dummy-secret")
        self.assert_not_configured(response)
        self.assertIn("at least 32 bytes", log)
        self.assertNotIn("short-dummy-secret", log + response.text)

    def test_secret_must_differ_from_auth_secret(self):
        response, log = self.run_with(auth_secret=TEST_JWT_SECRET)
        self.assert_not_configured(response)
        self.assertIn("different from AUTH_SECRET", log)
        self.assertNotIn(TEST_JWT_SECRET, log + response.text)

    def test_missing_or_empty_allowlist(self):
        for value in [None, "", " , ,"]:
            with self.subTest(staff_emails=value):
                response, log = self.run_with(staff_emails=value)
                self.assert_not_configured(response)
                self.assertIn("STAFF_EMAILS is missing or empty", log)

    def test_invalid_allowlist_entry(self):
        response, log = self.run_with(
            staff_emails="alice@example.com, not-an-email"
        )
        self.assert_not_configured(response)
        self.assertIn("STAFF_EMAILS contains an invalid email", log)

    def test_valid_settings(self):
        settings = auth.load_auth_settings({
            "BACKEND_JWT_SECRET": TEST_JWT_SECRET,
            "AUTH_SECRET": "a-different-dummy-session-secret-0123456789",
            "STAFF_EMAILS": " Alice@Example.com,,bob@example.com ",
        })

        self.assertEqual(
            settings.staff_emails,
            frozenset({"alice@example.com", "bob@example.com"}),
        )
        # The secret is hidden when the settings are printed
        self.assertNotIn(TEST_JWT_SECRET, repr(settings))


if __name__ == "__main__":
    unittest.main()
