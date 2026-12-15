#!/bin/sh
# Start AgentGuard inside its container (Docker Compose, Render, any host).
#
#   1. bring the database schema up to date (alembic)
#   2. RUN_FAKE_TOOLS=true -> also start the two FAKE tools in this container,
#      on 127.0.0.1 (the tool-url allowlist only accepts localhost). For a
#      hosted demo with one container. Docker Compose uses sidecars instead.
#   3. RUN_DEMO_TRAFFIC=true -> also start the FAKE demo agents
#      (fake_tools/traffic.py), so the dashboard's Live tab is never empty.
#      They wait until the API answers, then call it on 127.0.0.1.
#   4. start the API on $PORT (hosts like Render choose the port; default 8000)
set -e

alembic upgrade head

if [ "$RUN_FAKE_TOOLS" = "true" ]; then
  echo "Starting the fake demo tools on 127.0.0.1:8001 and :8002"
  uvicorn fake_tools.orders:app --host 127.0.0.1 --port 8001 --log-level warning &
  python -m fake_tools.notes_mcp &
fi

if [ "$RUN_DEMO_TRAFFIC" = "true" ]; then
  echo "Starting the fake demo agents"
  python -m fake_tools.traffic &
fi

# exec: uvicorn REPLACES this shell, so it receives the host's stop signal
# directly and shuts down cleanly.
exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8000}"
