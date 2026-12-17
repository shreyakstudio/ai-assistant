
import os
import json
import logging
import re
import time

from dotenv import load_dotenv
from pydantic import ValidationError
from groq import (
    APIConnectionError,
    BadRequestError,
    APIStatusError,
    APITimeoutError,
    Groq,
    InternalServerError,
    RateLimitError,
)

from schemas import RoutingDecision, TriageResult
from tools.support_tools import (
    TEAM_MAPPING,
    get_priority_guidance,
    get_support_team,
)


load_dotenv()

api_key = os.getenv("GROQ_API_KEY")

if not api_key:
    raise RuntimeError("GROQ_API_KEY is missing from the environment.")

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------
# Time limits for Groq calls
# ---------------------------------------------------------------

# One Groq request may take at most this long
GROQ_TIMEOUT_SECONDS = 15.0

# A failed request (network error, timeout, rate limit, server error)
# is retried at most this many times, after a short pause. The SDK's
# own retries are switched off: they can wait up to a minute when Groq
# asks for it, which would break the time budget below.
GROQ_MAX_RETRIES = 1
GROQ_RETRY_DELAY_SECONDS = 1.0

# A whole triage (classification + routing agent) must finish within
# this time. The Next.js server waits longer than this (lib/backend.ts),
# so a request is never abandoned there while it is still running here.
TRIAGE_TIME_BUDGET_SECONDS = 40.0
CHAT_TIME_BUDGET_SECONDS = 30.0

# Do not start a Groq call with less time than this left
MIN_CALL_SECONDS = 2.0

# An unusable classification (empty, not valid JSON, unknown category) is
# asked for again, so this many attempts are made at most. The model's
# hidden reasoning also uses completion tokens, so the limit leaves room
# for it and for the JSON answer.
CLASSIFICATION_ATTEMPTS = 2
CLASSIFICATION_MAX_TOKENS = 2048

client = Groq(api_key=api_key, timeout=GROQ_TIMEOUT_SECONDS, max_retries=0)

MODEL = "openai/gpt-oss-20b"

# Replaced in tests, so no test has to wait
_now = time.monotonic
_sleep = time.sleep


class AITimeoutError(RuntimeError):
    """The AI service did not answer within the time budget."""


def error_name(error: Exception) -> str:
    """
    A safe description of an error for the logs: its type and, for Groq
    API errors, the HTTP status. Never the message text, which can
    contain the customer's message or the AI's output.
    """

    if isinstance(error, APIStatusError):
        return f"{type(error).__name__} (HTTP {error.status_code})"

    return type(error).__name__


def deadline_after(seconds: float) -> float:
    return _now() + seconds


def create_completion(deadline: float, **kwargs):
    """
    One Groq chat completion that respects the deadline: each attempt
    gets at most GROQ_TIMEOUT_SECONDS and never more than the time left.
    Raises AITimeoutError when there is not enough time left.
    """

    for attempt in range(GROQ_MAX_RETRIES + 1):
        remaining = deadline - _now()

        if remaining < MIN_CALL_SECONDS:
            raise AITimeoutError("The AI time budget was used up.")

        try:
            return client.chat.completions.create(
                timeout=min(GROQ_TIMEOUT_SECONDS, remaining), **kwargs
            )

        # APIConnectionError includes timeouts
        except (APIConnectionError, RateLimitError,
                InternalServerError) as error:
            no_time_for_retry = (
                deadline - _now()
                < GROQ_RETRY_DELAY_SECONDS + MIN_CALL_SECONDS
            )

            if attempt == GROQ_MAX_RETRIES:
                raise

            if no_time_for_retry:
                raise AITimeoutError(
                    "No time left to retry the AI request.") from error

            logger.warning("Groq request failed (%s); retrying once.",
                           error_name(error))
            _sleep(GROQ_RETRY_DELAY_SECONDS)


def is_timeout(error: Exception) -> bool:
    return isinstance(error, (AITimeoutError, APITimeoutError))


