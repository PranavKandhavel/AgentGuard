# Phase 1: Simple REST API

**Done when:** I can trace a request. ✅ (traced 200, 405 and two 422 cases)

## What was built
- `app/schemas.py`: `ToolCallRequest` (what an agent sends) and
  `ToolCallResponse` (what AgentGuard replies).
- `app/validation.py`: `is_valid_tool_name` (allowlist check) and
  `describe_tool_call` (log-safe one-line summary).
- `app/main.py`: `POST /tool-calls`, which acknowledges a valid call.
- `tests/`: 24 pytest tests for the endpoints and both functions.

## Key concepts
- **Type hints**: `name: str`, `-> bool`. Python does not enforce them itself;
  FastAPI and Pydantic read them and act on them.
- **Pydantic model**: a class describing the shape of data. Incoming JSON is
  checked against it; if it does not match, FastAPI replies 422.
- **`extra="forbid"`**: unknown fields are rejected (deny by default).
- **`Field(min_length=1, max_length=64)`**: built-in limits on a value.
- **`@field_validator`**: our own extra check, run after the built-in ones.
- **Allowlist vs blocklist**: list what is allowed; anything forgotten is
  blocked automatically.
- **async**: `async def` lets the server handle other requests while one is
  waiting (on a network or database). It matters once we forward calls (Phase 3).
- **Status codes**: 200 ok, 404 unknown path, 405 known path but wrong
  method, 422 body failed validation.
- **pytest + TestClient**: sends fake requests to the app without a server.

## Tracing a request
```
client -> uvicorn -> router -> Pydantic -> create_tool_call -> FastAPI -> uvicorn -> client
   1         2         3          4              5                6          7
```
| Request | Result | Stopped at |
|---|---|---|
| valid body, no `arguments` | 200 | finishes (`arguments` defaults to `{}`) |
| `tool: "Send-Email"` | 422 | 4: `is_valid_tool_name` -> `all()` fails at `S` |
| `GET /tool-calls` | 405 | 3: path exists, method does not |
| extra field `role` | 422 | 4: `extra="forbid"` |
| `GET /banana` | 404 | 3: path does not exist |

Key point: when station 4 rejects a request, our function never runs. Bad
input is stopped before it reaches any logic.

## Decisions
- `arguments` is `dict[str, Any]` for now; per-tool argument checks belong
  to the policy engine (Phase 5).
- `describe_tool_call` takes a count, never argument values, so secrets
  cannot leak into logs.

## Limits
- Validation checks *shape*, not *permission*. A perfectly valid call from
  an unknown agent is still accepted. Authentication is Phase 4, policy Phase 5.
- `agent_id` accepts any characters (e.g. newlines). This is a log-injection
  risk; to be fixed with `is_valid_agent_id` in Phase 2.

## Not done (carried over)
- My own function (both were written by Claude).
- Phase 1 quiz and Phase 0 re-test.

## My notes
(Write your own explanation of Phase 1 here, in your own words.)
