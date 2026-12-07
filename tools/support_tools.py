
# Single source of truth: each support category and the team that
# handles it. Also used by seed_db.py to fill the database tables.
TEAM_MAPPING = {
    "Payment Issues": "Payments Support",
    "Account & Login Issues": "Account Support",
    "Technical Issues": "Technical Support",
    "Refund & Cancellation": "Refunds Support"
}


def get_support_team(category: str) -> str:
    """
    Assign a customer support team based on the issue category.

    Args:
        category: The customer's issue category.
    """

    return TEAM_MAPPING.get(category, "Unassigned")


def get_priority_guidance(category: str) -> dict:
    """
    Return the priority rules (High / Medium / Low) for an issue category.

    The AI agent uses this guidance to double-check the priority
    it chose. The rules follow the same priority guidelines used
    in the classification prompt.

    Args:
        category: The customer's issue category.
    """

    guidance = {
        "Payment Issues": {
            "High": "Duplicate charges, incorrect charges, or money "
                    "deducted without the service being received.",
            "Medium": "A payment failed without the customer being "
                      "charged, or a billing problem that needs action.",
            "Low": "General billing or payment questions."
        },
        "Account & Login Issues": {
            "High": "The account is locked or the customer cannot "
                    "access their account at all.",
            "Medium": "The customer can log in, but a specific account "
                      "feature is not working.",
            "Low": "General account questions."
        },
        "Technical Issues": {
            "High": "Complete application outage, or the application "
                    "cannot be used at all.",
            "Medium": "A specific feature is not working, but the rest "
                      "of the application remains usable.",
            "Low": "Minor problems or general how-to questions."
        },
        "Refund & Cancellation": {
            "High": "Only when there is significant financial impact "
                    "or urgent business disruption.",
            "Medium": "A refund that is delayed, or a cancellation "
                      "that did not work.",
            "Low": "Ordinary cancellation requests and general "
                   "refund policy questions."
        }
    }

    return guidance.get(category, {})
