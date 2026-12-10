"""Forward one tool call to the real tool over HTTP, and report what happened.

This file knows nothing about agents, policy or the database. It only does:
    send arguments to a url -> return the tool's JSON, or raise ForwardError.
"""

from collections.abc import Iterator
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


def get_http_client() -> Iterator[httpx.Client]:
    """FastAPI dependency: one HTTP client per request, always closed afterwards.

    Tests swap this out for a client with a fake transport, so they never
    need a real tool server running.
    """
    # follow_redirects=False: a tool must not bounce us to some other address
    # (that would sneak around the url check done at registration).
    with httpx.Client(timeout=TOOL_TIMEOUT_SECONDS, follow_redirects=False) as client:
        yield client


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
