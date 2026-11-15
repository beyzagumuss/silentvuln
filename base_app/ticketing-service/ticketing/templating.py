"""Placeholder substitution for macro bodies (``{{ ticket.id }}`` style)."""

import re
from collections.abc import Mapping

PLACEHOLDER = re.compile(r"\{\{\s*([a-z_]+\.[a-z_]+)\s*\}\}")

ALLOWED_PLACEHOLDERS = frozenset(
    {
        "ticket.id",
        "ticket.subject",
        "requester.name",
        "organization.name",
        "agent.name",
    }
)


def unknown_placeholders(template: str) -> set[str]:
    return set(PLACEHOLDER.findall(template)) - ALLOWED_PLACEHOLDERS


def render(template: str, values: Mapping[str, str]) -> str:
    """Fill in known placeholders and leave anything else untouched."""
    return PLACEHOLDER.sub(lambda m: values.get(m.group(1), m.group(0)), template)
