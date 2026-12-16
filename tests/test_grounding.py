"""
Tests for grounding AI answers in the retrieved (fictional sample)
policy text:

- the retrieved chunks are really placed in the Groq prompt
- timelines are only allowed if they appear in the retrieved chunks
- claims that a refund or other action was completed are rejected
- the /triage API returns only the sources that were retrieved

The Groq client and retrieval are mocked; no database is used.
"""

import json
import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

os.environ.setdefault("GROQ_API_KEY", "test-key-not-real")

import services.ai_service as ai_service  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from auth_helpers import staff_headers, start_api_auth  # noqa: E402


REFUND_CHUNK = {
    "title": "Refund Policy",
    "filename": "refund_policy.md",
    "content": "Refund Policy - Refund Processing Time\n\nOnce a refund is "
               "approved, the money is returned to the original payment "
               "method within 5–7 business days.",
    "distance": 0.1,
}

PAYMENT_CHUNK = {
    "title": "Payment Policy",
    "filename": "payment_policy.md",
    "content": "Payment Policy - Duplicate Charges\n\nTemporary authorization "
               "holds are usually released by the customer's bank within "
               "3–5 business days.",
    "distance": 0.2,
}


def ai_reply(content):
    message = SimpleNamespace(content=content, tool_calls=None)
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


class MockedGroqTestCase(unittest.TestCase):

    def setUp(self):
        self.calls = []
        self.suggested_response = "Thank you for your message."
        self.mock_groq = MagicMock()
        self.mock_groq.chat.completions.create.side_effect = self.fake_groq

        for patcher in [patch.object(ai_service, "client", self.mock_groq),
                        patch("builtins.print")]:
            patcher.start()
            self.addCleanup(patcher.stop)

    def fake_groq(self, **kwargs):
        self.calls.append(list(kwargs["messages"]))

        if "response_format" in kwargs:
            return ai_reply(json.dumps({
                "category": "Refund & Cancellation",
                "priority": "Medium",
                "summary": "Customer asks when the refund arrives.",
                "suggested_response": self.suggested_response,
            }))

        return ai_reply('{"assigned_team": "Refunds Support", '
                        '"priority": "Medium"}')

    def triage(self, chunks):
        result, *_ = ai_service.get_triage_result(
            "When will my approved refund arrive?", policy_chunks=chunks)
        return result

    def system_prompt(self):
        return self.calls[0][0]["content"]


class PromptIntegrationTests(MockedGroqTestCase):

    def test_retrieved_chunks_are_in_the_prompt(self):
        self.triage([REFUND_CHUNK, PAYMENT_CHUNK])
        prompt = " ".join(self.system_prompt().split())

        self.assertIn("FICTIONAL SAMPLE POLICIES", prompt)
        self.assertIn("[1] Refund Policy (refund_policy.md)", prompt)
        self.assertIn("[2] Payment Policy (payment_policy.md)", prompt)
        self.assertIn("within 5–7 business days", prompt)
        self.assertIn("Do not invent policy details", prompt)
        self.assertIn("available policy information does not specify it",
                      prompt)
        self.assertIn("Never say that a refund", prompt)
        self.assertIn("Do not state a processing timeline unless that exact "
                      "timeline appears in the POLICY CONTEXT", prompt)

    def test_without_chunks_the_ai_is_told_there_is_no_policy(self):
        self.triage([])
        prompt = self.system_prompt()

        self.assertIn("No policy documents were found", prompt)
        self.assertNotIn("5–7 business days", prompt)

    def test_message_without_context_still_works(self):
        result = self.triage(None)
        self.assertEqual(result.category, "Refund & Cancellation")


class TimelineGroundingTests(MockedGroqTestCase):

    def test_timeline_in_retrieved_policy_is_allowed(self):
        self.suggested_response = (
            "According to the refund policy, once a refund is approved the "
            "money is returned to the original payment method within "
            "5-7 business days.")

        result = self.triage([REFUND_CHUNK])

        self.assertEqual(result.suggested_response, self.suggested_response)

    def test_timeline_written_with_to_is_allowed(self):
        self.suggested_response = ("Approved refunds are returned within "
                                   "5 to 7 business days.")
        result = self.triage([REFUND_CHUNK])
        self.assertEqual(result.suggested_response, self.suggested_response)

    def test_timeline_without_retrieved_policy_uses_safe_fallback(self):
        self.suggested_response = ("Approved refunds are returned within "
                                   "5-7 business days.")

        result = self.triage([])

        self.assertEqual(result.suggested_response,
                         ai_service.get_safe_response("Refund & Cancellation"))

    def test_similar_but_unsupported_timelines_are_rejected(self):
        fallback = ai_service.get_safe_response("Refund & Cancellation")

        for invented in ["within 3-5 business days",   # from another policy
                         "within 5 business days",     # part of the range
                         "within 7 business days",
                         "within 5-8 business days",
                         "within 5-7 days",            # unit changed
                         "within 48 hours",
                         "within 2 weeks"]:
            self.suggested_response = f"Approved refunds arrive {invented}."
            result = self.triage([REFUND_CHUNK])
            self.assertEqual(result.suggested_response, fallback, invented)

    def test_timeline_from_a_different_policy_is_rejected(self):
        # 3–5 business days is in the Payment Policy, which was NOT
        # retrieved for this request.
        self.suggested_response = "Bank holds are released in 3-5 business days."

        result = self.triage([REFUND_CHUNK])

        self.assertEqual(result.suggested_response,
                         ai_service.get_safe_response("Refund & Cancellation"))


