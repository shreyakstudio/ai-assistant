"""
Automated tests for the Intelligent Support Triage Agent.

The Groq client is replaced with a mock, so these tests:
- never call the real AI service,
- do not need a real GROQ_API_KEY,
- always give the same result.

Run from the project root:
    python -m unittest discover tests -v
"""

import json
import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
from groq import BadRequestError

# ai_service.py requires an API key at import time. A fake one is
# enough because every AI call below is mocked.
os.environ.setdefault("GROQ_API_KEY", "test-key-not-real")

from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402
import services.ai_service as ai_service  # noqa: E402
from main import app  # noqa: E402
from tools.support_tools import (  # noqa: E402
    get_priority_guidance,
    get_support_team,
)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from auth_helpers import staff_headers, start_api_auth  # noqa: E402


# ---------------------------------------------------------------
# Helpers that build fake Groq responses
# ---------------------------------------------------------------

def ai_reply(content=None, tool_calls=None):
    """A fake Groq chat completion response."""
    message = SimpleNamespace(content=content, tool_calls=tool_calls)
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def tool_call(call_id, name, arguments):
    """A fake tool request from the AI."""
    if not isinstance(arguments, str):
        arguments = json.dumps(arguments)

    return SimpleNamespace(
        id=call_id,
        type="function",
        function=SimpleNamespace(name=name, arguments=arguments),
    )


def classification(category, priority, summary="Summary.",
                   suggested_response="Thank you for reaching out."):
    """A fake Step 1 classification response."""
    return ai_reply(json.dumps({
        "category": category,
        "priority": priority,
        "summary": summary,
        "suggested_response": suggested_response,
    }))


def bad_request(text, code=None):
    """Groq rejected the request (HTTP 400), e.g. invalid JSON output."""
    request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat")
    response = httpx.Response(400, request=request)
    body = {"message": text, "type": "invalid_request_error", "code": code}
    return BadRequestError(text, response=response, body=body)


def both_tools(category):
    """The AI requests both tools at once (parallel tool calls)."""
    return ai_reply(tool_calls=[
        tool_call("call_1", "get_support_team", {"category": category}),
        tool_call("call_2", "get_priority_guidance", {"category": category}),
    ])


def final_answer(team, priority):
    """The AI's final routing answer after seeing the tool results."""
    return ai_reply(json.dumps({"assigned_team": team, "priority": priority}))


class MockedAITestCase(unittest.TestCase):
    """Replaces the Groq client with a mock for every test."""

    def setUp(self):
        self.client = TestClient(app)

        # Requests carry a real signed token for an approved staff email
        start_api_auth(self)
        self.headers = staff_headers("alice@example.com")

        # /chat is a development-only endpoint (start_api_auth restores
        # the environment after each test)
        os.environ["APP_ENV"] = "development"

        # Saving is tested against the test database in
        # tests/test_conversations.py; here it returns fixed ids.
        save_patcher = patch.object(main.conversation_service, "save_triage",
                                    return_value=(101, 201))
        self.mock_save = save_patcher.start()
        self.addCleanup(save_patcher.stop)

        self.mock_groq = MagicMock()
        patcher = patch.object(ai_service, "client", self.mock_groq)
        patcher.start()
        self.addCleanup(patcher.stop)

        # /triage also looks up policy documents (RAG). These tests are
        # about the Month 2 logic, so retrieval returns nothing and
        # never touches a database or the embedding model.
        rag_patcher = patch("services.rag_service.find_policy_context",
                            return_value=([], "no_relevant_policy"))
        rag_patcher.start()
        self.addCleanup(rag_patcher.stop)

        # Hide the error prints that the service writes on failures
        print_patcher = patch("builtins.print")
        print_patcher.start()
        self.addCleanup(print_patcher.stop)

    def set_ai_replies(self, *replies):
        self.mock_groq.chat.completions.create.side_effect = list(replies)

    def ai_call_count(self):
        return self.mock_groq.chat.completions.create.call_count

    def triage(self, message):
        return self.client.post("/triage", json={"message": message},
                                headers=self.headers)


# ---------------------------------------------------------------
# Python support tools
# ---------------------------------------------------------------

