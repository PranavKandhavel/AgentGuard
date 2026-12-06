"""Small checks used by the schemas."""

import string

MAX_TOOL_NAME_LENGTH = 64

# The only characters a tool name may contain. Listing what is ALLOWED
# (an allowlist) is safer than listing what is forbidden: anything we
# forgot to think about is blocked automatically.
ALLOWED_TOOL_NAME_CHARS = frozenset(string.ascii_lowercase + string.digits + "_")


def is_valid_tool_name(name: str) -> bool:
    """Return True if name is 1-64 chars of lowercase letters, digits or "_"."""
    if not 1 <= len(name) <= MAX_TOOL_NAME_LENGTH:
        return False
    return all(char in ALLOWED_TOOL_NAME_CHARS for char in name)


def describe_tool_call(agent_id: str, tool: str, argument_count: int) -> str:
    """Return a one-line, log-safe summary of a tool call.

    Example: describe_tool_call("demo_agent", "send_email", 1)
             -> "demo_agent -> send_email (1 argument)"
    Use "argument" for exactly 1, "arguments" otherwise (0, 2, 3...).

    Takes only a count, never the argument values: values may hold
    secrets or personal data, and this text is meant for logs.
    """
    word = "argument" if argument_count == 1 else "arguments"
    return f"{agent_id} -> {tool} ({argument_count} {word})"
