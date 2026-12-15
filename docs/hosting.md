# Hosting AgentGuard (free tier)

This puts a **demo** online. It runs fake tools and fake data, like everything else in this repo.

## The pieces

| Piece | Hosted on | Like in a MERN project |
|---|---|---|
| PostgreSQL | Render Postgres (free) | MongoDB Atlas |
| Redis (rate limits) | Render Key Value (free) | (nothing) |
| AgentGuard API (FastAPI) | Render Web Service, Docker (free) | Express backend on Render |
| Dashboard (React) | Render Static Site, **or** Vercel | React frontend on Vercel |
| Fake tools | inside the API container (`RUN_FAKE_TOOLS=true`) | (nothing) |
| Fake demo agents | inside the API container (`RUN_DEMO_TRAFFIC=true`) | (nothing) |

The browser only ever talks to the dashboard's address. A **rewrite rule**
passes `/api/...` on to the API, the same job the Vite proxy did in
development and nginx did in Docker. So there is one origin, and no CORS
settings are needed.

## Option A: everything on Render (one click)

1. Push the repo to GitHub, including `render.yaml`.
2. On https://dashboard.render.com: **New → Blueprint**, pick the repo, then **Apply**.
   Render creates `agentguard-db`, `agentguard-redis`, `agentguard-api` and
   `agentguard-console`. The first build takes a few minutes.
3. **Get your admin key:** open `agentguard-api` → **Environment** and copy
   `ADMIN_API_KEY`. Render generated it, so it exists only there. Never put it in Git.
4. **Check the API address:** `agentguard-api` → the URL at the top. If it is
   not exactly `https://agentguard-api.onrender.com` (Render adds a suffix
   when a name is taken), edit the `/api/*` rewrite destination in
   `render.yaml` (or in `agentguard-console` → Redirects/Rewrites) and redeploy.
5. Open `https://agentguard-api.onrender.com/health`. It should say `{"status":"ok"}`.
6. Open the `agentguard-console` URL and log in with the admin key.

## Option B: dashboard on Vercel (what you used before)

Do Option A steps 1–5 for the API (you can delete `agentguard-console`), then:

1. Vercel → **Add New → Project**, import the repo.
2. **Root Directory: `dashboard`**. Vercel detects Vite; `dashboard/vercel.json`
   already holds the build settings, the `/api` rewrite and the security headers.
3. If your API address differs, edit the destination in `dashboard/vercel.json`.
4. Deploy, open the Vercel URL, and log in with the admin key.

## Live traffic on the hosted demo

With `RUN_DEMO_TRAFFIC=true` (already in `render.yaml`), four fake agents
start inside the API container, so the **Live** tab is busy within seconds
of the service waking up. If you created the Blueprint **before** this
setting existed, add it by hand: `agentguard-api` → **Environment** → add
`RUN_DEMO_TRAFFIC` = `true` → save (Render redeploys).

- Memory: about 230 MB in total, measured locally (the free plan has 512 MB).
- The bots run only while the service is awake. When nobody visits, Render
  puts it to sleep and the traffic stops too. That is fine, because nobody is watching.
- The audit log grows by roughly 1,500 entries per awake hour. The free
  Postgres has room for a lot of that, but "Verify chain" recomputes every
  entry, so it slows down slowly over weeks. A fresh database resets it.

## Put some approvals on screen yourself

The demo scripts can drive the hosted copy. On your laptop (PowerShell):

```powershell
$env:AGENTGUARD_URL = "https://agentguard-api.onrender.com"
$env:ADMIN_API_KEY  = "<paste from Render, do not save it in a file>"
python scripts/demo_dashboard.py   # parks 3 calls -> approve / reject them in the dashboard
python scripts/demo_agent.py       # allowed, masked, blocked calls
Remove-Item Env:ADMIN_API_KEY      # forget the key when done
```

## How it was tested before hosting

- The Docker image was run **exactly as Render runs it**: one container,
  `PORT=10000`, `RUN_FAKE_TOOLS=true`, and a `postgres://` URL. The demo
  scripts then ran against it: allowed call masked, 404/401/403 correct, MCP
  tool approved and executed, reject worked.
- CI checks the image's migrations and all tests on every push.
- Not tested: Render's own platform (no account was used). If the static
  site's `/api` rewrite does not pass requests on, use Option B (Vercel
  rewrites to external URLs are well supported).

## Limits of the free demo (be honest about these)

- **It sleeps.** A free Render web service stops after 15 idle minutes, and
  the first request then takes about 30–60 s. Do not benchmark it.
- **The free Postgres is temporary** (Render expires free databases after a
  while). The free Key Value has no persistence: rate-limit counters reset
  on restart, which is fine.
- **Lock-out is shared.** Behind Render's proxy, AgentGuard sees the proxy's
  address, not each visitor's (see docs/phase-8.md). 10 wrong keys from
  *anyone* lock *everyone* out for a minute. Fixing it means trusting
  `X-Forwarded-For`, which is only safe if the app can be reached *only*
  through the proxy.
- **The admin API is on the public internet.** The admin key is long and
  random, failed tries are locked out and logged, and HTTPS is automatic. It
  is still one shared key with no user accounts. Fine for a demo, not for
  real data.
- **The fake tools run inside the API container.** This is for the demo
  only. Real tools would be separate services, and the tool host allowlist
  (`app/validation.py`, localhost only) would become a setting.