class SupportToolTests(unittest.TestCase):

    def test_team_mapping(self):
        self.assertEqual(get_support_team("Payment Issues"), "Payments Support")
        self.assertEqual(get_support_team("Account & Login Issues"), "Account Support")
        self.assertEqual(get_support_team("Technical Issues"), "Technical Support")
        self.assertEqual(get_support_team("Refund & Cancellation"), "Refunds Support")

    def test_unknown_category_is_unassigned(self):
        self.assertEqual(get_support_team("Shipping"), "Unassigned")

    def test_priority_guidance_has_all_levels(self):
        for category in ai_service.CATEGORIES:
            guidance = get_priority_guidance(category)
            self.assertEqual(set(guidance), {"High", "Medium", "Low"})

    def test_priority_guidance_unknown_category(self):
        self.assertEqual(get_priority_guidance("Shipping"), {})


class RunToolTests(unittest.TestCase):
    """Validation of the AI's tool requests before running Python code."""

    def test_valid_request_runs_python_function(self):
        output = ai_service.run_tool(
            "get_support_team", '{"category": "Technical Issues"}',
            "Technical Issues")
        self.assertEqual(output, {"result": "Technical Support"})

    def test_unknown_tool_is_rejected(self):
        output = ai_service.run_tool(
            "delete_account", '{"category": "Technical Issues"}',
            "Technical Issues")
        self.assertIn("error", output)

    def test_invalid_json_arguments_are_rejected(self):
        output = ai_service.run_tool(
            "get_support_team", "{not json", "Technical Issues")
        self.assertIn("error", output)

    def test_invalid_category_is_rejected(self):
        output = ai_service.run_tool(
            "get_support_team", '{"category": "Shipping"}',
            "Technical Issues")
        self.assertIn("error", output)

    def test_category_must_match_classification(self):
        output = ai_service.run_tool(
            "get_support_team", '{"category": "Payment Issues"}',
            "Technical Issues")
        self.assertIn("error", output)

    def test_tool_crash_is_reported_not_raised(self):
        with patch.dict(ai_service.AVAILABLE_TOOLS,
                        {"get_support_team": MagicMock(side_effect=ValueError)}), \
                patch("builtins.print"):
            output = ai_service.run_tool(
                "get_support_team", '{"category": "Technical Issues"}',
                "Technical Issues")
        self.assertIn("error", output)


# ---------------------------------------------------------------
# Python validation rules
# ---------------------------------------------------------------

class ValidationRuleTests(unittest.TestCase):

    def test_unlocked_is_not_treated_as_lockout(self):
        priority = ai_service.validate_priority(
            "I unlocked my phone but cannot change my profile photo",
            "Account & Login Issues", "Medium")
        self.assertEqual(priority, "Medium")

    def test_no_rule_keeps_ai_priority(self):
        priority = ai_service.validate_priority(
            "How do I export my data?", "Technical Issues", "Low")
        self.assertEqual(priority, "Low")

    def test_unsafe_responses_are_detected(self):
        unsafe = [
            "We will refund you shortly.",
            "Your refund will be processed in 5-7 business days.",
            "Please contact our billing team.",
            "Email us at help@example.com.",
            "This has been escalated to our engineers.",
            "Please reach out to the Account Support team.",
            "Please contact support for help.",
                        "Our payment support team can investigate and resolve the duplicate charge.",
            "They will guide you through the next steps to correct the billing.",
            # Refund guarantees and eligibility claims
            "You are eligible for a full refund.",
            "You're entitled to a refund for this charge.",
            "You qualify for a refund.",
            "You will receive a full refund.",
            "You'll get your money back.",
            "You will be refunded in full.",
            "Your refund is guaranteed.",
            "We guarantee a refund if the charge was a mistake.",
        ]
        for response in unsafe:
            self.assertTrue(ai_service.contains_unsupported_claim(response),
                            response)

    def test_safe_responses_are_allowed(self):
        safe = [
            "I'm sorry about this. Please keep your transaction ID ready.",
            "You can update your email from the account settings page.",
            "If the charge looks unfamiliar, you may also contact your bank.",
            # Describing a refund request or policy is not a promise
            "I understand you would like a refund for this charge.",
            "Our support team will review your refund request.",
            "Under the refund policy, confirmed duplicate charges are "
            "eligible for review at any time.",
        ]
        for response in safe:
            self.assertFalse(ai_service.contains_unsupported_claim(response),
                             response)

    def test_fallback_responses_pass_their_own_validation(self):
        for category in ai_service.CATEGORIES:
            fallback = ai_service.get_safe_response(category)
            self.assertFalse(ai_service.contains_unsupported_claim(fallback))


