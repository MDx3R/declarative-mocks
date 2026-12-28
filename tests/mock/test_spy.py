"""Integration tests for DeclarativeSpy."""

from __future__ import annotations

import inspect
import re
from collections.abc import (
    AsyncIterable,
    AsyncIterator,
    Callable,
    Iterable,
    Iterator,
)
from contextlib import AbstractAsyncContextManager, AbstractContextManager
from functools import partial
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any

import pytest

from dmock import (
    ANY_ARGS,
    ANY_KWARGS,
    Anything,
    AnythingOfType,
    Check,
    LessThan,
    MatchedBy,
)
from dmock._exceptions import (
    BlockedCallError,
    ConfigurationError,
    DeclarativeMockError,
    NoMatchingCallError,
    UnexpectedCallError,
    UnexpectedObservationError,
    UnregisteredCallError,
    UnsatisfiedObservationError,
)
from dmock._interaction import in_order
from dmock._mock import DeclarativeMock
from dmock._spy import DeclarativeSpy, dspy


if TYPE_CHECKING:
    from types import TracebackType


# ---------------------------------------------------------------------------
# Object fixture
# ---------------------------------------------------------------------------


class MyService:
    def __init__(self) -> None:
        self.last_processed: int | None = None
        self.failed = False
        self.orders = iter(["ok", "fail", "fail"])

    def process_order(self, order_id: int) -> str:
        self.last_processed = order_id
        return next(self.orders)

    async def aprocess_order(self, order_id: int) -> str:
        self.last_processed = order_id
        return next(self.orders)

    async def ado_something(self) -> str:
        self.failed = True
        raise ValueError("async-boom")

    def do_something(self) -> str:
        self.failed = True
        raise ValueError("boom")

    def greet(self, name: str) -> str:
        return "hello"

    @property
    def value(self) -> int:
        return 999

    def __repr__(self) -> str:
        return "MyService()"


# ---------------------------------------------------------------------------
# dspy()
# ---------------------------------------------------------------------------


class TestDspyFactory:
    def test_returns_a_working_spy_of_the_object(self) -> None:
        # Arrange
        spy = dspy(MyService())
        spy.observe("process_order", 123).returns("ok")

        # Act
        result = spy.process_order(123)

        # Assert
        assert isinstance(spy, DeclarativeSpy)
        assert repr(spy) == "DeclarativeSpy(obj=MyService())"
        assert result == "ok"

    def test_dspy_on_class_raises_configuration_error(self) -> None:
        # Act & Assert
        with pytest.raises(ConfigurationError, match="has to be an instance"):
            dspy(MyService)

    def test_declarative_spy_on_class_raises_configuration_error(self) -> None:
        # Act & Assert
        with pytest.raises(ConfigurationError, match="has to be an instance"):
            DeclarativeSpy(MyService)


# ---------------------------------------------------------------------------
# Basic dispatch
# ---------------------------------------------------------------------------


