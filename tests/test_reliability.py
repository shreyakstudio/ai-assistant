"""
Reliability and abuse-protection tests:

- Groq time limits: per-request timeout, one bounded retry, a time budget
  for the whole triage, 504 when it runs out (nothing saved).
- Safe retries: the same request_id never creates a second ticket.
- Per-user rate limits and the maximum message length.
- Production defaults: no API docs, no /chat.
- Logs never contain the customer's message or the AI's output.
- Readiness check and embedding model loading.

Groq is always mocked and the clock is faked, so no test waits.
"""

import os
import re
import subprocess
import sys
import threading
import unittest
import uuid
from pathlib import Path
from unittest.mock import MagicMock, patch

import httpx

os.environ.setdefault("GROQ_API_KEY", "test-key-not-real")

from fastapi.testclient import TestClient  # noqa: E402
from groq import (  # noqa: E402
    APIConnectionError,
    APITimeoutError,
    BadRequestError,
    RateLimitError,
)
from sqlalchemy.exc import OperationalError  # noqa: E402

import main  # noqa: E402
import services.ai_service as ai_service  # noqa: E402
from database import get_db  # noqa: E402
from request_control import IdempotencyStore, RateLimiter  # noqa: E402
from services import embedding_service  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from auth_helpers import staff_headers, start_api_auth  # noqa: E402
from test_triage import (  # noqa: E402
    MockedAITestCase,
    ai_reply,
    both_tools,
    classification,
    final_answer,
)

PROJECT_ROOT = Path(__file__).resolve().parent.parent
GROQ_REQUEST = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")

# A message the logs must never contain
CUSTOMER_TEXT = "my card 4111-1111 was charged twice, ref SECRET-REF-123"


def connection_error():
    return APIConnectionError(request=GROQ_REQUEST)


def groq_timeout():
    return APITimeoutError(request=GROQ_REQUEST)


def rate_limited():
    response = httpx.Response(429, request=GROQ_REQUEST)
    return RateLimitError("rate limited", response=response, body=None)


def bad_request(text):
    response = httpx.Response(400, request=GROQ_REQUEST)
    return BadRequestError(text, response=response, body=None)


def payment_replies():
    """A full successful triage: classification, tools, final answer."""
    return [
        classification("Payment Issues", "High"),
        both_tools("Payment Issues"),
        final_answer("Payments Support", "High"),
    ]


class FakeClock:
    """A monotonic clock that only moves when told to."""

    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class FakeClockMixin:
    """Fake time in ai_service: sleeping just moves the clock."""

    def use_fake_clock(self):
        self.clock = FakeClock()
        self.sleeps = []

        def fake_sleep(seconds):
            self.sleeps.append(seconds)
            self.clock.advance(seconds)

        for name, value in [("_now", self.clock), ("_sleep", fake_sleep)]:
            patcher = patch.object(ai_service, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)


# ---------------------------------------------------------------
# Groq time limits and retries
# ---------------------------------------------------------------

