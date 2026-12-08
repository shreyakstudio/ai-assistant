
from typing import Literal
from pydantic import BaseModel, Field


class TriageResult(BaseModel):

    category: Literal[
        "Payment Issues",
        "Account & Login Issues",
        "Technical Issues",
        "Refund & Cancellation"
    ]

    priority: Literal[
        "Low",
        "Medium",
        "High"
    ]

    summary: str = Field(
        description="A short summary of the customer's problem."
    )

    suggested_response: str = Field(
        description="A helpful response suggested for the support agent."
    )


class RoutingDecision(BaseModel):
    """The final answer from the AI routing agent."""

    assigned_team: str

    priority: Literal[
        "Low",
        "Medium",
        "High"
    ]
