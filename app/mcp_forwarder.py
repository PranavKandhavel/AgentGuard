"""Forward one tool call to an MCP server, and report what happened (Phase 10).

The MCP twin of app/forwarder.py, with the same contract:
    send arguments -> return JSON for the agent, or raise ForwardError.
So every check in main.py (auth, policy, approval, limits, scans, masking,
audit) works for MCP tools without knowing MCP exists.

One call = one short MCP session:
    connect -> initialize handshake -> tools/call -> close
Simple and stateless, but it pays for a handshake on every call (see docs/phase-10.md).
"""

import logging
from collections.abc import Callable, Sequence
from typing import Any

import anyio
from mcp import Client
from mcp.server.mcpserver import MCPServer
from mcp.types import CallToolResult

from app.forwarder import TOOL_TIMEOUT_SECONDS, ForwardError

logger = logging.getLogger("agentguard")

# Where to find an MCP server: normally its URL (Streamable HTTP). Tests pass
# an in-process MCPServer object instead, so they need no network at all.
McpTarget = str | MCPServer
Connector = Callable[[str], McpTarget]


def connect_by_url(url: str) -> McpTarget:
    """The real connector: the registered url IS the address."""
    return url


def get_mcp_connector() -> Connector:
    """FastAPI dependency. Tests override it to point at a fake in-process server."""
    return connect_by_url


def content_to_text(content: Sequence[Any]) -> str:
    """Turn an MCP result's content list into ONE plain string.

    Text blocks keep their .text; EVERY other type (image, audio, resource,
    and any type MCP adds later) becomes "[<type> omitted]", so the agent
    can see that something was removed. Pieces are joined with "\\n".
    (Written by me in Phase 10; review fix: else instead of elif "image".)
    """
    pieces = []

    for block in content:
        if block.type == "text":
            pieces.append(block.text)
        else:
            pieces.append(f"[{block.type} omitted]")

    return "\n".join(pieces)


async def _call_tool(target: McpTarget, tool_name: str, arguments: dict[str, Any],
                     timeout: float) -> CallToolResult:
    """Open a session, call one tool, close the session, all within `timeout` seconds."""
    # fail_after covers EVERYTHING (connect + handshake + call), not just
    # the call: a server that accepts the connection and then hangs is
    # exactly as stuck as one that never answers.
    with anyio.fail_after(timeout):
        async with Client(target) as client:
            return await client.call_tool(tool_name, arguments)


def forward_mcp_call(target: McpTarget, tool_name: str, arguments: dict[str, Any],
                     timeout: float = TOOL_TIMEOUT_SECONDS) -> dict[str, str]:
    """Call tool_name on the MCP server and return {"text": ...} for the agent.

    Our endpoints are plain `def`, so FastAPI runs them in a worker thread
    with no event loop. anyio.run() starts a small event loop in that thread
    just for this call and closes it afterwards.
    """
    try:
        result = anyio.run(_call_tool, target, tool_name, arguments, timeout)
    except TimeoutError:
        raise ForwardError(504, "tool timed out")
    except Exception as error:
        # Connection refused, wrong path, protocol error... The SDK wraps
        # most of these in an ExceptionGroup, so we catch broadly: whatever
        # went wrong, the agent gets 502 (fail closed), and our log gets
        # the error type (never the arguments: they may be personal data).
        logger.warning("MCP call to %s failed: %s", tool_name, type(error).__name__)
        raise ForwardError(502, "tool unreachable")

    if result.is_error:
        # The tool ran and said "I failed". Like Phase 3, we do not relay its
        # error text: it may contain internal details (paths, stack traces).
        raise ForwardError(502, "tool reported an error")

    return {"text": content_to_text(result.content)}
