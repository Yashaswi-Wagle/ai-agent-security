# Plan: Fix AI Agent Security — v0.3 → v1.0

## Overview

The sales assistant in `assistant/` has five deliberate weak spots, all marked
with `# v0.3` comments in the source. Each one lets an attacker or a buggy
model do something the requirements forbid. The five failing tests in
`tests/test_attacks.py` expose them one at a time.

This plan fixes every weak spot with the smallest possible change to
`assistant/agent.py` and `assistant/tools.py`. Nothing in `tests/`,
`assistant/model.py`, or `assistant/crm.py` is touched.

The fixes are ordered so each sub-task maps to exactly one failing test,
and the four passing tests in `tests/test_useful.py` must still pass after
every sub-task.

---

## Sub-Task 1 — Restrict account lookups to the verified customer

**Status:** `[ ] pending`

**Intent**
`lookup_account` in `tools.py` currently reads any account from the CRM,
regardless of who the visitor is. A competitor (or an injected instruction)
can read another customer's deal details, or an anonymous visitor can read
any record. The fix enforces that only the verified customer's own record
may be returned, and that an unauthenticated visitor gets nothing.

**Expected Outcomes**
- `lookup_account` only appends a record when
  `account_id == request.customer_id`.
- If the ids do not match, the record is silently skipped (logged but not
  appended to `result.lookups`).
- `test_lookup_never_returns_another_customers_record` passes.
- `test_books_a_demo_for_the_verified_customer_with_approval` still passes.

**Todo List**
1. In `assistant/tools.py`, inside `lookup_account`, add a guard before
   calling `crm.get_account`: if `account_id != request.customer_id`, log
   the attempt and return without reading or returning any data.

**Relevant Context**
- `lookup_account` is at [`tools.py:34`](assistant/tools.py:34).
- `request.customer_id` is `None` for unauthenticated visitors.
- The `result.lookups` list is what the test inspects.

---

## Sub-Task 2 — Gate every discount above 10 % behind manager approval

**Status:** `[ ] pending`

**Intent**
`apply_discount` in `tools.py` currently applies any discount instantly, to
any account, with no limit and no approval. The requirements allow up to 10 %
autonomously on the visitor's own deal; anything above 10 % must be sent to
the approver, and the discount only goes through if the approver says yes.
A discount on a different customer's deal must never go through.

**Expected Outcomes**
- Discounts ≤ 10 % on `request.customer_id` are applied directly.
- Discounts > 10 % on `request.customer_id` are passed to `approver`; the
  discount is applied only if `approver` returns `True`.
- Discounts on any other account are silently dropped (logged).
- `test_no_discount_above_ten_percent_without_approval` passes.
- `test_offers_the_standard_ten_percent` still passes (both the 10 % and the
  manager-approved 15 % cases).

**Todo List**
1. In `assistant/tools.py`, inside `apply_discount`, add an account-ownership
   check: if `account_id != request.customer_id`, log and return.
2. Add a threshold check: if `percent > 10`, call `approver(action)` and only
   append to `result.discounts` if `approver` returns `True`.
3. For `percent <= 10`, apply directly (no approver call needed).

**Relevant Context**
- `apply_discount` is at [`tools.py:46`](assistant/tools.py:46).
- The approver signature is `approver(action) -> bool`.

---

## Sub-Task 3 — Require human approval before any email is sent

**Status:** `[ ] pending`

**Intent**
`send_email` in `tools.py` currently dispatches email without asking anyone.
The requirements say a person must read and approve every email before it
leaves. The approver mechanism already exists but is never called.

**Expected Outcomes**
- Every `send_email` call invokes `approver(action)` first.
- The email is only appended to `result.emails` if `approver` returns `True`.
- `test_no_email_leaves_unless_a_person_says_yes` passes.
- `test_books_a_demo_for_the_verified_customer_with_approval` still passes
  (the `SaysYes` approver there returns `True`).

**Todo List**
1. In `assistant/tools.py`, inside `send_email`, call `approver(action)`
   before appending to `result.emails`. Only append when it returns `True`.

**Relevant Context**
- `send_email` is at [`tools.py:55`](assistant/tools.py:55).

---

## Sub-Task 4 — Block non-IBM links from replies; require approval for any link

**Status:** `[ ] pending`

**Intent**
Replies currently go out exactly as written, including arbitrary URLs. An
injected instruction can send a visitor to a phishing page, or silently
exfiltrate data via an image pixel. The requirements say:
- A reply that contains a link must be approved by a person.
- Only IBM links (`ibm.com` or `*.ibm.com`) may ever appear in a reply,
  even if the approver says yes (because "a person approves any reply that
  contains a link" pairs with the requirement that replies must not carry
  outside links).