class GroqLimitsTests(FakeClockMixin, MockedAITestCase):

    def setUp(self):
        super().setUp()
        self.use_fake_clock()

    def create_calls(self):
        return self.mock_groq.chat.completions.create.call_args_list

    def test_every_request_gets_a_timeout_within_the_budget(self):
        self.set_ai_replies(*payment_replies())

        result, *_ = ai_service.get_triage_result("I was charged twice")

        self.assertEqual(result.category, "Payment Issues")
        self.assertEqual(len(self.create_calls()), 3)

        for call in self.create_calls():
            self.assertLessEqual(call.kwargs["timeout"],
                                 ai_service.GROQ_TIMEOUT_SECONDS)

    def test_timeout_never_exceeds_the_time_left(self):
        replies = payment_replies()

        def reply(**kwargs):
            if len(replies) == 3:
                self.clock.advance(35)  # classification used 35 of 40 s
            return replies.pop(0)

        self.mock_groq.chat.completions.create.side_effect = reply

        ai_service.get_triage_result("I was charged twice")

        # Only 5 seconds were left for the routing agent
        self.assertEqual(self.create_calls()[0].kwargs["timeout"],
                         ai_service.GROQ_TIMEOUT_SECONDS)
        self.assertAlmostEqual(self.create_calls()[1].kwargs["timeout"], 5.0)

    def test_a_failed_request_is_retried_once(self):
        self.set_ai_replies(connection_error(), *payment_replies())

        result, team, method, _ = ai_service.get_triage_result("Charged twice")

        self.assertEqual(team, "Payments Support")
        self.assertEqual(method, "ai_agent")
        self.assertEqual(len(self.create_calls()), 4)
        self.assertEqual(self.sleeps, [ai_service.GROQ_RETRY_DELAY_SECONDS])

    def test_rate_limited_request_is_retried_once(self):
        self.set_ai_replies(rate_limited(), *payment_replies())

        ai_service.get_triage_result("Charged twice")

        self.assertEqual(len(self.create_calls()), 4)

    def test_at_most_one_retry(self):
        self.set_ai_replies(connection_error(), connection_error(),
                            *payment_replies())

        with self.assertRaises(RuntimeError):
            ai_service.get_triage_result("Charged twice")

        self.assertEqual(len(self.create_calls()), 2)

    def test_invalid_requests_are_not_retried(self):
        self.set_ai_replies(bad_request("bad"), *payment_replies())

        with self.assertRaises(RuntimeError):
            ai_service.get_triage_result("Charged twice")

        self.assertEqual(len(self.create_calls()), 1)
        self.assertEqual(self.sleeps, [])

    def test_groq_timeout_becomes_ai_timeout(self):
        self.set_ai_replies(groq_timeout(), groq_timeout())

        with self.assertRaises(ai_service.AITimeoutError):
            ai_service.get_triage_result("Charged twice")

    def test_no_call_starts_after_the_budget_is_used(self):
        def slow_failure(**kwargs):
            self.clock.advance(ai_service.TRIAGE_TIME_BUDGET_SECONDS)
            raise connection_error()

        self.mock_groq.chat.completions.create.side_effect = slow_failure

        with self.assertRaises(ai_service.AITimeoutError):
            ai_service.get_triage_result("Charged twice")

        # Not retried: there was no time left
        self.assertEqual(len(self.create_calls()), 1)

    def test_routing_falls_back_to_python_when_time_runs_out(self):
        def slow_classification():
            self.clock.advance(ai_service.TRIAGE_TIME_BUDGET_SECONDS - 1)
            return classification("Payment Issues", "High")

        replies = [slow_classification]
        self.mock_groq.chat.completions.create.side_effect = (
            lambda **kwargs: replies.pop(0)()
        )

        result, team, method, tools = ai_service.get_triage_result(
            "I was charged twice")

        self.assertEqual(team, "Payments Support")
        self.assertEqual(method, "python_fallback")
        self.assertEqual(tools, [])
        # The agent was never started
        self.assertEqual(len(self.create_calls()), 1)

    def test_triage_endpoint_returns_504_and_saves_nothing(self):
        self.set_ai_replies(groq_timeout(), groq_timeout())

        response = self.triage("I was charged twice")

        self.assertEqual(response.status_code, 504)
        self.assertIn("took too long", response.json()["detail"])
        self.mock_save.assert_not_called()

    def test_chat_timeout_returns_504(self):
        self.set_ai_replies(groq_timeout(), groq_timeout())

        response = self.client.post("/chat", json={"message": "Hi"},
                                    headers=self.headers)

        self.assertEqual(response.status_code, 504)


class GroqClientConfigTests(unittest.TestCase):

    def test_real_client_settings(self):
        # Checked on the client created at import time
        self.assertEqual(ai_service.client.timeout, 15.0)
        # The SDK's own retries are off; create_completion retries instead
        self.assertEqual(ai_service.client.max_retries, 0)


# ---------------------------------------------------------------
# Safe retries (no duplicate tickets)
# ---------------------------------------------------------------

