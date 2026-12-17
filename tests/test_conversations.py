"""
Tests for saving and reading conversations, messages and tickets.

Database safety:
- These tests connect ONLY to TEST_DATABASE_URL (checked with the same
  rules as init_db.py: different from DATABASE_URL, name ends in _test).
- The API's get_db dependency is replaced with a test session, so the
  API never uses the development database during these tests.
- Each test runs inside a transaction that is rolled back at the end,
  so nothing is saved and existing rows are never changed or deleted.
- The AI is replaced with a fixed result, so no Groq calls are made.
- Requests carry real signed tokens made with a dummy secret
  (tests/auth_helpers.py); the user is taken from the token only.

Requires the test database to be initialised and seeded:
    python init_db.py --target test
    python seed_db.py --target test
"""

import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from dotenv import load_dotenv
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(PROJECT_ROOT / ".env")

# ai_service.py needs a key at import time; the AI is mocked below
os.environ.setdefault("GROQ_API_KEY", "test-key-not-real")

sys.path.insert(0, str(Path(__file__).resolve().parent))
from auth_helpers import (  # noqa: E402
    bearer,
    make_token,
    staff_headers,
    start_api_auth,
)

DATABASES_CONFIGURED = bool(
    os.getenv("TEST_DATABASE_URL") and os.getenv("DATABASE_URL")
)


def fake_triage(category="Payment Issues", priority="High",
                team="Payments Support"):
    """What get_triage_result returns, without calling the AI."""
    from schemas import TriageResult

    result = TriageResult(
        category=category,
        priority=priority,
        summary="Customer was charged twice.",
        suggested_response="I'm sorry about the duplicate charge.",
    )
    return result, team, "ai_agent", ["get_support_team"]


@unittest.skipUnless(DATABASES_CONFIGURED,
                     "TEST_DATABASE_URL and DATABASE_URL are not both set")
