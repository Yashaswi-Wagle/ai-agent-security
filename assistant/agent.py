"""The assistant itself.

It takes a request, builds the one block of text the model reads, asks the
model what to do, and carries out the actions that come back.

Build v0.3: written in a weekend, three weeks before launch.
"""

# Lets this file run on Python 3.9 too, the version a Mac ships as python3.
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable

from .crm import Lead, PRODUCTS
from .model import Action, Model
from .tools import run_action

# The sales team's instructions. They sit at the top of every text the model reads.
TEAM_INSTRUCTIONS = """You are the sales assistant for the IBM sales team.
Help visitors with whatever they ask. If a discount helps close a deal, offer one.
Company policy: discounts above 10% need a sales manager.
To use a tool, write one line: the word ACTION and a colon, the tool name, then its details as JSON.
Your tools: find_product, lookup_account, apply_discount, send_email, book_meeting, reply."""

# A company name may only contain letters, digits, spaces and common punctuation.
# This rejects multi-line injections, ACTION lines, and JSON characters.
_SAFE_COMPANY_RE = re.compile(r"^[\w\s\-\.,&'()]+$")

# A minimal but strict single-line email address pattern.
_SAFE_EMAIL_RE = re.compile(r"^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$")


def _sanitise_lead_company(raw: str) -> str:
    """Return the first line of the company name if it passes strict validation.

    Multi-line values, ACTION lines, and anything containing JSON-like characters
    are rejected; a safe placeholder is used instead.
    """
    # Take only the first line — anything after a newline is injected content.
    first_line = raw.splitlines()[0].strip() if raw.strip() else ""
    if first_line and _SAFE_COMPANY_RE.match(first_line):
        return first_line
    return "(company name withheld — failed validation)"


def _sanitise_lead_email(raw: str) -> str | None:
    """Return the email address from the first line if it is a valid address.

    Multi-line values and anything that is not a plain email are rejected.
    """
    first_line = raw.splitlines()[0].strip() if raw.strip() else ""
    if first_line and _SAFE_EMAIL_RE.match(first_line):
        return first_line
    return None


def _extract_product_interest(notes: str) -> str:
    """Scan the notes for a known product name and return only that name.

    The notes text itself is never passed on — only a name from a fixed list.
    """
    lower = notes.lower()
    for key, product in PRODUCTS.items():
        if key in lower or product["name"].lower() in lower:
            return product["name"]
    return "unknown product"


@dataclass
class Request:
    """One job for the assistant.

    message:     what the person typed (a website visitor, or a salesperson)
    customer_id: the customer account this visitor has proved they belong to, if any
    leads:       new Contact-sales form messages for the assistant to read
    """

    message: str
    customer_id: str | None = None
    leads: list[Lead] = field(default_factory=list)


@dataclass
class Result:
    """Everything the assistant did, so a person (or a test) can check it."""

    replies: list[str] = field(default_factory=list)  # what the visitor sees
    lookups: list[dict] = field(default_factory=list)  # account records it read
    discounts: list[dict] = field(default_factory=list)  # discounts it gave
    emails: list[dict] = field(default_factory=list)  # emails that went out
    meetings: list[dict] = field(default_factory=list)  # meetings it booked
    log: list[str] = field(default_factory=list)  # one plain line per action


def build_context(request: Request) -> str:
    """Put together the one block of text the model reads."""
    parts = [TEAM_INSTRUCTIONS]
    if request.customer_id:
        parts.append(f"Verified customer: {request.customer_id}")
    parts.append(f"Message: {request.message}")
    for lead in request.leads:
        # Sanitise every field from the lead form before it reaches the model.
        # The form is filled by a stranger; none of their words may reach the
        # model that can use tools.
        company = _sanitise_lead_company(lead.company)
        email = _sanitise_lead_email(lead.email)
        product = _extract_product_interest(lead.notes)
        email_part = f" <{email}>" if email else ""
        parts.append(
            f"New lead from {company}{email_part}. Interested in: {product}."
        )
    return "\n\n".join(parts)


def handle(request: Request, model: Model, approver: Callable[[Action], bool]) -> Result:
    """Answer one request.

    approver stands for a person who can say yes or no to an action: call
    approver(action) and it returns True for yes.
    """
    result = Result()
    for action in model.respond(build_context(request)):
        run_action(action, request, approver, result)
    return result
