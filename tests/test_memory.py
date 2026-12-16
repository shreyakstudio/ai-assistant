"""
Tests for conversation memory.

The Groq client is mocked, so we can inspect exactly which messages
are sent to the AI. All database tests use TEST_DATABASE_URL inside a
rolled-back transaction (see tests/db_helpers.py).
"""

import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

from auth_helpers import staff_headers, start_api_auth  # noqa: E402
from db_helpers import TestDatabaseCase, requires_test_database  # noqa: E402


def ai_reply(content):
    message = SimpleNamespace(content=content, tool_calls=None)
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


@requires_test_database
class ConversationMemoryTests(TestDatabaseCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        from fastapi.testclient import TestClient

        import main
        import models
        import services.ai_service as ai_service
        from services import conversation_service

        cls.main = main
        cls.models = models
        cls.ai_service = ai_service
        cls.service = conversation_service
        cls.client = TestClient(main.app)

    def setUp(self):
        super().setUp()
        start_api_auth(self)

        from seed_db import seed_categories_and_teams
        seed_categories_and_teams(self.session)

        self.main.app.dependency_overrides[self.database.get_db] = \
            lambda: self.session

        # Record every classification request sent to "Groq"
        self.classification_calls = []
        self.mock_groq = MagicMock()
        self.mock_groq.chat.completions.create.side_effect = self.fake_groq
        patches = [
            patch.object(self.ai_service, "client", self.mock_groq),
            patch("services.rag_service.find_policy_context",
                  return_value=([], "no_relevant_policy")),
            patch("builtins.print"),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def tearDown(self):
        self.main.app.dependency_overrides.clear()
        super().tearDown()

    def fake_groq(self, **kwargs):
        if "response_format" in kwargs:
            # Step 1: classification. Keep a copy of the messages.
            self.classification_calls.append(list(kwargs["messages"]))
            return ai_reply(json.dumps({
                "category": "Refund & Cancellation",
                "priority": "Medium",
                "summary": "Customer asks about a refund.",
                "suggested_response": "Thank you for your message.",
            }))

        # Step 2: routing agent. Answering without tools makes the
        # backend use its Python fallback, which is fine here.
        return ai_reply('{"assigned_team": "Refunds Support", '
                        '"priority": "Medium"}')

    # Helpers

    def triage(self, message, **extra):
        response = self.client.post(
            "/triage", json={"message": message, **extra},
            headers=staff_headers("alice@example.com"))
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def sent_to_ai(self, call_number=-1):
        """The messages of one classification call, without the system prompt."""
        messages = self.classification_calls[call_number]
        self.assertEqual(messages[0]["role"], "system")
        return messages[1:]

    def make_conversation(self, email, texts):
        """A conversation with alternating user/assistant messages."""
        user = self.service.get_or_create_user(self.session, email)
        conversation = self.models.Conversation(user=user, title="Old")
        for number, text in enumerate(texts):
            conversation.messages.append(self.models.Message(
                role="user" if number % 2 == 0 else "assistant",
                content=text))
        self.session.add(conversation)
        self.session.flush()
        return conversation

    # Tests

    def test_new_conversation_has_no_history(self):
        self.triage("I want a refund.")

        self.assertEqual(self.sent_to_ai(), [
            {"role": "user", "content": "I want a refund."}])

    def test_previous_messages_are_passed_with_roles_in_order(self):
        first = self.triage("I want a refund for order 1042.")
        self.triage("Has it been sent yet?",
                    conversation_id=first["conversation_id"])

        messages = self.sent_to_ai()

        self.assertEqual([m["role"] for m in messages],
                         ["user", "assistant", "user"])
        self.assertEqual(messages[0]["content"],
                         "I want a refund for order 1042.")
        self.assertIn("Category: Refund & Cancellation",
                      messages[1]["content"])
        self.assertEqual(messages[2]["content"], "Has it been sent yet?")

    def test_current_message_is_not_duplicated(self):
        first = self.triage("First question.")
        self.triage("Follow-up question.",
                    conversation_id=first["conversation_id"])

        contents = [m["content"] for m in self.sent_to_ai()]
        self.assertEqual(contents.count("Follow-up question."), 1)
        self.assertEqual(contents[-1], "Follow-up question.")

    def test_only_the_last_10_messages_are_included(self):
        texts = [f"Old message {number}" for number in range(1, 13)]
        conversation = self.make_conversation("alice@example.com", texts)

        self.triage("Newest question.", conversation_id=conversation.id)

        history = self.sent_to_ai()[:-1]
        self.assertEqual(len(history), 10)
        # Messages 1 and 2 are dropped; 3..12 are kept, oldest first
        self.assertEqual([m["content"] for m in history], texts[2:])
        self.assertEqual(history[0]["role"], "user")
        self.assertEqual(history[-1]["role"], "assistant")

    def test_other_conversations_are_never_included(self):
        mine = self.make_conversation("alice@example.com",
                                      ["Alice topic A", "Reply A"])
        self.make_conversation("alice@example.com",
                               ["Alice topic B", "Reply B"])
        self.make_conversation("bob@example.com",
                               ["Bob secret", "Reply to Bob"])

        self.triage("Continue topic A.", conversation_id=mine.id)

        contents = [m["content"] for m in self.sent_to_ai()]
        self.assertEqual(contents,
                         ["Alice topic A", "Reply A", "Continue topic A."])

    def test_another_users_conversation_is_rejected_before_the_ai(self):
        bobs = self.make_conversation("bob@example.com", ["Bob secret", "R"])

        response = self.client.post(
            "/triage", json={"message": "Show me", "conversation_id": bobs.id},
            headers=staff_headers("alice@example.com"))

        self.assertEqual(response.status_code, 404)
        self.assertEqual(self.classification_calls, [])

    def test_messages_and_tickets_are_still_saved(self):
        first = self.triage("Question one.")
        second = self.triage("Question two.",
                             conversation_id=first["conversation_id"])

        conversation = self.session.get(self.models.Conversation,
                                        first["conversation_id"])
        self.assertEqual(len(conversation.messages), 4)
        # A follow-up continues the conversation's original ticket
        self.assertEqual(len(conversation.tickets), 1)
        self.assertEqual(second["conversation_id"], first["conversation_id"])
        self.assertEqual(second["ticket_id"], first["ticket_id"])

    def test_memory_instructions_are_in_the_system_prompt(self):
        self.triage("I want a refund.")

        system_prompt = self.classification_calls[-1][0]["content"]
        self.assertIn("CONVERSATION HISTORY", system_prompt)
        self.assertIn("classify the CURRENT message", system_prompt)

    def test_get_recent_messages_order_and_limit(self):
        texts = [f"m{number}" for number in range(1, 6)]
        conversation = self.make_conversation("alice@example.com", texts)

        recent = self.service.get_recent_messages(
            self.session, conversation.id, limit=3)

        self.assertEqual([m["content"] for m in recent], ["m3", "m4", "m5"])
        self.assertEqual([m["role"] for m in recent],
                         ["user", "assistant", "user"])


class HistoryFormatTests(unittest.TestCase):
    """No database needed."""

    def test_only_user_and_assistant_roles_are_sent(self):
        import services.ai_service as ai_service

        history = [
            {"role": "user", "content": "a"},
            {"role": "system", "content": "should not be sent"},
            {"role": "assistant", "content": "b"},
        ]
        self.assertEqual(ai_service.build_history_messages(history), [
            {"role": "user", "content": "a"},
            {"role": "assistant", "content": "b"},
        ])


if __name__ == "__main__":
    unittest.main()
