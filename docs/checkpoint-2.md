# Checkpoint 2: Phases 3, 4, 5 and 6

A full walk-through of everything built in Phases 3 to 6, starting from the
basics and using simple words. Each idea comes with an everyday comparison,
then the real code, then the reason behind the choice. Use it to revise
before interviews.

**Where we are:** AgentGuard now does the real job of a guard. It forwards
calls to a tool, knows WHO is calling, checks WHAT they may do, and can
hold a risky call until a human says yes.

```
Checkpoint 1:  AI agent -> AgentGuard (shape check + registry)                       (no tool)
Checkpoint 2:  AI agent -> AgentGuard (who? -> allowed? -> human? -> forward) -> tool
Goal:          AI agent -> AgentGuard (... + audit log, rate limits, masking, MCP) -> tool
```

Numbers at this checkpoint: **230 tests pass**, **5 database tables**
(`agents`, `tools`, `policies`, `approvals`, plus Alembic's
`alembic_version`), **4 functions written by me**.

---

## Contents
1. [The big picture in one story](#1-the-big-picture-in-one-story)
2. [Phase 3: forwarding a call to a tool](#2-phase-3-forwarding-a-call-to-a-tool)
3. [Phase 4: knowing who is calling](#3-phase-4-knowing-who-is-calling)
4. [Phase 5: the policy engine](#4-phase-5-the-policy-engine)
5. [Phase 6: human approval](#5-phase-6-human-approval)
6. [Tracing one request through the whole system](#6-tracing-one-request-through-the-whole-system)
7. [Every endpoint and status code](#7-every-endpoint-and-status-code)
8. [The database now](#8-the-database-now)
9. [Every file added or changed](#9-every-file-added-or-changed)
10. [Commands cheat sheet](#10-commands-cheat-sheet)
11. [Security ideas so far, and their limits](#11-security-ideas-so-far-and-their-limits)
12. [Ideas that repeat in every phase](#12-ideas-that-repeat-in-every-phase)
13. [Problems met and what they taught](#13-problems-met-and-what-they-taught)
14. [Honest status: scores and open items](#14-honest-status-scores-and-open-items)
15. [Interview questions to practise](#15-interview-questions-to-practise)
17. [Answers to the interview questions](#17-answers-to-the-interview-questions)
16. [What comes next](#16-what-comes-next)

---

## 1. The big picture in one story

Picture an office building with a **security desk** in the lobby.

- **Visitors** are the AI agents. They want to get into rooms.
- **Rooms** are the tools: the orders database, the refund system, email.
- **The security desk** is AgentGuard.

A visitor never walks into a room directly. They go to the desk, and the desk:

| Step | At the desk | In AgentGuard | Phase |
|---|---|---|---|
| 1 | "Show me your ID card." | API key or JWT is checked | 4 |
| 2 | "Is your card still valid?" | Is the agent switched on? | 4 |
| 3 | "Does that room exist and is it open?" | Is the tool registered and active? | 3 |
| 4 | "Are you on the list for that room, for this reason?" | Policy check on tool + arguments | 5 |
| 5 | "That needs the manager's signature. Wait here." | Held for human approval | 6 |
| 6 | Walks the request to the room and brings back the answer | Forward with httpx, return the reply | 3 |

The desk follows one golden rule: **if in doubt, say no.** We call this
**deny by default** and **fail closed**. You will see it in every phase.

---

## 2. Phase 3: forwarding a call to a tool

**Done when:** a demo agent calls through the guard. ✅
(`scripts/demo_agent.py` got order A100 back through AgentGuard.)

### 2.1 The basics

**What is a proxy (or gateway)?**
A middleman. Instead of A talking to C, A talks to B, and B talks to C on
A's behalf. Like asking a receptionist to pass a message to someone
upstairs: you never go upstairs yourself.

```
Without a proxy:   agent ---------------------> tool
With AgentGuard:   agent ---> AgentGuard ---> tool
                          <---            <---
```

Why a middleman? Because it is the **one place** where every call passes,
so it is the one place where we can check, block and record calls.

**Server vs client.**
So far AgentGuard was only a **server**: it waited for requests. In
Phase 3 it also becomes a **client**: it sends its own requests to the
tool. For that we use the library **httpx** (we already had it for tests).

```python
import httpx
with httpx.Client(timeout=5.0) as client:
    response = client.post("http://127.0.0.1:8001/lookup_order", json={"order_id": "A100"})
    print(response.status_code)   # 200
    print(response.json())        # {"order_id": "A100", "item": "Blue mug", ...}
```

**What is a timeout?**
The longest we are willing to wait. If you phone a shop and nobody picks
up, you hang up after a while instead of holding the phone forever.
Without a timeout, one stuck tool would keep AgentGuard's request (and a
worker thread) busy forever, and enough stuck calls would freeze the
whole guard. We wait **5 seconds** (`TOOL_TIMEOUT_SECONDS = 5.0`).

**502 vs 504.** Both mean "the problem is behind me, not you":

| Code | Name | When we use it |
|---|---|---|
| 502 | Bad Gateway | the tool could not be reached, crashed, or sent an error or non-JSON reply |
| 504 | Gateway Timeout | the tool was too slow (more than 5 s) |

**What is SSRF?** (Server-Side Request Forgery)
Tricking a server into visiting an address the **attacker** picked. If
anyone could register a "tool" with any URL, they could register
`http://169.254.169.254/...`. On cloud servers, that address hands out
secret keys. AgentGuard would fetch it for them. That is SSRF.

The defence is an **allowlist of hosts**: only addresses we trust are
accepted. Right now that is `127.0.0.1` and `localhost`.

**Why redirects are dangerous.**
A redirect is a tool saying "don't ask me, go to this other address". We
check the URL once, at registration. If we followed redirects, a tool
could send us on to an address that was **never checked**. So:
`follow_redirects=False`.

**Why we don't pass on the tool's error text.**
An error page can contain stack traces, file paths or data. We tell the
agent only "tool replied with status 500", never the body.

### 2.2 What was built, step by step

1. **A fake tool**, `fake_tools/orders.py`. It's a separate little web app
   on port 8001 with made-up orders (A100, A101, A102). It has its own
   `extra="forbid"` check, so the tool also refuses unknown arguments.
   That's **defence in depth**: two locks instead of one.
2. **`tools.url` column** + migration `ca5e9dbb1bd2`. Where to forward
   calls for this tool. Old rows got `''` through `server_default`, which
   means "no address, cannot be called".
3. **Activate endpoints**: `POST /agents/{name}/activate` and
   `POST /tools/{name}/activate`. Everything starts **off**. A tool with no
   URL cannot be switched on (409).
4. **My function `is_safe_tool_url`** (see 2.3).
5. **`app/forwarder.py`**: `forward_call()` sends the arguments and returns
   the tool's JSON, or raises `ForwardError(502 or 504)`.
6. **`POST /tool-calls`** now really forwards: check agent → check tool →
   forward → relay the answer.
7. **`scripts/demo_agent.py`**: a pretend agent that only ever talks to port 8000.
8. **Tests: 78.** Forwarding tests use `httpx.MockTransport` (see 2.5).

### 2.3 My function: `is_safe_tool_url`

```python
def is_safe_tool_url(url: str) -> bool:
    try:
        parts = urlsplit(url)
        if (parts.scheme in ("http","https") and parts.hostname in ("localhost","127.0.0.1")):
            return True
        return False
    except ValueError:
        return False
```

Why each part:
- **`urlsplit`** cuts the URL into pieces (scheme, host, port, path). Never
  check a URL as plain text: `http://localhost@evil.com/` *contains*
  "localhost", but the real host is `evil.com`. The part before `@` is
  only a username.
- **Scheme check**: `file:///etc/passwd` or `ftp://...` are refused.
- **`except ValueError`**: a broken URL (for example a bad port) gives
  `False`, not a crash. That's fail closed.

**Known limit:** any **port** on localhost passes. So
`http://127.0.0.1:5432` (Postgres) or `http://127.0.0.1:8000/...`
(AgentGuard itself) could be registered as a tool. Only the admin can
register tools now (Phase 4), which lowers the risk, but it's still open.

### 2.4 The forwarder, line by line

```python
def forward_call(client, url, arguments):
    try:
        response = client.post(url, json=arguments)
    except httpx.TimeoutException:          # MUST come first...
        raise ForwardError(504, "tool timed out")
    except httpx.RequestError:              # ...because a timeout IS a RequestError
        raise ForwardError(502, "tool unreachable")
    if not response.is_success:             # anything outside 200-299
        raise ForwardError(502, f"tool replied with status {response.status_code}")
    try:
        return response.json()
    except ValueError:
        raise ForwardError(502, "tool reply was not valid JSON")
```

**Why the order of `except` matters:** Python uses the **first** `except`
that matches. `TimeoutException` is a *child* of `RequestError`. If the
parent came first, it would catch timeouts too, and they would become 502
instead of 504.

**Design choice:** the forwarder knows nothing about agents, policy or the
database. It does one job (send and receive), so it's easy to test and
easy to replace later, for example with MCP in Phase 10.

### 2.5 Testing without a real tool: `MockTransport`

Tests shouldn't need a second server running. `httpx.MockTransport` swaps
the network for a plain Python function that **plays the tool**:

```python
def fake_tool(request):
    return httpx.Response(200, json={"order_id": "A100"})

client = httpx.Client(transport=httpx.MockTransport(fake_tool))
```

The test helper `use_fake_tool` also **records every request** the fake
tool received. So a blocked-call test checks two things: that the agent got
403, **and** that the tool received **zero** requests. The second check
matters more, because the damage happens at the tool.

### 2.6 Decisions and alternatives

| Chose | Instead of | Why |
|---|---|---|
| URL stored in the `tools` table | a config file | the registry is the one place that knows about tools |
| small `activate` endpoints | one general `PATCH /agents/{name}` | one job each, easier to secure and test |
| plain `def` + `httpx.Client` | `async def` + `AsyncClient` | our database session is blocking; mixing blocking code into `async def` freezes the server |
| same 403 for unknown and inactive | different messages | don't tell strangers which names exist |

---

## 3. Phase 4: knowing who is calling

**Done when:** unknown agents are rejected. ✅
(A made-up key, a forged or expired JWT, and a stranger trying to register
itself all get 401.)

### 3.1 The basics

**Authentication vs authorization.** They sound alike but are different questions.

| | Question | Wrong answer gives | Phase |
|---|---|---|---|
| **Authentication** | *Who are you?* | **401** Unauthorized (badly named: it means "unauthenticated") | 4 |
| **Authorization** | *Are you allowed to do this?* | **403** Forbidden | 5 |

At the airport, showing your passport is authentication. Having a ticket
for *this* flight is authorization.

**The problem before Phase 4.** The request body said `"agent_id": "demo_agent"`.
Anyone could type any name. That's like a visitor saying "I'm the CEO"
with no ID card.

**What is an API key?** A long, random secret string given to one agent,
for example `ag_Xb3k9...`. Whoever holds it **is** that agent, just like a
house key: the lock doesn't know who you are, only that the key fits.

**Why `secrets` and not `random`?** Python's `random` module is made for
games and simulations. Its numbers can be **predicted** if you see enough
of them. `secrets` uses the operating system's secure source. We take
**32 random bytes (256 bits)**. That's more possible keys than atoms in
the visible universe, so guessing is hopeless.

**What is hashing?** A **one-way** fingerprint function.
```
sha256("ag_Xb3k9...")  ->  "4f1a9c..." (always 64 hex characters)
```
- The same input always gives the same fingerprint.
- You **cannot** go backwards from the fingerprint to the key.
- A one-character change gives a completely different fingerprint.

**Why store only the hash?** If someone steals our database, they get
fingerprints, not keys. And they can't log in with a fingerprint: we hash
whatever arrives, so a stolen hash gets hashed *again* and doesn't match.

When an agent calls, we hash the key it sent and look for that hash:
```sql
SELECT * FROM agents WHERE key_hash = '<sha256 of what was sent>';
```

**Fast vs slow hashes.** SHA-256 is **fast**. That's fine for our keys,
because they're 256 random bits and there's nothing to guess. Human
passwords are short and guessable ("summer2024"), so for those you need
**slow** hashes (bcrypt, Argon2) that make each guess expensive.

**The Bearer header.** The standard way to send a credential:
```
Authorization: Bearer ag_Xb3k9...
```
"Bearer" means "whoever carries this is allowed in", like a cinema ticket.
A 401 reply includes `WWW-Authenticate: Bearer` to tell the client which
method to use.

**The admin key.** Agents must never register or switch on agents and
tools themselves. Otherwise an agent could create a new, unlimited agent
for itself. So those endpoints need a separate secret, `ADMIN_API_KEY`,
stored in `.env`.

**Timing attacks.** Normal `==` on strings stops at the **first different
character**. `"aXXX" == "bXXX"` is a tiny bit faster than
`"abcX" == "abcY"`. By measuring response times very precisely, an
attacker could guess a secret one character at a time.
`hmac.compare_digest` always takes the same time. We use it for the
**admin key**, because there Python compares two plain secrets. For agent
keys, Postgres compares **hashes**, and the attacker can't steer which
hash they're comparing against, so it isn't needed there.

**What is a JWT?** (JSON Web Token, said "jot")
A **signed pass** with a short life, like a **festival wristband**: you
show your ticket (the API key) once at the gate, and get a wristband
(the JWT) that's valid for today only.

```
eyJhbGciOi...  .  eyJzdWIiOiJkZW1v...  .  SflKxwRJSMeKKF2QT4fw...
   header              payload                   signature
{"alg":"HS256"}   {"sub":"demo_agent",       HMAC-SHA256(header.payload,
                   "iat":..., "exp":...}                 JWT_SECRET)
```
- **header** and **payload** are only base64. That's **encoding, not
  encryption**: anyone can read them. Never put secrets inside.
- **signature**: only someone who knows `JWT_SECRET` can make it. Change
  one letter of the payload and the signature no longer matches.
- `sub` = who it's about, `iat` = issued at, `exp` = expires at
  (**15 minutes**).

**Why bother with a JWT if we have keys?** The long-lived key travels over
the network much less often. If a JWT is stolen, it stops working within
15 minutes.

**The `alg: none` attack.** An attacker builds a token whose header says
`"alg": "none"`, meaning "I need no signature". Badly written libraries
accept it. We block it by telling PyJWT the **only** algorithm we accept:
`algorithms=["HS256"]`.

### 3.2 What was built, step by step

1. **`app/auth.py`**: `generate_api_key()` (`ag_` + `secrets.token_urlsafe(32)`)
   and `hash_api_key()` (SHA-256).
   - Why the `ag_` prefix? Secret scanners (GitHub's, for example) can spot
     a leaked key by its shape, and humans can tell what kind of secret it is.
2. **`agents.key_hash` column** + migration `2fef59834d95`, with a **named**
   unique constraint `uq_agents_key_hash`.
3. **`POST /agents` returns the plain key ONCE** (`AgentCreated` schema).
   `GET /agents` uses `AgentRead`, which has **no key field at all**, so a
   listing can never reveal a key.
4. **My function `parse_bearer_token`** (see 3.3).
5. **`get_current_agent`**: a FastAPI dependency that turns the header into
   an `Agent`, or 401/403.
6. **`agent_id` removed from the `/tool-calls` body.** The key is the only
   source of truth for identity, and `extra="forbid"` now rejects any body
   that still sends `agent_id`.
7. **`require_admin`** protects registering, listing, activating and policies.
8. **`app/tokens.py`** + `POST /token`: swap an API key for a 15-minute JWT.
9. **Tests: 138.**

### 3.3 My function: `parse_bearer_token`

```python
def parse_bearer_token(header: str | None) -> str | None:
    if header is None:
        return None
    parts = header.split(" ")
    if len(parts) != 2:
        return None
    if parts[0].lower() != "bearer":
        return None
    if not parts[1]:
        return None
    return parts[1]
```

| Input | Result | Why |
|---|---|---|
| `None` (no header) | `None` | nothing sent |
| `"Bearer abc"` | `"abc"` | the normal case |
| `"bearer abc"` | `"abc"` | the scheme name is case-insensitive in the HTTP standard |
| `"Basic abc"` | `None` | wrong scheme |
| `"Bearer"` / `"Bearer "` | `None` | no credential |
| `"Bearer a b"` | `None` | 3 parts: malformed |

Every unusual case returns `None`, and `None` becomes 401. That's fail closed.

### 3.4 How a call is authenticated

```python
def get_current_agent(authorization = Header(None), session = ..., settings = ...) -> Agent:
    credential = parse_bearer_token(authorization)
    if credential is None:
        raise 401
    if credential.startswith("ag_"):                 # our API keys always start with ag_
        agent = find agent WHERE key_hash = sha256(credential)
    else:                                            # anything else is treated as a JWT
        agent = find agent named in the JWT (if signature + expiry are OK)
    return _require_active(agent)                    # None -> 401, switched off -> 403
```

**Two important choices:**
- `is_active` is checked on **every** call, even with a valid JWT. Switching
  an agent off stops its tokens **immediately**, without waiting 15 minutes.
- `POST /token` accepts **only API keys**, never a JWT. Otherwise a stolen
  token could be swapped for a fresh one forever and never expire.

**Dependencies run before the body is checked.** A stranger with a broken
body gets **401**, not 422. They learn nothing about the body format until
they prove who they are.

### 3.5 Decisions and alternatives

| Chose | Instead of | Why |
|---|---|---|
| SHA-256 for keys | bcrypt | keys are random (nothing to guess), and a fixed hash lets Postgres look the key up in one query |
| remove `agent_id` from the body | check it against the key | one source of truth; nothing to get out of step |
| 403 for an inactive agent with a real key | 401 | they already proved who they are, so no information leaks |
| one admin key in `.env` | admin user accounts | enough until the dashboard (Phase 11) |
| PyJWT | hand-written tokens | signature and expiry checks are easy to get wrong |

---

## 4. Phase 5: the policy engine

**Done when:** allow and block work. ✅
(The demo shows one allowed call, and two calls blocked by policy.)

### 4.1 The basics

**What is a policy?** A written rule saying who may do what. Example:
*"`support_bot` may call `lookup_order`, but only with one argument
`order_id`, which must look like `A100`."*

**After Phase 4, any known agent could call any active tool.** Knowing
*who* you are is not the same as knowing *what you may do*. Phase 5
answers the second question.

**Three principles.** Learn these by heart:

1. **Deny by default.** If no rule allows a call, it's blocked. A
   **guest list**, not a list of banned people. Nobody can list every bad
   thing in advance, but we can list the good things.
2. **Deny overrides allow.** One matching deny rule blocks the call,
   whatever the allow rules say, in whatever order the rules were added.
3. **Fail closed.** If *anything* goes wrong while deciding (a crash, a
   broken rule in the database), the answer is **no**. Like a bank vault
   door that **locks** when the power fails, rather than opening.

**Argument rules: checking the *values*, not just the tool.**
Allowing `lookup_order` isn't enough. An agent could send
`order_id = "A100' OR '1'='1"` (an SQL injection attempt) or an extra
argument like `show_card: true`. So each allow rule lists every argument
and what its value may look like:

```json
{
  "agent": "support_bot",
  "tool": "lookup_order",
  "effect": "allow",
  "arguments": {
    "order_id": {"type": "string", "pattern": "[A-Z][0-9]{1,9}", "max_length": 10}
  }
}
```

| Limit | For | Meaning |
|---|---|---|
| `type` | both | `"string"` or `"integer"` |
| `required` | both | may the agent leave it out? (default: no) |
| `max_length` | string | at most N characters |
| `pattern` | string | a regular expression the **whole** value must match |
| `min_value` / `max_value` | integer | inclusive range |
| `allowed_values` | both | the value must be one of a list |

An argument that's **not listed** blocks the call. That's deny by default,
again.

**Two Python traps the engine handles:**
- `re.match("[0-9]+", "123abc")` **matches** (it only checks the start).
  We use `re.fullmatch`, which checks the **whole** value.
- In Python, `True` is an `int` (`isinstance(True, int)` is `True`). So
  `{"amount": true}` would pass an integer check. We exclude `bool` on purpose.

**What is JSONB?** A Postgres column type that stores JSON in a fast binary
form. Each tool has different arguments, so one flexible JSON column fits
better than one table column per possible argument.

**What is a foreign key?** A column that must point at a real row in
another table. `policies.agent_name` → `agents.name`. Postgres **refuses** a
rule for an agent that doesn't exist. `ON DELETE CASCADE` means deleting
an agent also deletes its rules, so no orphan rules are left pointing at
nothing.

### 4.2 What was built, step by step

1. **`app/policy.py`**: the engine. A **pure function** (no database, no
   HTTP inside it):
   ```
   decide(agent, tool, arguments, rules) -> Decision(outcome, reason)
   ```
   - **Why pure?** It's tested in milliseconds without Postgres, and it's
     easy to reason about: the same inputs always give the same answer.
2. Rule shapes as **Pydantic models**: `PolicyRule` and `ArgumentRule`, both
   with `extra="forbid"`. A typo like `max_lenght` is **rejected**, not
   silently ignored, because an ignored limit would be a hole.
3. **My function `check_argument`** (see 4.3).
4. **I fixed** a crash: a broken regex raised `re.error`, which Pydantic
   doesn't convert to a 422. Catching it and raising `ValueError` makes it
   a clean validation error.
5. **`policies` table** + migration `0a477ad1d761`.
6. **Admin endpoints**: `POST /policies`, `GET /policies`, `DELETE /policies/{id}`.
7. **`/tool-calls` checks policy before forwarding.** If denied, it returns
   403 with the reason, and nothing is sent to the tool.
8. **Tests: 187.**

### 4.3 My function: `check_argument`

```python
def check_argument(value: Any, rule: ArgumentRule) -> bool:
    # 1. Type check
    if rule.type == "string":
        if not isinstance(value, str):
            return False
    elif rule.type == "integer":
        if not isinstance(value, int) or isinstance(value, bool):
            return False
    # 2. Allowed values
    if rule.allowed_values is not None:
        if value not in rule.allowed_values:
            return False
    # 3. String limits
    if rule.type == "string":
        if rule.max_length is not None and len(value) > rule.max_length:
            return False
        if rule.pattern is not None and re.fullmatch(rule.pattern, value) is None:
            return False
    # 4. Integer limits
    elif rule.type == "integer":
        if rule.min_value is not None and value < rule.min_value:
            return False
        if rule.max_value is not None and value > rule.max_value:
            return False
    return True
```

Why the **type check comes first**: every later check assumes the type.
`len(5)` would crash, and `"abc" < 10` would crash. By returning early we
never run a check on the wrong type.

### 4.4 How a reason is chosen

The reason names the **argument**, never its **value**:
`"argument 'order_id' has a value that is not allowed"`. The value might
be personal data (an email, a card number), and reasons end up in logs.

### 4.5 Fail closed, in code

```python
def decide(...):
    try:
        return _decide(...)
    except Exception:                       # deliberately broad
        return Decision(DENY, "policy check failed")
```
And in `main.py`, loading rules from the database is also wrapped: a row
that was damaged by hand fails `PolicyRule(...)` validation and becomes a
deny. A test even **forces** the engine to crash on purpose and checks the
answer is deny.

### 4.6 Decisions and alternatives

| Chose | Instead of | Why |
|---|---|---|
| rules in Postgres | a YAML file | the dashboard will edit them; no new dependency |
| exact names | wildcards (`*`) | one careless `*` would allow every agent |
| rules re-validated on every call | trust the database | a hand-edited row can't sneak past |
| reasons name the argument | reasons show the value | values may be personal data |

---

## 5. Phase 6: human approval

**Done when:** an approved call runs only once. ✅
(Ten parallel "approve" clicks in a test → one 200, nine 409, the tool ran
once. In the live demo, five clicks gave `[409, 409, 409, 200, 409]`, and
the fake tool's own counter rose by exactly 1.)

### 5.1 The basics

**Why approval at all?** Some calls are fine in shape but too risky to run
alone. Refunding 50 is routine; refunding 50,000 should need a person.
Like a shop where a cashier can give small refunds, but big ones need the
manager's signature.

**A new rule effect: `require_approval`.** Rules now have three effects,
and the **most careful one wins**:

```
deny  >  require_approval  >  allow  >  (nothing matched: deny by default)
```

Example: refunds of 1-100 are allowed; refunds of 101 and up need a human.

| Agent sends | Verdict | Why |
|---|---|---|
| `{"amount": 50}` | ALLOW | the allow rule matches |
| `{"amount": 500}` | NEEDS_APPROVAL | the approval rule matches |
| `{"amount": -5}` | DENY | no rule accepts −5 |
| `{"amount": 500, "note": "hi"}` | DENY | `note` isn't listed: unknown argument |

**Why does approval beat allow when both match?** Rules are written by
people, and people make overlapping mistakes. If allow came first, one
overly broad allow rule would **silently skip** every approval rule for
that tool, and the risky call would run with no human. With approval
first, the same mistake just costs someone a click. The mistake fails
toward safety.

**Three answers instead of yes/no: the `Outcome` enum.**
Before, `Decision` had `allowed: bool`. We could have added a second bool,
`needs_approval`. But then `allowed=True, needs_approval=True` could exist,
and that means nothing. An **enum** holds exactly one of
`ALLOW / DENY / NEEDS_APPROVAL`, so the nonsense combination **can't be
represented at all**. (`.allowed` still exists as a shortcut: true only for
ALLOW.)

**HTTP 202 Accepted.** "I received your request, but it isn't done yet."
Like a dry cleaner's ticket: they took your suit, here's a number, come
back later.
- **200** would make the agent think the refund **already happened**. It
  might tell the customer "refunded!" when nothing moved.
- **403** would make the agent think it's **forbidden** and give up,
  although the request is legal and waiting.
- **The status code decides what the agent does next**, so it must be honest.

**Polling.** The agent asks `GET /approvals/{id}` from time to time: "is it
done yet?" Like refreshing a parcel-tracking page.

**State machine.** A request is always in **exactly one** state, and only
certain moves are allowed, like a parcel: *ordered → shipped → delivered*.
It can never go from *delivered* back to *ordered*.

```
pending --approve--> approved --run ok--> executed
   |                         \--run err-> failed
   |--reject--> rejected
   \--timeout-> expired

rejected, expired, executed, failed are FINAL: nothing can leave them.
```

**Race condition.** Two people book the **last cinema seat** at the same
moment:
```
Person A: is seat 7 free?  -> yes
Person B: is seat 7 free?  -> yes        (A hasn't saved yet!)
Person A: book seat 7
Person B: book seat 7                    -> sold twice
```
The problem is the **gap** between *checking* and *changing*. With
approvals, two admins clicking "Approve" (or one double-click) would run
the refund **twice**.

**The fix: check and change in ONE step (an atomic update).**
```sql
UPDATE approvals SET status = 'approved'
WHERE id = 7 AND status = 'pending';
```
Postgres **locks the row** while it updates it. The second request has to
**wait**. When it continues, it re-checks `status = 'pending'`, finds
`'approved'`, and changes **0 rows**. Postgres tells us how many rows
changed (`rowcount`): 1 means "I won, run the tool"; 0 means "someone else
won, answer 409".

**Idempotency.** Doing something twice has the same effect as doing it
once. A **lift button**: pressing it five times doesn't call five lifts.
Our "approve" is safe to repeat: the second one gets 409, and the tool
isn't called again.

**At most once vs at least once.** When the tool fails after approval,
should we retry?
- **Retry (at least once):** maybe the tool **did** refund and only the
  reply got lost. A retry refunds **twice**.
- **No retry (at most once):** worst case, the refund didn't happen, and a
  human sees `failed` and decides.

For money and email, "maybe not at all" is better than "maybe twice". So
we **don't retry**.

**Check again at run time.** Approval may come an hour after the request.
Meanwhile the admin might have switched the agent off, disabled the tool,
or added a deny rule. A "yes" was given for the world **as it was**, so
just before running, we check agent, tool and policy **again**.

**Expiry.** A request nobody looked at shouldn't stay approvable forever
(someone might approve a stale request by accident weeks later). Pending
requests expire after **1 hour**.

### 5.2 What was built, step by step

1. **Engine** (`app/policy.py`): `Effect.REQUIRE_APPROVAL`, the `Outcome`
   enum, and the new order deny > approval > allow. 7 new tests.
2. **`app/approvals.py`**: `ApprovalStatus` (6 statuses),
   `ALLOWED_TRANSITIONS` (the legal moves, written as **data**: a dict),
   and `APPROVAL_LIFETIME = 1 hour`.
3. **My function `can_transition`** (see 5.3).
4. **`approvals` table** + migration `ae423cebb45c`, with a **CHECK
   constraint**: Postgres itself refuses any status outside the 6, even if
   our Python has a bug. That's defence in depth.
5. **Endpoints** (see 5.4).
6. **Fake refund tool** `POST /refund` in `fake_tools/orders.py`, with a
   counter of refunds actually done.
7. **`scripts/demo_approval.py`**: the live demo.
8. **Tests: 230.** That includes the concurrency test, and a check that it
   **can fail**: with the `status = current` condition removed, all 10
   clicks got 200 and the tool ran 10 times.

### 5.3 My function: `can_transition`

```python
def can_transition(current: ApprovalStatus, new: ApprovalStatus) -> bool:
    try:
        current_status = ApprovalStatus(current)
        new_status = ApprovalStatus(new)
    except (ValueError, TypeError):
        return False
    return new_status in ALLOWED_TRANSITIONS[current_status]
```

- `ApprovalStatus("pending")` turns a string into the enum.
  `ApprovalStatus("banana")` raises `ValueError`, and we return `False`.
  That's fail closed: an exception goes to whoever happens to catch it,
  but `False` always means a safe "no move".
- Same-state moves (`pending → pending`) return `False` **without extra
  code**, because no status lists itself in the map.
- **Open:** the type hints should say `str`, because the database passes
  plain strings.

### 5.4 The approval endpoints

| Endpoint | Who | Does |
|---|---|---|
| `POST /tool-calls` | agent | if the verdict is NEEDS_APPROVAL: save a pending row, reply **202** + `approval_id` |
| `GET /approvals?status=pending` | admin | the waiting list |
| `POST /approvals/{id}/approve` | admin | pending → approved, re-check, run once, → executed / failed |
| `POST /approvals/{id}/reject` | admin | pending → rejected; it never runs |
| `GET /approvals/{id}` | agent | its **own** request only; someone else's → **404** |

**Why 404, not 403, for another agent's approval?** A 403 says "this
exists, but it isn't yours", which confirms approval #7 exists. A 404
reveals nothing.

### 5.5 The heart of the phase: `_move()`

```python
def _move(session, approval_id, current, new, conditions=None, **values) -> bool:
    if not can_transition(current, new):        # my function guards every move
        return False
    statement = (
        update(Approval)
        .where(Approval.id == approval_id, Approval.status == current, *(conditions or []))
        .values(status=new, **values)
    )
    result = session.execute(statement)
    session.commit()
    return result.rowcount == 1                  # 1 = I won, 0 = I did not
```

And `approve` uses it like this:
```
1. _expire_overdue()            mark old pending rows as expired
2. _move(pending -> approved,   also: expires_at > now, so it can't expire in between
         decided_at = now)
   lost?  -> 404 (no such id) or 409 ("approval is executed, not pending")
3. _tool_if_still_allowed()     agent active? tool active? policy not DENY?
   no?    -> _move(approved -> failed, error="call is no longer allowed")
4. forward_call()
   error? -> _move(approved -> failed, error=...)       NO retry
   ok?    -> _move(approved -> executed, result=...)
```

### 5.6 Decisions and alternatives

| Chose | Instead of | Why |
|---|---|---|
| approve **runs** the call | agent calls a separate `/execute` | simpler for the agent; one race to guard, not two |
| conditional `UPDATE` | `SELECT ... FOR UPDATE` (lock, check in Python, update) | both are correct; one statement leaves less to get wrong |
| CHECK constraint | Postgres `ENUM` type | adding a status later is an easy migration |
| second approve → 409 | return the stored result again | the admin learns someone else already decided |
| lazy expiry (on read) | a background job | no extra moving parts |
| enum `Outcome` | two booleans | impossible combinations can't exist |

---

## 6. Tracing one request through the whole system

`POST /tool-calls` with header `Authorization: Bearer ag_...` and body
`{"tool": "refund", "arguments": {"order_id": "A101", "amount": 500}}`:

```
 1. uvicorn            receives the request on 127.0.0.1:8000
 2. Router             POST + /tool-calls -> create_tool_call          (404 / 405 if not)
 3. Dependencies       run BEFORE the body is checked:
    get_current_agent    parse_bearer_token -> None?               -> 401
                         starts with "ag_"? hash it, find key_hash
                         else: read JWT (signature, HS256, expiry)
                         unknown?                                   -> 401
                         is_active False?                           -> 403
    get_session          opens a database session
    get_http_client      opens an httpx client (5 s timeout, no redirects)
 4. Pydantic           ToolCallRequest: extra="forbid", valid tool name   -> 422
 5. Tool check         registered? active? has a url?                -> 403 "tool not allowed"
 6. check_policy       load rules for (agent, tool) -> PolicyRule objects
                       decide(): deny > require_approval > allow > deny by default
                       any error                                    -> DENY
 7a. DENY              -> 403 + reason (tool NOT called)
 7b. NEEDS_APPROVAL    -> INSERT approvals row (pending, expires in 1 h)
                       -> 202 {"status": "pending_approval", "approval_id": 1, ...}
 7c. ALLOW             -> forward_call(): POST tool.url with the arguments
                          timeout -> 504; unreachable / error / not JSON -> 502
                       -> 200 {"status": "ok", "agent_id": ..., "result": {...}}
 8. finally            session closed, httpx client closed
```

And for 7b, later:
```
 9. Admin  GET  /approvals?status=pending      sees request 1
10. Admin  POST /approvals/1/approve           UPDATE ... WHERE status='pending' -> 1 row (won)
                                               re-check agent, tool, policy
                                               forward_call -> executed + result
11. Agent  GET  /approvals/1                   {"status": "executed", "result": {...}}
```

---

## 7. Every endpoint and status code

### Endpoints

| Method + path | Who | Phase |
|---|---|---|
| `GET /`, `GET /health` | anyone | 0 |
| `POST /token` | agent (API key only) | 4 |
| `POST /tool-calls` | agent (key or JWT) | 1, 3-6 |
| `POST /agents`, `GET /agents` | admin | 2, 4 |
| `POST /tools`, `GET /tools` | admin | 2, 3 |
| `POST /agents/{name}/activate`, `POST /tools/{name}/activate` | admin | 3 |
| `POST /policies`, `GET /policies`, `DELETE /policies/{id}` | admin | 5 |
| `GET /approvals`, `POST /approvals/{id}/approve`, `POST /approvals/{id}/reject` | admin | 6 |
| `GET /approvals/{id}` | agent (own only) | 6 |

### Status codes

| Code | Meaning | Our example |
|---|---|---|
| 200 | OK | tool call ran, approval decided |
| 201 | Created | agent, tool or policy registered |
| **202** | Accepted, not done yet | call waiting for a human |
| 204 | No content | policy deleted |
| **401** | Who are you? | no key, made-up key, expired JWT, agent key on an admin endpoint |
| **403** | You may not | agent switched off, tool not allowed, policy denied |
| 404 | Not found | unknown agent/tool/policy/approval, or someone else's approval |
| 405 | Wrong method | `GET /tool-calls` |
| **409** | Conflict | duplicate name, tool without url, approval no longer pending |
| 422 | Bad body | unknown field, bad name, bad rule, `?status=banana` |
| **502** | Tool failed | unreachable, error reply, not JSON |
| **504** | Tool too slow | more than 5 seconds |

---

## 8. The database now

```
agents                         tools
------                         -----
id            PK               id            PK
name          UNIQUE  <---+    name          UNIQUE  <---+
key_hash      UNIQUE      |    description               |
is_active     (false)     |    url           ('' = none) |
created_at                |    is_active     (false)     |
                          |    created_at                |
                          |                              |
policies                  |    approvals                 |
--------                  |    ---------                 |
id            PK          |    id            PK          |
agent_name    FK ---------+    agent_name    FK ---------+--> agents.name
tool_name     FK ------------> tool_name     FK ------------> tools.name
effect        allow/deny/require_approval    arguments     JSONB (exactly as sent)
arguments     JSONB            status        CHECK (6 values), indexed
created_at                     result        JSONB
                               error
                               created_at, expires_at, decided_at
```

All foreign keys use `ON DELETE CASCADE`.

### Migrations, in order

| Revision | What it did | Phase |
|---|---|---|
| `96bea3838874` | create agents and tools | 2 |
| `ca5e9dbb1bd2` | add `tools.url` | 3 |
| `2fef59834d95` | add `agents.key_hash` (named unique) | 4 |
| `0a477ad1d761` | create policies | 5 |
| `ae423cebb45c` | create approvals | 6 |

Each migration was tested **upgrade → downgrade → upgrade**, because a
downgrade that was never run is a downgrade that probably doesn't work.

---

## 9. Every file added or changed

| File | Purpose | Phase |
|---|---|---|
| `fake_tools/orders.py` | fake tool app: `/lookup_order`, `/refund` (fake data only) | 3, 6 |
| `app/forwarder.py` | send a call to a tool; `ForwardError` 502/504 | 3 |
| `app/validation.py` | + `is_safe_tool_url` (**mine**) | 3 |
| `app/auth.py` | make and hash API keys; `parse_bearer_token` (**mine**) | 4 |
| `app/tokens.py` | create and read JWTs | 4 |
| `app/config.py` | + `admin_api_key`, `jwt_secret` (no defaults) | 4 |
| `app/policy.py` | the policy engine; `check_argument` (**mine**) | 5, 6 |
| `app/approvals.py` | approval state machine; `can_transition` (**mine**) | 6 |
| `app/models.py` | + `url`, `key_hash`, `Policy`, `Approval` | 3-6 |
| `app/schemas.py` | + `AgentCreated`, `TokenResponse`, `PolicyRead`, `ApprovalPending`, `ApprovalRead` | 4-6 |
| `app/main.py` | all endpoints and the wiring between the pieces | 3-6 |
| `scripts/demo_agent.py` | demo: forwarding, auth and policy | 3-5 |
| `scripts/demo_approval.py` | demo: approval and run-once | 6 |
| `migrations/versions/*` | 4 new migrations | 3-6 |
| `tests/test_forwarding.py` | forwarding with `MockTransport` | 3 |
| `tests/test_tool_url.py` | `is_safe_tool_url` | 3 |
| `tests/test_api_keys.py`, `test_bearer.py`, `test_tokens.py`, `test_admin.py` | auth | 4 |
| `tests/test_policy.py`, `test_policies_api.py` | engine and policy endpoints | 5, 6 |
| `tests/test_approvals.py`, `test_approval_flow.py` | state machine and workflow | 6 |
| `docs/phase-3.md` … `phase-6.md` | per-phase notes | 3-6 |

**The pattern in the design:** `forwarder.py`, `policy.py` and
`approvals.py` know **nothing** about HTTP or the database. `main.py` is
the only place that connects them. Small pure pieces are easy to test and
easy to swap.

---

## 10. Commands cheat sheet

```powershell
# Docker Desktop is NOT in C:\Program Files on this machine:
Start-Process "$env:LOCALAPPDATA\Programs\DockerDesktop\Docker Desktop.exe"
docker compose up -d                       # start Postgres
docker ps                                  # agentguard-db-1 should be "Up"

# Run everything for a demo (three terminals, venv active)
uvicorn fake_tools.orders:app --port 8001  # 1: the fake tool
uvicorn app.main:app --port 8000           # 2: AgentGuard
python scripts/demo_agent.py               # 3: forwarding, auth, policy demo
python scripts/demo_approval.py            # 3: approval demo

# Tests
pytest -q                                  # all 230
pytest tests/test_approval_flow.py -v      # one file, one line per test
pytest -k parallel                         # only tests whose name contains "parallel"

# Migrations
alembic revision --autogenerate -m "msg"   # write a migration, then READ it
alembic upgrade head                       # apply
alembic downgrade -1                       # undo the last one (test it!)

# Try the API by hand
# open http://127.0.0.1:8000/docs, click "Authorize", paste the admin key
```

**If tests hang or show ERROR (not FAILED):** Docker Desktop is off, so
Postgres is off. ERROR means the test's setup failed; FAILED means an
`assert` was wrong.

---

## 11. Security ideas so far, and their limits

| Defence | Where | What it stops | What it does NOT stop |
|---|---|---|---|
| Agent only talks to AgentGuard | design | unchecked tool calls, if agents obey | tools are still reachable directly on localhost |
| Host allowlist for tool URLs | `is_safe_tool_url` | SSRF to cloud metadata or other machines | any **port** on localhost (Postgres, AgentGuard itself) |
| No redirects | `forwarder.py` | sneaking around the URL check | a tool that's malicious itself |
| 5 s timeout | `forwarder.py` | a hung tool freezing the guard | many slow calls at once (Phase 8) |
| Error bodies hidden | `forwarder.py` | leaking stack traces and paths | |
| Random 256-bit API keys | `auth.py` | guessing | a stolen key: whoever holds it **is** the agent |
| Only hashes stored | `models.py` | a leaked database giving working keys | |
| Admin key, `compare_digest` | `require_admin` | agents making themselves agents and rules; timing attacks | a leaked admin key = full control; no per-admin identity |
| 15-minute JWT, HS256 only | `tokens.py` | long-lived stolen tokens; `alg: none` | a leaked `JWT_SECRET` forges any token |
| `is_active` checked every call | `get_current_agent` | a switched-off agent's tokens | |
| Deny by default, deny overrides | `policy.py` | calls nobody allowed | badly written rules (allow any string) |
| Argument rules | `check_argument` | wrong types, extra arguments, bad shapes | **meaning**: `A101` has the right shape even if it's someone else's order |
| Fail closed | `decide`, `check_policy` | crashes or damaged rules letting calls through | |
| Human approval | Phase 6 | risky calls running without a person | a human who clicks "yes" without reading (**approval fatigue**) |
| Atomic `UPDATE` | `_move` | double execution from double clicks or races | a crash **during** the tool call leaves the row stuck in `approved` |
| Re-check at run time | `_tool_if_still_allowed` | running a call that was made illegal while waiting | |
| CHECK constraint | `models.py` | an invalid status, even from buggy code | |

**Biggest open holes now:**
- **No record of who did what.** No audit log, so if something goes wrong
  we can't prove what happened. (Phase 7)
- **No limit on how many calls an agent makes.** An allowed agent could
  flood a tool. (Phase 8)
- **No HTTPS yet.** Keys and tokens travel in plain text on the network.
- **Tools are reachable directly.** Nothing forces traffic through the guard yet.

---

## 12. Ideas that repeat in every phase

If you remember only this section, you can still explain the whole project.

| Idea | Simple version | Where we used it |
|---|---|---|
| **Deny by default** | not on the list = no | unknown agent (401), unknown tool (403), no rule (403), unknown argument (403), unknown status (`False`), illegal state move |
| **Fail closed** | if anything breaks, say no | bad URL → `False`, bad header → `None`, engine crash → DENY, bad status → `False` |
| **Defence in depth** | two independent locks | tool checks its own arguments too; `UNIQUE` / foreign key / CHECK in Postgres as well as Python checks |
| **Let the database guarantee it** | the database sees everyone at once; Python doesn't | `UNIQUE` (Phase 2), the conditional `UPDATE` (Phase 6) |
| **One source of truth** | don't keep the same fact in two places | identity from the key only; the state machine map in one dict |
| **Reveal as little as possible** | answers that don't help attackers | same 403 for unknown and inactive tools; 404 for others' approvals; reasons without values; no tool error bodies; keys shown once |
| **Pure core, thin wiring** | logic files know nothing about HTTP or the DB | `forwarder.py`, `policy.py`, `approvals.py`; `main.py` connects them |
| **Prove the test can fail** | a test that always passes proves nothing | removing `status = current` made the concurrency test fail |

---

## 13. Problems met and what they taught

| Problem | Cause | Lesson |
|---|---|---|
| Tests hang or show ERROR, several times | Docker Desktop not running | ERROR = setup failed, FAILED = assert wrong; check `docker ps` first |
| Docker Desktop not found at `C:\Program Files` | installed per user, under `%LOCALAPPDATA%` | check where a program really is (`Get-Command docker`) |
| Alembic made an unnamed unique constraint | autogenerate default | upgrade worked but downgrade would crash; name constraints and test downgrade |
| Heredoc edits broke the demo script | `\n` turned into real line breaks | check edited files run, not just that they were written |
| Demo printed part of an API key | debug convenience | never log **any** part of a secret |
| `re.error` crashed instead of 422 | Pydantic only converts `ValueError` / `AssertionError` | convert other exceptions inside validators |
| Demo's "not found" call got 403 | the new rule blocked `ZZZ` before the tool saw it | tests and demos must change when rules tighten |
| Mixed up `extra="forbid"` and `check_arguments` | similar ideas, different places | `extra="forbid"` checks the **rules** an admin writes; `check_arguments` checks the **calls** an agent sends |

---

## 14. Honest status: scores and open items

### Quiz results

| Phase | Result | Weak spot |
|---|---|---|
| 3 | 5 right, 3 half right | the request path, the error body, SSRF limits |
| 4 | 5 right, 3 half right | key lifecycle, why no `compare_digest` for agent keys, fail closed |
| 5 | 2 right, 1 mostly, 5 half right | gave the WHAT, not the WHY |
| 6 | 3 right, 4 mostly, 1 half right | 202 vs 200/403 (no WHY); the row lock as the reason the others see 0 rows |

**Trend:** answers improved from Phase 5 to Phase 6. The habit to keep
building: **always add "because..."**.

### Open items
- `can_transition` type hints should be `str`; add a docstring.
- `is_safe_tool_url` allows any port on localhost. Fix: allowlist host **and** port.
- A tool's normal 404 ("order not found") becomes a 502. Should 4xx pass through?
- Tool replies have no size limit.
- Tools are reachable directly; they need a private Docker network.
- An approval stuck in `approved` after a crash: who notices?
- Which human approved? Needs per-admin identities (Phase 7).
- From checkpoint 1: `/health` docstring is still `"""."""`.
- "My notes" sections in `docs/phase-3.md` to `phase-6.md` are empty.

---

## 15. Interview questions to practise

Answer out loud **first**, then check section 17 at the very end.
Every answer should include a **"because"**.

**Phase 3: forwarding**

1. What is a proxy, and why does AgentGuard need to be one?

2. Why a timeout? What happens without one?

3. 502 vs 504?

4. What is SSRF? How does AgentGuard reduce it, and what's still open?

5. Why must `except TimeoutException` come before `except RequestError`?

6. Why does a blocked-call test check that the tool got zero requests, not only the 403?

**Phase 4: authentication**

7. Authentication vs authorization? Which status codes?

8. Why store only the hash of an API key? Why doesn't a stolen hash work as a key?

9. Why is SHA-256 fine for API keys but not for passwords?

10. Why `secrets` and not `random`?

11. What is a timing attack? Why `compare_digest` for the admin key but not for agent keys?

12. What's inside a JWT? Can anyone read it? Can anyone make one?

13. What is the `alg: none` attack and how is it blocked?

14. Why can't `POST /token` accept a JWT?

15. Why was `agent_id` removed from the request body?

16. A stranger sends a broken body with no key. 401 or 422? Why?

**Phase 5: policy**

17. Explain deny by default, deny overrides allow, and fail closed.

18. Why `re.fullmatch` and not `re.match`?

19. Why exclude `bool` in the integer check?

20. Why is the engine a pure function with no database code?

21. Why does a reason name the argument but not its value?

22. What can't argument rules check?

**Phase 6: approval**

23. Why does require_approval beat allow?

24. Why 202 and not 200 or 403 for a parked call?

25. What is a race condition? Give the approval example.

26. How does the conditional UPDATE prevent double execution? What does Postgres do?

27. Why not retry a tool call that failed after approval?

28. Why re-check the policy when the admin approves?

29. Why a CHECK constraint when Python already checks statuses?

30. Why 404, not 403, for another agent's approval?

31. Name two limits of the approval system.

**Whole system**

32. Trace a refund of 500 from the agent to "executed".

33. What can an attacker still do against AgentGuard today?

---

## 16. What comes next

**Phase 7: audit log.** Every decision (allowed, blocked, approved,
rejected) gets written to a log that **can't be secretly changed**. The
trick is **hash chaining**: each log entry includes the hash of the entry
before it, like a chain where every link is welded to the previous one.
Change one old entry and every link after it breaks, so tampering is
detected. This also answers the open question "which human approved?".

Before starting:
1. Fix the `can_transition` type hints and commit Phase 6.
2. Fill in "My notes" in `docs/phase-3.md` to `phase-6.md`.
3. Answer questions 1-33 above out loud, before reading section 17.

---

## 17. Answers to the interview questions

Read these only after answering out loud.

**1.** A middleman that receives requests and passes them on. Because every call
passes through one place, that place can check, block and record every
call. An agent talking to the tool directly would skip all checks.

**2.** Because a hung tool would keep our request and a worker thread busy
forever. Enough hung calls and AgentGuard stops answering anyone. With a
timeout, we give up after 5 s and answer 504.

**3.** Both mean the problem is behind the gateway. 502: the tool failed or
couldn't be reached (or sent an error or non-JSON). 504: the tool was too
slow. The difference tells the caller whether waiting or retrying later
might help.

**4.** Tricking a server into visiting an address the attacker chose, for example
the cloud metadata address that hands out secret keys. We allow only
http(s) on 127.0.0.1/localhost, parse URLs with `urlsplit` (not string
search), and refuse redirects. Still open: any port on localhost passes.

**5.** Python uses the first matching `except`, and a parent class matches its
children. `TimeoutException` is a child of `RequestError`, so with the
parent first, timeouts would become 502 instead of 504.

**6.** Because the 403 is only what the agent saw. The damage (a refund, an
email) happens at the tool. A bug could send the call AND return 403.

**7.** Authentication = who are you? (401). Authorization = may you do this?
(403). The passport vs the ticket for this flight.

**8.** So a leaked database gives no working keys. Because a hash is one-way, and
we hash whatever arrives: a stolen hash sent as a key gets hashed again
and matches nothing.

**9.** Because API keys are 256 random bits, there's nothing to guess, so speed
doesn't help an attacker. Passwords are short and guessable; a fast hash
lets attackers try billions of guesses a second, so passwords need slow
hashes like bcrypt or Argon2.

**10.** Because `random` is predictable: after seeing enough outputs, the next ones
can be calculated. `secrets` uses the operating system's secure source.

**11.** `==` stops at the first different character, so response time leaks how
much of a guess was right. `compare_digest` always takes the same time.
The admin key is compared in Python as a plain secret, so it needs it.
Agent keys are compared as hashes inside Postgres; the attacker can't
steer the hash character by character, so timing reveals nothing useful.

**12.** header.payload.signature. Header and payload are base64, so anyone can
read them (never put secrets inside). Only someone with `JWT_SECRET` can
make a valid signature; changing one character breaks it.

**13.** A forged token whose header says it needs no signature. Blocked because we
pass `algorithms=["HS256"]` when decoding, so only HS256 is accepted.

**14.** Because a stolen token could then be swapped for a fresh one every 15
minutes forever, so it would never expire. Only the API key can get a new token.

**15.** Because anyone can type any name. Identity must come from something only
the agent has (its key). One source of truth: nothing to compare, nothing
to get out of step.

**16.** 401, because dependencies (authentication) run before the body is
validated. Strangers learn nothing about the body format.

**17.** No matching allow rule → blocked (a guest list, because we can't list every
bad thing). One matching deny rule blocks whatever the allow rules say, in
any order. Any error while deciding → blocked, because an error is not a
reason to open the door.

**18.** `re.match` only checks the start: `[0-9]+` matches `"123abc"`.
`re.fullmatch` checks the whole value.

**19.** Because in Python `True` is an `int`, so `{"amount": true}` would pass as
the integer 1.

**20.** Because it can be tested in milliseconds without Postgres, the same inputs
always give the same answer, and the storage can change without touching
the logic.

**21.** Because values can be personal data (emails, card numbers), and reasons
end up in replies and logs.

**22.** Meaning. `order_id="A101"` has the right shape even if the order belongs
to another customer. That needs the tool's data. Rules are also only as
good as the admin who writes them.

**23.** Because humans write overlapping rules by mistake. If allow came first,
one broad allow rule would silently skip every approval rule, and risky
calls would run with no human. Approval first means the mistake fails
toward safety: a human gets an extra click.

**24.** Because the status code decides what the agent does next. 200 would make
it believe the refund happened; 403 would make it give up on a legal
request. 202 honestly says "received, not done yet, come back later".

**25.** Two requests check and then change the same thing, and the gap between
check and change lets both pass. Two admins both read "pending", both run
the tool, and the refund happens twice.

**26.** `UPDATE ... WHERE id=? AND status='pending'` checks and changes in one
statement. Postgres locks the row during the update, so the second
request waits. After the first commits, it re-checks the WHERE, finds
'approved', and changes 0 rows. `rowcount` 1 = won and runs the tool;
0 = 409.

**27.** Because the tool may have done the work and only the reply was lost. A
retry could refund twice. At most once: a human sees `failed` and decides.

**28.** Because time has passed. The agent or tool may have been switched off, or
a deny rule added. A "yes" was given for the world as it was; a deny added
meanwhile must still win.

**29.** Defence in depth: a bug in Python (or someone editing the database by
hand) can't store an invalid status, because Postgres itself refuses it.

**30.** Because 403 confirms the approval exists. 404 reveals nothing about other
agents' requests.

**31.** Approval fatigue (humans click yes without reading); a crash during the
tool call leaves the row stuck in `approved`; one shared admin key means
we can't tell which human approved; the approver sees only arguments, not
context.

**32.** Bearer header → `parse_bearer_token` → hash → agent found and active →
body validated → tool active with url → rules loaded → `decide` says
NEEDS_APPROVAL → approval row saved as pending → 202 + id. Admin lists
pending → approve → atomic pending→approved → re-check agent, tool,
policy → `forward_call` → approved→executed with result. Agent polls
`GET /approvals/{id}` and sees executed.

**33.** Use a stolen key (whoever holds it is the agent); sniff keys over plain
HTTP; flood allowed calls (no rate limit); reach tools directly on
localhost; register a tool on any localhost port if they have the admin
key; and nothing records what they did (no audit log).

## My notes
(Your own summary of checkpoint 2.)
