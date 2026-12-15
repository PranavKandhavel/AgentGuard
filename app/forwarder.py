"""Forward one tool call to the real tool over HTTP, and report what happened.

This file knows nothing about agents, policy or the database. It only does:
    send arguments to a url -> return the tool's JSON, or raise ForwardError.
"""

from functools import lru_cache
from typing import Any

import httpx

# How long we wait for a tool before giving up, in seconds. Without a limit,
# one hung tool would hold our request (and a worker thread) open forever.
TOOL_TIMEOUT_SECONDS = 5.0


class ForwardError(Exception):
    """The tool could not give us a usable answer.

    status_code is what AgentGuard replies to the agent:
      502 Bad Gateway     -> tool unreachable, or it answered with an error
      504 Gateway Timeout -> tool took too long
    """

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


@lru_cache
def _shared_http_client() -> httpx.Client:
    """ONE client for the whole app, made on first use and then reused.

    Phase 12 benchmark finding: we used to make a new client per request.
    Building one loads the TLS certificate store, which cost about 150 ms on
    Windows, and FastAPI built it even for calls that were then BLOCKED.
    A shared client also keeps connections to tools open (connection pooling).
    httpx.Client is safe to use from several threads at once.
    """
    # follow_redirects=False: a tool must not bounce us to some other address
    # (that would sneak around the url check done at registration).
    return httpx.Client(timeout=TOOL_TIMEOUT_SECONDS, follow_redirects=False)


def get_http_client() -> httpx.Client:
    """FastAPI dependency: the shared HTTP client.

    Tests swap this out for a client with a fake transport, so they never
    need a real tool server running.
    """
    return _shared_http_client()


def forward_call(client: httpx.Client, url: str, arguments: dict[str, Any]) -> Any:
    """POST the arguments as JSON to url and return the tool's JSON reply."""
    try:
        response = client.post(url, json=arguments)
    except httpx.TimeoutException:
        # Must come before RequestError: a timeout IS a kind of RequestError.
        raise ForwardError(504, "tool timed out")
    except httpx.RequestError:
        # Connection refused, DNS failure, connection dropped...
        raise ForwardError(502, "tool unreachable")

    if not response.is_success:  # any status outside 200-299
        # Report only the status code, never the tool's error body:
        # it may contain internal details (stack traces, paths, data).
        raise ForwardError(502, f"tool replied with status {response.status_code}")

    try:
        return response.json()
    except ValueError:
        raise ForwardError(502, "tool reply was not valid JSON")
