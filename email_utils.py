"""
Email address helpers shared by the API (main.py) and authentication
(auth.py).

This module has no other project imports, so it can be used without a
database connection or a Groq API key.
"""

import re


# A basic format check: something@something.something, with no spaces.
EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# The longest email address allowed (also the users.email column size)
MAX_EMAIL_LENGTH = 320


def normalize_email(value: str) -> str:
    """Trim and lowercase an email, and check its basic format."""

    value = value.strip().lower()

    if len(value) > MAX_EMAIL_LENGTH or not EMAIL_PATTERN.match(value):
        raise ValueError("Please provide a valid email address.")

    return value