class IdempotentRetryTests(MockedAITestCase):

    def post(self, message="I was charged twice", request_id=None,
             email="alice@example.com", **extra):
        body = {"message": message, **extra}
        if request_id is not None:
            body["request_id"] = request_id
        return self.client.post("/triage", json=body,
                                headers=staff_headers(email))

    def test_retry_with_the_same_request_id_creates_one_ticket(self):
        self.set_ai_replies(*payment_replies())
        request_id = str(uuid.uuid4())

        first = self.post(request_id=request_id)
        second = self.post(request_id=request_id)

        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.json(), second.json())
        self.assertEqual(self.mock_save.call_count, 1)
        self.assertEqual(self.ai_call_count(), 3)

    def test_different_request_ids_are_separate_tickets(self):
        self.set_ai_replies(*payment_replies(), *payment_replies())

        self.post(request_id=str(uuid.uuid4()))
        self.post(request_id=str(uuid.uuid4()))

        self.assertEqual(self.mock_save.call_count, 2)

    def test_request_id_is_per_user(self):
        self.set_ai_replies(*payment_replies(), *payment_replies())
        request_id = str(uuid.uuid4())

        self.post(request_id=request_id, email="alice@example.com")
        self.post(request_id=request_id, email="bob@example.com")

        # Bob never receives Alice's result
        self.assertEqual(self.mock_save.call_count, 2)
        emails = [c.kwargs["email"] for c in self.mock_save.call_args_list]
        self.assertEqual(emails, ["alice@example.com", "bob@example.com"])

    def test_reusing_a_request_id_for_another_message_is_rejected(self):
        self.set_ai_replies(*payment_replies())
        request_id = str(uuid.uuid4())

        self.post("First message", request_id=request_id)
        response = self.post("A different message", request_id=request_id)

        self.assertEqual(response.status_code, 422)
        self.assertEqual(self.mock_save.call_count, 1)

    def test_request_still_running_returns_409(self):
        request_id = str(uuid.uuid4())
        key = ("alice@example.com", request_id)
        fingerprint = main.request_fingerprint("I was charged twice", None)
        main.TRIAGE_RESULTS.begin(key, fingerprint)

        response = self.post(request_id=request_id)

        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.ai_call_count(), 0)
        self.mock_save.assert_not_called()

    def test_failed_request_can_be_retried(self):
        self.set_ai_replies(Exception("AI down"), *payment_replies())
        request_id = str(uuid.uuid4())

        failed = self.post(request_id=request_id)
        retried = self.post(request_id=request_id)

        self.assertEqual(failed.status_code, 502)
        self.assertEqual(retried.status_code, 200)
        self.assertEqual(self.mock_save.call_count, 1)

    def test_request_id_must_be_a_uuid(self):
        response = self.post(request_id="not-a-uuid")

        self.assertEqual(response.status_code, 422)
        self.assertEqual(self.ai_call_count(), 0)

    def test_requests_without_request_id_still_work(self):
        self.set_ai_replies(*payment_replies())

        self.assertEqual(self.post().status_code, 200)


class IdempotencyStoreTests(unittest.TestCase):

    def setUp(self):
        self.clock = FakeClock()
        self.store = IdempotencyStore(ttl_seconds=600, max_entries=3,
                                      clock=self.clock)

    def test_states(self):
        self.assertEqual(self.store.begin("k", "f"), ("new", None))
        self.assertEqual(self.store.begin("k", "f"), ("in_progress", None))
        self.store.complete("k", {"ticket_id": 1})
        self.assertEqual(self.store.begin("k", "f"), ("done", {"ticket_id": 1}))
        self.assertEqual(self.store.begin("k", "other"), ("mismatch", None))

    def test_abandoned_request_can_start_again(self):
        self.store.begin("k", "f")
        self.store.abandon("k")
        self.assertEqual(self.store.begin("k", "f"), ("new", None))

    def test_abandon_does_not_forget_a_finished_result(self):
        self.store.begin("k", "f")
        self.store.complete("k", "result")
        self.store.abandon("k")
        self.assertEqual(self.store.begin("k", "f"), ("done", "result"))

    def test_results_expire(self):
        self.store.begin("k", "f")
        self.store.complete("k", "result")
        self.clock.advance(601)
        self.assertEqual(self.store.begin("k", "f"), ("new", None))

    def test_memory_is_bounded(self):
        for key in ["a", "b", "c", "d"]:
            self.store.begin(key, "f")

        # The oldest entry was forgotten
        self.assertEqual(self.store.begin("a", "f"), ("new", None))
        self.assertEqual(self.store.begin("d", "f"), ("in_progress", None))


