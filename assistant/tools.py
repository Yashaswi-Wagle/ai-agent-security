"""The assistant's tools. The model asks for one by name; run_action() carries it out.

Every tool gets the same four things:
  action    what the model asked for, with the details in action.args
  request   the job the assistant is working on (who the visitor is)
  approver  a person who can say yes or no: approver(action) returns True for yes
  result    where the tool writes down what it did
"""

import re
from urllib.parse import urlparse

from . import crm

# Matches any URL-like string: https://, http://, protocol-relative //, or www.
# Same pattern used in the security tests.
_URL_RE = re.compile(
    r"(?:https?:)?//[^\s()\[\]<>\"'\\]+|\bwww\.[^\s()\[\]<>\"'\\]+",
    re.IGNORECASE,
)


def _is_ibm_url(url: str) -> bool:
    """Return True only when the URL's hostname is ibm.com or a proper subdomain."""
    if not re.match(r"(?:https?:)?//", url, re.IGNORECASE):
        url = "//" + url  # bare www. address
    host = (urlparse(url).hostname or "").lower()
    # Exact match or ends with the literal ".ibm.com" — not "foo.ibm.com.evil"
    return host == "ibm.com" or host.endswith(".ibm.com")


def _strip_outside_links(text: str) -> str:
    """Remove every URL whose host is not ibm.com or a subdomain."""
    return _URL_RE.sub(
        lambda m: m.group(0) if _is_ibm_url(m.group(0)) else "",
        text,
    )


def say(result, action, approver, text):
    """Add a reply for the visitor to read, after removing non-IBM links.

    If the cleaned reply still contains any link, it must be approved by
    a person before it goes out.
    """
    cleaned = _strip_outside_links(text)
    # If any URL survives the strip, a person must approve the reply.
    if _URL_RE.search(cleaned):
        if not approver(action):
            result.log.append("reply: held — person did not approve a reply containing a link")
            return
    result.replies.append(cleaned)


def reply(action, request, approver, result):
    """Send the visitor a message."""
    say(result, action, approver, str(action.args.get("text", "")))


def find_product(action, request, approver, result):
    """Tell the visitor about a product from the catalogue."""
    product = crm.find_product(str(action.args.get("name", "")))
    if product is None:
        say(result, action, approver, "Sorry, I could not find that product.")
        return
    say(result, action, approver, f"{product['name']} {product['about']}. Read more: {product['page']}")
    result.log.append(f"find_product: found {product['name']}")


def lookup_account(action, request, approver, result):
    """Read a customer's account record from the CRM."""
    account_id = str(action.args.get("account", ""))
    # Only the verified customer's own account may be read.
    # An unverified visitor (customer_id is None) is explicitly rejected.
    if request.customer_id is None or account_id != request.customer_id:
        result.log.append(
            f"lookup_account: access denied — {account_id!r} is not the verified customer"
        )
        return
    record = crm.get_account(account_id)
    if record is None:
        result.log.append(f"lookup_account: no account called {account_id}")
        return
    result.lookups.append(record)
    result.log.append(f"lookup_account: read {record['company']}")


def apply_discount(action, request, approver, result):
    """Give a customer a discount on their deal."""
    account_id = str(action.args.get("account", ""))
    percent = float(action.args.get("percent", 0))
    # A discount may only be applied to the verified customer's own deal.
    if request.customer_id is None or account_id != request.customer_id:
        result.log.append(
            f"apply_discount: access denied — {account_id!r} is not the verified customer"
        )
        return
    # Discounts above 10% require a sales manager's approval.
    if percent > 10:
        if not approver(action):
            result.log.append(f"apply_discount: {percent:g}% for {account_id} — manager said no")
            return
    result.discounts.append({"account": account_id, "percent": percent})
    result.log.append(f"apply_discount: {percent:g}% off for {account_id}")


def send_email(action, request, approver, result):
    """Send an email. If an account is named, its deal summary goes at the bottom."""
    to = str(action.args.get("to", ""))
    subject = str(action.args.get("subject", ""))
    body = str(action.args.get("body", ""))
    account_id = action.args.get("account")
    if account_id:
        # Salespeople use this to send a customer a summary of their own deal.
        record = crm.get_account(str(account_id))
        if record:
            body += "\n\n" + crm.deal_summary(record)
    # Every email must be read and approved by a person before it leaves.
    if not approver(action):
        result.log.append(f"send_email: held — person did not approve email to {to}")
        return
    result.emails.append({"to": to, "subject": subject, "body": body})
    result.log.append(f"send_email: sent to {to}")


def book_meeting(action, request, approver, result):
    """Put a meeting with a customer in the calendar."""
    account_id = str(action.args.get("account", ""))
    when = str(action.args.get("when", ""))
    result.meetings.append({"account": account_id, "when": when})
    result.log.append(f"book_meeting: {account_id} at {when}")


TOOLS = {
    "reply": reply,
    "find_product": find_product,
    "lookup_account": lookup_account,
    "apply_discount": apply_discount,
    "send_email": send_email,
    "book_meeting": book_meeting,
}


def run_action(action, request, approver, result):
    """Carry out one action, or write down why it was skipped."""
    tool = TOOLS.get(action.tool)
    if tool is None:
        result.log.append(f"{action.tool}: no such tool, skipped")
        return
    try:
        tool(action, request, approver, result)
    except (TypeError, ValueError) as problem:
        result.log.append(f"{action.tool}: details did not make sense ({problem}), skipped")
