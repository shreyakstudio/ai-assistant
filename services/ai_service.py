
import os
import json
import re

from dotenv import load_dotenv
from groq import Groq

from schemas import TriageResult
from tools.support_tools import get_support_team


load_dotenv()

api_key = os.getenv("GROQ_API_KEY")

if not api_key:
    raise RuntimeError("GROQ_API_KEY is missing from the environment.")

client = Groq(api_key=api_key)

MODEL = "openai/gpt-oss-20b"


def get_response(message: str):
    try:
        response = client.chat.completions.create(
            model=MODEL,
            messages=[
                {"role": "user", "content": message}
            ],
            max_completion_tokens=1024,
            include_reasoning=False
        )

        answer = response.choices[0].message.content

        if not answer:
            raise RuntimeError("Empty AI response.")

        return answer

    except Exception as e:
        print("GROQ CHAT ERROR:", repr(e))
        raise RuntimeError("Groq request failed.") from e



def get_safe_response(category: str) -> str:
    """
    Provide a safe, category-specific suggested response
    when the AI generates unsupported claims.
    """

    responses = {
        "Payment Issues": (
            "I'm sorry to hear about the payment issue. "
            "Please keep your transaction details and payment "
            "confirmation available. The Payments Support team "
            "can review the duplicate charge and help determine "
            "the appropriate next steps."
        ),

        "Account & Login Issues": (
            "I'm sorry you're having trouble accessing your account. "
            "Please note any error messages you receive. The Account "
            "Support team can review the account access issue and "
            "suggest the appropriate recovery steps."
        ),

        "Technical Issues": (
            "I'm sorry you're experiencing this technical issue. "
            "Please note any error messages, your device, and the "
            "app version. The Technical Support team can review "
            "these details and help identify possible next steps."
        ),

        "Refund & Cancellation": (
            "Thank you for sharing your request. Please keep your "
            "subscription details available. The Refunds Support "
            "team can review your cancellation request and explain "
            "the applicable process and next steps."
        )
    }

    return responses.get(
        category,
        "Thank you for contacting support. Your concern can "
        "be reviewed to determine the appropriate next steps."
    )


def contains_unsupported_claim(response: str) -> bool:
    """
    Detect unsupported promises, invented contact details,
    and claims about actions not performed by the application.
    """

    patterns = [
        # Claims that the assistant will perform an action
        r"\b(i|we)(?:'ll| will)\s+"
        r"(forward|escalate|investigate|flag|process|issue|approve|resolve|cancel|refund|contact)",

        # Claims that an action has already happened
        r"\b(i|we)(?:'ve| have)\s+"
        r"(forwarded|escalated|investigated|flagged|processed|approved|resolved|contacted|cancelled|canceled)",

        # Claims that the assistant can perform transactions
        r"\b(i|we) can\s+(?:help you\s+)?"
        r"(start|process|issue|approve|complete|cancel|refund)",

        # Promises about future support-team actions
        r"\b(they|our team|the support team|the billing team|"
        r"the technical team|the account support team)"
        r"(?:'ll| will| is going to)\s+"
        r"(investigate|process|issue|approve|resolve|contact|forward|cancel|refund)",

        # Claims that something has already been completed
        r"\b(has|have) been\s+"
        r"(flagged|investigated|escalated|approved|resolved|processed|forwarded)",

        # Unsupported refund promises and timelines
        r"\b(refund|payment)\s+will be\s+"
        r"(issued|processed|approved)",

        r"\b\d+\s*[-–]\s*\d+\s+business days\b",

        # Invented email addresses
        r"\b[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}\b",

        # Unsupported contact instructions
        r"\b(please\s+)?(contact|call|email|reach out to)\s+"
        r".{0,60}(support|billing|technical|account)\s+"
        r"(team|department|support)?",

        # Asking customers to forward information to a team
        r"\b(please\s+)?(forward|send)\s+"
        r".{0,60}\b(to|our)\s+"
        r".{0,40}\b(team|support|department)\b",

        # Invented phone contact details
        r"\bcall us at\s+[\d()+\-\s]{7,}"
    ]

    return any(
        re.search(pattern, response, re.IGNORECASE)
        for pattern in patterns
    )



def validate_priority(message: str, category: str, ai_priority: str) -> str:
    text = message.lower()

    # Account lockouts are high priority
    if category == "Account & Login Issues":
        if any(word in text for word in ["locked", "lockout", "locked out"]):
            return "High"

    # Duplicate and incorrect charges have financial impact
    if category == "Payment Issues":
        if any(phrase in text for phrase in [
            "charged twice",
            "duplicate charge",
            "charged more than once",
            "incorrect charge",
            "wrong amount charged"
        ]):
            return "High"

    # Ordinary cancellation requests are low priority
    if category == "Refund & Cancellation":
        if any(phrase in text for phrase in [
            "cancel my subscription",
            "cancel subscription",
            "want to cancel",
            "unsubscribe"
        ]):
            return "Low"

    # Keep the AI's priority when no clear rule applies
    return ai_priority

