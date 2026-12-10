# Phase 3: Forward one tool call

**Done when:** a demo agent calls through the guard. ✅ (`scripts/demo_agent.py`
got order A100 back through AgentGuard; a stranger and an unknown tool got 403;
with the tool stopped, the call got 502)

## What was built
- `fake_tools/orders.py`: a separate fake tool app on port 8001 with one
  tool, `lookup_order`. Fake data only. It rejects unknown arguments itself
  (defence in depth).
- `app/models.py` + migration `ca5e9dbb1bd2`: `tools.url` column. Existing
  rows got `''` (no address, cannot be called).
- `app/main.py`: `POST /agents/{name}/activate` and `POST /tools/{name}/activate`.
  Unknown name -> 404. A tool with no url cannot be activated -> 409.
- `app/validation.py`: `is_safe_tool_url`, **written by me**. Used by
  `ToolCreate`, so an unsafe url is rejected (422) at registration.
- `app/forwarder.py`: `forward_call` sends the arguments to the tool with
  httpx, 5 second timeout, no redirects. `ForwardError` carries 502 or 504.
- `app/main.py`: `POST /tool-calls` now checks agent, then tool, then
  forwards. Unknown or inactive -> 403 and nothing is sent to the tool.
- `scripts/demo_agent.py`: a pretend agent that only talks to AgentGuard.
- Tests: 78 passing (12 forwarding tests use `httpx.MockTransport`).

## Key concepts
- **Proxy / gateway**: a middleman. The agent talks only to AgentGuard,
  which decides whether to pass the call on and relays the answer back.
- **Timeout**: without one, a hung tool hangs AgentGuard too.
- **502 vs 504**: 502 Bad Gateway = the tool failed or could not be reached;
  504 Gateway Timeout = the tool was too slow.
- **Exception order**: Python runs the first matching `except`. A parent
  class matches its children, so the child (`TimeoutException`) must come
  before the parent (`RequestError`).
- **SSRF** (Server-Side Request Forgery): tricking a server into requesting
  an address the attacker chooses, e.g. `169.254.169.254` (cloud secret keys).
- **Allowlist of hosts**: `is_safe_tool_url` accepts only http(s) on
  `127.0.0.1` or `localhost`. Parse the url with `urlsplit`; never inspect it
  as a plain string (`http://localhost@evil.com/` really goes to evil.com).
- **Redirects bypass checks**: the url is checked once at registration;
  following a redirect would visit an unchecked address. So `follow_redirects=False`.
- **Do not leak upstream errors**: only the tool's status code is passed on,
  never its error body.
- **Path parameters**: `/agents/{name}/activate` gives the endpoint `name`.
- **Migrations add columns safely**: `server_default` gives existing rows a
  value for a new `NOT NULL` column.
- **Mocking the network**: `httpx.MockTransport` swaps the network for a
  Python function, so tests need no running tool and can fake timeouts.

## Decisions
- Tool url stored in the database (not in a config file): the registry from
  Phase 2 is the one place that knows about tools.
- Narrow `activate` endpoints instead of a general `PATCH`: one thing each,
  easier to secure and test.
- Sync `def` + `httpx.Client` instead of `async def` + `AsyncClient`: the
  database session is sync; mixing blocking calls into `async def` would
  freeze the server. Async is a later refactor if needed.
- Forwarder knows nothing about FastAPI or the database: easy to test and to
  replace (MCP in Phase 10).
- Same 403 message for unknown and inactive agents: do not reveal which
  names exist.
- Blocked tests check the tool received zero requests, not just the 403:
  a 403 shows what the agent saw; side effects happen at the tool.

## Limits
- `agent_id` is only claimed, not proven. Anyone can pretend to be
  `demo_agent` (Phase 4 fixes this).
- The activate and register endpoints have no login.
- The fake tool is still reachable directly on localhost; agents are not yet
  forced through the guard (needs a private Docker network).
- No limit on the size of the tool's reply.
- A tool's normal "not found" (404) becomes a 502, so the agent cannot tell
  "no such order" from "tool broken".
- `is_safe_tool_url` allows any port on localhost. A tool url like
  `http://127.0.0.1:8000/agents/x/activate` (AgentGuard itself) or
  `http://127.0.0.1:5432` (Postgres) passes. Localhost only is not the same as safe.
- `localhost` is resolved by name (hosts file); `127.0.0.1` is safer.

## Problems met
- 9 test errors: Docker Desktop was not running, so Postgres was down and
  each registry test waited for a connection timeout (131 s run). Fix: start
  Docker Desktop.

## My notes