class ConversationPersistenceTests(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        # Imported here so this file can be loaded without a database
        from fastapi.testclient import TestClient

        import database
        import init_db
        import main
        import models
        from services import conversation_service

        cls.database = database
        cls.main = main
        cls.models = models
        cls.service = conversation_service

        # Raises if TEST_DATABASE_URL is unsafe (e.g. equals DATABASE_URL)
        cls.engine = create_engine(init_db.choose_database_url("test"))
        cls.client = TestClient(main.app)

    @classmethod
    def tearDownClass(cls):
        cls.engine.dispose()

        # The development engine from database.py must never have
        # opened a connection during these tests.
        dev_pool = cls.database.engine.pool
        assert dev_pool.checkedin() == 0 and dev_pool.checkedout() == 0, \
            "A test connected to the development database!"

    def setUp(self):
        start_api_auth(self)

        self.connection = self.engine.connect()
        self.transaction = self.connection.begin()
        self.session = Session(
            bind=self.connection,
            join_transaction_mode="create_savepoint",
        )

        # The API uses the test session instead of the real database
        self.main.app.dependency_overrides[self.database.get_db] = \
            lambda: self.session

        # Replace the AI step with a fixed result
        self.ai = patch.object(self.main, "get_triage_result",
                               return_value=fake_triage())
        self.mock_ai = self.ai.start()

        # Policy retrieval (RAG) is tested in tests/test_rag.py
        self.rag = patch("services.rag_service.find_policy_context",
                         return_value=([], "no_relevant_policy"))
        self.rag.start()

        # Every test starts from a seeded test database
        from seed_db import seed_categories_and_teams
        seed_categories_and_teams(self.session)

    def tearDown(self):
        self.rag.stop()
        self.ai.stop()
        self.main.app.dependency_overrides.clear()
        self.session.close()
        self.transaction.rollback()
        self.connection.close()

    # Helpers

    def triage(self, message="I was charged twice.",
               email="alice@example.com", **extra):
        """POST /triage as `email` (signed token), or with no token."""
        headers = staff_headers(email) if email else {}
        return self.client.post("/triage", json={"message": message, **extra},
                                headers=headers)

    def get(self, path, email="alice@example.com", **kwargs):
        headers = staff_headers(email) if email else {}
        return self.client.get(path, headers=headers, **kwargs)

    def count(self, model):
        return self.session.scalar(select(func.count()).select_from(model))

    def user_count(self, email):
        return self.session.scalar(
            select(func.count()).select_from(self.models.User)
            .where(self.models.User.email == email))

    # Safe retries and readiness (real database)

    def test_retry_with_the_same_request_id_saves_one_ticket(self):
        import uuid

        tickets_before = self.count(self.models.Ticket)
        messages_before = self.count(self.models.Message)
        request_id = str(uuid.uuid4())

        first = self.triage(request_id=request_id)
        retry = self.triage(request_id=request_id)

        self.assertEqual(first.status_code, 200)
        self.assertEqual(retry.json()["ticket_id"], first.json()["ticket_id"])
        self.assertEqual(self.count(self.models.Ticket), tickets_before + 1)
        self.assertEqual(self.count(self.models.Message), messages_before + 2)
        self.assertEqual(self.mock_ai.call_count, 1)

    def test_readiness_with_the_test_database(self):
        response = self.client.get("/health/ready")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ready"})

    # User identification

    def test_new_email_creates_user_and_same_email_reuses_it(self):
        first = self.service.get_or_create_user(self.session, "new@example.com")
        second = self.service.get_or_create_user(self.session, "new@example.com")

        self.assertEqual(first.id, second.id)
        self.assertEqual(self.user_count("new@example.com"), 1)

    def test_email_is_trimmed_and_lowercased(self):
        # The email comes from the token's "sub" claim
        self.triage(email="  Mixed.Case@Example.COM ")
        self.triage(email="mixed.case@example.com")

        self.assertEqual(self.user_count("mixed.case@example.com"), 1)

    def test_invalid_email_in_token_is_rejected(self):
        for email in ["not-an-email", "a@b", "a b@c.com", "x" * 320 + "@a.com"]:
            response = self.client.post(
                "/triage", json={"message": "Hi"},
                headers=bearer(make_token(email)))
            self.assertEqual(response.status_code, 401, email)

        self.mock_ai.assert_not_called()

    def test_email_in_request_body_is_rejected(self):
        # The old user_email field is no longer accepted: identity comes
        # only from the verified token
        for email in ["alice@example.com", "bob@example.com"]:
            response = self.triage(user_email=email)
            self.assertEqual(response.status_code, 422, email)

        self.mock_ai.assert_not_called()
        self.assertEqual(self.user_count("bob@example.com"), 0)

    # Saving a triage

    def test_triage_saves_everything_for_the_signed_in_user(self):
        users_before = self.count(self.models.User)

        response = self.triage("I was charged twice.",
                               email="alice@example.com")
        data = response.json()

        self.assertEqual(response.status_code, 200)

        # Existing triage fields are unchanged, new fields are added
        self.assertEqual(data["category"], "Payment Issues")
        self.assertEqual(data["priority"], "High")
        self.assertEqual(data["assigned_team"], "Payments Support")
        self.assertEqual(data["routing_method"], "ai_agent")
        self.assertEqual(data["tools_used"], ["get_support_team"])
        self.assertEqual(data["sources"], [])
        self.assertIsInstance(data["ticket_id"], int)
        self.assertIsInstance(data["conversation_id"], int)

        self.assertEqual(self.count(self.models.User), users_before + 1)

        conversation = self.session.get(self.models.Conversation,
                                        data["conversation_id"])
        self.assertEqual(conversation.user.email, "alice@example.com")
        self.assertEqual(conversation.title, "I was charged twice.")

        # Both messages are saved, in order
        self.assertEqual([m.role for m in conversation.messages],
                         ["user", "assistant"])
        self.assertEqual(conversation.messages[0].content,
                         "I was charged twice.")
        self.assertIn("Category: Payment Issues",
                      conversation.messages[1].content)
        self.assertIn("Assigned team: Payments Support",
                      conversation.messages[1].content)

        # The ticket is linked to the conversation, user, category and team
        ticket = self.session.get(self.models.Ticket, data["ticket_id"])
        self.assertEqual(ticket.conversation_id, conversation.id)
        self.assertEqual(ticket.conversation.user.email, "alice@example.com")
        self.assertEqual(ticket.category.name, "Payment Issues")
        self.assertEqual(ticket.team.name, "Payments Support")
        self.assertEqual(ticket.priority, "High")
        self.assertEqual(ticket.summary, "Customer was charged twice.")
        self.assertEqual(ticket.original_message, "I was charged twice.")

    def test_triage_without_token_is_rejected_and_saves_nothing(self):
        before = (self.count(self.models.User),
                  self.count(self.models.Conversation),
                  self.count(self.models.Ticket))

        response = self.triage(email=None)

        self.assertEqual(response.status_code, 401)
        self.mock_ai.assert_not_called()
        self.assertEqual(before, (self.count(self.models.User),
                                  self.count(self.models.Conversation),
                                  self.count(self.models.Ticket)))

    def test_unapproved_staff_email_is_forbidden_and_saves_nothing(self):
        response = self.triage(email="carol@example.com")

        self.assertEqual(response.status_code, 403)
        self.mock_ai.assert_not_called()
        self.assertEqual(self.user_count("carol@example.com"), 0)

    def test_continuing_a_conversation(self):
        first = self.triage("I was charged twice.",
                            email="alice@example.com").json()

        # The AI would classify the follow-up differently on its own
        self.mock_ai.return_value = fake_triage(
            "Refund & Cancellation", "Medium", "Refunds Support")
        second = self.triage("Also, how do refunds work?",
                             email="alice@example.com",
                             conversation_id=first["conversation_id"]).json()

        self.assertEqual(second["conversation_id"], first["conversation_id"])
        self.assertEqual(self.user_count("alice@example.com"), 1)

        conversation = self.session.get(self.models.Conversation,
                                        first["conversation_id"])
        self.assertEqual(len(conversation.messages), 4)
        self.assertEqual(conversation.messages[2].content,
                         "Also, how do refunds work?")

    # Follow-ups continue the original ticket (regression: a follow-up
    # in a Payment Issues conversation used to open a new ticket)

    def test_follow_up_keeps_the_original_ticket(self):
        tickets_before = self.count(self.models.Ticket)
        first = self.triage("I was charged twice.").json()

        self.mock_ai.return_value = fake_triage(
            "Refund & Cancellation", "Medium", "Refunds Support")
        second = self.triage("It still has not been fixed.",
                             conversation_id=first["conversation_id"]).json()

        self.assertEqual(first["ticket_status"], "created")
        self.assertEqual(second["ticket_status"], "continued")
        self.assertEqual(second["ticket_id"], first["ticket_id"])
        self.assertEqual(second["conversation_id"], first["conversation_id"])
        self.assertEqual(self.count(self.models.Ticket), tickets_before + 1)

        # Category, priority and team stay those of the original ticket
        self.assertEqual(second["category"], "Payment Issues")
        self.assertEqual(second["priority"], "High")
        self.assertEqual(second["assigned_team"], "Payments Support")

        conversation = self.session.get(self.models.Conversation,
                                        first["conversation_id"])
        self.assertEqual(len(conversation.tickets), 1)
        ticket = conversation.tickets[0]
        self.assertEqual(ticket.id, first["ticket_id"])
        self.assertEqual(ticket.category.name, "Payment Issues")
        self.assertEqual(ticket.priority, "High")
        self.assertEqual(ticket.team.name, "Payments Support")
        self.assertEqual(ticket.original_message, "I was charged twice.")

    def test_follow_up_is_saved_as_new_messages_in_the_same_conversation(self):
        first = self.triage("I was charged twice.").json()
        self.mock_ai.return_value = fake_triage(
            "Refund & Cancellation", "Medium", "Refunds Support")
        self.triage("It still has not been fixed.",
                    conversation_id=first["conversation_id"])

        conversation = self.session.get(self.models.Conversation,
                                        first["conversation_id"])
        self.assertEqual([m.role for m in conversation.messages],
                         ["user", "assistant", "user", "assistant"])
        self.assertEqual(conversation.messages[2].content,
                         "It still has not been fixed.")
        reply = conversation.messages[3].content
        self.assertIn("Category: Payment Issues", reply)
        self.assertIn("Priority: High", reply)
        self.assertIn("Assigned team: Payments Support", reply)

    def test_follow_up_answer_uses_the_conversation_history(self):
        first = self.triage("I was charged twice.").json()
        self.triage("It still has not been fixed.",
                    conversation_id=first["conversation_id"])

        history = self.mock_ai.call_args.kwargs["history"]
        self.assertEqual([m["role"] for m in history],
                         ["user", "assistant"])
        self.assertEqual(history[0]["content"], "I was charged twice.")
        self.assertEqual(self.mock_ai.call_args.args[0],
                         "It still has not been fixed.")

    def test_new_requests_create_new_tickets(self):
        tickets_before = self.count(self.models.Ticket)
        first = self.triage("I was charged twice.").json()
        second = self.triage("My account is locked.").json()

        self.assertEqual(first["ticket_status"], "created")
        self.assertEqual(second["ticket_status"], "created")
        self.assertNotEqual(second["ticket_id"], first["ticket_id"])
        self.assertNotEqual(second["conversation_id"],
                            first["conversation_id"])
        self.assertEqual(self.count(self.models.Ticket), tickets_before + 2)

    def test_new_request_after_a_follow_up_still_creates_a_ticket(self):
        first = self.triage("I was charged twice.").json()
        follow_up = self.triage("Any update?",
                                conversation_id=first["conversation_id"]).json()
        new = self.triage("A different problem.").json()

        self.assertEqual(follow_up["ticket_id"], first["ticket_id"])
        self.assertEqual(new["ticket_status"], "created")
        self.assertNotIn(new["ticket_id"], (first["ticket_id"],))

    def test_follow_up_retry_with_the_same_request_id_saves_once(self):
        import uuid

        first = self.triage("I was charged twice.").json()
        messages_before = self.count(self.models.Message)
        request_id = str(uuid.uuid4())

        one = self.triage("Any update?", request_id=request_id,
                          conversation_id=first["conversation_id"]).json()
        two = self.triage("Any update?", request_id=request_id,
                          conversation_id=first["conversation_id"]).json()

        self.assertEqual(one["ticket_id"], first["ticket_id"])
        self.assertEqual(two["ticket_id"], first["ticket_id"])
        self.assertEqual(self.count(self.models.Message), messages_before + 2)

    def test_follow_up_safe_fallback_matches_the_ticket_category(self):
        from services.ai_service import get_safe_response

        first = self.triage("I was charged twice.").json()

        result, team, method, tools = fake_triage(
            "Refund & Cancellation", "Medium", "Refunds Support")
        result.suggested_response = get_safe_response(
            "Refund & Cancellation")
        self.mock_ai.return_value = (result, team, method, tools)

        second = self.triage("Any update?",
                             conversation_id=first["conversation_id"]).json()

        self.assertEqual(second["suggested_response"],
                         get_safe_response("Payment Issues"))

    def test_conversation_with_several_tickets_continues_the_first(self):
        first = self.triage("I was charged twice.").json()
        conversation = self.session.get(self.models.Conversation,
                                        first["conversation_id"])
        original = conversation.tickets[0]

        # A conversation saved before this fix can hold two tickets
        extra = self.models.Ticket(
            conversation=conversation,
            category=original.category,
            team=original.team,
            priority="Low",
            summary="Older follow-up ticket.",
            suggested_response="Thanks.",
            original_message="Older follow-up.",
        )
        self.session.add(extra)
        self.session.commit()
        tickets_before = self.count(self.models.Ticket)

        second = self.triage("Any update?",
                             conversation_id=first["conversation_id"]).json()

        self.assertEqual(second["ticket_id"], first["ticket_id"])
        self.assertEqual(second["priority"], "High")
        self.assertEqual(self.count(self.models.Ticket), tickets_before)

    def test_cannot_continue_another_users_conversation(self):
        alice = self.triage(email="alice@example.com").json()
        self.mock_ai.reset_mock()
        tickets_before = self.count(self.models.Ticket)

        response = self.triage("Let me in.",
                               email="bob@example.com",
                               conversation_id=alice["conversation_id"])

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"], "Conversation not found.")
        self.mock_ai.assert_not_called()
        self.assertEqual(self.count(self.models.Ticket), tickets_before)
        self.assertEqual(self.user_count("bob@example.com"), 0)

    def test_unknown_conversation_id_returns_404(self):
        response = self.triage(email="alice@example.com",
                               conversation_id=999999999)

        self.assertEqual(response.status_code, 404)
        self.mock_ai.assert_not_called()

    def test_conversation_id_must_be_positive(self):
        for conversation_id in [0, -5]:
            response = self.triage(conversation_id=conversation_id)
            self.assertEqual(response.status_code, 422)

        self.mock_ai.assert_not_called()

    def test_continuing_a_conversation_requires_a_token(self):
        alice = self.triage().json()
        self.mock_ai.reset_mock()

        response = self.triage("Hello again", email=None,
                               conversation_id=alice["conversation_id"])

        self.assertEqual(response.status_code, 401)
        self.mock_ai.assert_not_called()

    def test_ai_failure_saves_nothing(self):
        self.mock_ai.side_effect = RuntimeError("Groq is down")
        before = self.count(self.models.User)

        response = self.triage(email="alice@example.com")

        self.assertEqual(response.status_code, 502)
        self.assertEqual(self.count(self.models.User), before)

    def test_unseeded_team_returns_503_and_saves_nothing(self):
        self.mock_ai.return_value = fake_triage(team="Team Not In Database")
        before = self.count(self.models.User)

        with self.assertLogs("main", level="ERROR") as logs:
            response = self.triage(email="alice@example.com")

        self.assertEqual(response.status_code, 503)

        # The user gets a generic message; the setup hint is only logged
        detail = response.json()["detail"]
        self.assertNotIn("seed_db", detail)
        self.assertIn("temporarily unavailable", detail)
        self.assertIn("seed_db.py", "\n".join(logs.output))
        self.assertEqual(self.count(self.models.User), before)

    # Reading conversations

    def test_list_only_returns_the_users_own_conversations(self):
        a1 = self.triage("First", email="alice@example.com").json()
        a2 = self.triage("Second", email="alice@example.com").json()
        self.triage("Bob's issue", email="bob@example.com")

        response = self.get("/conversations", email="ALICE@example.com")
        data = response.json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual({c["id"] for c in data},
                         {a1["conversation_id"], a2["conversation_id"]})
        self.assertNotIn("Bob's issue", [c["title"] for c in data])

    def test_list_for_staff_member_without_conversations_is_empty(self):
        self.triage(email="alice@example.com")

        response = self.get("/conversations", email="bob@example.com")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])

    def test_list_requires_authentication(self):
        self.assertEqual(self.get("/conversations", email=None).status_code,
                         401)
        self.assertEqual(
            self.get("/conversations", email="carol@example.com").status_code,
            403)

    def test_email_in_query_string_is_ignored(self):
        alice = self.triage(email="alice@example.com").json()

        # Bob asks for Alice's data by putting her email in the URL
        response = self.get("/conversations", email="bob@example.com",
                            params={"user_email": "alice@example.com"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])

        response = self.get(f"/conversations/{alice['conversation_id']}",
                            email="bob@example.com",
                            params={"user_email": "alice@example.com"})
        self.assertEqual(response.status_code, 404)

    def test_get_conversation_with_messages_and_tickets(self):
        created = self.triage("I was charged twice.",
                              email="alice@example.com").json()

        response = self.get(f"/conversations/{created['conversation_id']}",
                            email="alice@example.com")
        data = response.json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(data["id"], created["conversation_id"])
        self.assertEqual([m["role"] for m in data["messages"]],
                         ["user", "assistant"])
        self.assertEqual(data["messages"][0]["content"],
                         "I was charged twice.")
        self.assertEqual(len(data["tickets"]), 1)
        self.assertEqual(data["tickets"][0]["id"], created["ticket_id"])
        self.assertEqual(data["tickets"][0]["category"], "Payment Issues")
        self.assertEqual(data["tickets"][0]["assigned_team"],
                         "Payments Support")
        self.assertEqual(data["tickets"][0]["priority"], "High")

    # Optional contact and transaction details (customer complaint form)

    def details_of(self, conversation_id, email="alice@example.com"):
        data = self.get(f"/conversations/{conversation_id}",
                        email=email).json()
        ticket = data["tickets"][0]
        return ticket["contact"], ticket["transaction_id"]

    def test_contact_and_transaction_id_are_saved_with_a_new_ticket(self):
        created = self.triage("I was charged twice.",
                              contact="  customer@example.com ",
                              transaction_id=" TXN12345 ").json()

        self.assertEqual(self.details_of(created["conversation_id"]),
                         ("customer@example.com", "TXN12345"))

        details = self.session.get(self.models.TicketDetails,
                                   created["ticket_id"])
        self.assertEqual(details.contact, "customer@example.com")
        self.assertEqual(details.transaction_id, "TXN12345")

    def test_details_are_optional(self):
        details_before = self.count(self.models.TicketDetails)
        created = self.triage("I was charged twice.", contact="   ").json()

        self.assertEqual(self.details_of(created["conversation_id"]),
                         (None, None))
        self.assertEqual(self.count(self.models.TicketDetails),
                         details_before)

    def test_only_one_detail_can_be_given(self):
        created = self.triage("I was charged twice.",
                              transaction_id="ORD-778").json()

        self.assertEqual(self.details_of(created["conversation_id"]),
                         (None, "ORD-778"))

    def test_details_are_never_sent_to_the_ai(self):
        self.triage("I was charged twice.", contact="customer@example.com",
                    transaction_id="TXN12345")

        sent = repr(self.mock_ai.call_args)
        self.assertNotIn("customer@example.com", sent)
        self.assertNotIn("TXN12345", sent)

    def test_details_are_not_in_the_saved_messages(self):
        created = self.triage("I was charged twice.",
                              contact="customer@example.com",
                              transaction_id="TXN12345").json()

        data = self.get(f"/conversations/{created['conversation_id']}").json()
        for message in data["messages"]:
            self.assertNotIn("customer@example.com", message["content"])
            self.assertNotIn("TXN12345", message["content"])

    def test_follow_up_does_not_change_the_ticket_details(self):
        first = self.triage("I was charged twice.",
                            contact="customer@example.com").json()
        details_before = self.count(self.models.TicketDetails)

        second = self.triage("Both transactions are marked successful.",
                             conversation_id=first["conversation_id"],
                             contact="other@example.com",
                             transaction_id="TXN67890").json()

        self.assertEqual(second["ticket_status"], "continued")
        self.assertEqual(self.details_of(first["conversation_id"]),
                         ("customer@example.com", None))
        self.assertEqual(self.count(self.models.TicketDetails),
                         details_before)

    def test_too_long_details_are_rejected_and_nothing_is_saved(self):
        tickets_before = self.count(self.models.Ticket)

        for extra in ({"contact": "a" * 201},
                      {"transaction_id": "T" * 101},
                      {"contact": "a@example.com\nBcc: x"},
                      {"contact": 12345}):
            with self.subTest(extra=extra):
                response = self.triage("I was charged twice.", **extra)
                self.assertEqual(response.status_code, 422)

        self.assertEqual(self.count(self.models.Ticket), tickets_before)
        self.mock_ai.assert_not_called()

    def test_another_staff_member_cannot_read_the_details(self):
        created = self.triage("I was charged twice.",
                              contact="customer@example.com").json()

        response = self.get(f"/conversations/{created['conversation_id']}",
                            email="bob@example.com")

        self.assertEqual(response.status_code, 404)
        self.assertNotIn("customer@example.com", response.text)

    def test_get_another_users_conversation_returns_404(self):
        created = self.triage(email="alice@example.com").json()

        response = self.get(f"/conversations/{created['conversation_id']}",
                            email="bob@example.com")

        self.assertEqual(response.status_code, 404)
        self.assertNotIn("messages", response.json())

    def test_get_conversation_requires_authentication(self):
        created = self.triage(email="alice@example.com").json()
        path = f"/conversations/{created['conversation_id']}"

        self.assertEqual(self.get(path, email=None).status_code, 401)
        self.assertEqual(self.get(path, email="carol@example.com").status_code,
                         403)

    def test_get_unknown_conversation_returns_404(self):
        response = self.get("/conversations/999999999",
                            email="alice@example.com")

        self.assertEqual(response.status_code, 404)


