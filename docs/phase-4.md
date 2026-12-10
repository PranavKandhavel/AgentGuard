# Phase 4: Agent authentication

**Done when:** unknown agents are rejected. ✅ (a made-up key, a forged or
expired JWT, and a stranger trying to register itself all get 401; the demo
agent's real key and its JWT both work)

## What was built
- `app/auth.py`: `generate_api_key` (`ag_` + 32 random bytes from `secrets`),
  `hash_api_key` (SHA-256), and `parse_bearer_token`, **written by me**.
- `agents.key_hash` column + migration `2fef59834d95` (named unique
  constraint `uq_agents_key_hash`). Only the hash is stored.
- `POST /agents` returns the plain API key once (`AgentCreated`); `GET /agents`
  never shows a key.
- `get_current_agent`: finds the caller from an API key OR a JWT.
  401 = unknown caller, 403 = known but inactive.
- `agent_id` removed from the `/tool-calls` body: identity comes only from
  the credential.
- `require_admin`: `ADMIN_API_KEY` from `.env` protects registering, listing
  and activating agents and tools. Compared with `hmac.compare_digest`.
- `app/tokens.py` + `POST /token`: swap an API key for a 15-minute JWT
  (PyJWT, HS256, `JWT_SECRET` from `.env`).
- Tests: 138 passing.

## Key concepts
- **Authentication vs authorization**: 401 = who are you? 403 = you may not.
- **API key**: a long random secret that identifies an agent. Whoever holds
  it IS the agent.
- **`secrets` vs `random`**: `random` is predictable; `secrets` uses the
  operating system's secure source.
- **Hashing**: one-way fingerprint. Store the hash, hash what arrives,
  compare. A leaked database gives no working keys; a stolen hash used as a
  key fails, because it gets hashed again.
- **Fast vs slow hash**: SHA-256 is fine for 256-bit random keys (nothing to
  guess). Human passwords are weak, so they need slow hashes (bcrypt, Argon2).
- **Bearer header**: `Authorization: Bearer <credential>`. 401 replies carry
  `WWW-Authenticate: Bearer`.
- **Timing attacks**: `==` stops at the first different character;
  `hmac.compare_digest` always takes the same time. Needed where Python
  compares plain secrets (admin key), not where Postgres compares hashes.
- **Dependencies run before body validation**: a stranger with a bad body
  gets 401, not 422, and learns nothing about the format.
- **JWT**: `header.payload.signature`. Anyone can READ it (base64, not
  encryption); only the secret holder can MAKE one. Contains `sub`, `iat`, `exp`.
- **`alg: none` attack**: a token claiming it needs no signature. Blocked by
  passing `algorithms=["HS256"]` when decoding.
- **Required secrets with no default**: the app refuses to start rather than
  run unprotected.

## Decisions
- SHA-256, not bcrypt, for API keys: keys are random, and a deterministic
  hash allows lookup by hash in one query.
- `agent_id` removed from the body instead of checked against the key: the
  credential is the single source of truth.
- Inactive agent with a real key -> 403 (not 401): they already know who
  they are, so no information leaks.
- One admin key in `.env` instead of admin users: enough until the dashboard.
- PyJWT instead of hand-written tokens: signature and expiry checks are easy
  to get wrong.
- `POST /token` accepts only API keys, never a JWT: otherwise a stolen token
  could be refreshed forever.
- `is_active` is checked on every call, even with a valid JWT: switching an
  agent off stops its tokens at once.
- Credentials starting with `ag_` are treated as API keys, anything else as
  a JWT.
- Tests swap `get_settings` for fake secrets; the real `.env` values never
  appear in test code.

## Limits
- Whoever holds a key or token IS the agent. Keys and tokens travel in
  plain text over HTTP; production needs HTTPS.
- No key rotation or revocation yet, other than switching the agent off.
- One shared admin key; if it leaks, the attacker is a full admin until it is
  changed and the app restarted. No record of which admin did what (Phase 7).
- Anyone with `JWT_SECRET` can forge a token for any agent.
- A JWT cannot be cancelled on its own before it expires (switching the
  whole agent off does stop it).
- Earlier limits still open: tool urls allow any localhost port; tools are
  reachable directly; tool 404 becomes 502; no size limit on tool replies.

## Problems met
- An Alembic draft created a unique constraint with no name: upgrade worked,
  downgrade would have crashed. Named it and tested upgrade/downgrade/upgrade.
- Heredoc edits turned `\n` into real line breaks and broke the demo script
  twice. Fixed with direct edits.
- The demo printed the first 10 characters of an agent key. Removed: never
  log any part of a secret.

## My notes