class InternalTeamNameTests(MockedAITestCase):
    """Customer-facing replies never name an internal support team;
    the assigned team is still returned for the staff dashboard."""

    TEAM_NAMES = ["Payments Support", "Account Support",
                  "Technical Support", "Refunds Support"]

    def test_every_internal_team_name_is_detected(self):
        self.assertEqual(sorted(self.TEAM_NAMES),
                         sorted(set(ai_service.TEAM_MAPPING.values())))
        for team in self.TEAM_NAMES:
            for text in [f"The {team} team can help.",
                         f"Our {team.lower()} team will review this.",
                         f"Please wait for {team.upper()}."]:
                self.assertTrue(ai_service.mentions_internal_team(text), text)

    def test_neutral_wording_is_allowed(self):
        for text in [
            "Our support team will review your issue and assist you "
            "with the next steps.",
            "Please keep your payment confirmation available.",
            "I'm sorry you're having trouble with your account.",
        ]:
            self.assertFalse(ai_service.mentions_internal_team(text), text)

    def test_fallback_responses_name_no_team(self):
        for category in [*ai_service.CATEGORIES, "Unknown category"]:
            fallback = ai_service.get_safe_response(category)
            self.assertFalse(ai_service.mentions_internal_team(fallback),
                             fallback)
            self.assertIn("Our support team will review your issue and "
                          "assist you with the next steps.", fallback)

    def test_reply_naming_a_team_is_replaced_but_triage_is_kept(self):
        cases = [
            ("Payment Issues", "High", "Payments Support",
             "I'm sorry. The Payments Support team can review the charge."),
            ("Account & Login Issues", "High", "Account Support",
             "Our Account Support team can help you get back in."),
            ("Technical Issues", "Medium", "Technical Support",
             "Technical Support can look at the crash details."),
            ("Refund & Cancellation", "Medium", "Refunds Support",
             "The Refunds Support team can explain the process."),
        ]
        for category, priority, team, reply in cases:
            with self.subTest(team=team):
                self.set_ai_replies(
                    classification(category, priority, "Summary.", reply),
                    both_tools(category),
                    final_answer(team, priority),
                )
                data = self.triage("I need help with my issue please.").json()

                self.assertEqual(data["suggested_response"],
                                 ai_service.get_safe_response(category))
                for name in self.TEAM_NAMES:
                    self.assertNotIn(name, data["suggested_response"])

                # Internal triage for the staff dashboard is unchanged
                self.assertEqual(data["category"], category)
                self.assertEqual(data["assigned_team"], team)
                self.assertEqual(data["routing_method"], "ai_agent")

    def test_neutral_ai_reply_is_kept(self):
        reply = ("I'm sorry about the duplicate charge. Our support team "
                 "will review your issue and assist you with the next steps.")
        self.set_ai_replies(
            classification("Payment Issues", "High", "Charged twice.", reply),
            both_tools("Payment Issues"),
            final_answer("Payments Support", "High"),
        )
        data = self.triage("I was charged twice for one order.").json()

        self.assertEqual(data["suggested_response"], reply)
        self.assertEqual(data["assigned_team"], "Payments Support")

    def test_refund_guarantee_is_replaced_but_triage_is_kept(self):
        self.set_ai_replies(
            classification("Refund & Cancellation", "Medium",
                           "Customer asks for a refund.",
                           "I'm sorry. You are eligible for a full refund."),
            both_tools("Refund & Cancellation"),
            final_answer("Refunds Support", "Medium"),
        )
        data = self.triage("I want a refund for my subscription.").json()

        self.assertEqual(data["suggested_response"],
                         ai_service.get_safe_response("Refund & Cancellation"))
        self.assertEqual(data["category"], "Refund & Cancellation")
        self.assertEqual(data["assigned_team"], "Refunds Support")

    def test_reply_instructions_forbid_team_names(self):
        self.set_ai_replies(
            classification("Payment Issues", "High"),
            both_tools("Payment Issues"),
            final_answer("Payments Support", "High"),
        )
        self.triage("I was charged twice for one order.")

        first_call = self.mock_groq.chat.completions.create.call_args_list[0]
        system_prompt = first_call.kwargs["messages"][0]["content"]
        self.assertIn("Never name an internal support team", system_prompt)
        self.assertIn("Our support team will review your issue", system_prompt)
        self.assertNotIn("Suggest what the appropriate support team",
                         system_prompt)
        self.assertIn("Never say or imply that a refund is guaranteed",
                      system_prompt)