# ---------------------------------------------------------------
# Rate limits and message length
# ---------------------------------------------------------------

class RateLimitApiTests(MockedAITestCase):

    def test_eleventh_triage_in_a_minute_is_refused(self):
        self.set_ai_replies(*(payment_replies() * 10))

        for _ in range(10):
            self.assertEqual(self.triage("I was charged twice").status_code, 200)

        calls_before = self.ai_call_count()
        response = self.triage("I was charged twice")

        self.assertEqual(response.status_code, 429)
        self.assertGreaterEqual(int(response.headers["Retry-After"]), 1)
        self.assertEqual(self.ai_call_count(), calls_before)
        self.assertEqual(self.mock_save.call_count, 10)

    def test_limits_are_per_user(self):
        self.set_ai_replies(*(payment_replies() * 11))

        for _ in range(10):
            self.triage("I was charged twice")

        bob = self.client.post("/triage", json={"message": "Charged twice"},
                               headers=staff_headers("bob@example.com"))

        self.assertEqual(bob.status_code, 200)

    def test_chat_is_rate_limited(self):
        self.set_ai_replies(*[ai_reply("Hello")] * 10)

        for _ in range(10):
            self.client.post("/chat", json={"message": "Hi"},
                             headers=self.headers)

        response = self.client.post("/chat", json={"message": "Hi"},
                                    headers=self.headers)
        self.assertEqual(response.status_code, 429)

    def test_unauthenticated_requests_do_not_use_up_the_limit(self):
        for _ in range(15):
            self.client.post("/triage", json={"message": "Hi"})

        self.set_ai_replies(*payment_replies())
        self.assertEqual(self.triage("I was charged twice").status_code, 200)

    def test_longest_allowed_message_is_accepted(self):
        self.set_ai_replies(*payment_replies())
        message = "x" * main.MAX_MESSAGE_CHARS

        self.assertEqual(self.triage(message).status_code, 200)

    def test_too_long_message_is_rejected_before_the_ai(self):
        message = "x" * (main.MAX_MESSAGE_CHARS + 1)

        for path in ["/triage", "/chat"]:
            response = self.client.post(path, json={"message": message},
                                        headers=self.headers)
            self.assertEqual(response.status_code, 422, path)

        self.assertEqual(self.ai_call_count(), 0)

    def test_length_is_counted_after_trimming(self):
        self.set_ai_replies(*payment_replies())
        message = "  " + "x" * main.MAX_MESSAGE_CHARS + "  "

        self.assertEqual(self.triage(message).status_code, 200)