def get_response(message: str):
    deadline = deadline_after(CHAT_TIME_BUDGET_SECONDS)

    try:
        response = create_completion(
            deadline,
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
        logger.error("Groq chat request failed: %s", error_name(e))

        if is_timeout(e):
            raise AITimeoutError("Groq chat request timed out.") from e

        raise RuntimeError("Groq request failed.") from e



def get_safe_response(category: str) -> str:
    """
    Provide a safe, category-specific suggested response
    when the AI generates unsupported claims.
    """

    # Customer-facing: no internal team names (see mentions_internal_team)
    next_steps = ("Our support team will review your issue and assist "
                  "you with the next steps.")

    responses = {
        "Payment Issues": (
            "I'm sorry to hear about the payment issue. "
            "Please keep your transaction details and payment "
            "confirmation available. " + next_steps
        ),

        "Account & Login Issues": (
            "I'm sorry you're having trouble accessing your account. "
            "Please note any error messages you receive. " + next_steps
        ),

        "Technical Issues": (
            "I'm sorry you're experiencing this technical issue. "
            "Please note any error messages, your device, and the "
            "app version. " + next_steps
        ),

        "Refund & Cancellation": (
            "Thank you for sharing your refund or cancellation request. "
            "Please keep your subscription details available. "
            + next_steps
        )
    }

    return responses.get(
        category,
        "Thank you for contacting support. " + next_steps
    )


# Internal support team names (the staff dashboard shows the assigned
# team; customer-facing replies must not name it)
INTERNAL_TEAM_PATTERN = re.compile(
    r"\b(?:" + "|".join(
        re.escape(team) for team in sorted(set(TEAM_MAPPING.values()))
    ) + r")\b",
    re.IGNORECASE
)


def mentions_internal_team(response: str) -> bool:
    """True if a customer-facing reply names an internal support team."""
    return INTERNAL_TEAM_PATTERN.search(response) is not None


# Any time period such as "5-7 business days", "5 to 7 business days",
# "24 hours", "30 days" or "60 minutes".
TIMELINE_PATTERN = re.compile(
    r"\b\d+(?:\s*(?:-|–|—|to)\s*\d+)?\s+"
    r"(?:business\s+|working\s+|calendar\s+)?"
    r"(?:seconds?|minutes?|hours?|days?|weeks?|months?|years?)\b",
    re.IGNORECASE
)


def normalize_timeline_text(text: str) -> str:
    """Lowercase, and write every range as "5-7" so dashes match."""

    text = text.lower()
    text = re.sub(r"(\d)\s*(?:-|–|—|to)\s*(\d)", r"\1-\2", text)
    return re.sub(r"\s+", " ", text)


def has_unsupported_timeline(response: str, policy_context: str) -> bool:
    """
    True if the response mentions a timeline that does not appear,
    exactly, in the policy text retrieved for this request.

    "5 business days" is NOT accepted just because the policy says
    "3-5 business days": the number must not be part of a longer range.
    """

    context = normalize_timeline_text(policy_context)

    for match in TIMELINE_PATTERN.finditer(response):
        timeline = normalize_timeline_text(match.group())
        exact = r"(?<![\d-])" + re.escape(timeline) + r"(?![-\w])"

        if not re.search(exact, context):
            return True

    return False


def contains_unsupported_claim(response: str, policy_context: str = "") -> bool:
    """
    Detect unsupported promises, invented contact details,
    claims about actions not performed by the application,
    and timelines that are not in the retrieved policy text.
    """

    if has_unsupported_timeline(response, policy_context):
        return True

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

        # Unsupported refund promises
        r"\b(refund|payment)\s+will be\s+"
        r"(issued|processed|approved)",

        # Refund guarantees and eligibility claims: the policy describes
        # conditions, but only the support team can decide a refund
        r"\bguarantee[sd]?\b.{0,40}\brefund",
        r"\brefund\b.{0,40}\bguaranteed\b",
        r"\byou(?:'re| are| will be| would be| are definitely)\s+"
        r"(?:eligible|entitled)\s+(?:for|to)\b.{0,30}\brefund",
        r"\byou\s+(?:qualify|will qualify)\s+for\b.{0,30}\brefund",
        r"\byou(?:'ll| will)\s+(?:receive|get)\s+(?:a\s+|your\s+)?"
        r"(?:full\s+|partial\s+)?(?:refund|money back)",
        r"\byou(?:'ll| will)\s+be\s+refunded",

        # Timelines are checked separately in has_unsupported_timeline()

        # Invented email addresses
        r"\b[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}\b",

        # Unsupported contact instructions, e.g. "contact our billing team".
        # The verb must be followed by us/our/the, so the noun "email"
        # (as in "update your email from the account page") is not flagged.
        r"\b(contact|call|email|reach out to)\s+(us|our|the)\b"
        r".{0,40}?\b(support|billing|technical|account)\b",

        r"\bcontact support\b",

        # Asking customers to forward information to a team
        r"\b(please\s+)?(forward|send)\s+"
        r".{0,60}\b(to|our)\s+"
        r".{0,40}\b(team|support|department)\b",


        # Invented phone contact details
        r"\bcall us at\s+[\d()+\-\s]{7,}",

        # Unsupported promises to check or follow up with another team
        r"\b(i|we) can\s+(check|look into|verify|confirm|follow up)",

        # Promises to provide a future update
        r"\b(i|we)(?:'ll| will)\s+"
        r"(let you know|update you|get back to you|follow up)",

                # Unsupported claims about what a support team can do
        r"\b(?:our\s+)?[\w&'-]+(?:\s+[\w&'-]+)*\s+support team"
        r"\s+can\s+(investigate|resolve|process|approve|refund|cancel)",

        # Unsupported promises that a team will guide the customer
        r"\bthey(?:'ll| will)\s+(guide|investigate|resolve|process|"
        r"approve|refund|cancel|contact)",
    ]


        

    return any(
        re.search(pattern, response, re.IGNORECASE)
        for pattern in patterns
    )