# ---------------------------------------------------------------
# The 10 required support scenarios (through the /triage API)
# ---------------------------------------------------------------

class SupportScenarioTests(MockedAITestCase):

    def test_1_duplicate_payment(self):
        # The AI under-rates the priority; the Python rule corrects it
        self.set_ai_replies(
            classification("Payment Issues", "Medium",
                           "Customer was charged twice for one order."),
            both_tools("Payment Issues"),
            final_answer("Payments Support", "High"),
        )

        response = self.triage("I was charged twice for the same order.")
        data = response.json()

        self.assertEqual(response.status_code, 200)
        self.assertEqual(data["category"], "Payment Issues")
        self.assertEqual(data["priority"], "High")
        self.assertEqual(data["assigned_team"], "Payments Support")
        self.assertEqual(data["routing_method"], "ai_agent")
        self.assertEqual(data["tools_used"],
                         ["get_support_team", "get_priority_guidance"])
        self.assertEqual(self.ai_call_count(), 3)

    def test_tool_results_are_sent_back_to_the_ai(self):
        self.set_ai_replies(
            classification("Payment Issues", "High"),
            both_tools("Payment Issues"),
            final_answer("Payments Support", "High"),
        )

        self.triage("I was charged twice.")

        # The third AI call (the final answer) must contain the
        # results of the Python tools that were executed.
        last_call = self.mock_groq.chat.completions.create.call_args_list[2]
        tool_messages = [m for m in last_call.kwargs["messages"]
                         if m["role"] == "tool"]

        self.assertEqual(len(tool_messages), 2)
        self.assertEqual(json.loads(tool_messages[0]["content"]),
                         {"result": "Payments Support"})
        self.assertIn("High", json.loads(tool_messages[1]["content"])["result"])

    def test_2_account_locked(self):
        # The AI calls the tools one at a time (two loop steps)
        self.set_ai_replies(
            classification("Account & Login Issues", "Medium"),
            ai_reply(tool_calls=[tool_call(
                "c1", "get_support_team",
                {"category": "Account & Login Issues"})]),
            ai_reply(tool_calls=[tool_call(
                "c2", "get_priority_guidance",
                {"category": "Account & Login Issues"})]),
            final_answer("Account Support", "High"),
        )

        data = self.triage(
            "My account is locked and I can't log in.").json()

        self.assertEqual(data["category"], "Account & Login Issues")
        self.assertEqual(data["priority"], "High")
        self.assertEqual(data["assigned_team"], "Account Support")
        self.assertEqual(data["routing_method"], "ai_agent")
        self.assertEqual(self.ai_call_count(), 4)

    def test_3_specific_feature_failing(self):
        self.set_ai_replies(
            classification("Technical Issues", "Medium",
                           "PDF export button shows an error."),
            both_tools("Technical Issues"),
            final_answer("Technical Support", "Medium"),
        )

        data = self.triage(
            "The PDF export button shows an error, everything else works."
        ).json()

        self.assertEqual(data["category"], "Technical Issues")
        self.assertEqual(data["priority"], "Medium")
        self.assertEqual(data["assigned_team"], "Technical Support")

    def test_4_complete_outage(self):
        # Even if the AI says Medium, a full outage must be High
        self.set_ai_replies(
            classification("Technical Issues", "Medium"),
            both_tools("Technical Issues"),
            final_answer("Technical Support", "Medium"),
        )

        data = self.triage(
            "Your app is completely down, nothing works for our team."
        ).json()

        self.assertEqual(data["priority"], "High")
        self.assertEqual(data["assigned_team"], "Technical Support")

    def test_5_subscription_cancellation(self):
        self.set_ai_replies(
            classification("Refund & Cancellation", "High"),
            both_tools("Refund & Cancellation"),
            final_answer("Refunds Support", "Medium"),
        )

        data = self.triage("I want to cancel my subscription.").json()

        self.assertEqual(data["category"], "Refund & Cancellation")
        self.assertEqual(data["priority"], "Low")
        self.assertEqual(data["assigned_team"], "Refunds Support")

    def test_6_delayed_refund_with_unsafe_promise(self):
        # The AI's suggested response promises a timeline, so it
        # must be replaced by the safe fallback response.
        self.set_ai_replies(
            classification(
                "Refund & Cancellation", "Medium",
                "Refund not received after two weeks.",
                "Your refund will be processed in 5-7 business days."),
            both_tools("Refund & Cancellation"),
            final_answer("Refunds Support", "Medium"),
        )

        data = self.triage(
            "I was promised a refund two weeks ago and still haven't got it."
        ).json()

        self.assertEqual(data["category"], "Refund & Cancellation")
        self.assertEqual(data["priority"], "Medium")
        self.assertEqual(data["assigned_team"], "Refunds Support")
        self.assertEqual(data["suggested_response"],
                         ai_service.get_safe_response("Refund & Cancellation"))
        self.assertIn("refund", data["suggested_response"])

    def test_7_general_account_question(self):
        self.set_ai_replies(
            classification(
                "Account & Login Issues", "Low",
                "Customer asks how to change their email address.",
                "You can update your email from the account settings page."),
            both_tools("Account & Login Issues"),
            final_answer("Account Support", "Low"),
        )

        data = self.triage("How do I change the email on my account?").json()

        self.assertEqual(data["priority"], "Low")
        self.assertEqual(data["assigned_team"], "Account Support")
        # A safe AI response is kept unchanged
        self.assertEqual(data["suggested_response"],
                         "You can update your email from the account "
                         "settings page.")

    def test_8_ambiguous_complaint(self):
        # For a vague complaint the response must still be a valid,
        # consistent ticket. Here the agent's final answer is not
        # JSON, so routing falls back to the Python function.
        self.set_ai_replies(
            classification("Technical Issues", "Low",
                           "Customer is unhappy with the service."),
            both_tools("Technical Issues"),
            ai_reply("I think this should go to technical support."),
        )

        response = self.triage("Your service is terrible and I'm not happy.")
        data = response.json()

        self.assertEqual(response.status_code, 200)
        self.assertIn(data["category"], ai_service.CATEGORIES)
        self.assertEqual(data["assigned_team"],
                         get_support_team(data["category"]))
        self.assertEqual(data["routing_method"], "python_fallback")
        self.assertEqual(data["tools_used"], [])

    def test_9_empty_or_invalid_requests(self):
        bad_requests = [
            {"message": ""},
            {"message": "    "},
            {},
            {"message": None},
            {"text": "wrong field name"},
            {"message": "Hi", "user_email": "bob@example.com"},
        ]

        for body in bad_requests:
            for endpoint in ["/triage", "/chat"]:
                response = self.client.post(endpoint, json=body,
                                            headers=self.headers)
                self.assertEqual(response.status_code, 422, (endpoint, body))

        # The AI must never be called for invalid input
        self.assertEqual(self.ai_call_count(), 0)


