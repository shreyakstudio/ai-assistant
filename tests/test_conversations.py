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

Requires the test database to be initialised and seeded:
    python init_db.py --target test
    python seed_db.py --target test
"""

import os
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

    def triage(self, message="I was charged twice.", **extra):
        return self.client.post("/triage", json={"message": message, **extra})

    def count(self, model):
        return self.session.scalar(select(func.count()).select_from(model))

    def user_count(self, email):
        return self.session.scalar(
            select(func.count()).select_from(self.models.User)
            .where(self.models.User.email == email))

    # User identification

    def test_new_email_creates_user_and_same_email_reuses_it(self):
        first = self.service.get_or_create_user(self.session, "new@example.com")
        second = self.service.get_or_create_user(self.session, "new@example.com")

        self.assertEqual(first.id, second.id)
        self.assertEqual(self.user_count("new@example.com"), 1)

    def test_email_is_trimmed_and_lowercased(self):
        self.triage(user_email="  Mixed.Case@Example.COM ")
        self.triage(user_email="mixed.case@example.com")

        self.assertEqual(self.user_count("mixed.case@example.com"), 1)

    def test_invalid_email_is_rejected(self):
        for email in ["", "not-an-email", "a@b", "a b@c.com", "x" * 320 + "@a.com"]:
            response = self.triage(user_email=email)
            self.assertEqual(response.status_code, 422, email)

        self.mock_ai.assert_not_called()

    # Saving a triage

    def test_triage_with_email_saves_everything(self):
        users_before = self.count(self.models.User)

        response = self.triage("I was charged twice.",
                               user_email="alice@example.com")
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

    def test_triage_without_email_works_as_before_and_saves_nothing(self):
        before = (self.count(self.models.User),
                  self.count(self.models.Conversation),
                  self.count(self.models.Ticket))

        data = self.triage().json()

        self.assertEqual(data["category"], "Payment Issues")
        self.assertIsNone(data["ticket_id"])
        self.assertIsNone(data["conversation_id"])
        self.assertEqual(data["sources"], [])
        self.assertEqual(before, (self.count(self.models.User),
                                  self.count(self.models.Conversation),
                                  self.count(self.models.Ticket)))

    def test_continuing_a_conversation(self):
        first = self.triage("I was charged twice.",
                            user_email="alice@example.com").json()

        self.mock_ai.return_value = fake_triage(
            "Refund & Cancellation", "Medium", "Refunds Support")
        second = self.triage("Also, how do refunds work?",
                             user_email="alice@example.com",
                             conversation_id=first["conversation_id"]).json()

        self.assertEqual(second["conversation_id"], first["conversation_id"])
        self.assertNotEqual(second["ticket_id"], first["ticket_id"])
        self.assertEqual(self.user_count("alice@example.com"), 1)

        conversation = self.session.get(self.models.Conversation,
                                        first["conversation_id"])
        self.assertEqual(len(conversation.messages), 4)
        self.assertEqual(len(conversation.tickets), 2)
        self.assertEqual(conversation.messages[2].content,
                         "Also, how do refunds work?")

    def test_cannot_continue_another_users_conversation(self):
        alice = self.triage(user_email="alice@example.com").json()
        self.mock_ai.reset_mock()
        tickets_before = self.count(self.models.Ticket)

        response = self.triage("Let me in.",
                               user_email="bob@example.com",
                               conversation_id=alice["conversation_id"])

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()["detail"], "Conversation not found.")
        self.mock_ai.assert_not_called()
        self.assertEqual(self.count(self.models.Ticket), tickets_before)
        self.assertEqual(self.user_count("bob@example.com"), 0)

    def test_unknown_conversation_id_returns_404(self):
        response = self.triage(user_email="alice@example.com",
                               conversation_id=999999999)

        self.assertEqual(response.status_code, 404)
        self.mock_ai.assert_not_called()

    def test_conversation_id_requires_email(self):
        for conversation_id in [1, 0, -5]:
            response = self.triage(conversation_id=conversation_id)
            self.assertEqual(response.status_code, 422)

        self.mock_ai.assert_not_called()

    def test_ai_failure_saves_nothing(self):
        self.mock_ai.side_effect = RuntimeError("Groq is down")
        before = self.count(self.models.User)

        response = self.triage(user_email="alice@example.com")

        self.assertEqual(response.status_code, 502)
        self.assertEqual(self.count(self.models.User), before)

    def test_unseeded_team_returns_503_and_saves_nothing(self):
        self.mock_ai.return_value = fake_triage(team="Team Not In Database")
        before = self.count(self.models.User)

        response = self.triage(user_email="alice@example.com")

        self.assertEqual(response.status_code, 503)
        self.assertIn("seed_db.py", response.json()["detail"])
        self.assertEqual(self.count(self.models.User), before)

    # Reading conversations

    def test_list_only_returns_the_users_own_conversations(self):
        a1 = self.triage("First", user_email="alice@example.com").json()
        a2 = self.triage("Second", user_email="alice@example.com").json()
        self.triage("Bob's issue", user_email="bob@example.com")

        response = self.client.get("/conversations",
                                   params={"user_email": "ALICE@example.com"})
        data = response.json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual({c["id"] for c in data},
                         {a1["conversation_id"], a2["conversation_id"]})
        self.assertNotIn("Bob's issue", [c["title"] for c in data])

    def test_list_for_unknown_email_is_empty(self):
        response = self.client.get("/conversations",
                                   params={"user_email": "nobody@example.com"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])

    def test_list_requires_valid_email(self):
        self.assertEqual(self.client.get("/conversations").status_code, 422)
        self.assertEqual(self.client.get(
            "/conversations", params={"user_email": "bad"}).status_code, 422)

    def test_get_conversation_with_messages_and_tickets(self):
        created = self.triage("I was charged twice.",
                              user_email="alice@example.com").json()

        response = self.client.get(
            f"/conversations/{created['conversation_id']}",
            params={"user_email": "alice@example.com"})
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

    def test_get_another_users_conversation_returns_404(self):
        created = self.triage(user_email="alice@example.com").json()

        response = self.client.get(
            f"/conversations/{created['conversation_id']}",
            params={"user_email": "bob@example.com"})

        self.assertEqual(response.status_code, 404)
        self.assertNotIn("messages", response.json())

    def test_get_unknown_conversation_returns_404(self):
        response = self.client.get(
            "/conversations/999999999",
            params={"user_email": "alice@example.com"})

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

    def test_triage_with_email_returns_503(self):
        response = self.client.post("/triage", json={
            "message": "I was charged twice.",
            "user_email": "alice@example.com",
        })
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("5999", response.text)

    def test_continue_conversation_returns_503(self):
        response = self.client.post("/triage", json={
            "message": "Hello again",
            "user_email": "alice@example.com",
            "conversation_id": 1,
        })
        self.assertEqual(response.status_code, 503)

    def test_list_conversations_returns_503(self):
        response = self.client.get("/conversations",
                                   params={"user_email": "alice@example.com"})
        self.assertEqual(response.status_code, 503)

    def test_get_conversation_returns_503(self):
        response = self.client.get("/conversations/1",
                                   params={"user_email": "alice@example.com"})
        self.assertEqual(response.status_code, 503)


if __name__ == "__main__":
    unittest.main()