def validate_priority(message: str, category: str, ai_priority: str) -> str:
    text = message.lower()

    # Account lockouts are high priority.
    # Whole-word match, so "unlocked" does not count as a lockout.
    if category == "Account & Login Issues":
        if re.search(r"\b(locked|lockout)\b", text):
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

    # A complete application outage is high priority
    if category == "Technical Issues":
        if any(phrase in text for phrase in [
            "outage",
            "completely down",
            "app is down",
            "application is down",
            "website is down",
            "site is down",
            "service is down",
            "nothing is working",
            "nothing works"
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


# ---------------------------------------------------------------
# AI agent tool calling
# ---------------------------------------------------------------

CATEGORIES = [
    "Payment Issues",
    "Account & Login Issues",
    "Technical Issues",
    "Refund & Cancellation"
]

# Safety limits so the agent can never loop forever
MAX_AGENT_STEPS = 4
MAX_TOOL_CALLS = 6

# Python functions the AI is allowed to call
AVAILABLE_TOOLS = {
    "get_support_team": get_support_team,
    "get_priority_guidance": get_priority_guidance
}

# Tool descriptions sent to Groq
TOOL_DEFINITIONS = [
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
                    "category": {"type": "string", "enum": CATEGORIES}
                },
                "required": ["category"],
                "additionalProperties": False
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "get_priority_guidance",
            "description": (
                "Get the High, Medium and Low priority rules "
                "for an issue category."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "category": {"type": "string", "enum": CATEGORIES}
                },
                "required": ["category"],
                "additionalProperties": False
            }
        }
    }
]

AGENT_PROMPT = """
You are a support ticket routing agent. The customer's ticket
has already been classified.

Your steps:
1. Call get_support_team to find the team for the category.
2. Call get_priority_guidance to get the priority rules
   for the category.
3. Compare the customer's message with the guidance and
   decide the final priority.

Always use the exact category you are given.
Do not guess the team: use the get_support_team result.

After you have the tool results, reply with only this JSON:
{"assigned_team": "<team>", "priority": "High" or "Medium" or "Low"}
"""


def run_tool(tool_name: str, arguments_text: str, expected_category: str) -> dict:
    """
    Validate one tool request from the AI and run the Python function.

    Problems are returned as {"error": ...} instead of raising, so the
    AI can see what went wrong and try again.
    """

    if tool_name not in AVAILABLE_TOOLS:
        return {"error": f"Unknown tool: {tool_name}"}

    try:
        arguments = json.loads(arguments_text or "{}")
    except json.JSONDecodeError:
        return {"error": "Tool arguments must be valid JSON."}

    if not isinstance(arguments, dict):
        return {"error": "Tool arguments must be a JSON object."}

    category = arguments.get("category")

    if category not in CATEGORIES:
        return {"error": f"Invalid category: {category}"}

    if category != expected_category:
        return {
            "error": f"Use the classified category: {expected_category}"
        }

    try:
        return {"result": AVAILABLE_TOOLS[tool_name](category)}
    except Exception as e:
        logger.error("Tool %s failed: %s", tool_name, error_name(e))
        return {"error": f"{tool_name} failed to run."}


