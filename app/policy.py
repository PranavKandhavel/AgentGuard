"""The policy engine: decide whether one tool call is allowed.

This file knows nothing about HTTP or the database. It only does:
    (agent, tool, arguments, rules) -> Decision(outcome, reason)

Three principles:
  1. Deny by default: if no rule allows a call, it is blocked.
  2. Most cautious rule wins: deny > require_approval > allow.
     One matching deny rule blocks the call, whatever the others say.
  3. Fail closed: if anything goes wrong while deciding, the call is blocked.
"""

import re
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, field_validator


class Effect(StrEnum):
    """What a rule does when it matches."""

    ALLOW = "allow"
    DENY = "deny"
    # The call is fine in shape, but a human must say yes before it runs.
    REQUIRE_APPROVAL = "require_approval"


class Outcome(StrEnum):
    """The engine's verdict. Three values, so one enum, not two booleans:
    two booleans could say "allowed AND needs approval", which makes no sense."""

    ALLOW = "allow"
    DENY = "deny"
    NEEDS_APPROVAL = "needs_approval"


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
    # Used by allow and require_approval rules. Every argument the agent sends must be listed
    # here; an argument that is not listed blocks the call (deny by default).
    # An empty dict means "this tool may only be called with no arguments".
    arguments: dict[str, ArgumentRule] = {}


@dataclass(frozen=True)
class Decision:
    """The engine's answer. frozen=True: nobody can change it after the fact."""

    outcome: Outcome
    reason: str

    @property
    def allowed(self) -> bool:
        """True only for a plain allow. needs_approval is NOT allowed (yet)."""
        return self.outcome == Outcome.ALLOW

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


def _first_problem(arguments: dict[str, Any], rules: list[PolicyRule]) -> str | None:
    """None if ANY of the rules accepts the arguments, else the first reason why not."""
    first_problem = ""
    for rule in rules:
        problem = check_arguments(arguments, rule.arguments)
        if problem is None:
            return None
        first_problem = first_problem or problem
    return first_problem


def _decide(agent: str, tool: str, arguments: dict[str, Any], rules: list[PolicyRule]) -> Decision:
    matching = _matching_rules(agent, tool, rules)

    # 1. Deny overrides everything: check deny rules first.
    if any(r.effect == Effect.DENY for r in matching):
        return Decision(Outcome.DENY, "denied by policy")

    approval_rules = [r for r in matching if r.effect == Effect.REQUIRE_APPROVAL]
    allow_rules = [r for r in matching if r.effect == Effect.ALLOW]
    if not approval_rules and not allow_rules:
        return Decision(Outcome.DENY, "no policy allows this call")  # deny by default

    # 2. Approval beats allow: if an approval rule accepts these arguments, a
    #    human must decide, even if an allow rule would accept them too.
    approval_problem = _first_problem(arguments, approval_rules)
    if approval_rules and approval_problem is None:
        return Decision(Outcome.NEEDS_APPROVAL, "needs human approval")

    # 3. Allowed if ANY allow rule accepts the arguments.
    allow_problem = _first_problem(arguments, allow_rules)
    if allow_rules and allow_problem is None:
        return Decision(Outcome.ALLOW, "allowed by policy")

    # 4. Nothing accepted them: report the first problem we found.
    return Decision(Outcome.DENY, allow_problem or approval_problem or "no policy allows this call")

def decide(agent: str, tool: str, arguments: dict[str, Any], rules: list[PolicyRule]) -> Decision:
    """Decide one tool call. Never raises: any error becomes a deny (fail closed)."""
    try:
        return _decide(agent, tool, arguments, rules)
    except Exception:
        # Deliberately broad: whatever broke, the safe answer is "no".
        return Decision(Outcome.DENY, "policy check failed")