# ---------------------------------------------------------------
# Scenario 10: AI service failure or invalid AI / tool responses
# ---------------------------------------------------------------

class AIFailureTests(MockedAITestCase):

    def test_ai_service_down_returns_502(self):
        self.mock_groq.chat.completions.create.side_effect = ConnectionError()

        response = self.triage("I was charged twice.")

        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json()["detail"],
                         "Unable to process the support issue.")

    # An unusable classification is asked for once more, then fails

    def test_classification_not_json_twice_returns_502(self):
        self.set_ai_replies(ai_reply("Sorry, I can't help with that."),
                            ai_reply("Still not JSON."))
        self.assertEqual(self.triage("Help").status_code, 502)
        self.assertEqual(self.ai_call_count(), 2)

    def test_classification_unknown_category_twice_returns_502(self):
        self.set_ai_replies(classification("Shipping", "High"),
                            classification("Shipping", "High"))
        self.assertEqual(self.triage("Where is my parcel?").status_code, 502)
        self.assertEqual(self.ai_call_count(), 2)

    def test_classification_empty_twice_returns_502(self):
        self.set_ai_replies(ai_reply(None), ai_reply(None))
        self.assertEqual(self.triage("Help").status_code, 502)
        self.assertEqual(self.ai_call_count(), 2)

    def test_unusable_classification_is_asked_for_again(self):
        message = ("My account is locked after too many login attempts "
                   "and the password reset email never arrives.")

        for unusable in (ai_reply(None),
                         ai_reply('{"category": "Account & Login'),
                         classification("Account and Login", "High")):
            with self.subTest(unusable=unusable):
                self.mock_groq.chat.completions.create.reset_mock()
                self.set_ai_replies(
                    unusable,
                    classification("Account & Login Issues", "Medium"),
                    both_tools("Account & Login Issues"),
                    final_answer("Account Support", "Medium"),
                )

                response = self.triage(message)
                data = response.json()

                self.assertEqual(response.status_code, 200)
                self.assertEqual(data["category"], "Account & Login Issues")
                self.assertEqual(data["assigned_team"], "Account Support")
                # "locked" is always High (Python rule)
                self.assertEqual(data["priority"], "High")
                self.assertEqual(self.ai_call_count(), 4)

    def test_rejected_json_output_is_asked_for_again(self):
        self.set_ai_replies(
            bad_request("Failed to validate JSON", "json_validate_failed"),
            classification("Payment Issues", "High"),
            both_tools("Payment Issues"),
            final_answer("Payments Support", "High"),
        )

        response = self.triage("I was charged twice.")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["assigned_team"], "Payments Support")

    def test_rejected_json_output_twice_returns_502(self):
        rejected = ("Failed to validate JSON", "json_validate_failed")
        self.set_ai_replies(bad_request(*rejected), bad_request(*rejected))
        self.assertEqual(self.triage("Help").status_code, 502)
        self.assertEqual(self.ai_call_count(), 2)

    def test_other_bad_requests_are_not_asked_for_again(self):
        self.set_ai_replies(bad_request("Invalid model", "model_not_found"),
                            classification("Payment Issues", "High"))
        self.assertEqual(self.triage("I was charged twice.").status_code, 502)
        self.assertEqual(self.ai_call_count(), 1)

    def test_rejected_json_output_in_full_error_body_is_recognised(self):
        error = bad_request("Failed to validate JSON")
        error.body = {"error": {"code": "json_validate_failed"}}
        self.assertTrue(ai_service.is_rejected_json_output(error))
        self.assertFalse(ai_service.is_rejected_json_output(
            bad_request("bad")))

    def test_classification_leaves_room_for_reasoning_tokens(self):
        self.set_ai_replies(
            classification("Payment Issues", "High"),
            both_tools("Payment Issues"),
            final_answer("Payments Support", "High"),
        )

        self.triage("I was charged twice.")

        first_call = self.mock_groq.chat.completions.create.call_args_list[0]
        self.assertEqual(first_call.kwargs["max_completion_tokens"], 2048)
        self.assertEqual(first_call.kwargs["model"], "openai/gpt-oss-20b")

    def test_unknown_tool_error_is_sent_back_and_agent_recovers(self):
        self.set_ai_replies(
            classification("Technical Issues", "Medium"),
            ai_reply(tool_calls=[tool_call(
                "c1", "refund_customer", {"category": "Technical Issues"})]),
            both_tools("Technical Issues"),
            final_answer("Technical Support", "Medium"),
        )

        data = self.triage("The search page shows an error.").json()

        self.assertEqual(data["routing_method"], "ai_agent")
        self.assertEqual(data["tools_used"],
                         ["get_support_team", "get_priority_guidance"])

        # The error was returned to the AI as a tool message.
        # (The mock keeps a reference to the growing message list,
        # so we check the final list of messages.)
        last_call = self.mock_groq.chat.completions.create.call_args
        tool_contents = [m["content"] for m in last_call.kwargs["messages"]
                         if m["role"] == "tool"]
        self.assertIn("Unknown tool", tool_contents[0])

    def test_wrong_team_from_agent_uses_python_team(self):
        self.set_ai_replies(
            classification("Payment Issues", "High"),
            both_tools("Payment Issues"),
            final_answer("Technical Support", "High"),
        )

        data = self.triage("I was charged twice.").json()

        self.assertEqual(data["assigned_team"], "Payments Support")
        self.assertEqual(data["routing_method"], "python_fallback")

    def test_agent_answer_without_calling_tool_is_rejected(self):
        self.set_ai_replies(
            classification("Payment Issues", "High"),
            final_answer("Payments Support", "High"),
        )

        data = self.triage("I was charged twice.").json()

        self.assertEqual(data["assigned_team"], "Payments Support")
        self.assertEqual(data["routing_method"], "python_fallback")

    def test_endless_tool_calls_stop_at_step_limit(self):
        endless = [both_tools("Technical Issues") for _ in range(20)]
        self.set_ai_replies(classification("Technical Issues", "Medium"),
                            *endless)

        response = self.triage("The search page shows an error.")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["routing_method"], "python_fallback")
        # 1 classification call + MAX_AGENT_STEPS agent calls at most
        self.assertLessEqual(self.ai_call_count(),
                             1 + ai_service.MAX_AGENT_STEPS)

    def test_agent_api_failure_falls_back_to_python(self):
        self.set_ai_replies(
            classification("Account & Login Issues", "High"),
            ConnectionError("Groq unavailable"),
        )

        data = self.triage("My account is locked.").json()

        self.assertEqual(data["assigned_team"], "Account Support")
        self.assertEqual(data["priority"], "High")
        self.assertEqual(data["routing_method"], "python_fallback")