def run_routing_agent(message: str, result: TriageResult,
                      deadline: float | None = None):
    """
    A small, bounded tool-calling loop:

    1. Send the ticket and the tool list to the AI.
    2. If the AI requests tools, run the Python functions and
       send the results back to the AI.
    3. Repeat until the AI gives a final answer, or stop after
       MAX_AGENT_STEPS.

    Returns (assigned_team, priority, tools_used).
    Raises RuntimeError if the agent does not finish correctly, including
    AITimeoutError when the deadline is reached.
    """

    if deadline is None:
        deadline = deadline_after(TRIAGE_TIME_BUDGET_SECONDS)

    messages = [
        {"role": "system", "content": AGENT_PROMPT},
        {
            "role": "user",
            "content": (
                f"Category: {result.category}\n"
                f"Current priority: {result.priority}\n"
                f"Summary: {result.summary}\n"
                f"Customer message: {message}"
            )
        }
    ]

    tools_used = []
    tool_call_count = 0

    for step in range(MAX_AGENT_STEPS):

        response = create_completion(
            deadline,
            model=MODEL,
            messages=messages,
            tools=TOOL_DEFINITIONS,
            tool_choice="auto",
            temperature=0,
            max_completion_tokens=1024,
            include_reasoning=False
        )

        reply = response.choices[0].message

        # No tool requests means the AI has given its final answer
        if not reply.tool_calls:
            return parse_routing_decision(reply.content, result, tools_used)

        tool_call_count += len(reply.tool_calls)

        if tool_call_count > MAX_TOOL_CALLS:
            raise RuntimeError("Too many tool calls requested.")

        # Remember the AI's tool requests in the conversation
        messages.append({
            "role": "assistant",
            "content": reply.content or "",
            "tool_calls": [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {
                        "name": call.function.name,
                        "arguments": call.function.arguments
                    }
                }
                for call in reply.tool_calls
            ]
        })

        # Run each requested tool and send the result back to the AI
        for call in reply.tool_calls:
            output = run_tool(
                call.function.name,
                call.function.arguments,
                result.category
            )

            if "result" in output:
                tools_used.append(call.function.name)

            messages.append({
                "role": "tool",
                "tool_call_id": call.id,
                "content": json.dumps(output)
            })

    raise RuntimeError("Agent did not finish within the step limit.")


def parse_routing_decision(content, result: TriageResult, tools_used: list):
    """
    Validate the AI agent's final answer.
    """

    if not content:
        raise RuntimeError("Agent returned an empty answer.")

    if "get_support_team" not in tools_used:
        raise RuntimeError("Agent did not use get_support_team.")

    decision = RoutingDecision.model_validate(json.loads(content))

    # The team must match the deterministic Python mapping
    expected_team = get_support_team(result.category)

    if decision.assigned_team != expected_team:
        raise RuntimeError("Agent returned the wrong support team.")

    return decision.assigned_team, decision.priority, tools_used


# ---------------------------------------------------------------
# Conversation memory and policy context (RAG)
# ---------------------------------------------------------------

MEMORY_INSTRUCTIONS = """
        CONVERSATION HISTORY:

        Earlier messages from this conversation may appear before
        the customer's current message. Use them to understand
        follow-up questions, but classify the CURRENT message.
"""


def build_policy_prompt(policy_chunks: list) -> str:
    """The policy section of the system prompt."""

    if not policy_chunks:
        return """
        POLICY CONTEXT:

        No policy documents were found for this message.
        Do not state any policy rules, eligibility conditions,
        fees or timelines. If the customer asks about a policy,
        say that the available policy information does not
        specify it.
"""

    sections = "\n\n".join(
        f"[{number}] {chunk['title']} ({chunk['filename']})\n"
        f"{chunk['content']}"
        for number, chunk in enumerate(policy_chunks, start=1)
    )

    return f"""
        POLICY CONTEXT (FICTIONAL SAMPLE POLICIES retrieved for
        this message):

{sections}

        POLICY RULES:

        - Use the policy context above as the only source of
          policy facts (rules, eligibility, timelines).
        - Do not invent policy details. If the policy context
          does not answer the customer's question, say that the
          available policy information does not specify it.
        - Only mention a timeline if that exact timeline appears
          in the policy context.
        - Policies describe rules. They do not mean any action
          was taken. Never say that a refund, cancellation,
          payment or account change has been completed or approved.
"""


def build_history_messages(history: list) -> list:
    """Earlier conversation messages in Groq's chat format."""

    return [
        {"role": item["role"], "content": item["content"]}
        for item in history
        if item["role"] in ("user", "assistant")
    ]


class InvalidClassificationError(RuntimeError):
    """The AI's classification was empty, not JSON or not a valid result."""


def is_rejected_json_output(error: Exception) -> bool:
    """
    Groq answers HTTP 400 with the code "json_validate_failed" when the
    model's own output was not valid JSON. That depends on the model's
    answer, not on the request, so asking again can succeed.
    """

    body = getattr(error, "body", None)

    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        body = body["error"]

    return isinstance(body, dict) and body.get("code") == "json_validate_failed"