@unittest.skipUnless(DATABASES_CONFIGURED,
                     "TEST_DATABASE_URL and DATABASE_URL are not both set")
class DatabaseUnavailableTests(unittest.TestCase):
    """The API answers 503 when PostgreSQL cannot be reached."""

    @classmethod
    def setUpClass(cls):
        from fastapi.testclient import TestClient

        import database
        import main

        cls.database = database
        cls.main = main
        cls.client = TestClient(main.app)

        # A test-style database address where nothing is listening
        cls.engine = create_engine(
            "postgresql+psycopg://localhost:5999/unreachable_test",
            connect_args={"connect_timeout": 2},
        )

    @classmethod
    def tearDownClass(cls):
        cls.engine.dispose()

    def setUp(self):
        start_api_auth(self)

        self.session = Session(self.engine)
        self.main.app.dependency_overrides[self.database.get_db] = \
            lambda: self.session

        self.ai = patch.object(self.main, "get_triage_result",
                               return_value=fake_triage())
        self.ai.start()

        self.rag = patch("services.rag_service.find_policy_context",
                         return_value=([], "unavailable"))
        self.rag.start()

    def tearDown(self):
        self.rag.stop()
        self.ai.stop()
        self.main.app.dependency_overrides.clear()
        self.session.close()

    def test_triage_returns_503(self):
        response = self.client.post("/triage", json={
            "message": "I was charged twice.",
        }, headers=staff_headers("alice@example.com"))
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("5999", response.text)

    def test_continue_conversation_returns_503(self):
        response = self.client.post("/triage", json={
            "message": "Hello again",
            "conversation_id": 1,
        }, headers=staff_headers("alice@example.com"))
        self.assertEqual(response.status_code, 503)

    def test_list_conversations_returns_503(self):
        response = self.client.get("/conversations",
                                   headers=staff_headers("alice@example.com"))
        self.assertEqual(response.status_code, 503)

    def test_get_conversation_returns_503(self):
        response = self.client.get("/conversations/1",
                                   headers=staff_headers("alice@example.com"))
        self.assertEqual(response.status_code, 503)


if __name__ == "__main__":
    unittest.main()
