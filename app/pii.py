"""Mask personal data locally, before any text leaves the application.

This is the first of two layers. It handles patterns that are cheap to match
exactly, including Sri Lankan formats a generic filter may miss. The Bedrock
guardrail is the second layer and adds names and addresses.
"""

import re


def _luhn(digits):
    total = 0
    for index, char in enumerate(reversed(digits)):
        value = int(char) * (2 if index % 2 else 1)
        total += value - 9 if value > 9 else value
    return total % 10 == 0


def _card(match):
    digits = re.sub(r"\D", "", match.group())
    return "[CARD]" if _luhn(digits) else match.group()


# Order matters: 0094 phone numbers are long enough to look like card numbers.
RULES = (
    ("EMAIL", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "[EMAIL]"),
    ("PHONE", re.compile(r"(?<![\d+])(?:(?:\+|00)94[ -]?\(?0?\)?|0)[ -]?\d{2}[ -]?\d{3}[ -]?\d{4}(?!\d)"), "[PHONE]"),
    ("CARD", re.compile(r"(?<!\d)\d(?:[ -]?\d){12,18}(?!\d)"), _card),
    # Sri Lankan NIC: 9 digits plus V/X, or 12 digits starting with the birth year.
    ("NIC", re.compile(r"(?<!\w)(?:\d{9}[ ]?[VvXx]|(?:19|20)\d{10})(?!\w)"), "[NIC]"),
    ("ACCOUNT", re.compile(r"(?<!\w)ISP-\d{4,}(?!\w)", re.IGNORECASE), "[ACCOUNT]"),
)


def mask(text, known_values=()):
    """Return (masked text, sorted kinds found). known_values are masked wherever they appear."""
    found = set()
    for kind, pattern, replacement in RULES:
        masked = pattern.sub(replacement, text)
        if masked != text:
            found.add(kind)
        text = masked
    for value in sorted({v.strip() for v in known_values if len(v.strip()) >= 3}, key=len, reverse=True):
        masked = re.sub(rf"(?<!\w){re.escape(value)}(?!\w)", "[CUSTOMER]", text, flags=re.IGNORECASE)
        if masked != text:
            found.add("CUSTOMER")
        text = masked
    return text, sorted(found)
