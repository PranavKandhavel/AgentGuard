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


def is_valid_agent_id(agent_id: str) -> bool:
    """Return True if agent_id follows our naming rule, else False.

    Rule:
      - length 3 to 64 characters
      - the FIRST character must be a lowercase letter a-z
      - every other character must be a-z, 0-9, "_" or "-"

    Examples:
      "demo_agent"   -> True
      "bot-2"        -> True
      "ab"           -> False  (too short)
      "2bot"         -> False  (starts with a digit)
      "Bot"          -> False  (uppercase)
      "bot\\nFAKE"    -> False  (newline: could forge fake log lines)
    """
    # YOUR CODE HERE. Delete the line below and write the function.
    # Hint: look at is_valid_tool_name above; you need one extra check.
    raise NotImplementedError("is_valid_agent_id is not written yet")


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

def is_valid_agent_id(agent_id: str) -> bool:
    if not 3 <= len(agent_id) <= 64:
        return False

    if not 'a' <= agent_id[0] <= 'z':
        return False

    allowed = "abcdefghijklmnopqrstuvwxyz0123456789_-"

    return all(char in allowed for char in agent_id[1:])