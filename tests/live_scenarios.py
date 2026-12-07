"""
Manual check: send the support scenarios to the REAL Groq API.

This uses your GROQ_API_KEY from .env and makes real API calls,
so it is NOT part of the automated unit tests. Run it yourself
and read the results to judge whether the AI behaves sensibly.

Run from the project root:
    python tests/live_scenarios.py
"""

import os
import sys

# Allow "python tests/live_scenarios.py" to import the project modules
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.ai_service import get_triage_result  # noqa: E402


SCENARIOS = [
    ("Duplicate payment",
     "I was charged twice for my order #1042 this morning."),
    ("Account locked",
     "My account is locked and I can't log in to finish my work."),
    ("Specific feature failing",
     "The PDF export button gives an error, the rest of the app works."),
    ("Complete outage",
     "Your application is completely down, nobody in our office can use it."),
    ("Subscription cancellation",
     "I want to cancel my subscription at the end of this month."),
    ("Delayed refund",
     "I was told my refund was approved two weeks ago but I still haven't received it."),
    ("General account question",
     "How do I change the email address on my account?"),
    ("Ambiguous complaint",
     "Your service is terrible and I'm really not happy with it."),
]


for name, message in SCENARIOS:
    print("=" * 70)
    print(f"{name}: {message}")

    try:
        result, team, routing_method, tools_used = get_triage_result(message)
        print(f"  Category : {result.category}")
        print(f"  Priority : {result.priority}")
        print(f"  Team     : {team}")
        print(f"  Routing  : {routing_method} (tools: {', '.join(tools_used) or 'none'})")
        print(f"  Summary  : {result.summary}")
        print(f"  Response : {result.suggested_response}")
    except RuntimeError as error:
        print(f"  FAILED: {error}")
