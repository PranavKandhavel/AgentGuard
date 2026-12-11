"""Tests for the policy engine (app/policy.py). No database needed."""

import pytest
from pydantic import ValidationError

from app.policy import ArgumentRule, Effect, PolicyRule, check_argument, decide

# --- Helpers ---

ORDER_ID = ArgumentRule(type="string", pattern="[0-9]+", max_length=10)


def allow(agent: str = "support_bot", tool: str = "lookup_order", **arguments: ArgumentRule) -> PolicyRule:
    return PolicyRule(agent=agent, tool=tool, effect=Effect.ALLOW, arguments=arguments)


def deny(agent: str = "support_bot", tool: str = "lookup_order") -> PolicyRule:
    return PolicyRule(agent=agent, tool=tool, effect=Effect.DENY)


# --- decide: who may call what ---


def test_no_rules_means_deny() -> None:
    decision = decide("support_bot", "lookup_order", {}, [])
    assert not decision.allowed
    assert decision.reason == "no policy allows this call"


def test_allow_rule_allows() -> None:
    assert decide("support_bot", "lookup_order", {}, [allow()]).allowed


def test_rule_for_another_agent_does_not_apply() -> None:
    rules = [allow(agent="billing_bot")]
    assert not decide("support_bot", "lookup_order", {}, rules).allowed


def test_rule_for_another_tool_does_not_apply() -> None:
    rules = [allow(tool="send_email")]
    assert not decide("support_bot", "lookup_order", {}, rules).allowed


def test_deny_overrides_allow() -> None:
    # Order must not matter: deny wins whether it comes first or last.
    for rules in ([allow(), deny()], [deny(), allow()]):
        decision = decide("support_bot", "lookup_order", {}, rules)
        assert not decision.allowed
        assert decision.reason == "denied by policy"


def test_deny_for_another_agent_does_not_block() -> None:
    rules = [allow(), deny(agent="billing_bot")]
    assert decide("support_bot", "lookup_order", {}, rules).allowed


# --- decide: arguments (some need YOUR check_argument to pass) ---


def test_unknown_argument_is_blocked() -> None:
    decision = decide("support_bot", "lookup_order", {"admin": True}, [allow()])
    assert not decision.allowed
    assert decision.reason == "argument 'admin' is not allowed"


def test_missing_required_argument_is_blocked() -> None:
    decision = decide("support_bot", "lookup_order", {}, [allow(order_id=ORDER_ID)])
    assert not decision.allowed
    assert decision.reason == "argument 'order_id' is missing"


def test_missing_optional_argument_is_fine() -> None:
    optional = ArgumentRule(type="string", required=False)
    assert decide("support_bot", "lookup_order", {}, [allow(note=optional)]).allowed


def test_good_argument_is_allowed() -> None:
    decision = decide("support_bot", "lookup_order", {"order_id": "123"}, [allow(order_id=ORDER_ID)])
    assert decision.allowed


def test_bad_argument_is_blocked_without_echoing_value() -> None:
    decision = decide("support_bot", "lookup_order", {"order_id": "1; DROP TABLE"}, [allow(order_id=ORDER_ID)])
    assert not decision.allowed
    assert decision.reason == "argument 'order_id' has a value that is not allowed"
    assert "DROP" not in decision.reason


def test_any_allow_rule_can_accept() -> None:
    # Two allow rules: the first refuses the arguments, the second accepts them.
    by_number = allow(order_id=ORDER_ID)
    by_email = allow(email=ArgumentRule(type="string", max_length=100))
    assert decide("support_bot", "lookup_order", {"email": "a@example.com"}, [by_number, by_email]).allowed


def test_engine_error_means_deny(monkeypatch: pytest.MonkeyPatch) -> None:
    # Make the engine crash on purpose: the answer must be deny, not an exception.
    def explode(*args: object) -> None:
        raise RuntimeError("boom")

    monkeypatch.setattr("app.policy._matching_rules", explode)
    decision = decide("support_bot", "lookup_order", {}, [allow()])
    assert not decision.allowed
    assert decision.reason == "policy check failed"


# --- Rule shapes are validated when built ---


def test_broken_regex_is_rejected() -> None:
    with pytest.raises(ValidationError):
        ArgumentRule(type="string", pattern="[0-9")


def test_unknown_effect_is_rejected() -> None:
    with pytest.raises(ValidationError):
        PolicyRule(agent="a_bot", tool="t", effect="maybe")


def test_unknown_rule_field_is_rejected() -> None:
    with pytest.raises(ValidationError):
        ArgumentRule(type="string", max_lenght=5)  # typo must not be silently ignored


# --- check_argument: YOUR FUNCTION. Each pair = an allowed and a blocked case. ---


@pytest.mark.parametrize(
    ("value", "rule", "expected"),
    [
        # type
        ("abc", ArgumentRule(type="string"), True),
        (123, ArgumentRule(type="string"), False),
        (5, ArgumentRule(type="integer"), True),
        ("5", ArgumentRule(type="integer"), False),
        (True, ArgumentRule(type="integer"), False),  # bool is not an integer here
        (None, ArgumentRule(type="string"), False),
        ([1], ArgumentRule(type="integer"), False),
        # allowed_values
        ("eu", ArgumentRule(type="string", allowed_values=["eu", "us"]), True),
        ("asia", ArgumentRule(type="string", allowed_values=["eu", "us"]), False),
        (2, ArgumentRule(type="integer", allowed_values=[1, 2]), True),
        (3, ArgumentRule(type="integer", allowed_values=[1, 2]), False),
        # max_length
        ("abcde", ArgumentRule(type="string", max_length=5), True),
        ("abcdef", ArgumentRule(type="string", max_length=5), False),
        # pattern must match the WHOLE value
        ("123", ArgumentRule(type="string", pattern="[0-9]+"), True),
        ("123abc", ArgumentRule(type="string", pattern="[0-9]+"), False),
        ("abc123", ArgumentRule(type="string", pattern="[0-9]+"), False),
        # min_value / max_value (inclusive)
        (1, ArgumentRule(type="integer", min_value=1, max_value=10), True),
        (10, ArgumentRule(type="integer", min_value=1, max_value=10), True),
        (0, ArgumentRule(type="integer", min_value=1, max_value=10), False),
        (11, ArgumentRule(type="integer", min_value=1, max_value=10), False),
    ],
)
def test_check_argument(value: object, rule: ArgumentRule, expected: bool) -> None:
    assert check_argument(value, rule) is expected
