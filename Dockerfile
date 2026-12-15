# The AgentGuard image: a packed-up copy of the app (code + Python + libraries).
# Build: docker compose --profile app build      (see docker-compose.yml)
# The same image also runs the fake tools, with a different command.

# "slim" = Debian with only the basics: smaller image, fewer things to patch.
FROM python:3.12-slim

# No .pyc files in the image; print logs at once instead of buffering them.
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

WORKDIR /app

# Dependencies FIRST, code later. Docker caches each step: if only the code
# changes, the slow "pip install" step is reused instead of re-run.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY alembic.ini .
COPY migrations ./migrations
COPY app ./app
COPY fake_tools ./fake_tools
COPY deploy ./deploy

# Run as a normal user, not root: if someone breaks into the app, they do
# not get root inside the container too.
RUN useradd --create-home agentguard
USER agentguard

EXPOSE 8000

# deploy/start.sh: migrations, optional fake tools, then uvicorn on $PORT.
# It listens on 0.0.0.0 (127.0.0.1 inside a container would be unreachable
# from outside it); docker-compose.yml still publishes the port on the host's
# 127.0.0.1 only.
CMD ["sh", "deploy/start.sh"]