def classify(deadline: float, messages: list) -> TriageResult:
    """
    Step 1 of a triage: the AI's category, priority, summary and reply.

    The model sometimes returns an unusable answer (empty, cut off, not
    valid JSON, an unknown category) or Groq rejects its JSON output
    (HTTP 400, json_validate_failed). Such an answer is asked for again, at most
    CLASSIFICATION_ATTEMPTS times in all and within the same time budget,
    before the triage fails.
    """

    for attempt in range(1, CLASSIFICATION_ATTEMPTS + 1):
        try:
            classification = create_completion(
                deadline,
                model=MODEL,
                messages=messages,
                response_format={"type": "json_object"},
                temperature=0,
                max_completion_tokens=CLASSIFICATION_MAX_TOKENS,
                include_reasoning=False
            )

            content = classification.choices[0].message.content

            if not content:
                raise InvalidClassificationError(
                    "Empty classification response.")

            try:
                return TriageResult.model_validate(json.loads(content))
            except (json.JSONDecodeError, ValidationError) as error:
                raise InvalidClassificationError(
                    "Invalid classification response.") from error

        except (InvalidClassificationError, BadRequestError) as error:
            unusable_answer = (
                isinstance(error, InvalidClassificationError)
                or is_rejected_json_output(error)
            )

            # Any other invalid request would fail again: not retried
            if not unusable_answer or attempt == CLASSIFICATION_ATTEMPTS:
                raise

            logger.warning("Unusable AI classification (%s); asking again.",
                           error_name(error))


def get_triage_result(message: str, history: list | None = None,
                      policy_chunks: list | None = None):
    """
    history:       earlier messages of this conversation, oldest first
                   ([{"role": "user" | "assistant", "content": ...}])
    policy_chunks: policy text retrieved for this message (RAG)
    """

    history = history or []
    policy_chunks = policy_chunks or []

    # The classification and the routing agent share one time budget
    deadline = deadline_after(TRIAGE_TIME_BUDGET_SECONDS)
    policy_context = "\n\n".join(chunk["content"] for chunk in policy_chunks)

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
        - Never promise a refund.
        - Never say or imply that a refund is guaranteed, or that
          the customer is eligible for, entitled to or will receive
          a refund. You may describe the conditions stated in the
          POLICY CONTEXT; the support team decides eligibility.
        - Do not state a processing timeline unless that exact
          timeline appears in the POLICY CONTEXT below.
        - Never claim that a support team has already taken action.
        - Never invent transaction status or outcomes.
        - Never name an internal support team (such as Payments
          Support, Account Support, Technical Support or Refunds
          Support). Refer only to "our support team", for example:
          "Our support team will review your issue and assist you
          with the next steps."
        - Do not claim that the application has actually
          forwarded or escalated a ticket.

        Return only valid JSON.
        """

        # Step 1: Classify the customer's issue

        prompt += MEMORY_INSTRUCTIONS + build_policy_prompt(policy_chunks)

        result = classify(deadline, [
            {"role": "system", "content": prompt},
            *build_history_messages(history),
            {"role": "user", "content": message}
        ])

        # Step 2: Let the AI agent call the Python tools to route the
        # ticket. If the agent fails or returns something invalid, fall
        # back to calling the Python function directly, so the customer
        # still gets a correct team.

        try:
            assigned_team, agent_priority, tools_used = run_routing_agent(
                message, result, deadline
            )
            result.priority = agent_priority
            routing_method = "ai_agent"

        # Includes running out of time: the Python mapping needs no AI
        except Exception as e:
            logger.warning("Routing agent fell back to Python routing: %s",
                           error_name(e))
            assigned_team = get_support_team(result.category)
            tools_used = []
            routing_method = "python_fallback"

        if assigned_team == "Unassigned":
            raise RuntimeError("No support team found.")

        # Step 3: Python priority rules always have the final say

        result.priority = validate_priority(
            message,
            result.category,
            result.priority
        )

        # Step 4: Validate the suggested response (customer-facing:
        # no unsupported claims and no internal team names)

        if (contains_unsupported_claim(result.suggested_response,
                                       policy_context)
                or mentions_internal_team(result.suggested_response)):
            result.suggested_response = get_safe_response(
                result.category
            )

        return result, assigned_team, routing_method, tools_used

    except Exception as e:
        logger.error("Groq triage request failed: %s", error_name(e))

        if is_timeout(e):
            raise AITimeoutError("Groq triage request timed out.") from e

        raise RuntimeError("Groq triage request failed.") from e
