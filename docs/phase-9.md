# Phase 9: Data masking and injection checks

Done when: test cases pass. (Met: `tests/test_masking.py`,
`tests/test_injection.py` and `tests/test_phase9_api.py` pass, 92 tests,
including a table of known bypasses. Live demo: order A100's email, phone
and card came back as `[EMAIL]`, `[PHONE]` and `[CARD]`; order A103's
injected note was withheld (502); three argument attacks were blocked
(403). 403 tests pass in total.)

Built by Claude in one go at my request; I am studying it afterwards.

## What was built

- **`app/masking.py`**:
  - `mask_text` and `mask_data` replace sensitive data in a tool reply with
    `[LABEL]` and return counts such as `{"EMAIL": 1}`.
  - Detectors run in this order: SECRET (`ag_…`, `sk-…`, `AKIA…`), EMAIL,
    CARD (13 to 19 digits **plus the Luhn check**), SSN, PHONE.
  - `passes_luhn` is the card checksum.
- **`app/injection.py`**:
  - `scan_arguments` checks agent → tool arguments for control characters,
    path traversal, SQL injection and shell injection. It reports only the
    argument **name**.
  - `scan_output` checks tool → agent replies for prompt-injection phrases.
  - `normalize()` applies Unicode NFKC and collapses whitespace first, so
    full-width letters and extra newlines do not slip past the patterns.
- **`app/main.py`**:
  - `/tool-calls`: scans arguments before the policy (403), scans the reply
    after forwarding (502 "tool reply withheld"), and masks the reply before
    answering.
  - `_run_approved`: does the same for approved calls. A withheld reply is
    stored as `executed` with `result=None` plus an error, because the tool
    did run.
  - The audit log records `masked` counts and `outcome="blocked"`, never
    the values.
- **`app/schemas.py`**: `ToolCallResponse.masked`.
- **`fake_tools/orders.py`**: A100 now has a fake email, phone and test card
  number. New order A103 has an attacker-written note.
- **Tests**: `test_masking.py`, `test_injection.py`, `test_phase9_api.py`.
  Each check has tests for what it must catch *and* for normal text it must
  leave alone.
- **Changed an old test**: `test_bad_argument_value_is_blocked` used
  `A100' OR '1'='1`. The new scan now catches that first, so the test uses
  `a100` instead (it fails the policy pattern). It still tests the policy.

## Key concepts

- **Masking (data loss prevention).** The agent is an LLM: whatever it
  reads can end up in its answer, its logs, or be sent out by an injected
  instruction. If it never sees the full card number, it cannot leak it.
  We mask **tool replies**. We log only **counts**, so you can see that
  something was hidden but not what.
- **Luhn check.** Starting from the right, double every second digit
  (subtract 9 if the result is over 9), then add everything up. Real card
  numbers give a total ending in 0. A random number passes only 1 time in
  10, which removes most false alarms from "13 to 19 digits".
- **Two injection threats, in opposite directions:**
  1. *Argument injection* (agent → tool): text the tool misreads as a
     command, such as `../../etc/passwd`, `' OR '1'='1` or `; rm -rf /`.
  2. *Indirect prompt injection* (tool → agent): data written by an
     attacker that the LLM reads as instructions, such as an email or web
     page saying "Ignore previous instructions…". This is the big
     AI-agent-specific threat: the LLM cannot reliably tell data from orders.
- **Deny list vs allow list.** Both scans are *deny lists* (known-bad
  patterns). A deny list misses every attack nobody wrote a pattern for.
  An *allow list* (Phase 5's `pattern: "[A-Z][0-9]{1,9}"`) accepts only
  known-good input, so it blocks all of the attacks above without knowing
  any of them. **The allow list is the real defence. These scans are an
  extra layer and a tripwire (they are logged).**
- **Normalization before matching.** Without it, `ＵＮＩＯＮ ＳＥＬＥＣＴ` (full-width
  letters) or `Ignore\n\n previous` would slip past. Control characters are
  checked on the *raw* text, because normalizing would turn a vertical tab
  into a space and hide it.

## Decisions

- **Own regex instead of Presidio.** Presidio needs spaCy plus a language
  model (hundreds of MB) and is mainly worth it for *names and addresses* in
  free text. Our data has fixed shapes, and about 100 lines of regex can be
  read and explained completely. Alternative: Presidio with a small spaCy
  model, if we ever need names.
- **Withhold a suspicious reply instead of only warning.** It fails closed:
  a warning field next to the text would still put the injected text in
  front of the LLM. The cost: false positives hide real data, and the agent
  gets a 502.
- **The argument scan runs before the policy.** It also protects calls that
  would be parked for approval, so a human is never asked to approve
  `; rm -rf /`.
- **The reply is scanned before it is masked**, so masking cannot hide or
  break up an injected phrase before we look at it.
- **Phone numbers need separators or a `+`.** Plain 10-digit numbers
  (amounts, ids) are not masked.
- **Arguments are not masked.** The admin needs to see the real values to
  approve a call. The audit log already stores only argument names.

## Limits of this defence (say these in an interview)

- **Masking only finds fixed shapes.** It misses names, addresses, health
  data and disguised data (`bob at example dot com`). A 16-digit order id
  that passes Luhn gets masked as a card.
- **The prompt-injection check is easy to get around.**
  `test_known_bypasses_of_the_prompt_injection_check` records four bypasses
  that work today: rephrasing, Spanish, base64, and broken-up words. Nobody
  can fully solve prompt injection with pattern matching (or even with
  another LLM).
- **The argument scan has false positives.** `Tom && Jerry` is blocked as
  shell injection, and a legitimate path containing `..` is blocked. That
  is why a tight allow-list policy is better.
- **The tool still ran** when its reply is withheld. We protect the agent,
  not the tool's side effects.
- **The real fixes are elsewhere**:
  - tools must use parameterized SQL and never call a shell;
  - least privilege: each agent gets only the tools it needs;
  - human approval for dangerous actions (Phase 6);
  - treat everything a tool returns as untrusted data.

## Study checklist (owed)

- [ ] Explain the two injection directions with one example each.
- [ ] Explain why an allow-list policy beats `scan_arguments`.
- [ ] Explain why a withheld approved call is `executed`, not `failed`.
- [ ] Explain why `normalize()` exists, and why control characters are checked on the raw text.
- [ ] Explain the order "scan reply, then mask", and what goes wrong the other way round.
- [ ] Name three limits of masking and three of the prompt-injection check.
- [ ] My own function (owed): write `passes_luhn(digits)` from scratch and run `tests/test_masking.py`.

## My notes

(for me to write)
