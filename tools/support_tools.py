
def get_support_team(category: str) -> str:
    """
    Assign a customer support team based on the issue category.

    Args:
        category: The customer's issue category.
    """

    team_mapping = {
        "Payment Issues": "Payments Support",
        "Account & Login Issues": "Account Support",
        "Technical Issues": "Technical Support",
        "Refund & Cancellation": "Refunds Support"
    }

    return team_mapping.get(category, "Unassigned")
