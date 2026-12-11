"""The policy engine: decide whether one tool call is allowed.

This file knows nothing about HTTP or the database. It only does:
    (agent, tool, arguments, rules) -> Decision(allowed, reason)

Three principles:
  1. Deny by default: if no rule allows a call, it is blocked.
  2. Deny overrides allow: one matching deny rule blocks the call,
     whatever the allow rules say.
  3. Fail closed: if anything goes wrong while deciding, the call is blocked.
"""

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, field_validator


class Effect(StrEnum):
    """What a rule does when it matches. (Phase 6 will add "require_approval".)"""

    ALLOW = "allow"
    DENY = "deny"


class ArgumentRule(BaseModel):
    """What ONE argument's value may look like.

    Example: {"type": "string", "pattern": "[0-9]+", "max_length": 10}
    means "a string of digits, at most 10 characters".
    Limits that do not fit the type are ignored (max_length on an integer).
    """

    model_config = ConfigDict(extra="forbid")

    type: Literal["string", "integer"]
    # False = the agent may leave this argument out.
    required: bool = True
    # Strings only:
    max_length: int | None = None
    pattern: str | None = None  # the WHOLE value must match (re.fullmatch)
    # Integers only:
    min_value: int | None = None
    max_value: int | None = None
    # Either type: the value must be one of these.
    allowed_values: list[str | int] | None = None


    @field_validator("pattern")
    @classmethod
    def check_pattern_compiles(cls, value: str | None) -> str | None:
        if value is not None:
            try:
                re.compile(value)
            except re.error as exc:
                raise ValueError("Invalid regular expression") from exc

        return value



class PolicyRule(BaseModel):
    """One rule: may this agent call this tool (and with which arguments)?"""

    model_config = ConfigDict(extra="forbid")

    agent: str
    tool: str
    effect: Effect
    # Only used by allow rules. Every argument the agent sends must be listed
    # here; an argument that is not listed blocks the call (deny by default).
    # An empty dict means "this tool may only be called with no arguments".
    arguments: dict[str, ArgumentRule] = {}


@dataclass(frozen=True)
class Decision:
    """The engine's answer. frozen=True: nobody can flip allowed after the fact."""

    allowed: bool
    reason: str

def check_argument(value: Any, rule: ArgumentRule) -> bool:
    # 1. Type check
    if rule.type == "string":
        if not isinstance(value, str):
            return False

    elif rule.type == "integer":
        if not isinstance(value, int) or isinstance(value, bool):
            return False

    # 2. Allowed values check
    if rule.allowed_values is not None:
        if value not in rule.allowed_values:
            return False

    # 3. String restrictions
    if rule.type == "string":
        if rule.max_length is not None:
            if len(value) > rule.max_length:
                return False

        if rule.pattern is not None:
            if re.fullmatch(rule.pattern, value) is None:
                return False

    # 4. Integer restrictions
    elif rule.type == "integer":
        if rule.min_value is not None:
            if value < rule.min_value:
                return False

        if rule.max_value is not None:
            if value > rule.max_value:
                return False

    return True



def check_arguments(arguments: dict[str, Any], rules: dict[str, ArgumentRule]) -> str | None:
    """Check every argument of a call. Return None if all are fine, else the reason."""
    for name in arguments:
        if name not in rules:
            return f"argument '{name}' is not allowed"
    for name, rule in rules.items():
        if name not in arguments:
            if rule.required:
                return f"argument '{name}' is missing"
            continue
        if not check_argument(arguments[name], rule):
            # Name only, never the value: values may hold personal data.
            return f"argument '{name}' has a value that is not allowed"
    return None

def _matching_rules(agent: str, tool: str, rules: list[PolicyRule]) -> list[PolicyRule]:
    """The rules written for exactly this agent and this tool."""
    return [r for r in rules if r.agent == agent and r.tool == tool]


def _decide(agent: str, tool: str, arguments: dict[str, Any], rules: list[PolicyRule]) -> Decision:
    matching = _matching_rules(agent, tool, rules)

    # Deny overrides allow: check deny rules first.
    if any(r.effect == Effect.DENY for r in matching):
        return Decision(False, "denied by policy")

    allow_rules = [r for r in matching if r.effect == Effect.ALLOW]
    if not allow_rules:
        return Decision(False, "no policy allows this call")  # deny by default
    # Allowed if ANY allow rule accepts the arguments.
    first_problem = ""
    for rule in allow_rules:
        problem = check_arguments(arguments, rule.arguments)
        if problem is None:
            return Decision(True, "allowed by policy")
        first_problem = first_problem or problem
    return Decision(False, first_problem)

def decide(agent: str, tool: str, arguments: dict[str, Any], rules: list[PolicyRule]) -> Decision:
    """Decide one tool call. Never raises: any error becomes a deny (fail closed)."""
    try:
        return _decide(agent, tool, arguments, rules)
    except Exception:
        # Deliberately broad: whatever broke, the safe answer is "no".
        return Decision(False, "policy check failed")