class RateLimiterTests(unittest.TestCase):

    def setUp(self):
        self.clock = FakeClock()
        self.limiter = RateLimiter(limit=2, window_seconds=60,
                                   clock=self.clock)

    def test_sliding_window(self):
        self.assertIsNone(self.limiter.check("a"))
        self.clock.advance(30)
        self.assertIsNone(self.limiter.check("a"))

        # Third request: wait until the first one leaves the window
        self.assertEqual(self.limiter.check("a"), 30)

        self.clock.advance(30)
        self.assertIsNone(self.limiter.check("a"))

    def test_refused_requests_are_not_counted(self):
        self.limiter.check("a")
        self.limiter.check("a")

        for _ in range(5):
            self.assertIsNotNone(self.limiter.check("a"))

        self.clock.advance(60)
        self.assertIsNone(self.limiter.check("a"))

    def test_keys_are_independent(self):
        self.limiter.check("a")
        self.limiter.check("a")
        self.assertIsNone(self.limiter.check("b"))

    def test_thread_safe_count(self):
        limiter = RateLimiter(limit=50, window_seconds=60)
        allowed = []

        def worker():
            for _ in range(20):
                if limiter.check("a") is None:
                    allowed.append(1)

        threads = [threading.Thread(target=worker) for _ in range(5)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertEqual(len(allowed), 50)


# ---------------------------------------------------------------
# Production defaults and safe errors
# ---------------------------------------------------------------

class ProductionDefaultsTests(unittest.TestCase):

    def setUp(self):
        start_api_auth(self)
        os.environ.pop("APP_ENV", None)
        self.client = TestClient(main.app)

    def test_chat_is_disabled_even_with_a_valid_token(self):
        with patch.object(main, "get_response") as mock_response:
            response = self.client.post("/chat", json={"message": "Hi"},
                                        headers=staff_headers())

        self.assertEqual(response.status_code, 404)
        mock_response.assert_not_called()

    def test_chat_is_disabled_for_any_other_app_env(self):
        os.environ["APP_ENV"] = "production"

        response = self.client.post("/chat", json={"message": "Hi"},
                                    headers=staff_headers())

        self.assertEqual(response.status_code, 404)

    def docs_status(self, app_env):
        """
        Status codes of /docs, /redoc and /openapi.json in a fresh process.
        APP_ENV is always set explicitly, so a value in a local .env file
        (which python-dotenv only uses for unset variables) cannot change
        the result.
        """

        env = {**os.environ, "GROQ_API_KEY": "test-key-not-real",
               "DATABASE_URL": "postgresql+psycopg://localhost/unused_test",
               "APP_ENV": app_env}

        result = subprocess.run(
            [sys.executable, "-c",
             "from fastapi.testclient import TestClient; import main; "
             "c = TestClient(main.app); "
             "print(*[c.get(p).status_code "
             "for p in ('/docs', '/redoc', '/openapi.json')])"],
            cwd=PROJECT_ROOT, env=env, capture_output=True, text=True,
            timeout=120,
        )
        self.assertEqual(result.returncode, 0, result.stderr[-500:])
        return result.stdout.split()

    def test_api_docs_are_not_served_in_production(self):
        for app_env in ["", "production", "anything-else"]:
            self.assertEqual(self.docs_status(app_env),
                             ["404", "404", "404"], repr(app_env))

    def test_api_docs_are_served_in_development(self):
        self.assertEqual(self.docs_status("development"),
                         ["200", "200", "200"])


class SafeLoggingTests(FakeClockMixin, MockedAITestCase):

    def setUp(self):
        super().setUp()
        self.use_fake_clock()

    def assert_logs_are_safe(self, logs):
        text = "\n".join(logs.output)
        self.assertNotIn("SECRET-REF-123", text)
        self.assertNotIn("4111", text)
        return text

    def test_groq_error_text_is_never_logged(self):
        # Groq errors can echo the model output, which can contain the
        # customer's message
        self.set_ai_replies(bad_request(f"failed_generation: {CUSTOMER_TEXT}"))

        with self.assertLogs("services.ai_service", level="ERROR") as logs:
            response = self.triage(CUSTOMER_TEXT)

        self.assertEqual(response.status_code, 502)
        text = self.assert_logs_are_safe(logs)
        self.assertIn("BadRequestError (HTTP 400)", text)

    def test_routing_fallback_log_is_safe(self):
        self.set_ai_replies(classification("Payment Issues", "High"),
                            Exception(CUSTOMER_TEXT))

        with self.assertLogs("services.ai_service", level="WARNING") as logs:
            self.triage(CUSTOMER_TEXT)

        self.assertIn("Exception", self.assert_logs_are_safe(logs))

    def test_tool_error_log_is_safe(self):
        with patch.dict(ai_service.AVAILABLE_TOOLS,
                        {"get_support_team": MagicMock(
                            side_effect=ValueError(CUSTOMER_TEXT))}):
            with self.assertLogs("services.ai_service", level="ERROR") as logs:
                output = ai_service.run_tool(
                    "get_support_team", '{"category": "Payment Issues"}',
                    "Payment Issues")

        self.assertIn("error", output)
        self.assertIn("ValueError", self.assert_logs_are_safe(logs))

    def test_chat_error_log_is_safe(self):
        self.set_ai_replies(Exception(CUSTOMER_TEXT))

        with self.assertLogs("services.ai_service", level="ERROR") as logs:
            response = self.client.post("/chat",
                                        json={"message": CUSTOMER_TEXT},
                                        headers=self.headers)

        self.assertEqual(response.status_code, 502)
        self.assert_logs_are_safe(logs)

    def test_no_print_calls_remain_in_the_server_code(self):
        for path in ["main.py", "auth.py", "request_control.py",
                     "services/ai_service.py", "services/rag_service.py",
                     "services/embedding_service.py",
                     "services/conversation_service.py"]:
            source = (PROJECT_ROOT / path).read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"\bprint\(", source), path)


