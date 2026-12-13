# Phase 10: MCP support

Done when: an MCP tool works through the guard. (Met: `scripts/demo_mcp.py`
run live on 2026-12-13. `search_notes` came back with its email masked;
a poisoned note was withheld (502); SQL injection and a bad argument were
blocked (403); an unregistered MCP tool was denied; `delete_note` waited
for approval, ran once, and a second approve got 409. Audit chain intact.
427 tests pass with the reference `content_to_text`.)

## Key concepts

- **MCP (Model Context Protocol)**: one shared format for "an AI app uses a
  tool", so every tool does not need custom glue code. Two roles:
  - the **client** (it wants tools)
  - the **server** (it offers tools)
- **JSON-RPC 2.0**: the message format. A request has an `id` and gets a
  reply with the same `id`; a notification has no `id` and gets no reply.
- **Lifecycle**:
  1. `initialize` (agree on a version)
  2. `notifications/initialized`
  3. `tools/list` (the server describes its tools, with a JSON Schema each)
  4. `tools/call`
- **Result shape**: `content` is a list of blocks (text, image, audio,
  resource...). `is_error: true` means "the tool ran and failed". That is
  a normal reply, not a crash.
- **Transport** is separate from the messages:
  - **stdio**: a child process, talking over stdin/stdout
  - **Streamable HTTP**: POSTs to a URL. We use this, because a URL fits
    our registry and the SSRF check.
- **Where AgentGuard sits**: it is an MCP **client** toward the real MCP
  server. The agent still uses our own `/tool-calls` API, so every Phase
  4–9 check happens before and after the MCP call, unchanged.

## What was built

- **`fake_tools/notes_mcp.py`**: a fake MCP server (port 8002, path `/mcp`)
  with fake notes. It has two tools:
  - `search_notes` (harmless)
  - `delete_note` (dangerous)

  One note has a fake email (masking), and one has an injected
  instruction (reply scan).
- **`app/mcp_forwarder.py`**: `forward_mcp_call` has the **same contract
  as `forward_call`**: arguments go in, JSON comes out, or it raises
  `ForwardError`.
  - One call = one short session: connect → handshake → `tools/call` → close.
  - `anyio.fail_after(5 s)` covers connect, handshake **and** call → 504.
  - Any other error → 502, fail closed. The SDK wraps most errors in an
    `ExceptionGroup`, so we catch broadly.
  - `is_error` → 502. The tool's error text is **not** relayed (same as
    Phase 3).
  - The reply becomes `{"text": content_to_text(content)}`.
- **`tools.kind`** column (`http` | `mcp`):
  - Postgres CHECK constraint `ck_tools_kind`
  - migration `ef1ad29ecd5d`. The constraint was added by hand, because
    autogenerate cannot see CHECK constraints.
  - Old rows became `http`.
  - `ToolCreate.kind` is a `Literal`, so a wrong kind gets 422.
- **`app/main.py`**: `call_tool()` is the **only** place that knows about
  kinds. `/tool-calls` and approved runs both use it. An unknown kind →
  502 (fail closed).
- **Tests**:
  - `tests/test_mcp_forwarding.py` (17). Each test builds an
    **in-process** fake MCP server: the SDK's `Client` can connect straight
    to an `MCPServer` object, so no network is needed.
  - `tests/test_mcp_content.py` (7, for your function).
- **`scripts/demo_mcp.py`**: the live demo.

## Decisions

- **SDK instead of hand-written JSON-RPC.** Streamable HTTP brings a
  handshake, session ids and sometimes streamed (SSE) replies. Writing that
  by hand is where protocol bugs come from. Cost: one more dependency
  (`mcp==2.3.0`), which pulls in several sub-dependencies. Our pinned
  versions did not change.
- **AgentGuard is an MCP client only (for now).** Alternative: also make
  AgentGuard an MCP **server**, so MCP-native apps could point straight at
  it, and its `tools/list` would show only the tools each agent's policy
  allows. That is the full gateway shape (possible Step 4). It needs care,
  because tool descriptions would then reach the agent (see Limits).
- **Sync endpoint + `anyio.run()`** instead of turning the endpoints into
  `async def`.
  - Our endpoints are plain `def`, so FastAPI runs them in a worker thread
    with no event loop, and `anyio.run()` makes a small loop just for the
    call.
  - The alternative (rewriting the endpoints as `async def`) would also
    mean an async database session everywhere: too big a change for this
    phase.
- **The registry name must equal the MCP tool name.** Simple, but two MCP
  servers that both have a `search` tool cannot both be registered
  (see Open questions).
- **Text only.** Images and other blocks become `[image omitted]`. Our
  scanners and masking read text; an image could contain text (even an
  injected instruction) that we cannot inspect, so it is dropped, not
  passed on blind.

## Limits (what this does NOT stop)

- **A handshake on every call**: extra latency, and one TCP connection
  per call. A session pool would fix it, at the cost of state to manage
  (reconnects, a session dying mid-call).
- **The agent can still reach the MCP server directly** if it is on the same
  machine (port 8002 is open on 127.0.0.1). A real deployment puts tools
  on a private network that only AgentGuard can reach.
- **Tool poisoning**: an MCP server controls its own tool descriptions and
  replies. Replies are scanned (Phase 9, with its known bypasses).
  Descriptions are never shown to the agent today, but would be in Step 4.
- **We trust the server's `is_error`.** A malicious server can say
  "success" while doing harm. Policy limits *what we ask for*, not what the
  server really does.
- **The 5 s timeout**: when it fires we stop waiting, but the tool may
  still finish the work (the same as Phase 3). For `delete_note` that means
  "failed" in the approval does not prove "nothing was deleted".

## Your own function: `content_to_text`

In `app/mcp_forwarder.py`. The rules are in its docstring. The tests are
in `tests/test_mcp_content.py`:

    .venv/Scripts/python -m pytest tests/test_mcp_content.py -q

Written by me. Review found one bug: only "image" got a marker, so
audio/resource blocks vanished silently (`elif block.type == "image"`
instead of `else`). Lesson: name the one trusted type and treat EVERYTHING
else the same (allowlist), so unknown future types are handled too. A new
test covers it; fixed at my request. 428 tests pass.

## Study checklist

- [ ] Explain the 4 lifecycle messages and which ones have an `id`
- [ ] Read `forward_mcp_call` and say which line turns each failure into 502 or 504
- [ ] Why does `fail_after` wrap the whole session, not just `call_tool`?
- [ ] Follow a `delete_note` call through `/tool-calls` → approval → `call_tool` → MCP
- [ ] Why does the test suite need no running MCP server?

## My notes