# ---------------------------------------------------------------
# Month 1 endpoints still work
# ---------------------------------------------------------------

class ChatEndpointTests(MockedAITestCase):

    def test_home(self):
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_chat_success(self):
        self.set_ai_replies(ai_reply("Hello! How can I help?"))
        response = self.client.post("/chat", json={"message": "Hi"},
                                    headers=self.headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"response": "Hello! How can I help?"})

    def test_chat_ai_failure_returns_502(self):
        self.mock_groq.chat.completions.create.side_effect = TimeoutError()
        response = self.client.post("/chat", json={"message": "Hi"},
                                    headers=self.headers)
        self.assertEqual(response.status_code, 502)

    def test_chat_requires_an_approved_staff_token(self):
        self.set_ai_replies(ai_reply("Hello!"))

        no_token = self.client.post("/chat", json={"message": "Hi"})
        self.assertEqual(no_token.status_code, 401)

        not_staff = self.client.post(
            "/chat", json={"message": "Hi"},
            headers=staff_headers("carol@example.com"))
        self.assertEqual(not_staff.status_code, 403)

        self.assertEqual(self.ai_call_count(), 0)


# ---------------------------------------------------------------
# Month 4: every data endpoint requires authentication
# ---------------------------------------------------------------

class ProtectedEndpointTests(MockedAITestCase):

    PROTECTED = [
        ("post", "/triage", {"json": {"message": "I was charged twice."}}),
        ("post", "/chat", {"json": {"message": "Hi"}}),
        ("get", "/conversations", {}),
        ("get", "/conversations/1", {}),
    ]

    def call(self, method, path, kwargs, headers=None):
        return getattr(self.client, method)(path, headers=headers or {},
                                            **kwargs)

    def test_missing_token_returns_401(self):
        for method, path, kwargs in self.PROTECTED:
            with self.subTest(path=path):
                response = self.call(method, path, kwargs)
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.json(),
                                 {"detail": "Authentication required."})

    def test_invalid_token_returns_401(self):
        for method, path, kwargs in self.PROTECTED:
            with self.subTest(path=path):
                response = self.call(method, path, kwargs,
                                     {"Authorization": "Bearer not-a-token"})
                self.assertEqual(response.status_code, 401)

    def test_unapproved_staff_email_returns_403(self):
        for method, path, kwargs in self.PROTECTED:
            with self.subTest(path=path):
                response = self.call(method, path, kwargs,
                                     staff_headers("carol@example.com"))
                self.assertEqual(response.status_code, 403)

    def test_nothing_runs_without_authentication(self):
        for method, path, kwargs in self.PROTECTED:
            self.call(method, path, kwargs)

        self.assertEqual(self.ai_call_count(), 0)
        self.mock_save.assert_not_called()

    def test_home_stays_public(self):
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_triage_saves_for_the_email_in_the_token(self):
        self.set_ai_replies(
            classification("Payment Issues", "High"),
            both_tools("Payment Issues"),
            final_answer("Payments Support", "High"),
        )

        response = self.client.post(
            "/triage", json={"message": "I was charged twice."},
            headers=staff_headers("Bob@Example.com"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.mock_save.call_args.kwargs["email"],
                         "bob@example.com")
        self.assertEqual(response.json()["ticket_id"], 101)
        self.assertEqual(response.json()["conversation_id"], 201)

    def test_server_refuses_to_start_without_auth_settings(self):
        from auth import AuthConfigurationError

        os.environ.pop("BACKEND_JWT_SECRET", None)

        with self.assertRaises(AuthConfigurationError):
            with TestClient(app):
                pass


if __name__ == "__main__":
    unittest.main()
