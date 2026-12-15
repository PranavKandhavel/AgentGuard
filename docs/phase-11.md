# Phase 11: Dashboard

Done when: approvals work in the UI. (Status: built, and every API call the
page makes was checked through the dashboard's proxy. The live click test
in the browser is still for me to do: see "Live demo" below.)

## Key concepts

- **A frontend is just another API client.** It runs in the browser and
  calls our API with `fetch`, the way the demo scripts use `httpx`. The
  backend did not change at all in this phase.
- **React**:
  - **Component**: a function that returns what to show (JSX).
  - **State** (`useState`): a value React remembers. Changing it redraws
    the component.
  - **`useEffect`**: "run this after the component appears". The function
    it returns runs when the component goes away, which we use to stop
    timers.
  - **`useCallback`**: keeps the same function between redraws, so effects
    that depend on it do not restart every time.
- **Same-origin policy / CORS.** `localhost:5173` and `localhost:8000` are
  different origins, and the browser will not let one page read the
  other's replies unless that server allows it (CORS).
  - CORS protects **users' browsers**, not our API: `curl` ignores it.
  - What protects the API is the admin key check.
- **XSS (cross-site scripting).** The approvals list shows **arguments
  that the agent chose**. If the page inserted them as HTML, an agent could
  run JavaScript in the admin's browser, for example to click "Approve"
  for itself. The Phase 9 scan does **not** catch HTML
  (`<img src=x onerror=...>` passes `scan_arguments`).

## What was built

- **`dashboard/`**: Vite + React + TypeScript. Versions are pinned exactly
  (`.npmrc` `save-exact=true`, plus `package-lock.json`). `node_modules/`
  is in `dashboard/.gitignore`.
- **`vite.config.ts`**: the dev server runs on 127.0.0.1:5173 and has a
  **proxy**: `/api/...` is passed on to `127.0.0.1:8000/...`.
- **`src/api.ts`**: the only file that knows URLs and HTTP. It has typed
  `Approval` and `AuditCheck` types, and `ApiError` carries the status code
  so the UI can react to each one:
  - 401 → log out
  - 409 → "already decided"
  - 0 → unreachable
- **`src/App.tsx`**: shows the login form until there is a key, then the
  tabs. The admin key lives **only in React state (memory)**.
- **`src/Login.tsx`**: checks the key with one real call, and explains
  401 and 429 (the Phase 8 lock-out).
- **`src/PendingApprovals.tsx`**:
  - the pending list, refreshed every 5 s, with a countdown that ticks
    every second
  - Approve / Reject: all buttons are disabled while one decision runs
  - the result or a 409 is shown
- **`src/History.tsx`**: decided approvals with their status, result or
  error (results were already masked by Phase 9).
- **`src/AuditBadge.tsx`**: the Phase 7 chain check, shown as a
  green/red badge (click it to check again).
- **`src/time.ts`**: `timeLeft` (your function), `formatTime`, `asText`.
  The tests are in `src/time.test.ts` (Vitest).
- **`scripts/demo_dashboard.py`**: parks 3 calls, one of them with an XSS
  probe.

## Decisions

- **Proxy instead of CORS.** No backend change, and no CORS setting that
  could be configured wrongly (`allow_origins=["*"]`). Alternative: FastAPI
  `CORSMiddleware` allowing only `http://127.0.0.1:5173`. Production needs
  one of the two; the simplest is serving the built dashboard from the same
  origin as the API (Phase 12).
- **Key in memory, not `localStorage`.**
  - `localStorage` survives a refresh, but any script that ever runs on
    the page can read it: one XSS bug = a stolen admin key.
  - Memory is lost on refresh. That is annoying, but safer.
  - The proper fix is a real login: per-admin accounts and an `HttpOnly`
    session cookie, which JavaScript cannot read at all.
- **TypeScript instead of plain JavaScript.** It does for the frontend
  what our Python type hints do, and it catches mistakes like
  `approval.agentName` vs `agent_name`.
- **Polling every 5 s instead of push (WebSocket or server-sent events).**
  It is simple and needs no backend change. The cost is up to 5 s of delay
  plus a request every 5 s per open tab.
- **No UI library.** Plain CSS: one less thing to learn.
- **The linter warns about `set-state-in-effect`** in `AuditBadge` and
  `PendingApprovals`. Loading data from an API inside `useEffect` is the
  textbook case of "synchronizing with an external system", so we keep it.
  A data library such as TanStack Query would remove the warning, but it
  is another dependency.

## Limits

- **One shared admin key**: the History tab cannot say *who* approved.
- **The dev server only.** No HTTPS, no production build served yet.
- **React escapes text, but that is not the end of XSS.**
  `dangerouslySetInnerHTML`, `href={userValue}` (`javascript:` links) or
  a vulnerable dependency would bring it back.
- **Approve waits for the tool** (up to 5 s). If the browser closes in
  the meantime, the call still runs once (the backend decides), and the
  result is in History.
- **The disabled buttons are only for convenience.** The real guarantee
  against double runs is the backend's atomic UPDATE plus 409 (Phase 6).

## Live demo (my part)

1. Start: `python -m fake_tools.notes_mcp`, `uvicorn app.main:app --port 8000`,
   `cd dashboard && npm run dev`
2. `python scripts/demo_dashboard.py`
3. Open http://127.0.0.1:5173 and log in with `ADMIN_API_KEY` from `.env`
4. Approve `delete_note n1` → the message says "executed", with a result
5. Reject `delete_note n2` → "rejected. The call never ran."
6. Look at the `search_notes` row: the `<img ...>` text must appear **as
   text**, and **no alert box** may pop up
7. Open the History tab: you should see executed and rejected rows; the
   badge stays green

## Your own function: `timeLeft`

In `dashboard/src/time.ts`; the rules are in its comment. Test with:

    cd dashboard
    npm test

Written by Claude at my request (2026-12-15); all 12 Vitest tests pass.
How it works: turn the text into milliseconds (`NaN` means "unknown"),
subtract now, divide by 1000 and round **down** (so 0.5 s counts as
expired), then split into minutes (`/ 60`) and seconds (`% 60`).
Alternative: a date library such as date-fns `formatDistance`. We did not
use it because it adds a dependency for about 8 lines of code, and its
wording ("about 4 minutes") is fuzzier than we want.

## Done when: checked 2026-12-15

Checked through the Vite proxy (the same path the UI's buttons use), with
the demo script's 3 parked calls:
- wrong key → 401
- approve #7 `delete_note n1` → 200 `executed`, result `deleted n1`
- approve #7 **again** → 409 (runs at most once, which the backend enforces)
- reject #8 `delete_note n2` → 200 `rejected`
- the XSS probe arguments come back as plain text; the page has no
  `dangerouslySetInnerHTML`, so React shows them as characters
- audit verify → intact

Limit: Claude checked this by HTTP calls, not by clicking in a real
browser. One manual click-through (steps above) is still worth doing
before a demo.

## Study checklist

- [ ] Follow a click on Approve: button → `decide()` → `api.approve()` →
      proxy → `/approvals/{id}/approve` → back to the screen
- [ ] Why is the key not in `localStorage`?
- [ ] Why can the agent's arguments not run as JavaScript on this page?
- [ ] What does the function returned from `useEffect` do, and what breaks without it?

## My notes