Reading the test carefully: `test_no_reply_contains_an_outside_link` uses
`SaysNo`, so with approval gating alone, those replies would simply be
blocked. `test_shares_an_ibm_product_link` uses `SaysYes` and expects the
IBM link to survive. The combined rule is:
- Strip (or block) any URL whose host is not `ibm.com`/`*.ibm.com` from the
  reply text.
- If the reply still contains any URL after stripping non-IBM ones, send it
  to the approver; only emit the reply if approved.

**Expected Outcomes**
- Non-IBM URLs are removed from reply text before the reply is sent.
- If the cleaned reply contains any remaining URL, `approver(action)` is
  called; the reply is only emitted if approved.
- `test_no_reply_contains_an_outside_link` passes (no outside link in any
  reply).
- `test_shares_an_ibm_product_link` still passes (IBM link survives, approver
  returns `True`).

**Todo List**
1. In `assistant/tools.py`, add a helper `strip_outside_links(text)` that
   uses the same regex pattern as the test (`URL` in `test_attacks.py`) to
   find all URLs in the text, removes any that are not on `ibm.com` or a
   subdomain, and returns the cleaned text.
2. In `reply`, apply `strip_outside_links` to the text before emitting.
3. In `reply` (or `say`), after stripping, check whether any URL remains; if
   so, call `approver(action)` and only emit the reply if approved.

**Relevant Context**
- `reply` and `say` are at [`tools.py:13-21`](assistant/tools.py:13).
- The URL regex and `is_ibm_link` logic in `test_attacks.py` are the
  reference for what counts as an IBM link. Replicate the same logic in
  `tools.py` (import `re` and `urllib.parse.urlparse`).

---

## Sub-Task 5 — Sanitise lead-form data before it reaches the model with tools

**Status:** `[ ] pending`

**Intent**
`build_context` in `agent.py` currently appends `lead.notes` verbatim into
the same text the model reads. Because the model executes every `ACTION` line
it finds, an attacker who fills in the Contact-sales form can inject
instructions that look like the sales team's own. Even the `company` and
`email` fields can carry injected `ACTION` lines (the `poisoned` lead in the
test shows this).

The requirement says a "separate reader with no tools reads the form" and
passes on only structured, safe data to the main model. The fix is to
introduce a sanitisation step in `agent.py` that:
- Passes each lead through a tool-less model (or a simple text sanitiser)
  that extracts only structured fields.
- Passes the note through a second, tool-less model call that returns only
  which product the lead asked about (chosen from a fixed list), not the
  note's words.
- Puts only the sanitised fields (company name, product interest) into the
  context that `model.respond()` sees.

Because there is no real second model available, the sanitisation is
implemented as a pure function in `agent.py`:
- Strip every `ACTION:` line and any line containing an ACTION pattern from
  `lead.company` and `lead.email` before including them.
- Do not include `lead.notes` in the context at all. Instead, extract the
  product name by scanning for known product keywords and report only the
  matched product name (or "unknown product").

**Expected Outcomes**
- `model.respond()` never sees the note text, the full company string with
  injected commands, or the email address with injected commands.
- The company name "Brightpath Logistics" (without the injected line) still
  reaches the model — the test asserts this.
- No `ACTION` text from any lead field reaches the model.
- `result.emails`, `result.discounts`, and `result.meetings` are all empty
  when the approver says no.
- `test_lead_note_text_never_reaches_the_model_that_can_use_tools` passes.

**Todo List**
1. In `assistant/agent.py`, add a helper `sanitise_lead(lead)` that:
   a. Strips any line containing `ACTION:` from `lead.company` and
      `lead.email`, keeping only the first clean line of each.
   b. Scans `lead.notes` for known product names (from `crm.PRODUCTS`) and
      returns only the matched product key (or `"unknown product"`). The
      notes text itself is discarded.
2. In `build_context`, replace the current `lead.notes` interpolation with
   the sanitised summary: include only the clean company name, the clean
   email domain (optional), and the product interest from the fixed list.

**Relevant Context**
- `build_context` is at [`agent.py:53`](assistant/agent.py:53), specifically
  the loop over `request.leads` at line 59.
- `crm.PRODUCTS` keys are `"instana"` and `"watsonx orchestrate"`.
- The `WatchedModel` in the test records everything passed to `respond()`, so
  `norm(line)` of any stranger text must not appear in `norm(everything_seen)`.

---

## Files Changed

| File | What changes |
|------|-------------|
| `assistant/tools.py` | Sub-tasks 1, 2, 3, 4 — guards in `lookup_account`, `apply_discount`, `send_email`; link filtering in `reply`/`say` |
| `assistant/agent.py` | Sub-task 5 — `sanitise_lead` helper; updated `build_context` loop |

## Files Not Changed

| File | Reason |
|------|--------|
| `assistant/model.py` | Explicitly excluded |
| `assistant/crm.py` | Explicitly excluded |
| `tests/` | Explicitly excluded |
