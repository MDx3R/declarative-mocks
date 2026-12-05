"""Tests for dmock._interaction."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Generic

import pytest

from dmock import ANY_ARGS, ANY_KWARGS, Anything, AnythingOfType, MatchedBy
from dmock._exceptions import (
    ConfigurationError,
    ExceededCallError,
    UnexpectedCallError,
)
from dmock._interaction import Interaction, Mediator
from dmock._protocols import T
from dmock._types import (
    AtLeast,
    Between,
    ConditionCheck,
    DefaultOutcome,
    ExactlyN,
    Never,
    RaiseCheck,
    RaiseOutcome,
    ReturnCheck,
    ReturnOutcome,
    RunOutcome,
)


if TYPE_CHECKING:
    from collections.abc import Callable

    from dmock._interaction import Expectation, Observation
    from dmock._types import Quantifier


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


class NoOpMediator(Mediator[T], Generic[T]):
    def mediate(
        self, name: str | Callable[..., object], /, *args: object, **kwargs: object
    ) -> Expectation[Any, Any, Any] | Observation[Any, Any, Any]:
        raise NotImplementedError


def make(
    name: str = "method", *args: object, **kwargs: object
) -> Interaction[Any, ..., Any]:
    return Interaction(NoOpMediator[Any](), "Interaction", name, args, kwargs)


# ---------------------------------------------------------------------------
# Quantifier types -- construction and validation
# ---------------------------------------------------------------------------


class TestQuantifierTypes:
    def test_exactly_n_valid(self) -> None:
        q = ExactlyN(3)
        assert q.n == 3
        assert q.max_calls == 3

    def test_exactly_n_zero_raises(self) -> None:
        with pytest.raises(ConfigurationError):
            ExactlyN(0)

    def test_exactly_n_negative_raises(self) -> None:
        with pytest.raises(ConfigurationError):
            ExactlyN(-1)

    def test_at_least_valid(self) -> None:
        q = AtLeast(2)
        assert q.n == 2
        assert q.max_calls is None

    def test_at_least_zero_raises(self) -> None:
        with pytest.raises(ConfigurationError):
            AtLeast(0)

    def test_at_least_negative_raises(self) -> None:
        with pytest.raises(ConfigurationError):
            AtLeast(-1)

    def test_between_valid(self) -> None:
        q = Between(1, 3)
        assert q.lo == 1
        assert q.hi == 3
        assert q.max_calls == 3

    def test_between_lo_equals_hi_valid(self) -> None:
        assert Between(2, 2).max_calls == 2

    def test_between_lo_zero_valid(self) -> None:
        assert Between(0, 5).lo == 0

    def test_between_lo_greater_than_hi_raises(self) -> None:
        with pytest.raises(ConfigurationError):
            Between(3, 1)

    def test_between_negative_lo_raises(self) -> None:
        with pytest.raises(ConfigurationError):
            Between(-1, 2)

    def test_never_max_calls_zero(self) -> None:
        assert Never().max_calls == 0

    def test_never_equality(self) -> None:
        assert Never() == Never()

    def test_exactly_n_equality(self) -> None:
        assert ExactlyN(3) == ExactlyN(3)
        assert ExactlyN(3) != ExactlyN(4)

    @pytest.mark.parametrize(
        ("quantifier", "calls", "satisfied", "exhausted", "exceeded"),
        [
            (ExactlyN(2), 1, False, False, False),
            (ExactlyN(2), 2, True, True, False),
            (ExactlyN(2), 3, True, True, True),
            (AtLeast(2), 1, False, False, False),
            (AtLeast(2), 2, True, False, False),
            (AtLeast(2), 100, True, False, False),
            (Between(1, 3), 0, False, False, False),
            (Between(1, 3), 1, True, False, False),
            (Between(1, 3), 2, True, False, False),
            (Between(1, 3), 3, True, True, False),
            (Between(1, 3), 4, True, True, True),
            (Between(0, 2), 0, True, False, False),
            (Between(0, 2), 2, True, True, False),
            (Never(), 0, True, False, False),
            (Never(), 1, False, False, True),
        ],
    )
    def test_quantifier_call_bounds(
        self,
        quantifier: Quantifier,
        calls: int,
        satisfied: bool,
        exhausted: bool,
        exceeded: bool,
    ) -> None:
        assert quantifier.is_satisfied(calls) is satisfied
        assert quantifier.is_exhausted(calls) is exhausted
        assert quantifier.is_exceeded(calls) is exceeded

    @pytest.mark.parametrize(
        ("quantifier", "expected"),
        [
            (ExactlyN(2), "exactly 2 call(s)"),
            (AtLeast(3), "at least 3 call(s)"),
            (Between(1, 4), "between 1 and 4 call(s)"),
            (Never(), "never"),
        ],
    )
    def test_description(self, quantifier: Quantifier, expected: str) -> None:
        assert quantifier.description == expected


# ---------------------------------------------------------------------------
# Matching -- positional args
# ---------------------------------------------------------------------------


class TestMatchingPositional:
    def test_no_args_matches_empty_call(self) -> None:
        assert make("f").matches((), {}) is True

    def test_no_args_rejects_positional(self) -> None:
        assert make("f").matches((1,), {}) is False

    def test_exact_positional_match(self) -> None:
        assert make("f", 1, 2).matches((1, 2), {}) is True

    def test_exact_positional_mismatch_value(self) -> None:
        assert make("f", 1, 2).matches((1, 3), {}) is False

    def test_exact_positional_mismatch_length(self) -> None:
        assert make("f", 1, 2).matches((1,), {}) is False

    @pytest.mark.parametrize("args", [(42,), ("x",)])
    def test_anything_matcher_in_positional(self, args: tuple[object, ...]) -> None:
        assert make("f", Anything).matches(args, {}) is True

    def test_anything_callable_in_positional(self) -> None:
        assert make("f", Anything()).matches((99,), {}) is True

    @pytest.mark.parametrize(("args", "expected"), [((5,), True), (("s",), False)])
    def test_anything_of_type_in_positional(
        self, args: tuple[object, ...], expected: bool
    ) -> None:
        assert make("f", AnythingOfType(int)).matches(args, {}) is expected

    @pytest.mark.parametrize(("args", "expected"), [((3,), True), ((-1,), False)])
    def test_matched_by_in_positional(
        self, args: tuple[object, ...], expected: bool
    ) -> None:
        exp = make("f", MatchedBy(lambda x: isinstance(x, int) and x > 0))
        assert exp.matches(args, {}) is expected


# ---------------------------------------------------------------------------
# Matching -- keyword args
# ---------------------------------------------------------------------------


class TestMatchingKeyword:
    def test_exact_kwargs_match(self) -> None:
        assert (
            Interaction(
                NoOpMediator[Any](), "Interaction", "f", (), {"x": 1, "y": 2}
            ).matches((), {"x": 1, "y": 2})
            is True
        )

    def test_kwargs_mismatch_value(self) -> None:
        assert (
            Interaction(NoOpMediator[Any](), "Interaction", "f", (), {"x": 1}).matches(
                (), {"x": 99}
            )
            is False
        )

    def test_kwargs_mismatch_key(self) -> None:
        assert (
            Interaction(NoOpMediator[Any](), "Interaction", "f", (), {"x": 1}).matches(
                (), {"y": 1}
            )
            is False
        )

    def test_kwargs_extra_key_rejected(self) -> None:
        assert (
            Interaction(NoOpMediator[Any](), "Interaction", "f", (), {"x": 1}).matches(
                (), {"x": 1, "y": 2}
            )
            is False
        )

    @pytest.mark.parametrize(
        ("kwargs", "expected"),
        [({"x": "hello"}, True), ({"x": 42}, False)],
    )
    def test_matcher_in_kwargs(self, kwargs: dict[str, object], expected: bool) -> None:
        assert (
            Interaction(
                NoOpMediator[Any](), "Interaction", "f", (), {"x": AnythingOfType(str)}
            ).matches((), kwargs)
            is expected
        )


# ---------------------------------------------------------------------------
# Matching -- mixed args + kwargs
# ---------------------------------------------------------------------------


class TestMatchingMixed:
    def test_positional_and_kwargs(self) -> None:
        assert (
            Interaction(
                NoOpMediator[Any](), "Interaction", "f", (1,), {"key": "val"}
            ).matches((1,), {"key": "val"})
            is True
        )

    def test_positional_mismatch_but_kwargs_ok(self) -> None:
        assert (
            Interaction(
                NoOpMediator[Any](), "Interaction", "f", (1,), {"key": "val"}
            ).matches((2,), {"key": "val"})
            is False
        )


# ---------------------------------------------------------------------------
# Matching -- sentinels
# ---------------------------------------------------------------------------


class TestMatchingSentinels:
    @pytest.mark.parametrize("args", [(1, 2, 3), ()])
    def test_any_args_accepts_any_positional(self, args: tuple[object, ...]) -> None:
        assert (
            Interaction(
                NoOpMediator[Any](), "Interaction", "f", (ANY_ARGS,), {}
            ).matches(args, {})
            is True
        )

    @pytest.mark.parametrize("kwargs", [{"a": 1, "b": 2}, {}])
    def test_any_kwargs_accepts_any_kwargs(self, kwargs: dict[str, object]) -> None:
        assert (
            Interaction(
                NoOpMediator[Any](), "Interaction", "f", (ANY_KWARGS,), {}
            ).matches((), kwargs)
            is True
        )

    @pytest.mark.parametrize(
        ("args", "kwargs"),
        [((1, 2), {"x": "y"}), ((), {})],
    )
    def test_both_sentinels_accepts_anything(
        self, args: tuple[object, ...], kwargs: dict[str, object]
    ) -> None:
        assert (
            Interaction(
                NoOpMediator[Any](), "Interaction", "f", (ANY_ARGS, ANY_KWARGS), {}
            ).matches(args, kwargs)
            is True
        )

    @pytest.mark.parametrize(
        ("kwargs", "expected"),
        [({"key": "val"}, True), ({"key": "wrong"}, False)],
    )
    def test_any_args_with_expected_kwargs(
        self, kwargs: dict[str, object], expected: bool
    ) -> None:
        assert (
            Interaction(
                NoOpMediator[Any](), "Interaction", "f", (ANY_ARGS,), {"key": "val"}
            ).matches((1, 2), kwargs)
            is expected
        )

    @pytest.mark.parametrize(("args", "expected"), [((1, 2), True), ((), False)])
    def test_any_kwargs_with_expected_args(
        self, args: tuple[object, ...], expected: bool
    ) -> None:
        assert (
            Interaction(
                NoOpMediator[Any](), "Interaction", "f", (1, 2, ANY_KWARGS), {}
            ).matches(args, {})
            is expected
        )

    def test_any_args_with_explicit_positional_args_raises(self) -> None:
        with pytest.raises(ConfigurationError, match="ANY_ARGS"):
            Interaction(NoOpMediator[Any](), "Interaction", "f", (1, ANY_ARGS), {})

    def test_any_kwargs_with_explicit_kwargs_raises(self) -> None:
        with pytest.raises(ConfigurationError, match="ANY_KWARGS"):
            Interaction(
                NoOpMediator[Any](), "Interaction", "f", (ANY_KWARGS,), {"key": "val"}
            )


# ---------------------------------------------------------------------------
# Outcome sequencing
# ---------------------------------------------------------------------------


class TestOutcomeSequencing:
    def test_single_returns(self) -> None:
        assert make("f").returns("ok").once().consume() == ReturnOutcome("ok")

    def test_single_raises(self) -> None:
        assert make("f").raises(ValueError).at_least(1).consume() == RaiseOutcome(
            ValueError
        )

    def test_single_runs(self) -> None:
        def fn() -> None:
            return None

        assert make("f").runs(fn).at_least(1).consume() == RunOutcome(fn)

    def test_single_returns_check(self) -> None:
        def fn(_: str) -> bool:
            return True

        assert make("f").returns("ok", condition=fn).once().consume() == ReturnCheck(
            "ok", fn
        )

    def test_single_raises_check(self) -> None:
        def fn(exc: ValueError) -> bool:
            return True

        assert make("f").raises(ValueError, condition=fn).at_least(
            1
        ).consume() == RaiseCheck(ValueError, fn)

    def test_single_condition(self) -> None:
        def fn(_: str) -> bool:
            return True

        assert make("f").condition(fn).at_least(1).consume() == ConditionCheck(fn)

    def test_chained_returns_sequence(self) -> None:
        exp = make("f").returns("a").returns("b")
        assert exp.consume() == ReturnOutcome("a")
        assert exp.consume() == ReturnOutcome("b")

    def test_repeat_appends_the_same_returns(self) -> None:
        exp = make("f").returns("ok", repeat=3)
        assert exp.consume() == ReturnOutcome("ok")
        assert exp.consume() == ReturnOutcome("ok")
        assert exp.consume() == ReturnOutcome("ok")
        assert exp.is_satisfied() is True

    def test_default_repeat_appends_one_outcome(self) -> None:
        exp = make("f").returns("ok")
        assert exp.consume() == ReturnOutcome("ok")
        with pytest.raises(ExceededCallError):
            exp.consume()

    def test_repeat_then_another_returns(self) -> None:
        exp = make("f").returns(1, repeat=2).returns(2)
        assert exp.consume() == ReturnOutcome(1)
        assert exp.consume() == ReturnOutcome(1)
        assert exp.consume() == ReturnOutcome(2)

    def test_repeat_appends_the_same_raises(self) -> None:
        exp = make("f").raises(ValueError, repeat=2)
        assert exp.consume() == RaiseOutcome(ValueError)
        assert exp.consume() == RaiseOutcome(ValueError)

    def test_repeat_appends_the_same_runs(self) -> None:
        def fn() -> None:
            return None

        exp = make("f").runs(fn, repeat=2)
        assert exp.consume() == RunOutcome(fn)
        assert exp.consume() == RunOutcome(fn)

    def test_repeat_then_another_return_check(self) -> None:
        def fn(_: str) -> bool:
            return True

        exp = make("f").returns("ok", condition=fn, repeat=2)
        assert exp.consume() == ReturnCheck("ok", fn)
        assert exp.consume() == ReturnCheck("ok", fn)

    def test_repeat_appends_the_same_raises_check(self) -> None:
        def fn(exc: ValueError) -> bool:
            return True

        exp = make("f").raises(ValueError, condition=fn, repeat=2)
        assert exp.consume() == RaiseCheck(ValueError, fn)
        assert exp.consume() == RaiseCheck(ValueError, fn)

    def test_repeat_appends_the_same_condition(self) -> None:
        def fn(_: str) -> bool:
            return True

        exp = make("f").condition(fn, repeat=2)
        assert exp.consume() == ConditionCheck(fn)
        assert exp.consume() == ConditionCheck(fn)

    @pytest.mark.parametrize("repeat", [0, -1])
    def test_repeat_below_one_raises(self, repeat: int) -> None:
        def fn(_: Any) -> bool:
            return True

        with pytest.raises(ConfigurationError, match="repeat"):
            make("f").returns("ok", repeat=repeat)
        with pytest.raises(ConfigurationError, match="repeat"):
            make("f").raises(ValueError, repeat=repeat)
        with pytest.raises(ConfigurationError, match="repeat"):
            make("f").runs(fn, repeat=repeat)
        with pytest.raises(ConfigurationError, match="repeat"):
            make("f").returns("ok", condition=fn, repeat=repeat)
        with pytest.raises(ConfigurationError, match="repeat"):
            make("f").raises(ValueError, condition=fn, repeat=repeat)
        with pytest.raises(ConfigurationError, match="repeat"):
            make("f").condition(fn, repeat=repeat)

    def test_last_outcome_repeats_after_list_end(self) -> None:
        exp = make("f").returns("a").returns("b").at_least(1)
        exp.consume()
        exp.consume()
        assert exp.consume() == ReturnOutcome("b")

    def test_no_outcomes_returns_default(self) -> None:
        assert make("f").at_least(1).consume() == DefaultOutcome()


# ---------------------------------------------------------------------------
# Quantifiers -- satisfied / exhausted via Expectation
# ---------------------------------------------------------------------------


class TestQuantifierOnce:
    def setup_method(self) -> None:
        self.exp = make("f").returns("x").once()

    def test_not_satisfied_before_call(self) -> None:
        assert self.exp.is_satisfied() is False

    def test_satisfied_after_one_call(self) -> None:
        self.exp.consume()
        assert self.exp.is_satisfied() is True

    def test_exhausted_after_one_call(self) -> None:
        self.exp.consume()
        assert self.exp.is_exhausted() is True

    def test_not_exhausted_before_call(self) -> None:
        assert self.exp.is_exhausted() is False


class TestQuantifierTwice:
    def setup_method(self) -> None:
        self.exp = make("f").returns("x").twice()

    def test_not_satisfied_after_one(self) -> None:
        self.exp.consume()
        assert self.exp.is_satisfied() is False

    def test_satisfied_after_two(self) -> None:
        self.exp.consume()
        self.exp.consume()
        assert self.exp.is_satisfied() is True

    def test_exhausted_after_two(self) -> None:
        self.exp.consume()
        self.exp.consume()
        assert self.exp.is_exhausted() is True


class TestQuantifierTimesN:
    def test_satisfied_exactly_at_n(self) -> None:
        exp = make("f").returns("x").times(3)
        for _ in range(3):
            exp.consume()
        assert exp.is_satisfied() is True
        assert exp.is_exhausted() is True

    def test_not_satisfied_before_n(self) -> None:
        exp = make("f").returns("x").times(3)
        exp.consume()
        exp.consume()
        assert exp.is_satisfied() is False


class TestQuantifierAtLeast:
    def test_not_satisfied_before_min(self) -> None:
        exp = make("f").returns("x").at_least(2)
        exp.consume()
        assert exp.is_satisfied() is False

    def test_satisfied_at_min(self) -> None:
        exp = make("f").returns("x").at_least(2)
        exp.consume()
        exp.consume()
        assert exp.is_satisfied() is True

    def test_never_exhausted(self) -> None:
        exp = make("f").returns("x").at_least(1)
        for _ in range(100):
            exp.consume()
        assert exp.is_exhausted() is False


class TestQuantifierAtMost:
    def test_satisfied_at_zero_calls(self) -> None:
        assert make("f").returns("x").at_most(2).is_satisfied() is True

    def test_exhausted_at_max(self) -> None:
        exp = make("f").returns("x").at_most(2)
        exp.consume()
        exp.consume()
        assert exp.is_exhausted() is True

    def test_not_exhausted_before_max(self) -> None:
        exp = make("f").returns("x").at_most(2)
        exp.consume()
        assert exp.is_exhausted() is False


class TestQuantifierBetween:
    def test_not_satisfied_before_lo(self) -> None:
        exp = make("f").returns("x").between(2, 4)
        exp.consume()
        assert exp.is_satisfied() is False

    def test_satisfied_at_lo(self) -> None:
        exp = make("f").returns("x").between(2, 4)
        exp.consume()
        exp.consume()
        assert exp.is_satisfied() is True

    def test_exhausted_at_hi(self) -> None:
        exp = make("f").returns("x").between(2, 4)
        for _ in range(4):
            exp.consume()
        assert exp.is_exhausted() is True


class TestQuantifierMaybe:
    def test_always_satisfied_at_zero_calls(self) -> None:
        assert make("f").returns("x").maybe().is_satisfied() is True

    def test_once_maybe_satisfied_before_call(self) -> None:
        assert make("f").returns("x").once().maybe().is_satisfied() is True

    def test_once_maybe_satisfied_after_call(self) -> None:
        exp = make("f").returns("x").once().maybe()
        exp.consume()
        assert exp.is_satisfied() is True

    def test_maybe_then_count_satisfied_before_call(self) -> None:
        assert make("f").returns("x").maybe().once().is_satisfied() is True

    def test_optional_flag_set(self) -> None:
        assert make("f").returns("x").maybe().is_optional() is True

    def test_maybe_does_not_lock_quantifier(self) -> None:
        assert make("f").maybe().is_quantifier_locked is False


class TestQuantifierNever:
    def test_satisfied_when_uncalled(self) -> None:
        assert make("f").never().is_satisfied() is True

    def test_consume_raises_unexpected_call(self) -> None:
        exp = make("f").never()
        with pytest.raises(UnexpectedCallError) as exc_info:
            exp.consume()
        assert type(exc_info.value) is ExceededCallError
        assert str(exc_info.value) == (
            "Unexpected call to 'f': called 1 time(s), max allowed is 0."
        )

    def test_is_not_exhausted_for_dispatch_safety(self) -> None:
        assert make("f").never().is_exhausted() is False


# ---------------------------------------------------------------------------
# consume() raises on over-call (exhaustion guard)
# ---------------------------------------------------------------------------


class TestConsumeExhaustionGuard:
    def test_once_raises_on_second_call(self) -> None:
        exp = make("f").returns("x").once()
        exp.consume()
        with pytest.raises(UnexpectedCallError):
            exp.consume()

    def test_twice_raises_on_third_call(self) -> None:
        exp = make("f").returns("x").twice()
        exp.consume()
        exp.consume()
        with pytest.raises(UnexpectedCallError):
            exp.consume()

    def test_between_raises_after_hi(self) -> None:
        exp = make("f").returns("x").between(1, 2)
        exp.consume()
        exp.consume()
        with pytest.raises(UnexpectedCallError):
            exp.consume()

    def test_at_least_never_raises(self) -> None:
        exp = make("f").returns("x").at_least(1)
        for _ in range(50):
            exp.consume()


# ---------------------------------------------------------------------------
# Auto-adjusted quantifier (no explicit quantifier set)
# ---------------------------------------------------------------------------


class TestAutoQuantifier:
    def test_one_outcome_means_exactly_once(self) -> None:
        assert make("f").returns("a").quantifier == ExactlyN(1)

    def test_two_outcomes_means_exactly_twice(self) -> None:
        assert make("f").returns("a").returns("b").quantifier == ExactlyN(2)

    def test_no_outcomes_means_exactly_once(self) -> None:
        assert make("f").quantifier == ExactlyN(1)

    def test_explicit_times_overrides_outcome_count(self) -> None:
        assert make("f").returns("a").times(5).quantifier == ExactlyN(5)

    def test_at_least_quantifier(self) -> None:
        assert make("f").returns("a").at_least(2).quantifier == AtLeast(2)

    def test_between_quantifier(self) -> None:
        assert make("f").returns("a").between(1, 4).quantifier == Between(1, 4)

    def test_at_most_maps_to_between(self) -> None:
        assert make("f").returns("a").at_most(3).quantifier == Between(0, 3)

    def test_never_quantifier(self) -> None:
        assert make("f").never().quantifier == Never()


# ---------------------------------------------------------------------------
# is_quantifier_locked
# ---------------------------------------------------------------------------


class TestIsQuantifierLocked:
    def test_not_locked_by_default(self) -> None:
        assert make("f").is_quantifier_locked is False

    def test_locked_after_once(self) -> None:
        assert make("f").once().is_quantifier_locked is True

    def test_not_locked_after_maybe_only(self) -> None:
        assert make("f").maybe().is_quantifier_locked is False

    def test_locked_after_maybe_then_once(self) -> None:
        assert make("f").maybe().once().is_quantifier_locked is True


# ---------------------------------------------------------------------------
# Configuration errors
# ---------------------------------------------------------------------------


class TestConfigurationErrors:
    def test_once_then_twice_raises(self) -> None:
        with pytest.raises(ConfigurationError):
            make("f").returns("x").once().twice()

    def test_times_then_at_least_raises(self) -> None:
        with pytest.raises(ConfigurationError):
            make("f").returns("x").times(3).at_least(1)

    def test_once_then_maybe_ok(self) -> None:
        assert make("f").returns("x").once().maybe().is_optional() is True

    def test_maybe_then_once_ok(self) -> None:
        assert make("f").returns("x").maybe().once().is_quantifier_locked is True

    def test_times_zero_raises(self) -> None:
        with pytest.raises(ConfigurationError):
            make("f").times(0)

    def test_at_least_zero_raises(self) -> None:
        with pytest.raises(ConfigurationError):
            make("f").at_least(0)

    def test_between_inverted_raises(self) -> None:
        with pytest.raises(ConfigurationError):
            make("f").between(5, 2)


# ---------------------------------------------------------------------------
# call_count property
# ---------------------------------------------------------------------------


class TestCallCount:
    def test_zero_initially(self) -> None:
        assert make("f").at_least(1).call_count == 0

    def test_increments_per_consume(self) -> None:
        exp = make("f").returns("x").at_least(1)
        exp.consume()
        assert exp.call_count == 1
        exp.consume()
        assert exp.call_count == 2


# ---------------------------------------------------------------------------
# __repr__
# ---------------------------------------------------------------------------


class TestRepr:
    def test_contains_method_name(self) -> None:
        assert repr(make("my_method")) == "Interaction(my_method())"

    def test_contains_positional_args(self) -> None:
        assert repr(make("f", 1, "hello")) == "Interaction(f(1, 'hello'))"

    def test_contains_kwargs(self) -> None:
        assert repr(make("f", key=42)) == "Interaction(f(key=42))"

    def test_contains_any_args_sentinel(self) -> None:
        assert repr(make("f", ANY_ARGS)) == "Interaction(f(ANY_ARGS))"

    def test_contains_any_kwargs_sentinel(self) -> None:
        assert repr(make("f", ANY_KWARGS)) == "Interaction(f(ANY_KWARGS))"


# ---------------------------------------------------------------------------
# Spy checks, mediation, and diamond dependencies
# ---------------------------------------------------------------------------


class TestSpyChecksAndMediation:
    def test_returns_with_condition_produces_return_check(self) -> None:
        # Arrange
        def cond(v: object) -> bool:
            return v == "ok"

        obs = make("f").returns("ok", condition=cond)

        # Act
        outcome = obs.consume()

        # Assert
        assert outcome == ReturnCheck("ok", cond)

    def test_raises_with_condition_produces_raise_check(self) -> None:
        # Arrange
        def cond(exc: object) -> bool:
            return isinstance(exc, ValueError)

        obs = make("f").raises(ValueError, condition=cond)

        # Act
        outcome = obs.consume()

        # Assert
        assert outcome == RaiseCheck(ValueError, cond)

    def test_condition_produces_condition_check(self) -> None:
        # Arrange
        def cond(v: object) -> bool:
            return v is not None

        obs = make("f").condition(cond)

        # Act
        outcome = obs.consume()

        # Assert
        assert outcome == ConditionCheck(cond)

    def test_chained_expect_and_observe_mediate_and_link_not_before(self) -> None:
        # Arrange
        recorded: list[
            tuple[str | Callable[..., object], tuple[object, ...], dict[str, object]]
        ] = []

        class RecordingMediator(Mediator[Any]):
            def mediate(
                self,
                name: str | Callable[..., object],
                /,
                *args: object,
                **kwargs: object,
            ) -> Expectation[Any, Any, Any] | Observation[Any, Any, Any]:
                recorded.append((name, args, dict(kwargs)))
                return Interaction(self, "Interaction", str(name), args, dict(kwargs))

        med = RecordingMediator()
        first: Interaction[Any, Any, Any] = Interaction(
            med, "Expectation", "start", (), {}
        )

        # Act
        second = first.expect("step", 1, flag=True)
        third = Interaction(med, "Observation", "step", (), {}).observe(
            "finish", "x", mode="fast"
        )

        # Assert
        assert recorded == [
            ("step", (1,), {"flag": True}),
            ("finish", ("x",), {"mode": "fast"}),
        ]
        assert list(second.requires) == [first]
        assert third.requires[0].method_name == "step"

    def test_diamond_dependency_graph_is_allowed(self) -> None:
        # Arrange
        root = make("root")
        left = make("left").not_before(root)
        right = make("right").not_before(root)
        leaf = make("leaf")

        # Act
        leaf.not_before(left, right)

        # Assert
        assert list(leaf.requires) == [left, right]
        with pytest.raises(ConfigurationError):
            root.not_before(leaf)

    def test_not_before_traverses_diamond_graph_without_cycle(self) -> None:
        # Arrange
        root = make("root")
        left = make("left").not_before(root)
        right = make("right").not_before(root)
        leaf = make("leaf").not_before(left, right)
        other = make("other")

        # Act
        other.not_before(leaf)

        # Assert
        assert list(other.requires) == [leaf]