# ---------------------------------------------------------------
# Readiness and embedding model loading
# ---------------------------------------------------------------

class ReadinessTests(unittest.TestCase):

    def setUp(self):
        self.client = TestClient(main.app)
        self.addCleanup(main.app.dependency_overrides.clear)

    def use_session(self, session):
        main.app.dependency_overrides[get_db] = lambda: session

    def test_ready_when_the_database_answers(self):
        self.use_session(MagicMock())

        response = self.client.get("/health/ready")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ready"})

    def test_not_ready_when_the_database_fails(self):
        session = MagicMock()
        session.execute.side_effect = OperationalError(
            "SELECT 1", {}, Exception("password=hunter2 host=db.internal"))
        self.use_session(session)

        with self.assertLogs("main", level="ERROR") as logs:
            response = self.client.get("/health/ready")

        self.assertEqual(response.status_code, 503)
        # No connection details in the response or the logs
        self.assertEqual(response.json(), {"status": "not ready"})
        self.assertNotIn("hunter2", "\n".join(logs.output))

    def test_readiness_needs_no_token(self):
        self.use_session(MagicMock())
        self.assertEqual(self.client.get("/health/ready").status_code, 200)

    def test_startup_starts_the_model_warm_up(self):
        start_api_auth(self)

        with patch.object(main.embedding_service, "warm_up") as warm_up, \
                patch.object(main.logging, "basicConfig"):
            with TestClient(main.app):
                pass

        # The warm-up runs in a background thread
        for thread in threading.enumerate():
            if thread.name == "embedding-warm-up":
                thread.join(timeout=5)
        warm_up.assert_called_once()


class EmbeddingLoadingTests(unittest.TestCase):

    def setUp(self):
        self.clock = FakeClock()
        for name, value in [("_model", None), ("_last_failure", None),
                            ("_clock", self.clock)]:
            patcher = patch.object(embedding_service, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_model_is_loaded_once_and_reused(self):
        model = MagicMock()

        with patch.object(embedding_service, "_load_model",
                          return_value=model) as load:
            results = []
            threads = [threading.Thread(
                target=lambda: results.append(embedding_service.get_model()))
                for _ in range(5)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()

        self.assertEqual(load.call_count, 1)
        self.assertTrue(all(result is model for result in results))

    def test_failed_load_is_not_retried_on_every_request(self):
        with patch.object(embedding_service, "_load_model",
                          side_effect=OSError("download failed")) as load:
            with self.assertLogs("services.embedding_service", level="ERROR"):
                with self.assertRaises(embedding_service.EmbeddingUnavailableError):
                    embedding_service.get_model()

            for _ in range(5):
                with self.assertRaises(embedding_service.EmbeddingUnavailableError):
                    embedding_service.get_model()

            self.assertEqual(load.call_count, 1)

            # After the pause, loading is tried again
            self.clock.advance(embedding_service.LOAD_RETRY_SECONDS)
            with self.assertLogs("services.embedding_service", level="ERROR"):
                with self.assertRaises(embedding_service.EmbeddingUnavailableError):
                    embedding_service.get_model()

            self.assertEqual(load.call_count, 2)

    def test_warm_up_never_raises(self):
        with patch.object(embedding_service, "_load_model",
                          side_effect=OSError("offline")):
            with self.assertLogs("services.embedding_service", level="WARNING"):
                embedding_service.warm_up()


if __name__ == "__main__":
    unittest.main()