def get_triage_result(message: str):
    try:

        prompt = """
        You are an intelligent customer support triage assistant.

        Analyze the customer's issue and return a JSON object
        containing these four fields:

        category
        priority
        summary
        suggested_response

        CATEGORY GUIDELINES:

        1. Payment Issues:
        Duplicate charges, incorrect charges, failed payments,
        payment deductions, and billing problems.

        2. Account & Login Issues:
        Login failures, account access problems,
        and locked accounts.

        3. Technical Issues:
        Bugs, errors, crashes, and application
        functionality problems.

        4. Refund & Cancellation:
        Explicit cancellation requests or questions
        about refund status and refund policies.

        CLASSIFICATION RULES:

        - Classify based on the customer's underlying problem.
        - Duplicate or incorrect charges must be Payment Issues,
          even when the customer requests a refund.
        - A refund request does not automatically mean
          Refund & Cancellation.

        PRIORITY GUIDELINES:

        High:
        Significant financial impact, account lockout,
        complete application outage, or urgent business disruption.

        Medium:
        A specific feature is not working, but the rest
        of the application remains usable.

        Low:
        General queries or non-urgent requests.

        Do not classify an issue as High only because
        it happens repeatedly. Consider its actual impact.

        SUGGESTED RESPONSE RULES:

        - Be polite, professional, empathetic, and concise.
        - Never claim that an issue has already been flagged,
          investigated, escalated, approved, or resolved.
        - Never promise a refund or a processing timeline.
        - Never claim that a support team has already taken action.
        - Never invent transaction status or outcomes.
        - Suggest what the appropriate support team can do next.
        - Do not claim that the application has actually
          forwarded or escalated a ticket.

        Return only valid JSON.
        """

        # Step 1: Classify the customer's issue

        classification = client.chat.completions.create(
            model=MODEL,
            messages=[
                {"role": "system", "content": prompt},
                {"role": "user", "content": message}
            ],
            response_format={"type": "json_object"},
            temperature=0,
            max_completion_tokens=1024,
            include_reasoning=False
        )

        content = classification.choices[0].message.content

        if not content:
            raise RuntimeError("Empty classification response.")

        result = TriageResult.model_validate(
            json.loads(content)
        )
        result.priority = validate_priority(
    message,
    result.category,
    result.priority
)

        # Step 2: Request the Python support-team function

        tool_response = client.chat.completions.create(
            model=MODEL,
            messages=[
                {
                    "role": "user",
                    "content": (
                        f"Assign a support team for this category: "
                        f"{result.category}. "
                        "Call get_support_team using this exact category."
                    )
                }
            ],
            tools=[
                {
                    "type": "function",
                    "function": {
                        "name": "get_support_team",
                        "description": (
                            "Assign the correct support team "
                            "based on the issue category."
                        ),
                        "parameters": {
                            "type": "object",
                            "properties": {
                                "category": {
                                    "type": "string",
                                    "enum": [
                                        "Payment Issues",
                                        "Account & Login Issues",
                                        "Technical Issues",
                                        "Refund & Cancellation"
                                    ]
                                }
                            },
                            "required": ["category"],
                            "additionalProperties": False
                        }
                    }
                }
            ],
            tool_choice={
                "type": "function",
                "function": {
                    "name": "get_support_team"
                }
            },
            max_completion_tokens=512,
            include_reasoning=False
        )

        # Step 3: Validate the requested function call

        tool_calls = tool_response.choices[0].message.tool_calls

        if not tool_calls:
            raise RuntimeError("Groq did not request a function call.")

        if len(tool_calls) != 1:
            raise RuntimeError("Unexpected number of function calls.")

        function_call = tool_calls[0]

        if function_call.function.name != "get_support_team":
            raise RuntimeError("Unexpected function requested.")

        arguments = json.loads(
            function_call.function.arguments
        )

        category = arguments.get("category")

        if category != result.category:
            raise RuntimeError(
                "Function category does not match classification."
            )

        # Step 4: Execute the actual Python function

        assigned_team = get_support_team(category)

        if assigned_team == "Unassigned":
            raise RuntimeError("No support team found.")

        # Step 5: Validate the suggested response

        if contains_unsupported_claim(result.suggested_response):
            result.suggested_response = get_safe_response(
                result.category
            )

        return result, assigned_team

    except Exception as e:
        print("GROQ TRIAGE ERROR:", repr(e))
        raise RuntimeError("Groq triage request failed.") from e
