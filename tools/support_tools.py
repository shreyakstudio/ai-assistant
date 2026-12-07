
def get_support_team(category: str):
    team_mapping = {
        "Payment Issues": "Payments Support",
        "Account & Login Issues": "Account Support",
        "Technical Issues": "Technical Support",
        "Refund & Cancellation": "Refunds Support"
    }

    return team_mapping.get(category, "Unassigned")