class TestBasicDispatch:
    def test_returns_checks_configured_value(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe(MyService.process_order, 123).returns("ok")

        # Act
        result = spy.process_order(123)

        # Assert
        assert result == "ok"
        spy.verify()

    def test_returns_mismatch_raises_declarative_mock_error(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("process_order", 123).returns("wrong")

        # Act & Assert
        with pytest.raises(DeclarativeMockError):
            spy.process_order(123)

    def test_returns_checks_configured_condition(self) -> None:
        # Arrange
        svc = MyService()
        checked = False

        def capture(value: str) -> bool:
            nonlocal checked
            checked = True
            return svc.last_processed is not None and value == "ok"

        spy = DeclarativeSpy(svc)
        spy.observe("process_order", 123).returns("ok", condition=capture)

        # Act
        result = spy.process_order(123)

        # Assert
        assert result == "ok"
        assert checked

    def test_returns_condition_false_raises_declarative_mock_error(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("process_order", 123).returns("ok", condition=lambda _: False)

        # Act & Assert
        with pytest.raises(DeclarativeMockError):
            spy.process_order(123)

    async def test_async_returns_checks_configured_value(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("aprocess_order", 123).returns("ok")

        # Act
        result = await spy.aprocess_order(123)

        # Assert
        assert result == "ok"

    async def test_async_returns_checks_configured_condition(self) -> None:
        # Arrange
        svc = MyService()
        checked = False

        def capture(value: str) -> bool:
            nonlocal checked
            checked = True
            return svc.last_processed is not None and value == "ok"

        spy = DeclarativeSpy(svc)
        spy.observe("aprocess_order", 123).returns("ok", condition=capture)

        # Act
        result = await spy.aprocess_order(123)

        # Assert
        assert result == "ok"
        assert checked

    def test_raises_checks_exception_instance(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("do_something").raises(ValueError("boom"))

        # Act & Assert
        with pytest.raises(ValueError, match="boom"):
            spy.do_something()

    def test_raises_exception_instance_message_mismatch_raises(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("do_something").raises(ValueError("other"))

        # Act & Assert
        with pytest.raises(DeclarativeMockError):
            spy.do_something()

    def test_raises_checks_exception_type(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("do_something").raises(ValueError)

        # Act & Assert
        with pytest.raises(ValueError, match="boom"):
            spy.do_something()

    def test_raises_exception_type_mismatch_raises(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("do_something").raises(KeyError)

        # Act & Assert
        with pytest.raises(DeclarativeMockError):
            spy.do_something()

    def test_raises_checks_configured_condition(self) -> None:
        # Arrange
        svc = MyService()
        checked = False

        def capture(exc: BaseException) -> bool:
            nonlocal checked
            checked = True
            return svc.failed and isinstance(exc, ValueError)

        spy = DeclarativeSpy(svc)
        spy.observe("do_something").raises(ValueError, condition=capture)

        # Act & Assert
        with pytest.raises(ValueError, match="boom"):
            spy.do_something()

        assert checked

    def test_raises_condition_false_raises_declarative_mock_error(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("do_something").raises(ValueError, condition=lambda _: False)

        # Act & Assert
        with pytest.raises(UnexpectedObservationError, match="condition failed"):
            spy.do_something()

    def test_raises_instance_with_condition_passes_and_fails(self) -> None:
        # Arrange
        def capture(exc: Any) -> bool:
            return isinstance(exc, ValueError)

        spy = DeclarativeSpy(MyService())
        spy.observe("do_something").raises(ValueError("boom"), condition=capture).once()

        # Act & Assert
        with pytest.raises(ValueError, match="boom"):
            spy.do_something()

        spy.verify()

    def test_raises_instance_mismatch_with_condition_raises_observation_error(
        self,
    ) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("do_something").raises(
            ValueError("wrong"), condition=lambda _: True
        )

        # Act & Assert
        with pytest.raises(
            UnexpectedObservationError, match=r"expected raise ValueError\('wrong'\)"
        ):
            spy.do_something()

    def test_returns_anything_when_real_method_raises_fails(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("do_something").returns(Anything())

        # Act & Assert
        with pytest.raises(
            UnexpectedObservationError,
            match=r"expected return Anything, but raised ValueError\('boom'\)",
        ):
            spy.do_something()

    def test_raises_when_real_method_returns_exception_object_fails(self) -> None:
        # Arrange
        class ReturningExc:
            def make_exc(self) -> ValueError:
                return ValueError("not raised")

        spy = DeclarativeSpy(ReturningExc())
        spy.observe("make_exc").raises(ValueError)

        # Act & Assert
        with pytest.raises(
            UnexpectedObservationError,
            match=r"expected raise <class 'ValueError'>, but returned ValueError\('not raised'\)",
        ):
            spy.make_exc()

    @pytest.mark.parametrize(
        "pattern",
        [
            pytest.param(r"^bo+m$", id="str-regex"),
            pytest.param(re.compile(r"oom"), id="compiled-pattern"),
        ],
    )
    def test_raises_match_succeeds(self, pattern: str | re.Pattern[str]) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("do_something").raises(ValueError, match=pattern).once()

        # Act & Assert
        with pytest.raises(ValueError, match="boom"):
            spy.do_something()

        spy.verify()

    def test_raises_match_mismatch_raises_unexpected_observation_error(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("do_something").raises(ValueError, match=r"^nope$")

        # Act & Assert
        with pytest.raises(
            UnexpectedObservationError,
            match=r"expected raise matching '\^nope\$', got ValueError\('boom'\)",
        ):
            spy.do_something()

    def test_raises_match_combined_with_condition(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("do_something").raises(
            ValueError,
            match=r"boom",
            condition=lambda exc: exc.args == ("boom",),
        ).once()

        # Act & Assert
        with pytest.raises(ValueError, match="boom"):
            spy.do_something()

        spy.verify()

    async def test_async_raises_match_succeeds(self) -> None:
        # Arrange
        class AsyncFailing:
            async def fail(self) -> None:
                raise RuntimeError("async boom 42")

        spy = DeclarativeSpy(AsyncFailing())
        spy.observe("fail").raises(RuntimeError, match=r"\d+").once()

        # Act & Assert
        with pytest.raises(RuntimeError, match="42"):
            await spy.fail()

        spy.verify()

    def test_condition_checks_configured_condition(self) -> None:
        # Arrange
        svc = MyService()
        checked = False

        def capture(value: Any) -> bool:
            nonlocal checked
            checked = True
            return svc.last_processed is not None and value == "ok"

        spy = DeclarativeSpy(svc)
        spy.observe("process_order", 123).condition(capture)

        # Act
        result = spy.process_order(123)

        # Assert
        assert result == "ok"
        assert checked

    def test_condition_false_raises_declarative_mock_error(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("process_order", 123).condition(lambda _: False)

        # Act & Assert
        with pytest.raises(DeclarativeMockError):
            spy.process_order(123)

    def test_condition_accepts_composable_check(self) -> None:
        # Arrange
        def check(value: str) -> bool:
            return value == "ok"

        spy = DeclarativeSpy(MyService())
        is_ok = Check[Any](lambda v: isinstance(v, str)) & check
        spy.observe("process_order", 123).condition(is_ok)

        # Act
        result = spy.process_order(123)

        # Assert
        assert result == "ok"
        spy.verify()

    async def test_async_condition_checks_configured_condition(self) -> None:
        # Arrange
        svc = MyService()
        checked = False

        def capture(value: Any) -> bool:
            nonlocal checked
            checked = True
            return svc.last_processed is not None and value == "ok"

        spy = DeclarativeSpy(svc)
        spy.observe("aprocess_order", 123).condition(capture)

        # Act
        result = await spy.aprocess_order(123)

        # Assert
        assert result == "ok"
        assert checked

    def test_default_outcome_delegates_to_object(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("process_order", 123)

        # Act
        result = spy.process_order(123)

        # Assert
        assert result == "ok"

    def test_chained_returns_consumed_in_order(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("process_order", 123).returns("ok").returns("fail")

        # Act
        first = spy.process_order(123)
        second = spy.process_order(123)

        # Assert
        assert first == "ok"
        assert second == "fail"

    def test_last_outcome_repeats_beyond_list(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("process_order", 123).returns("ok").returns("fail").at_least(1)

        # Act
        first = spy.process_order(123)
        second = spy.process_order(123)
        third = spy.process_order(123)

        # Assert
        assert first == "ok"
        assert second == "fail"
        assert third == "fail"

    def test_condition_skipped_on_failed_returns_observation(self) -> None:
        # Arrange
        checked = False

        def capture(value: Any) -> bool:
            nonlocal checked
            checked = True
            return True

        spy = DeclarativeSpy(MyService())
        spy.observe("do_something").returns("ok", condition=capture)

        # Act
        with pytest.raises(DeclarativeMockError):
            spy.do_something()

        # Assert
        assert checked is False

    def test_condition_skipped_on_failed_raises_observation(self) -> None:
        # Arrange
        checked = False

        def capture(value: Any) -> bool:
            nonlocal checked
            checked = True
            return True

        spy = DeclarativeSpy(MyService())
        spy.observe("process_order", 123).raises(ValueError, condition=capture)

        # Act
        with pytest.raises(DeclarativeMockError):
            spy.process_order(123)

        # Assert
        assert checked is False

    def test_condition_runs_on_any_condition_observation(self) -> None:
        # Arrange
        checked = False

        def capture(value: Any) -> bool:
            nonlocal checked
            checked = True
            return True

        spy = DeclarativeSpy(MyService())
        spy.observe("do_something").condition(capture)

        # Act
        with pytest.raises(ValueError, match=r"boom"):
            spy.do_something()

        # Assert
        assert checked is True


# ---------------------------------------------------------------------------
# Pass-through proxy
# ---------------------------------------------------------------------------


class TestPassthroughProxy:
    def test_call_without_observe_delegates_to_object(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())

        # Act
        result = spy.process_order(1)

        # Assert
        assert result == "ok"

    def test_attribute_access_without_observe_delegates_to_object(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())

        # Act
        val = spy.value

        # Assert
        assert val == 999

    def test_nonexistent_attr_raises_attribute_error(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())

        # Act & Assert
        with pytest.raises(AttributeError):
            _ = spy.nonexistent

    def test_repr_works_without_observe(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())

        # Act
        result = repr(spy)

        # Assert
        assert result == "DeclarativeSpy(obj=MyService())"

    def test_dunder_passthrough_via_getattr(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())

        # Act
        cls = spy.__class__

        # Assert
        assert cls is MyService
        assert type(spy) is DeclarativeSpy
        assert isinstance(spy, MyService)
        assert isinstance(spy, DeclarativeSpy)

    def test_strict_mode_blocks_unhooked_sync_call(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService(), strict=True)

        # Act & Assert
        with pytest.raises(UnregisteredCallError, match="greet"):
            spy.greet("ada")

    async def test_strict_mode_blocks_unhooked_async_call(self) -> None:
        # Arrange
        spy = dspy(MyService(), strict=True)

        # Act & Assert
        with pytest.raises(UnregisteredCallError, match="aprocess_order"):
            await spy.aprocess_order(1)

    def test_strict_mode_allows_hooked_methods_data_attrs_and_dunders(self) -> None:
        # Arrange
        class WithDunderAndData:
            def __init__(self) -> None:
                self.value = 42

            def greet(self, name: str) -> str:
                return f"hi {name}"

            def __custom__(self) -> str:
                return "dunder"

        spy = dspy(WithDunderAndData(), strict=True)
        spy.observe("greet", "ada").returns("hi ada").once()

        # Act
        greeting = spy.greet("ada")
        val = spy.value
        dunder = spy.__custom__()

        # Assert
        assert greeting == "hi ada"
        assert val == 42
        assert dunder == "dunder"
        spy.verify()


# ---------------------------------------------------------------------------
# Order and selection (per-name)
# ---------------------------------------------------------------------------


class TestOrderAndSelection:
    def test_first_matching_non_exhausted_wins(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("process_order", 1).returns("fail")
        spy.observe("process_order", 2).returns("ok")

        # Act
        two = spy.process_order(2)
        one = spy.process_order(1)

        # Assert
        assert two == "ok"
        assert one == "fail"

    def test_exhausted_observation_skipped(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("process_order", 1).returns("ok").once()
        spy.observe("process_order", 1).returns("fail").once()

        # Act
        first = spy.process_order(1)
        second = spy.process_order(1)

        # Assert
        assert first == "ok"
        assert second == "fail"

    def test_order_same_args_registration_order(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("greet", "ada").returns("hello").once()
        spy.observe("greet", "ada").returns("hello").once()

        # Act
        first = spy.greet("ada")
        second = spy.greet("ada")

        # Assert
        assert first == "hello"
        assert second == "hello"

    def test_never_blocks_matching_call(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("greet", "ada").never()

        # Act & Assert
        with pytest.raises(UnexpectedCallError):
            spy.greet("ada")

    def test_never_after_once_guards_extra_calls(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("greet", "ada").returns("hello").once()
        spy.observe("greet", "ada").never()

        # Act
        result = spy.greet("ada")

        # Assert
        assert result == "hello"

        # Act & Assert
        with pytest.raises(UnexpectedCallError):
            spy.greet("ada")

    def test_different_methods_independent_order(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("process_order", 1).returns("ok")
        spy.observe("greet", "ada").returns("hello")

        # Act
        greeted = spy.greet("ada")
        processed = spy.process_order(1)

        # Assert
        assert greeted == "hello"
        assert processed == "ok"


# ---------------------------------------------------------------------------
# Unexpected calls (with observations registered)
# ---------------------------------------------------------------------------


class TestUnexpectedCallsWithObservations:
    def test_unmatched_args_raises(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("process_order", 99).returns("ok")

        # Act & Assert
        with pytest.raises(UnexpectedCallError):
            spy.process_order(1)

    def test_all_exhausted_raises(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("greet", "ada").returns("hello").once()
        spy.greet("ada")

        # Act & Assert
        with pytest.raises(UnexpectedCallError):
            spy.greet("ada")


# ---------------------------------------------------------------------------
# Error diagnostics
# ---------------------------------------------------------------------------


class TestErrorDiagnostics:
    def test_args_mismatch_lists_candidate(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("process_order", 99).returns("ok")

        # Act & Assert
        with pytest.raises(UnexpectedCallError) as exc_info:
            spy.process_order(1)

        assert type(exc_info.value) is NoMatchingCallError
        assert str(exc_info.value) == (
            "Unexpected call: 'process_order' called with args=(1,), kwargs={} "
            "- no matching non-exhausted interaction.\n"
            "Candidates:\n"
            "  Observation(process_order(99)) - args mismatch\n"
            "Call history:\n"
            "  1. process_order(1)"
        )

    def test_exhausted_lists_candidate_with_counts(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("greet", "ada").returns("hello").once()
        spy.greet("ada")

        # Act & Assert
        with pytest.raises(UnexpectedCallError) as exc_info:
            spy.greet("ada")

        assert type(exc_info.value) is NoMatchingCallError
        assert str(exc_info.value) == (
            "Unexpected call: 'greet' called with args=('ada',), kwargs={} "
            "- no matching non-exhausted interaction.\n"
            "Candidates:\n"
            "  Observation(greet('ada')) - exhausted (1/1 calls)\n"
            "Call history:\n"
            "  1. greet('ada')\n"
            "  2. greet('ada')"
        )

    def test_multiple_candidates_mix_exhausted_and_mismatch(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("process_order", 1).returns("ok").once()
        spy.observe("process_order", 2).returns("fail")
        spy.process_order(1)

        # Act & Assert
        with pytest.raises(UnexpectedCallError) as exc_info:
            spy.process_order(3)

        assert type(exc_info.value) is NoMatchingCallError
        assert str(exc_info.value) == (
            "Unexpected call: 'process_order' called with args=(3,), kwargs={} "
            "- no matching non-exhausted interaction.\n"
            "Candidates:\n"
            "  Observation(process_order(1)) - exhausted (1/1 calls)\n"
            "  Observation(process_order(2)) - args mismatch\n"
            "Call history:\n"
            "  1. process_order(1)\n"
            "  2. process_order(3)"
        )

    def test_blocked_by_prerequisite_uses_shared_format(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        init = spy.observe("greet", "ada").returns("hello").once()
        spy.observe("process_order", 1).returns("ok").not_before(init)

        # Act & Assert
        with pytest.raises(UnexpectedCallError) as exc_info:
            spy.process_order(1)

        assert type(exc_info.value) is BlockedCallError
        assert str(exc_info.value) == (
            "Out-of-order call: 'process_order' called with args=(1,), kwargs={}\n"
            "  Observation(process_order(1)) - blocked by greet "
            "(expected exactly 1 call(s), got 0)\n"
            "Call history:\n"
            "  1. process_order(1)"
        )

    def test_verify_reports_expected_and_got(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("greet", "ada").returns("hello").twice()
        spy.greet("ada")

        # Act & Assert
        with pytest.raises(UnsatisfiedObservationError) as exc_info:
            spy.verify()

        assert str(exc_info.value) == (
            "Unsatisfied observations:\n"
            "  Observation(greet('ada')) - expected exactly 2 call(s), got 1\n"
            "Call history:\n"
            "  1. greet('ada')"
        )

    def test_verify_at_least_uses_quantifier_description(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("greet", "ada").returns("hello").at_least(2)
        spy.greet("ada")

        # Act & Assert
        with pytest.raises(UnsatisfiedObservationError) as exc_info:
            spy.verify()

        assert str(exc_info.value) == (
            "Unsatisfied observations:\n"
            "  Observation(greet('ada')) - expected at least 2 call(s), got 1\n"
            "Call history:\n"
            "  1. greet('ada')"
        )

    def test_unexpected_observation_error_includes_call_history(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("process_order", 1).returns("ok").once()
        spy.observe("process_order", 2).returns("expected_other").once()
        spy.process_order(1)

        # Act
        with pytest.raises(UnexpectedObservationError) as exc_info:
            spy.process_order(2)

        # Assert
        assert str(exc_info.value) == (
            "Unexpected observation for process_order(2): "
            "expected return 'expected_other', got 'fail'\n"
            "Call history:\n"
            "  1. process_order(1)\n"
            "  2. process_order(2)"
        )


# ---------------------------------------------------------------------------
# Quantifier verification via verify()
# ---------------------------------------------------------------------------


class TestAssertObservations:
    def test_all_satisfied_passes(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("greet", "ada").returns("hello").once()
        spy.greet("ada")

        # Act
        spy.verify()

    def test_unsatisfied_once_raises(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("greet", "ada").returns("hello").once()

        # Act & Assert
        with pytest.raises(UnsatisfiedObservationError):
            spy.verify()

    def test_maybe_uncalled_passes(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("greet", "ada").returns("hello").maybe()

        # Act
        spy.verify()

    def test_never_uncalled_passes(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("greet", "ada").never()

        # Act
        spy.verify()

    def test_at_least_not_met_raises(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("greet", "ada").returns("hello").at_least(2)
        spy.greet("ada")

        # Act & Assert
        with pytest.raises(UnsatisfiedObservationError):
            spy.verify()

    def test_between_satisfied(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("greet", "ada").returns("hello").between(1, 3)
        spy.greet("ada")
        spy.greet("ada")

        # Act
        spy.verify()

    def test_mixed_satisfied_and_unsatisfied_lists_all(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("greet", "ada").returns("hello").once()
        spy.observe("process_order", 1).returns("ok").once()
        spy.greet("ada")

        # Act & Assert
        with pytest.raises(UnsatisfiedObservationError) as exc_info:
            spy.verify()

        assert "process_order" in str(exc_info.value)


# ---------------------------------------------------------------------------
# Matchers through dispatch
# ---------------------------------------------------------------------------


class TestMatchersThroughDispatch:
    @pytest.mark.parametrize("order_id", [42, 0])
    def test_anything_matcher_dispatches(self, order_id: int) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("process_order", Anything()).returns("ok").at_least(1)

        # Act
        result = spy.process_order(order_id)

        # Assert
        assert result == "ok"

    @pytest.mark.parametrize("order_id", [1, 2])
    def test_any_args_any_kwargs_dispatches(self, order_id: int) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("process_order", ANY_ARGS, ANY_KWARGS).returns("ok").at_least(1)

        # Act
        result = spy.process_order(order_id)

        # Assert
        assert result == "ok"

    @pytest.mark.parametrize("order_id", [1, 2])
    def test_any_args_and_specific_kwargs_dispatches(self, order_id: int) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("process_order", ANY_ARGS, order_id=order_id).returns(
            "ok"
        ).at_least(1)

        # Act
        result = spy.process_order(order_id=order_id)

        # Assert
        assert result == "ok"

    @pytest.mark.parametrize("order_id", [1, 2])
    def test_any_kwargs_and_specific_args_dispatches(self, order_id: int) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("process_order", order_id, ANY_KWARGS).returns("ok").at_least(1)

        # Act
        result = spy.process_order(order_id)

        # Assert
        assert result == "ok"

    def test_any_args_with_explicit_positional_args_raises(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())

        # Act & Assert
        with pytest.raises(ConfigurationError, match="ANY_ARGS"):
            spy.observe("process_order", 1, ANY_ARGS)

    def test_any_kwargs_with_explicit_kwargs_raises(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())

        # Act & Assert
        with pytest.raises(ConfigurationError, match="ANY_KWARGS"):
            spy.observe("process_order", ANY_KWARGS, order_id=1)

    def test_matched_by_dispatches(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe(
            "process_order", MatchedBy(lambda x: isinstance(x, int) and x > 0)
        ).returns("ok")

        # Act
        result = spy.process_order(5)

        # Assert
        assert result == "ok"

    def test_anything_of_type_dispatches(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("greet", AnythingOfType(str)).returns("hello")

        # Act
        result = spy.greet("world")

        # Assert
        assert result == "hello"

    def test_later_matcher_runs_only_after_earlier_observation_is_exhausted(
        self,
    ) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("greet", "ada").returns("hello")
        spy.observe("greet", LessThan(3)).returns("hello")

        # Act
        spy.greet("ada")

        # Assert
        with pytest.raises(TypeError):
            spy.greet("ada")


# ---------------------------------------------------------------------------
# Multiple methods
# ---------------------------------------------------------------------------


class TestMultipleMethods:
    def test_independent_methods_observations(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("process_order", 1).returns("ok")
        spy.observe("greet", "ada").returns("hello")

        # Act
        processed = spy.process_order(1)
        greeted = spy.greet("ada")

        # Assert
        assert processed == "ok"
        assert greeted == "hello"

    def test_observe_nonexistent_method_raises_attribute_error(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())

        # Act & Assert
        with pytest.raises(AttributeError):
            spy.observe("nonexistent")


# ---------------------------------------------------------------------------
# __repr__
# ---------------------------------------------------------------------------


class TestRepr:
    def test_repr_contains_wrapped_object_repr(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())

        # Act
        result = repr(spy)

        # Assert
        assert result == "DeclarativeSpy(obj=MyService())"


# ---------------------------------------------------------------------------
# Reserved DSL names
# ---------------------------------------------------------------------------


class TestReservedDslNames:
    @pytest.mark.parametrize(
        "name",
        [
            pytest.param("observe", id="observe"),
            pytest.param("verify", id="verify"),
        ],
    )
    def test_observe_on_reserved_dsl_name_raises(self, name: str) -> None:
        # Arrange
        def func(self: Any) -> None:
            return None

        cls = type("CollidingObj", (), {name: func})
        spy = DeclarativeSpy(cls())

        # Act & Assert
        with pytest.raises(ConfigurationError, match=name):
            spy.observe(name)

    def test_object_with_reserved_name_still_allows_other_methods(self) -> None:
        # Arrange
        class _CollidingService:
            def verify(self) -> bool:
                return True

            def greet(self, name: str) -> str:
                return f"hi {name}"

        spy = DeclarativeSpy(_CollidingService())
        spy.observe(_CollidingService.greet, "ada").returns("hi ada").once()

        # Act
        result = spy.greet("ada")

        # Assert
        assert result == "hi ada"
        spy.verify()


# ---------------------------------------------------------------------------
# Async dispatch
# ---------------------------------------------------------------------------


class TestAsyncDispatch:
    def test_async_method_is_coroutine_function(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("aprocess_order", 1).returns("ok")

        # Act
        result = inspect.iscoroutinefunction(spy.aprocess_order)

        # Assert
        assert result is True

    async def test_async_raises_exception(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("ado_something").raises(ValueError("async-boom"))

        # Act & Assert
        with pytest.raises(ValueError, match="async-boom"):
            await spy.ado_something()

    async def test_async_default_outcome(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("aprocess_order", 1)

        # Act
        result = await spy.aprocess_order(1)

        # Assert
        assert result == "ok"

    async def test_async_chained_returns(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("aprocess_order", ANY_ARGS).returns("ok").returns("fail")

        # Act
        first = await spy.aprocess_order(1)
        second = await spy.aprocess_order(1)

        # Assert
        assert first == "ok"
        assert second == "fail"

    async def test_async_unmatched_args_raises(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("aprocess_order", 99).returns("ok")

        # Act & Assert
        with pytest.raises(UnexpectedCallError):
            await spy.aprocess_order(1)


# ---------------------------------------------------------------------------
# Object attributes passed to observe
# ---------------------------------------------------------------------------


class TestObjectAttributeForms:
    async def test_observe_async_method_returns_configured_value(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe(MyService.aprocess_order, 7).returns("ok")

        # Act
        result = await spy.aprocess_order(7)

        # Assert
        assert result == "ok"

    def test_observe_method_matches_keyword_argument(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe(MyService.greet, name="ada").returns("hello")

        # Act
        result = spy.greet(name="ada")

        # Assert
        assert result == "hello"

    def test_observe_method_without_arguments(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe(MyService.do_something).raises(ValueError("boom")).once()

        # Act & Assert
        with pytest.raises(ValueError, match="boom"):
            spy.do_something()

        with pytest.raises(UnexpectedCallError):
            spy.do_something()

    def test_observe_without_attribute_name_raises_configuration_error(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())

        # Act & Assert
        with pytest.raises(ConfigurationError, match="Cannot resolve"):
            spy.observe(object())  # ty: ignore[no-matching-overload]

    def test_observe_callable_missing_from_object_raises_attribute_error(self) -> None:
        # Arrange
        def missing(self: MyService) -> str:
            return "nope"

        spy = DeclarativeSpy(MyService())

        # Act & Assert
        with pytest.raises(AttributeError):
            spy.observe(missing)

    async def test_observe_method_with_any_args_and_any_kwargs_overloads(self) -> None:
        # Arrange
        class _Worker:
            def run(self, task: str, *, job_id: int) -> str:
                return f"{task}#{job_id}"

            async def arun(self, task: str, *, job_id: int) -> str:
                return f"a:{task}#{job_id}"

        spy = DeclarativeSpy(_Worker())
        (
            spy.observe(_Worker.run, ANY_ARGS, ANY_KWARGS)
            .returns("t1#1")
            .once()
            .observe(_Worker.run, ANY_KWARGS, ANY_ARGS)
            .returns("t2#2")
            .once()
            .observe(_Worker.run, ANY_ARGS, job_id=3)
            .returns("t3#3")
            .once()
            .observe(_Worker.run, ANY_KWARGS, "t4")
            .returns("t4#4")
            .once()
        )
        (
            spy.observe(_Worker.arun, ANY_ARGS, ANY_KWARGS)
            .returns("a:t1#1")
            .once()
            .observe(_Worker.arun, ANY_KWARGS, ANY_ARGS)
            .returns("a:t2#2")
            .once()
            .observe(_Worker.arun, ANY_ARGS, job_id=3)
            .returns("a:t3#3")
            .once()
            .observe(_Worker.arun, ANY_KWARGS, "t4")
            .returns("a:t4#4")
            .once()
        )

        # Act
        sync_results = [
            spy.run("t1", job_id=1),
            spy.run("t2", job_id=2),
            spy.run("t3", job_id=3),
            spy.run("t4", job_id=4),
        ]
        async_results = [
            await spy.arun("t1", job_id=1),
            await spy.arun("t2", job_id=2),
            await spy.arun("t3", job_id=3),
            await spy.arun("t4", job_id=4),
        ]

        # Assert
        assert sync_results == ["t1#1", "t2#2", "t3#3", "t4#4"]
        assert async_results == ["a:t1#1", "a:t2#2", "a:t3#3", "a:t4#4"]
        spy.verify()

    async def test_observe_preserves_original_function_identity(self) -> None:
        # Arrange
        svc = MyService()
        spy = DeclarativeSpy(svc)
        spy.observe("greet", Anything())

        # Act
        func = spy.greet
        orig = svc.greet

        # Assert
        attrs = ("__module__", "__name__", "__qualname__", "__doc__", "__annotations__")
        for attr in attrs:
            assert getattr(func, attr) == getattr(orig, attr), f"Mismatch in {attr}"

        assert inspect.signature(func) == inspect.signature(orig), (
            "Mismatch in signature"
        )

    async def test_observe_on_callabale_attribute_no_error(self) -> None:  # noqa: C901
        # Arrange
        class _Callable:
            def __call__(self, *args: Any, **kwds: Any) -> Any:
                return True

        class _AsyncCallable:
            async def __call__(self, *args: Any, **kwds: Any) -> Any:
                return True

        def func() -> bool:
            return True

        async def afunc() -> bool:
            return True

        class _Service:
            class_callable = _Callable()
            aclass_callable = _AsyncCallable()
            class_staticmethod = staticmethod(func)
            aclass_staticmethod = staticmethod(afunc)

            def __init__(self) -> None:
                self.instance_callable = func
                self.ainstance_callable = afunc

            def method(self) -> bool:
                return True

            async def amethod(self) -> bool:
                return True

            @classmethod
            def class_method(cls) -> bool:
                return True

            @classmethod
            async def aclass_method(cls) -> bool:
                return True

            @staticmethod
            def static_method() -> bool:
                return True

            @staticmethod
            async def astatic_method() -> bool:
                return True

        spy = DeclarativeSpy(_Service())

        # Act
        spy.observe("method")
        spy.observe("amethod")
        spy.observe("class_method")
        spy.observe("aclass_method")
        spy.observe("static_method")
        spy.observe("astatic_method")
        spy.observe("class_callable")
        spy.observe("aclass_callable")
        spy.observe("class_staticmethod")
        spy.observe("aclass_staticmethod")
        spy.observe("instance_callable")
        spy.observe("ainstance_callable")

        # Assert
        assert spy.method()
        assert await spy.amethod()
        assert spy.class_method()
        assert await spy.aclass_method()
        assert spy.static_method()
        assert await spy.astatic_method()
        assert spy.class_callable()
        assert await spy.aclass_callable()
        assert spy.class_staticmethod()
        assert await spy.aclass_staticmethod()
        assert spy.instance_callable()
        assert await spy.ainstance_callable()
        spy.verify()

    def test_observe_on_non_callabale_attribute_raises_configuration_error(
        self,
    ) -> None:
        # Arrange
        class _Service:
            class_attr = 0

            def __init__(self) -> None:
                self.instance_attr = 1

            @property
            def value(self) -> int:
                return 999

        spy = DeclarativeSpy(_Service())

        # Act & Assert
        with pytest.raises(
            ConfigurationError,
            match=(
                r"Cannot register observation for non-callable attribute "
                r"'value' of '_Service' \(got int: 999\)"
            ),
        ):
            spy.observe("value")

        with pytest.raises(
            ConfigurationError,
            match=(
                r"Cannot register observation for non-callable attribute "
                r"'class_attr' of '_Service' \(got int: 0\)"
            ),
        ):
            spy.observe("class_attr")

        with pytest.raises(
            ConfigurationError,
            match=(
                r"Cannot register observation for non-callable attribute "
                r"'instance_attr' of '_Service' \(got int: 1\)"
            ),
        ):
            spy.observe("instance_attr")


# ---------------------------------------------------------------------------
# not_before & chained observe
# ---------------------------------------------------------------------------


class TestNotBefore:
    def test_not_before_satisfied_allows_call(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        a = spy.observe("greet", "ada").returns("hello").once()
        spy.observe("process_order", 1).returns("ok").not_before(a)

        # Act
        spy.greet("ada")
        result = spy.process_order(1)

        # Assert
        assert result == "ok"

    def test_not_before_unsatisfied_raises(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        a = spy.observe("greet", "ada").returns("hello").once()
        spy.observe("process_order", 1).returns("ok").not_before(a)

        # Act & Assert
        with pytest.raises(UnexpectedCallError, match="greet"):
            spy.process_order(1)

    def test_not_before_multiple_deps_all_satisfied(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        a = spy.observe("greet", "ada").returns("hello").once()
        b = spy.observe("process_order", 1).returns("ok").once()
        spy.observe("process_order", 2).returns("fail").not_before(a, b)

        # Act
        spy.greet("ada")
        spy.process_order(1)
        result = spy.process_order(2)

        # Assert
        assert result == "fail"

    def test_not_before_multiple_deps_one_unsatisfied(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        a = spy.observe("greet", "ada").returns("hello").once()
        b = spy.observe("process_order", 1).returns("ok").once()
        spy.observe("process_order", 2).returns("fail").not_before(a, b)
        spy.greet("ada")

        # Act & Assert
        with pytest.raises(UnexpectedCallError, match="process_order"):
            spy.process_order(2)

    def test_not_before_chain_transitive(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        a = spy.observe("process_order", 1).returns("ok").once()
        b = spy.observe("greet", "ada").returns("hello").once().not_before(a)
        spy.observe("greet", "bob").returns("hello").not_before(b)

        # Act & Assert
        with pytest.raises(UnexpectedCallError):
            spy.greet("bob")

        spy.process_order(1)
        with pytest.raises(UnexpectedCallError):
            spy.greet("bob")

        spy.greet("ada")
        result = spy.greet("bob")

        # Assert
        assert result == "hello"

    def test_not_before_cross_spy(self) -> None:
        # Arrange
        spy1 = DeclarativeSpy(MyService())
        spy2 = DeclarativeSpy(MyService())
        a = spy1.observe("process_order", 1).returns("ok").once()
        spy2.observe("greet", "ada").returns("hello").not_before(a)

        # Act & Assert
        with pytest.raises(UnexpectedCallError):
            spy2.greet("ada")

        # Act
        spy1.process_order(1)
        result = spy2.greet("ada")

        # Assert
        assert result == "hello"

    def test_not_before_maybe_uncalled_satisfies_dep(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        a = spy.observe("greet", "ada").returns("hello").maybe()
        spy.observe("process_order", 1).returns("ok").not_before(a)

        # Act
        result = spy.process_order(1)

        # Assert
        assert result == "ok"

    def test_not_before_never_uncalled_satisfies_dep(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        a = spy.observe("greet", "ada").never()
        spy.observe("process_order", 1).returns("ok").not_before(a)

        # Act
        result = spy.process_order(1)

        # Assert
        assert result == "ok"

    def test_not_before_never_violated_blocks_dep(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        a = spy.observe("greet", "ada").never()
        spy.observe("process_order", 1).returns("ok").not_before(a)

        # Act & Assert
        with pytest.raises(UnexpectedCallError):
            spy.greet("ada")

        with pytest.raises(UnexpectedCallError, match="greet"):
            spy.process_order(1)

    def test_not_before_cycle_raises_config_error(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        a = spy.observe("greet", "ada").returns("hello")
        b = spy.observe("process_order", 1).returns("ok")
        a.not_before(b)

        # Act & Assert
        with pytest.raises(ConfigurationError, match=r"[Cc]ycle"):
            b.not_before(a)

    def test_not_before_self_dep_raises_config_error(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        a = spy.observe("greet", "ada").returns("hello")

        # Act & Assert
        with pytest.raises(ConfigurationError, match=r"[Cc]ycle"):
            a.not_before(a)

    def test_not_before_returns_self_for_chaining(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        a = spy.observe("greet", "ada").returns("hello").once()
        b = spy.observe("process_order", 1)

        # Act
        result = b.not_before(a).returns("ok")

        # Assert
        assert result is b

    def test_not_before_does_not_affect_verify(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        a = spy.observe("greet", "ada").returns("hello").once()
        spy.observe("process_order", 1).returns("ok").once().not_before(a)

        # Act & Assert
        with pytest.raises(UnsatisfiedObservationError):
            spy.verify()

    def test_chained_observe_forwards_args_and_enforces_order(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        (
            spy.observe("process_order", 1)
            .returns("ok")
            .once()
            .observe("greet", name="ada")
            .returns("hello")
            .once()
        )

        # Act & Assert
        with pytest.raises(UnexpectedCallError, match="process_order"):
            spy.greet(name="ada")

        assert spy.process_order(1) == "ok"
        assert spy.greet(name="ada") == "hello"
        spy.verify()


# ---------------------------------------------------------------------------
# in_order
# ---------------------------------------------------------------------------


class TestInOrder:
    def test_in_order_enforces_sequence(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        a = spy.observe("greet", "ada").returns("hello").once()
        b = spy.observe("process_order", 1).returns("ok").once()
        c = spy.observe("process_order", 2).returns("fail").once()
        in_order(a, b, c)

        # Act
        spy.greet("ada")
        spy.process_order(1)
        result = spy.process_order(2)

        # Assert
        assert result == "fail"

    def test_in_order_violation_raises(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        a = spy.observe("greet", "ada").returns("hello").once()
        b = spy.observe("process_order", 1).returns("ok").once()
        c = spy.observe("process_order", 2).returns("fail").once()
        in_order(a, b, c)
        spy.greet("ada")

        # Act & Assert
        with pytest.raises(UnexpectedCallError, match="process_order"):
            spy.process_order(2)

    def test_in_order_single_arg_noop(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        a = spy.observe("greet", "ada").returns("hello").once()

        # Act
        in_order(a)

        # Assert
        assert list(a.requires) == []

    def test_in_order_empty_noop(self) -> None:
        in_order()

    def test_in_order_cross_spy(self) -> None:
        # Arrange
        spy1 = DeclarativeSpy(MyService())
        spy2 = DeclarativeSpy(MyService())
        a = spy1.observe("process_order", 1).returns("ok").once()
        b = spy2.observe("greet", "ada").returns("hello").once()
        in_order(a, b)

        # Act & Assert
        with pytest.raises(UnexpectedCallError):
            spy2.greet("ada")

        # Act
        spy1.process_order(1)
        result = spy2.greet("ada")

        # Assert
        assert result == "hello"

    def test_in_order_cross_mock_and_spy(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        spy = DeclarativeSpy(MyService())
        a = mock.expect("do_something").returns("a").once()
        b = spy.observe("greet", "ada").returns("hello").once()
        in_order(a, b)

        # Act & Assert
        with pytest.raises(UnexpectedCallError):
            spy.greet("ada")

        # Act
        mock.do_something()
        result = spy.greet("ada")

        # Assert
        assert result == "hello"

    def test_in_order_with_quantifiers(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        a = spy.observe("process_order", 1).returns("ok").returns("fail").times(2)
        b = spy.observe("greet", "ada").returns("hello").once()
        in_order(a, b)

        # Act
        spy.process_order(1)

        # Act & Assert
        with pytest.raises(UnexpectedCallError, match="process_order"):
            spy.greet("ada")

        # Act
        spy.process_order(1)
        result = spy.greet("ada")

        # Assert
        assert result == "hello"

    def test_in_order_and_not_before_across_distinct_typed_specs(self) -> None:
        # Arrange
        class _Audit:
            def record(self, event: str) -> bool:
                return bool(event)

        mock = DeclarativeMock(MyService)
        spy = DeclarativeSpy(_Audit())
        step1 = mock.expect(MyService.do_something).returns("a").once()
        step2 = mock.expect(MyService.greet, "ada").returns("hi").once()
        step3 = spy.observe(_Audit.record, "done").returns(True).once()
        in_order(step1, step2)
        step3.not_before(step1, step2)

        # Act & Assert
        with pytest.raises(UnexpectedCallError):
            spy.record("done")

        assert mock.do_something() == "a"
        assert mock.greet("ada") == "hi"
        assert spy.record("done") is True
        mock.verify()
        spy.verify()


# ---------------------------------------------------------------------------
# Protocol fixtures & tests for DeclarativeSpy
# ---------------------------------------------------------------------------


class RealSyncUoW:
    def __init__(self, *, suppress: bool = False, resource: object = None) -> None:
        self.entered = False
        self.exited = False
        self.committed = False
        self._suppress = suppress
        self._resource = resource

    def __enter__(self) -> object:
        self.entered = True
        return self if self._resource is None else self._resource

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> bool | None:
        self.exited = True
        return self._suppress

    def commit(self) -> str:
        self.committed = True
        return "committed"


class RealAsyncUoW:
    def __init__(self, *, suppress: bool = False, resource: object = None) -> None:
        self.entered = False
        self.exited = False
        self.committed = False
        self._suppress = suppress
        self._resource = resource

    async def __aenter__(self) -> object:
        self.entered = True
        return self if self._resource is None else self._resource

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> bool | None:
        self.exited = True
        return self._suppress

    async def commit(self) -> str:
        self.committed = True
        return "committed"


class RealSyncIterator:
    def __init__(self, items: list[int]) -> None:
        self._items = items
        self._idx = 0

    def __iter__(self) -> RealSyncIterator:
        return self

    def __next__(self) -> int:
        if self._idx >= len(self._items):
            raise StopIteration

        val = self._items[self._idx]
        self._idx += 1
        return val


class RealAsyncIterator:
    def __init__(self, items: list[str]) -> None:
        self._items = items
        self._idx = 0

    def __aiter__(self) -> RealAsyncIterator:
        return self

    async def __anext__(self) -> str:
        if self._idx >= len(self._items):
            raise StopAsyncIteration

        val = self._items[self._idx]
        self._idx += 1
        return val


class RealSyncCallable:
    def __call__(self, x: int) -> int:
        if x < 0:
            raise ValueError("negative")

        return x * 2


class RealAsyncCallable:
    async def __call__(self, x: int) -> int:
        if x < 0:
            raise ValueError("negative")

        return x * 2


class TestSpyProtocols:
    def test_protocol_isinstance_and_callable_fidelity(self) -> None:
        # Arrange
        plain = DeclarativeSpy(MyService())
        sync_uow = DeclarativeSpy(RealSyncUoW())
        async_uow = DeclarativeSpy(RealAsyncUoW())
        sync_iter = DeclarativeSpy(RealSyncIterator([]))
        async_iter = DeclarativeSpy(RealAsyncIterator([]))
        sync_fn = DeclarativeSpy(RealSyncCallable())
        async_fn = DeclarativeSpy(RealAsyncCallable())

        # Assert
        assert isinstance(plain, MyService)
        assert not isinstance(plain, AbstractContextManager)
        assert not isinstance(plain, AbstractAsyncContextManager)
        assert not isinstance(plain, Iterable)
        assert not isinstance(plain, AsyncIterable)
        assert not callable(plain)

        assert isinstance(sync_uow, RealSyncUoW)
        assert isinstance(sync_uow, AbstractContextManager)
        assert not isinstance(sync_uow, AbstractAsyncContextManager)

        assert isinstance(async_uow, RealAsyncUoW)
        assert isinstance(async_uow, AbstractAsyncContextManager)
        assert not isinstance(async_uow, AbstractContextManager)

        assert isinstance(sync_iter, Iterable)
        assert isinstance(sync_iter, Iterator)

        assert isinstance(async_iter, AsyncIterable)
        assert isinstance(async_iter, AsyncIterator)

        assert callable(sync_fn)
        assert isinstance(sync_fn, Callable)
        assert not inspect.iscoroutinefunction(sync_fn.__call__)

        assert callable(async_fn)
        assert isinstance(async_fn, Callable)
        assert inspect.iscoroutinefunction(async_fn.__call__)

        bare = object.__new__(DeclarativeSpy)
        assert bare.__class__ is DeclarativeSpy

    def test_sync_cm_passthrough_and_observation(self) -> None:
        # Arrange: self-returning CM keeps spy active inside `with`
        real = RealSyncUoW()
        spy = DeclarativeSpy(real)
        spy.observe(RealSyncUoW.commit).returns("committed").once()

        # Act
        with spy as tx:
            assert tx is spy
            assert tx.commit() == "committed"

        # Assert
        assert real.entered
        assert real.exited
        assert real.committed
        spy.verify()

        # Arrange: separate resource returned as-is
        token = object()
        spy_res = DeclarativeSpy(RealSyncUoW(resource=token))
        spy_res.observe(RealSyncUoW.__enter__).returns(token).once()
        spy_res.observe(RealSyncUoW.__exit__, None, None, None).returns(False).once()

        # Act
        with spy_res as res:
            assert res is token

        # Assert
        spy_res.verify()

    async def test_async_cm_passthrough_and_observation(self) -> None:
        # Arrange: self-returning async CM keeps spy active inside `async with`
        real = RealAsyncUoW()
        spy = DeclarativeSpy(real)
        spy.observe(RealAsyncUoW.__aenter__).returns(real).once()
        spy.observe(RealAsyncUoW.commit).returns("committed").once()
        spy.observe(RealAsyncUoW.__aexit__, None, None, None).returns(False).once()

        # Act
        async with spy as tx:
            assert tx is spy
            assert await tx.commit() == "committed"

        # Assert
        assert real.entered
        assert real.exited
        spy.verify()

        # Arrange: unhooked passthrough with separate resource
        token = object()
        spy_res = DeclarativeSpy(RealAsyncUoW(resource=token))
        async with spy_res as res:
            assert res is token

    def test_sync_iterator_passthrough_and_observation(self) -> None:
        # Arrange: unhooked passthrough
        spy_plain = DeclarativeSpy(RealSyncIterator([1, 2]))
        assert list(spy_plain) == [1, 2]

        # Arrange: hooked __next__ intercepts through self-returning __iter__
        spy = DeclarativeSpy(RealSyncIterator([10, 20]))
        spy.observe(RealSyncIterator.__next__).returns(10).returns(20).raises(
            StopIteration
        ).times(3)

        # Act
        items = list(spy)

        # Assert
        assert items == [10, 20]
        spy.verify()

    async def test_async_iterator_passthrough_and_observation(self) -> None:
        # Arrange: unhooked passthrough
        spy_plain = DeclarativeSpy(RealAsyncIterator(["a", "b"]))
        assert [x async for x in spy_plain] == ["a", "b"]

        # Arrange: hooked __anext__ intercepts through self-returning __aiter__
        spy = DeclarativeSpy(RealAsyncIterator(["x", "y"]))
        spy.observe(RealAsyncIterator.__anext__).returns("x").returns("y").raises(
            StopAsyncIteration
        ).times(3)

        # Act
        items = [x async for x in spy]

        # Assert
        assert items == ["x", "y"]
        spy.verify()

    def test_sync_callable_passthrough_strict_and_observation(self) -> None:
        # Arrange: non-strict passthrough
        spy = DeclarativeSpy(RealSyncCallable())
        assert spy(5) == 10

        # Arrange: strict mode rejects unhooked __call__
        strict_spy = DeclarativeSpy(RealSyncCallable(), strict=True)
        with pytest.raises(UnregisteredCallError, match="__call__"):
            strict_spy(5)

        # Arrange: hooked observation for return and raise
        spy.observe(RealSyncCallable.__call__, 3).returns(6).once()
        spy.observe(RealSyncCallable.__call__, -1).raises(
            ValueError, match="negative"
        ).once()

        # Act & Assert
        assert spy(3) == 6
        with pytest.raises(ValueError, match="negative"):
            spy(-1)
        spy.verify()

    async def test_async_callable_passthrough_strict_and_observation(self) -> None:
        # Arrange: non-strict passthrough
        spy = DeclarativeSpy(RealAsyncCallable())
        assert await spy(5) == 10

        # Arrange: strict mode rejects unhooked __call__
        strict_spy = DeclarativeSpy(RealAsyncCallable(), strict=True)
        with pytest.raises(UnregisteredCallError, match="__call__"):
            await strict_spy(5)

        # Arrange: hooked observation for return and raise
        spy.observe(RealAsyncCallable.__call__, 4).returns(8).once()
        spy.observe(RealAsyncCallable.__call__, -2).raises(
            ValueError, match="negative"
        ).once()

        # Act & Assert
        assert await spy(4) == 8
        with pytest.raises(ValueError, match="negative"):
            await spy(-2)
        spy.verify()

    async def test_standalone_async_function_spy(self) -> None:
        # Arrange
        async def double(x: int) -> int:
            return x * 2

        spy = DeclarativeSpy(double)
        spy.observe("__call__", 6).returns(12).once()

        # Act
        result = await spy(6)

        # Assert
        assert result == 12
        spy.verify()

    def test_standalone_sync_function_spy(self) -> None:
        # Arrange
        def double(x: int) -> int:
            return x * 2

        spy = DeclarativeSpy(double)
        spy.observe("__call__", 6).returns(12).once()

        # Act
        result = spy(6)

        # Assert
        assert result == 12
        spy.verify()

    def test_sync_cm_exception_suppression_and_enter_failure(self) -> None:
        # Arrange: body raises, __exit__ suppresses it
        real = RealSyncUoW(suppress=True)
        spy = DeclarativeSpy(real)
        spy.observe(RealSyncUoW.__enter__).returns(real).once()
        spy.observe(RealSyncUoW.__exit__, ValueError, Anything(), Anything()).returns(
            True
        ).once()

        # Act
        with spy:
            raise ValueError("suppressed")

        # Assert
        assert real.entered
        assert real.exited
        spy.verify()

        # Arrange: __enter__ raises
        class FailingSyncUoW(RealSyncUoW):
            def __enter__(self) -> object:
                raise RuntimeError("enter failed")

        failing_spy = DeclarativeSpy(FailingSyncUoW())
        failing_spy.observe(FailingSyncUoW.__enter__).raises(
            RuntimeError, match="enter failed"
        ).once()

        # Act & Assert
        with pytest.raises(RuntimeError, match="enter failed"), failing_spy:
            pass  # pragma: no cover
        failing_spy.verify()

    async def test_async_cm_exception_suppression_and_enter_failure(self) -> None:
        # Arrange: body raises, __aexit__ suppresses it
        real = RealAsyncUoW(suppress=True)
        spy = DeclarativeSpy(real)
        spy.observe(RealAsyncUoW.__aenter__).returns(real).once()
        spy.observe(RealAsyncUoW.__aexit__, ValueError, Anything(), Anything()).returns(
            True
        ).once()

        # Act
        async with spy:
            raise ValueError("suppressed")

        # Assert
        assert real.entered
        assert real.exited
        spy.verify()

        # Arrange: __aenter__ raises
        class FailingAsyncUoW(RealAsyncUoW):
            async def __aenter__(self) -> object:
                raise RuntimeError("aenter failed")

        failing_spy = DeclarativeSpy(FailingAsyncUoW())
        failing_spy.observe(FailingAsyncUoW.__aenter__).raises(
            RuntimeError, match="aenter failed"
        ).once()

        # Act & Assert
        with pytest.raises(RuntimeError, match="aenter failed"):
            async with failing_spy:
                pass  # pragma: no cover
        failing_spy.verify()

    def test_strict_mode_allows_unhooked_cm_and_iterator_dunders(self) -> None:
        # Arrange
        uow_spy = DeclarativeSpy(RealSyncUoW(), strict=True)
        iter_spy = DeclarativeSpy(RealSyncIterator([1, 2]), strict=True)

        # Act & Assert
        with uow_spy as tx:
            assert tx is uow_spy

        assert list(iter_spy) == [1, 2]

    def test_non_protocol_object_rejects_protocol_operations_and_observe(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())

        # Act & Assert
        with pytest.raises(AttributeError):
            spy.observe("__call__")

        with pytest.raises(TypeError), spy:  # type: ignore[attr-defined]
            pass

        with pytest.raises(TypeError):
            iter(spy)  # type: ignore[call-overload]

        with pytest.raises(TypeError):
            spy()  # type: ignore[operator]

    def test_descriptor_staticmethod_classmethod_and_partial_dunders(self) -> None:
        # Arrange: @staticmethod __call__
        class StaticCallable:
            @staticmethod
            def __call__(x: int) -> int:
                return x * 3

        static_spy = DeclarativeSpy(StaticCallable())
        static_spy.observe("__call__", 4).returns(12).once()

        # Arrange: non-descriptor callable object as __call__
        class Adder:
            def __call__(self, x: int) -> int:
                return x + 10

        class CallableAttrClass:
            __call__ = Adder()

        attr_spy = DeclarativeSpy(CallableAttrClass())
        attr_spy.observe("__call__", 5).returns(15).once()

        # Arrange: standalone functools.partial
        partial_spy = DeclarativeSpy(partial(lambda a, b: a + b, 10))
        partial_spy.observe("__call__", 5).returns(15).once()

        # Arrange: custom descriptor as __call__
        class CallableDescriptor:
            def __get__(self, obj: object, objtype: type | None = None) -> object:
                if obj is None:
                    return self

                return lambda x: x + 100

        class DescriptorCallable:
            __call__ = CallableDescriptor()

        descr_spy = DeclarativeSpy(DescriptorCallable())
        descr_spy.observe("__call__", 7).returns(107).once()

        # Arrange: @staticmethod and @classmethod context managers
        class StaticCM:
            @staticmethod
            def __enter__() -> str:
                return "static-entered"

            @staticmethod
            def __exit__(
                exc_type: type[BaseException] | None,
                exc_val: BaseException | None,
                exc_tb: TracebackType | None,
            ) -> bool:
                return False

        class ClassMethodCM:
            @classmethod
            def __enter__(cls) -> str:
                return cls.__name__

            @classmethod
            def __exit__(
                cls,
                exc_type: type[BaseException] | None,
                exc_val: BaseException | None,
                exc_tb: TracebackType | None,
            ) -> bool:
                return False

        static_cm_spy = DeclarativeSpy(StaticCM())
        static_cm_spy.observe("__enter__").returns("static-entered").once()
        static_cm_spy.observe("__exit__", None, None, None).returns(False).once()

        cls_cm_spy = DeclarativeSpy(ClassMethodCM())
        cls_cm_spy.observe("__enter__").returns("ClassMethodCM").once()
        cls_cm_spy.observe("__exit__", None, None, None).returns(False).once()

        # Act & Assert
        assert static_spy(4) == 12
        assert attr_spy(5) == 15
        assert partial_spy(5) == 15
        assert descr_spy(7) == 107

        with static_cm_spy as val:
            assert val == "static-entered"

        with cls_cm_spy as val:
            assert val == "ClassMethodCM"

        static_spy.verify()
        attr_spy.verify()
        partial_spy.verify()
        descr_spy.verify()
        static_cm_spy.verify()
        cls_cm_spy.verify()

    def test_instance_dict_dunders_do_not_leak_to_spy_protocols(self) -> None:
        # Arrange
        ns = SimpleNamespace(__enter__=lambda: 1, __exit__=lambda *a: False)
        spy = DeclarativeSpy(ns)

        # Assert
        assert not isinstance(spy, AbstractContextManager)
        with pytest.raises(TypeError), spy:  # type: ignore[attr-defined]
            pass

    async def test_instance_shadowed_call_does_not_fool_sync_async_dispatch(
        self,
    ) -> None:
        # Arrange: async callable with sync attribute shadowing __call__ on instance
        async_obj = RealAsyncCallable()
        async_obj.__dict__["__call__"] = lambda x: x + 999
        async_spy = DeclarativeSpy(async_obj)
        async_spy.observe("__call__", 3).returns(6).once()

        # Arrange: sync callable with async attribute shadowing __call__ on instance
        async def decoy(x: int) -> int:
            return x + 999

        sync_obj = RealSyncCallable()
        sync_obj.__dict__["__call__"] = decoy
        sync_spy = DeclarativeSpy(sync_obj)
        sync_spy.observe("__call__", 3).returns(6).once()

        # Act & Assert
        assert await async_spy(3) == 6
        assert sync_spy(3) == 6
        async_spy.verify()
        sync_spy.verify()

    async def test_non_descriptor_async_callable_attribute_on_spy(self) -> None:
        # Arrange
        class AsyncAdder:
            async def __call__(self, x: int) -> int:
                return x + 50

        class Holder:
            __call__ = AsyncAdder()

        spy = DeclarativeSpy(Holder())
        spy.observe("__call__", 7).returns(57).once()

        # Act
        result = await spy(7)

        # Assert
        assert result == 57
        spy.verify()

    def test_str_dunder_passthrough_and_hooked_observation(self) -> None:
        # Arrange
        class Order:
            def __str__(self) -> str:
                return "order-42"

        spy = DeclarativeSpy(Order())

        # Assert: unhooked str() delegates to wrapped object
        assert str(spy) == "order-42"
        assert repr(spy).startswith("DeclarativeSpy(obj=")

        # Arrange: hooked __str__
        spy.observe("__str__").returns("order-42").once()

        # Act & Assert
        assert str(spy) == "order-42"
        spy.verify()


# ---------------------------------------------------------------------------
# Unregistering observations (unobserve)
# ---------------------------------------------------------------------------


class TestUnobserve:
    def test_unobserve_by_string_removes_observations_and_restores_passthrough(
        self,
    ) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe("process_order", 1).returns("ok").once()
        spy.observe("process_order", 2).returns("ok").once()

        # Act
        returned = spy.unobserve("process_order")

        # Assert
        assert returned is spy
        spy.verify()
        assert spy.process_order(99) == "ok"

    def test_unobserve_by_method_reference_and_re_observe(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe(MyService.process_order, 1).returns("wrong").once()

        # Act
        spy.unobserve(MyService.process_order).observe(
            MyService.process_order, 1
        ).returns("ok").once()

        # Assert
        assert spy.process_order(1) == "ok"
        spy.verify()

    def test_unobserve_leaves_other_method_observations_intact(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe(MyService.do_something).returns("ignored").once()
        spy.observe(MyService.process_order, 7).returns("ok").once()

        # Act
        spy.unobserve(MyService.do_something)

        # Assert
        assert spy.process_order(7) == "ok"
        spy.verify()

    def test_unobserve_none_clears_all_observations(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())
        spy.observe(MyService.do_something).returns("a").once()
        spy.observe(MyService.process_order, 1).returns("b").once()

        # Act
        returned = spy.unobserve()

        # Assert
        assert returned is spy
        spy.verify()
        assert spy.process_order(99) == "ok"

    def test_unobserve_in_strict_mode_blocks_subsequent_calls(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService(), strict=True)
        spy.observe(MyService.do_something).returns("real").once()

        # Act
        spy.unobserve(MyService.do_something)

        # Assert
        spy.verify()
        with pytest.raises(UnregisteredCallError, match="do_something"):
            spy.do_something()

    @pytest.mark.parametrize("name", ["observe", "unobserve", "verify"])
    def test_unobserve_reserved_dsl_name_raises_configuration_error(
        self, name: str
    ) -> None:
        # Arrange
        class WithReserved:
            def observe(self) -> None:
                pass

            def unobserve(self) -> None:
                pass

            def verify(self) -> None:
                pass

        spy = DeclarativeSpy(WithReserved())

        # Act & Assert
        with pytest.raises(ConfigurationError, match=name):
            spy.unobserve(name)

    def test_unobserve_nonspec_name_raises_attribute_error(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())

        # Act & Assert
        with pytest.raises(AttributeError):
            spy.unobserve("nonexistent")

    def test_unobserve_non_callable_attribute_raises_configuration_error(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())

        # Act & Assert
        with pytest.raises(ConfigurationError, match="non-callable"):
            spy.unobserve("value")

    def test_unobserve_when_not_registered_raises_configuration_error(self) -> None:
        # Arrange
        spy = DeclarativeSpy(MyService())

        # Act & Assert
        with pytest.raises(ConfigurationError, match="not registered"):
            spy.unobserve(MyService.do_something)