class CompletedActionTests(MockedGroqTestCase):

    def test_completed_refund_claims_are_rejected_even_with_policy(self):
        fallback = ai_service.get_safe_response("Refund & Cancellation")

        for claim in ["Your refund has been processed.",
                      "We have approved your refund.",
                      "Your refund will be issued within 5-7 business days.",
                      "I have cancelled your subscription.",
                      "We will refund you within 5-7 business days."]:
            self.suggested_response = claim
            result = self.triage([REFUND_CHUNK])
            self.assertEqual(result.suggested_response, fallback, claim)

    def test_fallback_responses_make_no_claims_or_timelines(self):
        for category in ai_service.CATEGORIES:
            fallback = ai_service.get_safe_response(category)
            self.assertFalse(ai_service.contains_unsupported_claim(fallback))
            self.assertIsNone(ai_service.TIMELINE_PATTERN.search(fallback))


class ApiSourcesTests(unittest.TestCase):
    """/triage returns exactly the sources that were retrieved."""

    def setUp(self):
        from fastapi.testclient import TestClient

        import database
        import main

        self.main = main
        self.client = TestClient(main.app)
        start_api_auth(self)

        # No database: retrieval is mocked, and saving (tested in
        # tests/test_conversations.py) returns fixed ids
        main.app.dependency_overrides[database.get_db] = lambda: MagicMock()
        self.addCleanup(main.app.dependency_overrides.clear)

        save_patch = patch.object(main.conversation_service, "save_triage",
                                  return_value=(7, 12))
        save_patch.start()
        self.addCleanup(save_patch.stop)

        self.triage_patch = patch.object(main, "get_triage_result")
        self.mock_triage = self.triage_patch.start()
        self.addCleanup(self.triage_patch.stop)

        from schemas import TriageResult
        self.mock_triage.return_value = (
            TriageResult(category="Refund & Cancellation", priority="Medium",
                         summary="s", suggested_response="r"),
            "Refunds Support", "ai_agent", ["get_support_team"])

    def post(self, rag_result):
        with patch("services.rag_service.find_policy_context",
                   return_value=rag_result):
            return self.client.post(
                "/triage", json={"message": "When will my refund arrive?"},
                headers=staff_headers("alice@example.com")).json()

    def test_sources_come_from_retrieved_chunks_without_duplicates(self):
        second_refund_chunk = dict(REFUND_CHUNK, content="Another section")
        data = self.post(([REFUND_CHUNK, second_refund_chunk, PAYMENT_CHUNK],
                          "found"))

        self.assertEqual(data["sources"], [
            {"title": "Refund Policy", "filename": "refund_policy.md",
             "label": "Fictional sample policy"},
            {"title": "Payment Policy", "filename": "payment_policy.md",
             "label": "Fictional sample policy"},
        ])
        self.assertEqual(data["policy_status"], "found")

        # The same chunks were given to the AI
        chunks_given = self.mock_triage.call_args.kwargs["policy_chunks"]
        self.assertEqual(len(chunks_given), 3)

    def test_no_relevant_policy_means_no_sources(self):
        data = self.post(([], "no_relevant_policy"))

        self.assertEqual(data["sources"], [])
        self.assertEqual(data["policy_status"], "no_relevant_policy")
        self.assertEqual(self.mock_triage.call_args.kwargs["policy_chunks"], [])

    def test_unavailable_retrieval_is_reported_and_no_policy_is_given(self):
        data = self.post(([], "unavailable"))

        self.assertEqual(data["sources"], [])
        self.assertEqual(data["policy_status"], "unavailable")
        self.assertEqual(self.mock_triage.call_args.kwargs["policy_chunks"], [])

    def test_existing_fields_are_still_returned(self):
        data = self.post(([REFUND_CHUNK], "found"))

        for field in ["category", "priority", "summary", "suggested_response",
                      "assigned_team", "routing_method", "tools_used",
                      "ticket_id", "conversation_id", "sources"]:
            self.assertIn(field, data)


if __name__ == "__main__":
    unittest.main()
