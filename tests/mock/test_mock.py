"""Integration tests for DeclarativeMock."""

from __future__ import annotations

import inspect
from abc import ABC, abstractmethod
from collections.abc import (
    AsyncIterable,
    AsyncIterator,
    Callable,
    Iterable,
    Iterator,
)
from contextlib import AbstractAsyncContextManager, AbstractContextManager
from enum import Enum
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, Mock, NonCallableMagicMock

import pytest

from dmock import (
    ANY_ARGS,
    ANY_KWARGS,
    Anything,
    AnythingOfType,
    LessThan,
    MatchedBy,
)
from dmock._dunder import EmptyAsyncIterator, ProtocolInspector
from dmock._exceptions import (
    BlockedCallError,
    ConfigurationError,
    NoMatchingCallError,
    UnexpectedCallError,
    UnregisteredCallError,
    UnsatisfiedExpectationError,
)
from dmock._interaction import in_order
from dmock._mock import DeclarativeMock, dmock


if TYPE_CHECKING:
    from types import TracebackType


# ---------------------------------------------------------------------------
# Spec fixture
# ---------------------------------------------------------------------------


class MyService(ABC):
    @abstractmethod
    def process_order(self, order_id: int) -> str: ...
    @abstractmethod
    async def aprocess_order(self, order_id: int) -> str: ...
    @abstractmethod
    def do_something(self) -> str: ...
    @abstractmethod
    def greet(self, name: str) -> str: ...

    @property
    def value(self) -> int:
        raise NotImplementedError


# ---------------------------------------------------------------------------
# dmock()
# ---------------------------------------------------------------------------


class TestDmockFactory:
    def test_returns_a_working_mock_of_the_spec(self) -> None:
        # Arrange
        mock = dmock(MyService)
        mock.expect("process_order", 123).returns("ok")

        # Act
        result = mock.process_order(123)

        # Assert
        assert isinstance(mock, DeclarativeMock)
        assert repr(mock) == "DeclarativeMock(spec=MyService)"
        assert result == "ok"


# ---------------------------------------------------------------------------
# Basic dispatch
# ---------------------------------------------------------------------------


class TestBasicDispatch:
    def test_returns_configured_value(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect(MyService.process_order, 123).returns("ok")

        # Act
        result = mock.process_order(123)

        # Assert
        assert result == "ok"

    async def test_async_returns_configured_value(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("aprocess_order", 123).returns("ok")

        # Act
        result = await mock.aprocess_order(123)

        # Assert
        assert result == "ok"

    def test_raises_exception_instance(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("do_something").raises(ValueError("boom"))

        # Act & Assert
        with pytest.raises(ValueError, match="boom"):
            mock.do_something()

    def test_raises_exception_type(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("do_something").raises(ValueError)

        # Act & Assert
        with pytest.raises(ValueError, match=r".*"):
            mock.do_something()

    def test_runs_callable_receives_call_args(self) -> None:
        # Arrange
        received: list[str] = []

        def capture(name: str) -> str:
            received.append(name)
            return name

        mock = DeclarativeMock(MyService)
        mock.expect("greet", Anything()).runs(capture)

        # Act
        mock.greet("hi")

        # Assert
        assert received == ["hi"]

    def test_runs_returns_callable_result(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)

        def upper(name: str) -> str:
            return name.upper()

        mock.expect("greet", Anything()).runs(upper)

        # Act
        result = mock.greet("hi")

        # Assert
        assert result == "HI"

    def test_default_outcome_delegates_to_mock(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("do_something")

        # Act
        result = mock.do_something()

        # Assert
        assert isinstance(result, (Mock, MagicMock, NonCallableMagicMock))

    def test_chained_returns_consumed_in_order(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("do_something").returns("a").returns("b")

        # Act
        first = mock.do_something()
        second = mock.do_something()

        # Assert
        assert first == "a"
        assert second == "b"

    def test_last_outcome_repeats_beyond_list(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("do_something").returns("a").returns("b").at_least(1)

        # Act
        first = mock.do_something()
        second = mock.do_something()
        third = mock.do_something()

        # Assert
        assert first == "a"
        assert second == "b"
        assert third == "b"


# ---------------------------------------------------------------------------
# Whitelist proxy
# ---------------------------------------------------------------------------


class TestWhitelistProxy:
    def test_call_without_expect_raises(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)

        # Act & Assert
        with pytest.raises(UnexpectedCallError):
            mock.process_order(1)

    def test_attribute_access_without_expect_raises(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)

        # Act & Assert
        with pytest.raises(UnexpectedCallError):
            _ = mock.process_order

    def test_nonexistent_attr_raises_attribute_error(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)

        # Act & Assert
        with pytest.raises(AttributeError):
            _ = mock.nonexistent

    def test_repr_works_without_expect(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)

        # Act
        result = repr(mock)

        # Assert
        assert "MyService" in result

    def test_dunder_passthrough_via_getattr(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)

        # Act
        cls = mock.__class__

        # Assert
        assert cls is not None

    def test_dunder_attribute_delegates_to_internal_mock(self) -> None:
        # Arrange
        class WithCustomDunder:
            def __custom__(self) -> str:
                return "ok"

        mock = DeclarativeMock(WithCustomDunder)

        # Act
        dunder = mock.__custom__

        # Assert
        assert callable(dunder)


# ---------------------------------------------------------------------------
# Order and selection (per-name)
# ---------------------------------------------------------------------------


class TestOrderAndSelection:
    def test_first_matching_non_exhausted_wins(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("process_order", 1).returns("one")
        mock.expect("process_order", 2).returns("two")

        # Act
        two = mock.process_order(2)
        one = mock.process_order(1)

        # Assert
        assert two == "two"
        assert one == "one"

    def test_exhausted_expectation_skipped(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("process_order", 1).returns("first").once()
        mock.expect("process_order", 1).returns("second").once()

        # Act
        first = mock.process_order(1)
        second = mock.process_order(1)

        # Assert
        assert first == "first"
        assert second == "second"

    def test_order_same_args_registration_order(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("do_something").returns("alpha").once()
        mock.expect("do_something").returns("beta").once()

        # Act
        first = mock.do_something()
        second = mock.do_something()

        # Assert
        assert first == "alpha"
        assert second == "beta"

    def test_never_blocks_matching_call(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("do_something").never()

        # Act & Assert
        with pytest.raises(UnexpectedCallError):
            mock.do_something()

    def test_never_after_once_guards_extra_calls(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("do_something").returns("ok").once()
        mock.expect("do_something").never()

        # Act
        result = mock.do_something()

        # Assert
        assert result == "ok"

        # Act & Assert
        with pytest.raises(UnexpectedCallError):
            mock.do_something()

    def test_different_methods_independent_order(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("process_order", 1).returns("processed")
        mock.expect("do_something").returns("done")

        # Act
        done = mock.do_something()
        processed = mock.process_order(1)

        # Assert
        assert done == "done"
        assert processed == "processed"


# ---------------------------------------------------------------------------
# Unexpected calls (with expectations registered)
# ---------------------------------------------------------------------------


class TestUnexpectedCallsWithExpectations:
    def test_unmatched_args_raises(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("process_order", 99).returns("x")

        # Act & Assert
        with pytest.raises(UnexpectedCallError):
            mock.process_order(1)

    def test_all_exhausted_raises(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("do_something").returns("ok").once()
        mock.do_something()

        # Act & Assert
        with pytest.raises(UnexpectedCallError):
            mock.do_something()


# ---------------------------------------------------------------------------
# Error diagnostics
# ---------------------------------------------------------------------------


class TestErrorDiagnostics:
    def test_unregistered_name(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)

        # Act & Assert
        with pytest.raises(UnexpectedCallError) as exc_info:
            mock.do_something()

        assert type(exc_info.value) is UnregisteredCallError
        assert str(exc_info.value) == (
            "Unexpected call: 'do_something' has no registered interaction."
        )

    def test_args_mismatch_lists_candidate(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("process_order", 99).returns("x")

        # Act & Assert
        with pytest.raises(UnexpectedCallError) as exc_info:
            mock.process_order(1)

        assert type(exc_info.value) is NoMatchingCallError
        assert str(exc_info.value) == (
            "Unexpected call: 'process_order' called with args=(1,), kwargs={} "
            "- no matching non-exhausted interaction.\n"
            "Candidates:\n"
            "  Expectation(process_order(99)) - args mismatch\n"
            "Call history:\n"
            "  1. process_order(1)"
        )

    def test_exhausted_lists_candidate_with_counts(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("do_something").returns("ok").once()
        mock.do_something()

        # Act & Assert
        with pytest.raises(UnexpectedCallError) as exc_info:
            mock.do_something()

        assert type(exc_info.value) is NoMatchingCallError
        assert str(exc_info.value) == (
            "Unexpected call: 'do_something' called with args=(), kwargs={} "
            "- no matching non-exhausted interaction.\n"
            "Candidates:\n"
            "  Expectation(do_something()) - exhausted (1/1 calls)\n"
            "Call history:\n"
            "  1. do_something()\n"
            "  2. do_something()"
        )

    def test_multiple_candidates_mix_exhausted_and_mismatch(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("process_order", 1).returns("a").once()
        mock.expect("process_order", 2).returns("b")
        mock.process_order(1)

        # Act & Assert
        with pytest.raises(UnexpectedCallError) as exc_info:
            mock.process_order(3)

        assert type(exc_info.value) is NoMatchingCallError
        assert str(exc_info.value) == (
            "Unexpected call: 'process_order' called with args=(3,), kwargs={} "
            "- no matching non-exhausted interaction.\n"
            "Candidates:\n"
            "  Expectation(process_order(1)) - exhausted (1/1 calls)\n"
            "  Expectation(process_order(2)) - args mismatch\n"
            "Call history:\n"
            "  1. process_order(1)\n"
            "  2. process_order(3)"
        )

    def test_blocked_by_prerequisite_uses_shared_format(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        init = mock.expect("do_something").returns("a").once()
        mock.expect("process_order", 1).returns("b").not_before(init)

        # Act & Assert
        with pytest.raises(UnexpectedCallError) as exc_info:
            mock.process_order(1)

        assert type(exc_info.value) is BlockedCallError
        assert str(exc_info.value) == (
            "Out-of-order call: 'process_order' called with args=(1,), kwargs={}\n"
            "  Expectation(process_order(1)) - blocked by do_something "
            "(expected exactly 1 call(s), got 0)\n"
            "Call history:\n"
            "  1. process_order(1)"
        )

    def test_verify_reports_expected_and_got(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("do_something").returns("ok").twice()
        mock.do_something()

        # Act & Assert
        with pytest.raises(UnsatisfiedExpectationError) as exc_info:
            mock.verify()

        assert str(exc_info.value) == (
            "Unsatisfied expectations:\n"
            "  Expectation(do_something()) - expected exactly 2 call(s), got 1\n"
            "Call history:\n"
            "  1. do_something()"
        )

    def test_verify_at_least_uses_quantifier_description(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("do_something").returns("ok").at_least(2)
        mock.do_something()

        # Act & Assert
        with pytest.raises(UnsatisfiedExpectationError) as exc_info:
            mock.verify()

        assert str(exc_info.value) == (
            "Unsatisfied expectations:\n"
            "  Expectation(do_something()) - expected at least 2 call(s), got 1\n"
            "Call history:\n"
            "  1. do_something()"
        )


# ---------------------------------------------------------------------------
# Quantifier verification via verify()
# ---------------------------------------------------------------------------


class TestAssertExpectations:
    def test_all_satisfied_passes(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("do_something").returns("ok").once()
        mock.do_something()

        # Act
        mock.verify()

    def test_unsatisfied_once_raises(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("do_something").returns("ok").once()

        # Act & Assert
        with pytest.raises(UnsatisfiedExpectationError):
            mock.verify()

    def test_maybe_uncalled_passes(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("do_something").returns("ok").maybe()

        # Act
        mock.verify()

    def test_never_uncalled_passes(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("do_something").never()

        # Act
        mock.verify()

    def test_at_least_not_met_raises(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("do_something").returns("ok").at_least(2)
        mock.do_something()

        # Act & Assert
        with pytest.raises(UnsatisfiedExpectationError):
            mock.verify()

    def test_between_satisfied(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("do_something").returns("ok").between(1, 3)
        mock.do_something()
        mock.do_something()

        # Act
        mock.verify()

    def test_mixed_satisfied_and_unsatisfied_lists_all(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("do_something").returns("ok").once()
        mock.expect("process_order", 1).returns("x").once()
        mock.do_something()

        # Act & Assert
        with pytest.raises(UnsatisfiedExpectationError) as exc_info:
            mock.verify()

        assert "process_order" in str(exc_info.value)


# ---------------------------------------------------------------------------
# Matchers through dispatch
# ---------------------------------------------------------------------------


class TestMatchersThroughDispatch:
    @pytest.mark.parametrize("order_id", [42, 0])
    def test_anything_matcher_dispatches(self, order_id: int) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("process_order", Anything()).returns("matched").at_least(1)

        # Act
        result = mock.process_order(order_id)

        # Assert
        assert result == "matched"

    @pytest.mark.parametrize("order_id", [1, 2])
    def test_any_args_any_kwargs_dispatches(self, order_id: int) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("process_order", ANY_ARGS, ANY_KWARGS).returns("wild").at_least(1)

        # Act
        result = mock.process_order(order_id)

        # Assert
        assert result == "wild"

    @pytest.mark.parametrize("order_id", [1, 2])
    def test_any_args_and_specific_kwargs_dispatches(self, order_id: int) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("process_order", ANY_ARGS, order_id=order_id).returns(
            "wild"
        ).at_least(1)

        # Act
        result = mock.process_order(123, order_id=order_id)

        # Assert
        assert result == "wild"

    @pytest.mark.parametrize("order_id", [1, 2])
    def test_any_kwargs_and_specific_args_dispatches(self, order_id: int) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("process_order", order_id, ANY_KWARGS).returns("wild").at_least(1)

        # Act
        result = mock.process_order(order_id, kwarg=123)

        # Assert
        assert result == "wild"

    def test_any_args_with_explicit_positional_args_raises(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)

        # Act & Assert
        with pytest.raises(ConfigurationError, match="ANY_ARGS"):
            mock.expect("process_order", 1, ANY_ARGS)

    def test_any_kwargs_with_explicit_kwargs_raises(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)

        # Act & Assert
        with pytest.raises(ConfigurationError, match="ANY_KWARGS"):
            mock.expect("process_order", ANY_KWARGS, order_id=1)

    def test_matched_by_dispatches(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect(
            "process_order", MatchedBy(lambda x: isinstance(x, int) and x > 0)
        ).returns("positive")

        # Act
        result = mock.process_order(5)

        # Assert
        assert result == "positive"

    def test_anything_of_type_dispatches(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("greet", AnythingOfType(str)).returns("hello")

        # Act
        result = mock.greet("world")

        # Assert
        assert result == "hello"

    def test_later_matcher_runs_only_after_earlier_expectation_is_exhausted(
        self,
    ) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("do_something", "x").returns("exact")
        mock.expect("do_something", LessThan(3)).returns("small")

        # Act
        mock.do_something("x")

        # Assert
        with pytest.raises(TypeError):
            mock.do_something("x")


# ---------------------------------------------------------------------------
# Multiple methods
# ---------------------------------------------------------------------------


class TestMultipleMethods:
    def test_independent_methods_expectations(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("process_order", 1).returns("p")
        mock.expect("do_something").returns("d")

        # Act
        processed = mock.process_order(1)
        done = mock.do_something()

        # Assert
        assert processed == "p"
        assert done == "d"

    def test_expect_nonexistent_method_raises_attribute_error(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)

        # Act & Assert
        with pytest.raises(AttributeError):
            mock.expect("nonexistent")


# ---------------------------------------------------------------------------
# __repr__
# ---------------------------------------------------------------------------


class TestRepr:
    def test_repr_contains_spec_name(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)

        # Act
        result = repr(mock)

        # Assert
        assert result == "DeclarativeMock(spec=MyService)"


# ---------------------------------------------------------------------------
# Reserved DSL names
# ---------------------------------------------------------------------------


class TestReservedDslNames:
    @pytest.mark.parametrize(
        "name",
        [
            pytest.param("expect", id="expect"),
            pytest.param("property", id="property"),
            pytest.param("verify", id="verify"),
        ],
    )
    def test_expect_on_reserved_dsl_name_raises(self, name: str) -> None:
        # Arrange
        def func(_: object) -> None:
            return None

        spec: type[object] = type("CollidingSpec", (), {name: func})
        mock = DeclarativeMock(spec)

        # Act & Assert
        with pytest.raises(ConfigurationError, match=name):
            mock.expect(name)

    @pytest.mark.parametrize(
        "name",
        [
            pytest.param("expect", id="expect"),
            pytest.param("property", id="property"),
            pytest.param("verify", id="verify"),
        ],
    )
    def test_property_on_reserved_dsl_name_raises(self, name: str) -> None:
        # Arrange
        spec: type[object] = type("CollidingSpec", (), {name: 1})
        mock = DeclarativeMock(spec)

        # Act & Assert
        with pytest.raises(ConfigurationError, match=name):
            mock.property(name, 2)

    def test_spec_with_reserved_name_still_allows_other_methods(self) -> None:
        # Arrange
        class _CollidingService:
            def verify(self) -> bool:
                return True

            def ping(self) -> str:
                return "pong"

        mock = DeclarativeMock(_CollidingService)
        mock.expect(_CollidingService.ping).returns("ok").once()

        # Act
        result = mock.ping()

        # Assert
        assert result == "ok"
        mock.verify()


# ---------------------------------------------------------------------------
# Async dispatch
# ---------------------------------------------------------------------------


class TestAsyncDispatch:
    def test_async_method_is_coroutine_function(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("aprocess_order", 1).returns("ok")

        # Act
        result = inspect.iscoroutinefunction(mock.aprocess_order)

        # Assert
        assert result is True

    async def test_async_raises_exception(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("aprocess_order", 123).raises(ValueError("async-boom"))

        # Act & Assert
        with pytest.raises(ValueError, match="async-boom"):
            await mock.aprocess_order(123)

    async def test_async_runs_sync_callable(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)

        def sync_label(order_id: int) -> str:
            return f"sync-{order_id}"

        mock.expect("aprocess_order", Anything()).runs(sync_label)

        # Act
        result = await mock.aprocess_order(7)

        # Assert
        assert result == "sync-7"

    async def test_async_runs_async_callable(self) -> None:
        # Arrange
        async def async_fn(x: object) -> str:
            return f"async-{x}"

        mock = DeclarativeMock(MyService)
        mock.expect("aprocess_order", Anything()).runs(async_fn)

        # Act
        result = await mock.aprocess_order(9)

        # Assert
        assert result == "async-9"

    async def test_async_default_outcome(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("aprocess_order", 1)

        # Act
        result = await mock.aprocess_order(1)

        # Assert
        assert isinstance(result, (Mock, MagicMock, NonCallableMagicMock))

    async def test_async_chained_returns(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("aprocess_order", ANY_ARGS).returns("first").returns("second")

        # Act
        first = await mock.aprocess_order(1)
        second = await mock.aprocess_order(1)

        # Assert
        assert first == "first"
        assert second == "second"

    async def test_async_whitelist_blocks_without_expect(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)

        # Act & Assert
        with pytest.raises(UnexpectedCallError):
            await mock.aprocess_order(1)

    async def test_sync_method_runs_async_callable_returns_awaitable(self) -> None:
        # Arrange
        async def async_fn(order_id: int) -> str:
            return f"async-{order_id}"

        mock = DeclarativeMock(MyService)
        mock.expect("process_order", 7).runs(async_fn)

        # Act
        result = mock.process_order(7)

        # Assert
        assert inspect.isawaitable(result)
        assert await result == "async-7"


# ---------------------------------------------------------------------------
# Property stubs
# ---------------------------------------------------------------------------


class TestPropertySupport:
    def test_basic_property_access_returns_value(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.property("value", 123)

        # Act
        result = mock.value

        # Assert
        assert result == 123

    def test_property_with_none_value(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.property("value", None)

        # Act
        result = mock.value

        # Assert
        assert result is None

    def test_property_nonspec_name_raises_attribute_error(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)

        # Act & Assert
        with pytest.raises(AttributeError):
            mock.property("nonexistent", 42)

    def test_property_does_not_require_call(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.property("value", 99)

        # Act
        result = mock.value

        # Assert
        assert result == 99

    def test_property_can_be_overwritten_with_new_value(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.property("value", 1)
        mock.property("value", 2)

        # Act
        result = mock.value

        # Assert
        assert result == 2
        mock.verify()

    def test_verify_passes_with_only_properties(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.property("value", 7)

        # Act
        mock.verify()

    def test_property_after_expect_same_name_raises_configuration_error(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("do_something").returns("ok")

        # Act & Assert
        with pytest.raises(ConfigurationError):
            mock.property("do_something", "stub")

    def test_expect_after_property_same_name_raises_configuration_error(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.property("value", 1)

        # Act & Assert
        with pytest.raises(ConfigurationError):
            mock.expect("value")

    def test_expect_unbound_method_uses_its_name(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect(MyService.process_order, 123).returns("ok")

        # Act
        result = mock.process_order(123)

        # Assert
        assert result == "ok"

    def test_property_from_class_uses_getter_name(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.property(MyService.value, 123)

        # Act
        result = mock.value

        # Assert
        assert result == 123

    def test_property_without_getter_raises_configuration_error(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)

        # Act & Assert
        with pytest.raises(ConfigurationError, match="no getter"):
            mock.property(property(), 1)

    def test_expect_without_attribute_name_raises_configuration_error(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)

        # Act & Assert
        with pytest.raises(ConfigurationError, match="Cannot resolve"):
            mock.expect(object())  # ty: ignore[no-matching-overload]

    def test_multiple_properties_on_different_names(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.property("value", 42)
        mock.expect("do_something").returns("done")

        # Act
        value = mock.value
        done = mock.do_something()

        # Assert
        assert value == 42
        assert done == "done"


# ---------------------------------------------------------------------------
# Spec attributes passed to expect / property
# ---------------------------------------------------------------------------


class TestSpecAttributeForms:
    async def test_expect_async_method_returns_configured_value(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect(MyService.aprocess_order, 7).returns("ok")

        # Act
        result = await mock.aprocess_order(7)

        # Assert
        assert result == "ok"

    def test_expect_method_matches_keyword_argument(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect(MyService.greet, name="ada").returns("hello")

        # Act
        result = mock.greet(name="ada")

        # Assert
        assert result == "hello"

    def test_expect_method_without_arguments(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect(MyService.do_something).returns("done").once()

        # Act
        result = mock.do_something()

        # Assert
        assert result == "done"
        with pytest.raises(UnexpectedCallError):
            mock.do_something()

    def test_expect_method_argument_mismatch_raises_unexpected_call(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect(MyService.process_order, 1).returns("ok")

        # Act & Assert
        with pytest.raises(UnexpectedCallError):
            mock.process_order(2)

    def test_expect_method_runs_receives_call_arguments(self) -> None:
        # Arrange
        received: list[object] = []

        def capture(name: str) -> str:
            received.append(name)
            return "hi"

        mock = DeclarativeMock(MyService)
        mock.expect(MyService.greet, Anything()).runs(capture)

        # Act
        mock.greet("hi")

        # Assert
        assert received == ["hi"]

    def test_expect_callable_missing_from_spec_raises_attribute_error(self) -> None:
        # Arrange
        def missing(self: MyService) -> str:
            raise NotImplementedError

        mock = DeclarativeMock(MyService)

        # Act & Assert
        with pytest.raises(AttributeError):
            mock.expect(missing)

    def test_property_after_method_expectation_raises_configuration_error(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect(MyService.do_something).returns("ok")

        # Act & Assert
        with pytest.raises(ConfigurationError):
            mock.property("do_something", "stub")

    def test_expect_after_property_object_raises_configuration_error(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.property(MyService.value, 1)

        # Act & Assert
        with pytest.raises(ConfigurationError):
            mock.expect("value")

    async def test_expect_method_with_any_args_and_any_kwargs_overloads(self) -> None:
        # Arrange
        class _Worker:
            def run(self, task: str, *, job_id: int) -> str:
                raise NotImplementedError

            async def arun(self, task: str, *, job_id: int) -> str:
                raise NotImplementedError

        mock = DeclarativeMock(_Worker)
        (
            mock.expect(_Worker.run, ANY_ARGS, ANY_KWARGS)
            .returns("r1")
            .once()
            .expect(_Worker.run, ANY_KWARGS, ANY_ARGS)
            .returns("r2")
            .once()
            .expect(_Worker.run, ANY_ARGS, job_id=3)
            .returns("r3")
            .once()
            .expect(_Worker.run, ANY_KWARGS, "t4")
            .returns("r4")
            .once()
        )
        (
            mock.expect(_Worker.arun, ANY_ARGS, ANY_KWARGS)
            .returns("a1")
            .once()
            .expect(_Worker.arun, ANY_KWARGS, ANY_ARGS)
            .returns("a2")
            .once()
            .expect(_Worker.arun, ANY_ARGS, job_id=3)
            .returns("a3")
            .once()
            .expect(_Worker.arun, ANY_KWARGS, "t4")
            .returns("a4")
            .once()
        )

        # Act
        sync_results = [
            mock.run("t1", job_id=1),
            mock.run("t2", job_id=2),
            mock.run("t3", job_id=3),
            mock.run("t4", job_id=4),
        ]
        async_results = [
            await mock.arun("t1", job_id=1),
            await mock.arun("t2", job_id=2),
            await mock.arun("t3", job_id=3),
            await mock.arun("t4", job_id=4),
        ]

        # Assert
        assert sync_results == ["r1", "r2", "r3", "r4"]
        assert async_results == ["a1", "a2", "a3", "a4"]
        mock.verify()


# ---------------------------------------------------------------------------
# not_before
# ---------------------------------------------------------------------------


class TestNotBefore:
    def test_not_before_satisfied_allows_call(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        a = mock.expect("do_something").returns("a").once()
        mock.expect("process_order", 1).returns("b").not_before(a)

        # Act
        mock.do_something()
        result = mock.process_order(1)

        # Assert
        assert result == "b"

    def test_chained_expect_forwards_args_and_enforces_order(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        (
            mock.expect("do_something")
            .returns("a")
            .once()
            .expect("process_order", 1)
            .returns("b")
            .once()
            .expect("greet", name="ada")
            .returns("hi")
            .once()
        )

        # Act & Assert
        with pytest.raises(UnexpectedCallError, match="do_something"):
            mock.process_order(1)

        mock.do_something()
        with pytest.raises(UnexpectedCallError, match="process_order"):
            mock.greet(name="ada")

        assert mock.process_order(1) == "b"
        assert mock.greet(name="ada") == "hi"
        mock.verify()

    def test_not_before_unsatisfied_raises(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        a = mock.expect("do_something").returns("a").once()
        mock.expect("process_order", 1).returns("b").not_before(a)

        # Act & Assert
        with pytest.raises(UnexpectedCallError, match="do_something"):
            mock.process_order(1)

    def test_not_before_multiple_deps_all_satisfied(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        a = mock.expect("do_something").returns("a").once()
        b = mock.expect("greet", "hi").returns("b").once()
        mock.expect("process_order", 1).returns("c").not_before(a, b)

        # Act
        mock.do_something()
        mock.greet("hi")
        result = mock.process_order(1)

        # Assert
        assert result == "c"

    def test_not_before_multiple_deps_one_unsatisfied(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        a = mock.expect("do_something").returns("a").once()
        b = mock.expect("greet", "hi").returns("b").once()
        mock.expect("process_order", 1).returns("c").not_before(a, b)
        mock.do_something()

        # Act & Assert
        with pytest.raises(UnexpectedCallError, match="greet"):
            mock.process_order(1)

    def test_not_before_chain_transitive(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        a = mock.expect("do_something").returns("a").once()
        b = mock.expect("greet", "hi").returns("b").once().not_before(a)
        mock.expect("process_order", 1).returns("c").not_before(b)

        # Act & Assert
        with pytest.raises(UnexpectedCallError):
            mock.process_order(1)

        # Act
        mock.do_something()

        # Act & Assert
        with pytest.raises(UnexpectedCallError):
            mock.process_order(1)

        # Act
        mock.greet("hi")
        result = mock.process_order(1)

        # Assert
        assert result == "c"

    def test_not_before_cross_mock(self) -> None:
        # Arrange
        mock1 = DeclarativeMock(MyService)
        mock2 = DeclarativeMock(MyService)
        a = mock1.expect("do_something").returns("a").once()
        mock2.expect("process_order", 1).returns("b").not_before(a)

        # Act & Assert
        with pytest.raises(UnexpectedCallError):
            mock2.process_order(1)

        # Act
        mock1.do_something()
        result = mock2.process_order(1)

        # Assert
        assert result == "b"

    def test_not_before_maybe_uncalled_satisfies_dep(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        a = mock.expect("do_something").returns("a").maybe()
        mock.expect("process_order", 1).returns("b").not_before(a)

        # Act
        result = mock.process_order(1)

        # Assert
        assert result == "b"

    def test_not_before_never_uncalled_satisfies_dep(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        a = mock.expect("do_something").never()
        mock.expect("process_order", 1).returns("b").not_before(a)

        # Act
        result = mock.process_order(1)

        # Assert
        assert result == "b"

    def test_not_before_never_violated_blocks_dep(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        a = mock.expect("do_something").never()
        mock.expect("process_order", 1).returns("b").not_before(a)

        # Act & Assert
        with pytest.raises(UnexpectedCallError):
            mock.do_something()

        # Act & Assert
        with pytest.raises(UnexpectedCallError, match="do_something"):
            mock.process_order(1)

    def test_not_before_cycle_raises_config_error(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        a = mock.expect("do_something").returns("a")
        b = mock.expect("process_order", 1).returns("b")
        a.not_before(b)

        # Act & Assert
        with pytest.raises(ConfigurationError, match=r"[Cc]ycle"):
            b.not_before(a)

    def test_not_before_self_dep_raises_config_error(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        a = mock.expect("do_something").returns("a")

        # Act & Assert
        with pytest.raises(ConfigurationError, match=r"[Cc]ycle"):
            a.not_before(a)

    def test_not_before_returns_self_for_chaining(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        a = mock.expect("do_something").returns("a").once()
        b = mock.expect("process_order", 1)

        # Act
        result = b.not_before(a).returns("b")

        # Assert
        assert result is b

    def test_not_before_does_not_affect_verify(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        a = mock.expect("do_something").returns("a").once()
        mock.expect("process_order", 1).returns("b").once().not_before(a)

        # Act & Assert
        with pytest.raises(UnsatisfiedExpectationError):
            mock.verify()


# ---------------------------------------------------------------------------
# in_order
# ---------------------------------------------------------------------------


class TestInOrder:
    def test_in_order_enforces_sequence(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        a = mock.expect("do_something").returns("a").once()
        b = mock.expect("process_order", 1).returns("b").once()
        c = mock.expect("greet", "hi").returns("c").once()
        in_order(a, b, c)

        # Act
        mock.do_something()
        mock.process_order(1)
        result = mock.greet("hi")

        # Assert
        assert result == "c"

    def test_in_order_violation_raises(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        a = mock.expect("do_something").returns("a").once()
        b = mock.expect("process_order", 1).returns("b").once()
        c = mock.expect("greet", "hi").returns("c").once()
        in_order(a, b, c)
        mock.do_something()

        # Act & Assert
        with pytest.raises(UnexpectedCallError, match="process_order"):
            mock.greet("hi")

    def test_in_order_single_arg_noop(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        a = mock.expect("do_something").returns("a").once()

        # Act
        in_order(a)

        # Assert
        assert list(a.requires) == []

    def test_in_order_empty_noop(self) -> None:
        in_order()

    def test_in_order_cross_mock(self) -> None:
        # Arrange
        mock1 = DeclarativeMock(MyService)
        mock2 = DeclarativeMock(MyService)
        a = mock1.expect("do_something").returns("a").once()
        b = mock2.expect("process_order", 1).returns("b").once()
        in_order(a, b)

        # Act & Assert
        with pytest.raises(UnexpectedCallError):
            mock2.process_order(1)

        # Act
        mock1.do_something()
        result = mock2.process_order(1)

        # Assert
        assert result == "b"

    def test_in_order_with_quantifiers(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        a = mock.expect("do_something").returns("a").times(2)
        b = mock.expect("process_order", 1).returns("b").once()
        in_order(a, b)

        # Act
        mock.do_something()

        # Act & Assert
        with pytest.raises(UnexpectedCallError, match="do_something"):
            mock.process_order(1)

        # Act
        mock.do_something()
        result = mock.process_order(1)

        # Assert
        assert result == "b"

    def test_chained_expect_forwards_args_and_enforces_order(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        (
            mock.expect("do_something")
            .returns("a")
            .once()
            .expect("process_order", 1)
            .returns("b")
            .once()
            .expect("greet", name="ada")
            .returns("hi")
            .once()
        )

        # Act & Assert
        with pytest.raises(UnexpectedCallError, match="do_something"):
            mock.process_order(1)

        mock.do_something()
        with pytest.raises(UnexpectedCallError, match="process_order"):
            mock.greet(name="ada")

        assert mock.process_order(1) == "b"
        assert mock.greet(name="ada") == "hi"
        mock.verify()


# ---------------------------------------------------------------------------
# Protocol fixtures for dunder support
# ---------------------------------------------------------------------------


class SyncUnitOfWork(ABC):
    @abstractmethod
    def __enter__(self) -> SyncUnitOfWork: ...
    @abstractmethod
    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> bool | None: ...
    @abstractmethod
    def commit(self) -> None: ...


class AsyncUnitOfWork(ABC):
    @abstractmethod
    async def __aenter__(self) -> AsyncUnitOfWork: ...
    @abstractmethod
    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> bool | None: ...
    @abstractmethod
    async def commit(self) -> None: ...


class SyncStream(ABC):
    @abstractmethod
    def __iter__(self) -> Iterator[int]: ...
    @abstractmethod
    def __next__(self) -> int: ...


class AsyncStream(ABC):
    @abstractmethod
    def __aiter__(self) -> AsyncIterator[str]: ...
    @abstractmethod
    async def __anext__(self) -> str: ...


class SyncHandler(ABC):
    @abstractmethod
    def __call__(self, order_id: int) -> str: ...


class AsyncHandler(ABC):
    @abstractmethod
    async def __call__(self, order_id: int) -> str: ...


# ---------------------------------------------------------------------------
# isinstance & protocol capability fidelity
# ---------------------------------------------------------------------------


class TestProtocolCapabilitiesAndIsinstance:
    def test_plain_spec_isinstance_and_no_false_protocols(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)

        # Assert
        assert isinstance(mock, MyService)
        assert isinstance(mock, DeclarativeMock)
        assert not isinstance(mock, AbstractContextManager)
        assert not isinstance(mock, AbstractAsyncContextManager)
        assert not isinstance(mock, Iterable)
        assert not isinstance(mock, Iterator)
        assert not isinstance(mock, AsyncIterable)
        assert not isinstance(mock, AsyncIterator)
        assert not isinstance(mock, Callable)
        assert not callable(mock)

    def test_protocol_specs_match_only_declared_abcs(self) -> None:
        # Arrange
        sync_uow = DeclarativeMock(SyncUnitOfWork)
        async_uow = DeclarativeMock(AsyncUnitOfWork)
        sync_stream = DeclarativeMock(SyncStream)
        async_stream = DeclarativeMock(AsyncStream)
        sync_handler = DeclarativeMock(SyncHandler)
        async_handler = DeclarativeMock(AsyncHandler)

        # Assert
        assert isinstance(sync_uow, SyncUnitOfWork)
        assert isinstance(sync_uow, AbstractContextManager)
        assert not isinstance(sync_uow, AbstractAsyncContextManager)
        assert not callable(sync_uow)

        assert isinstance(async_uow, AsyncUnitOfWork)
        assert isinstance(async_uow, AbstractAsyncContextManager)
        assert not isinstance(async_uow, AbstractContextManager)
        assert not callable(async_uow)

        assert isinstance(sync_stream, Iterable)
        assert isinstance(sync_stream, Iterator)
        assert not isinstance(sync_stream, AsyncIterable)

        assert isinstance(async_stream, AsyncIterable)
        assert isinstance(async_stream, AsyncIterator)
        assert not isinstance(async_stream, Iterable)

        assert callable(sync_handler)
        assert isinstance(sync_handler, Callable)
        assert not inspect.iscoroutinefunction(sync_handler.__call__)

        assert callable(async_handler)
        assert isinstance(async_handler, Callable)
        assert inspect.iscoroutinefunction(async_handler.__call__)

    def test_callable_detection_handles_instances_functions_and_disabled_call(
        self,
    ) -> None:
        # Arrange
        class ConcreteCallable:
            def __call__(self, x: int) -> int:
                return x

        class DisabledCallable:
            __call__ = None  # type: ignore[assignment]

        class StaticAsyncCallable:
            @staticmethod
            async def __call__(x: int) -> int:
                return x

        class AsyncAdder:
            async def __call__(self, x: int) -> int:
                return x + 10

        class NonDescriptorAsyncCallable:
            __call__ = AsyncAdder()

        class PlainNonCallable:
            pass

        async def async_fn(x: int) -> int:
            return x

        shadowed_sync = ConcreteCallable()
        shadowed_sync.__dict__["__call__"] = async_fn

        # Assert
        assert ProtocolInspector.is_callable(ConcreteCallable())
        assert not ProtocolInspector.is_async_callable(ConcreteCallable())
        assert not ProtocolInspector.is_async_callable(shadowed_sync)
        assert not ProtocolInspector.is_async_callable(PlainNonCallable)
        assert ProtocolInspector.is_callable(async_fn)
        assert ProtocolInspector.is_async_callable(async_fn)
        assert ProtocolInspector.is_async_callable(StaticAsyncCallable)
        assert ProtocolInspector.is_async_callable(StaticAsyncCallable())
        assert ProtocolInspector.is_async_callable(NonDescriptorAsyncCallable)
        assert ProtocolInspector.is_async_callable(NonDescriptorAsyncCallable())
        assert not ProtocolInspector.is_callable(DisabledCallable)
        assert not callable(DeclarativeMock(DisabledCallable))

    def test_uninitialized_mock_class_falls_back_to_type(self) -> None:
        # Arrange
        bare = object.__new__(DeclarativeMock)

        # Assert
        assert bare.__class__ is DeclarativeMock

    def test_hooked_custom_dunder_dispatches_via_getattr(self) -> None:
        # Arrange
        class WithCustomDunder:
            def __custom__(self, x: int) -> str:
                return str(x)

        mock = DeclarativeMock(WithCustomDunder)
        mock.expect("__custom__", 7).returns("seven").once()

        # Act
        result = mock.__custom__(7)

        # Assert
        assert result == "seven"
        mock.verify()

    def test_iterable_only_partial_cm_and_dual_cm_specs(self) -> None:
        # Arrange
        class SyncIterableOnly(ABC):
            @abstractmethod
            def __iter__(self) -> Iterator[int]: ...

        class AsyncIterableOnly(ABC):
            @abstractmethod
            def __aiter__(self) -> AsyncIterator[str]: ...

        class EnterOnly(ABC):
            @abstractmethod
            def __enter__(self) -> EnterOnly: ...

        class DualContextManager(ABC):
            @abstractmethod
            def __enter__(self) -> DualContextManager: ...
            @abstractmethod
            def __exit__(
                self,
                exc_type: type[BaseException] | None,
                exc_val: BaseException | None,
                exc_tb: TracebackType | None,
            ) -> bool | None: ...
            @abstractmethod
            async def __aenter__(self) -> DualContextManager: ...
            @abstractmethod
            async def __aexit__(
                self,
                exc_type: type[BaseException] | None,
                exc_val: BaseException | None,
                exc_tb: TracebackType | None,
            ) -> bool | None: ...

        sync_it = DeclarativeMock(SyncIterableOnly)
        async_it = DeclarativeMock(AsyncIterableOnly)
        enter_only = DeclarativeMock(EnterOnly)
        dual = DeclarativeMock(DualContextManager)

        # Assert
        assert isinstance(sync_it, Iterable)
        assert not isinstance(sync_it, Iterator)
        with pytest.raises(AttributeError):
            sync_it.expect("__next__")

        assert isinstance(async_it, AsyncIterable)
        assert not isinstance(async_it, AsyncIterator)
        with pytest.raises(AttributeError):
            async_it.expect("__anext__")

        assert not isinstance(enter_only, AbstractContextManager)
        with pytest.raises(AttributeError):
            enter_only.expect("__enter__")

        assert isinstance(dual, AbstractContextManager)
        assert isinstance(dual, AbstractAsyncContextManager)
        with dual as tx:
            assert tx is dual

    def test_enum_spec_does_not_leak_metaclass_iter(self) -> None:
        # Arrange
        class Color(Enum):
            RED = "red"

        mock = DeclarativeMock(Color)

        # Assert
        assert not isinstance(mock, Iterable)
        with pytest.raises(AttributeError):
            mock.expect("__iter__")
        with pytest.raises(TypeError):
            iter(mock)  # type: ignore[call-overload]

    def test_property_rejects_protocol_dunders(self) -> None:
        # Arrange
        uow = DeclarativeMock(SyncUnitOfWork)
        handler = DeclarativeMock(SyncHandler)

        # Act & Assert
        with pytest.raises(ConfigurationError, match="__enter__"):
            uow.property("__enter__", 123)

        with pytest.raises(ConfigurationError, match="__call__"):
            handler.property("__call__", 456)

        with pytest.raises(ConfigurationError, match="__str__"):
            handler.property("__str__", "x")

        with pytest.raises(ConfigurationError, match="__repr__"):
            handler.property("__repr__", "y")

    def test_str_dunder_passthrough_and_hooked_expectation(self) -> None:
        # Arrange
        class Order:
            def __str__(self) -> str:
                return "order"

        mock = DeclarativeMock(Order)

        # Assert: unhooked str() falls back to repr()
        assert str(mock) == "DeclarativeMock(spec=Order)"

        # Arrange: hooked __str__
        mock.expect("__str__").returns("order-42").once()

        # Act & Assert
        assert str(mock) == "order-42"
        mock.verify()


# ---------------------------------------------------------------------------
# Sync & Async Context Manager protocols
# ---------------------------------------------------------------------------


class TestContextManagerProtocols:
    def test_sync_cm_unhooked_passthrough_returns_self_and_propagates_errors(
        self,
    ) -> None:
        # Arrange
        uow = DeclarativeMock(SyncUnitOfWork)
        uow.expect(SyncUnitOfWork.commit).returns(None).once()

        # Act
        with uow as tx:
            assert tx is uow
            tx.commit()

        # Assert
        uow.verify()

        with pytest.raises(RuntimeError, match="boom"), uow:
            raise RuntimeError("boom")

    def test_sync_cm_hooked_expectations_default_returns_and_suppression(
        self,
    ) -> None:
        # Arrange
        uow = DeclarativeMock(SyncUnitOfWork)
        entered = uow.expect(SyncUnitOfWork.__enter__).once()
        committed = uow.expect(SyncUnitOfWork.commit).returns(None).once()
        exited = uow.expect(SyncUnitOfWork.__exit__, None, None, None).once()
        in_order(entered, committed, exited)

        # Act
        with uow as tx:
            assert tx is uow
            tx.commit()

        # Assert
        uow.verify()

        # Arrange: suppress exception with returns(True)
        uow2 = DeclarativeMock(SyncUnitOfWork)
        uow2.expect(
            SyncUnitOfWork.__exit__, ValueError, Anything(), Anything()
        ).returns(True).once()

        # Act
        with uow2:
            raise ValueError("suppressed")

        # Assert
        uow2.verify()

    async def test_async_cm_unhooked_passthrough_returns_self_and_propagates_errors(
        self,
    ) -> None:
        # Arrange
        uow = DeclarativeMock(AsyncUnitOfWork)
        uow.expect(AsyncUnitOfWork.commit).returns(None).once()

        # Act
        async with uow as tx:
            assert tx is uow
            await tx.commit()

        # Assert
        uow.verify()

        with pytest.raises(RuntimeError, match="async-boom"):
            async with uow:
                raise RuntimeError("async-boom")

    async def test_async_cm_hooked_expectations_and_async_runs(self) -> None:
        # Arrange
        uow = DeclarativeMock(AsyncUnitOfWork)
        events: list[str] = []

        async def on_exit(
            exc_type: type[BaseException] | None,
            exc_val: BaseException | None,
            exc_tb: TracebackType | None,
        ) -> bool:
            events.append(f"exit:{exc_type}")
            return True

        entered = uow.expect(AsyncUnitOfWork.__aenter__).once()
        exited = (
            uow.expect(AsyncUnitOfWork.__aexit__, ValueError, Anything(), Anything())
            .runs(on_exit)
            .once()
        )
        in_order(entered, exited)

        # Act
        async with uow as tx:
            assert tx is uow
            raise ValueError("handled")

        # Assert
        assert events == ["exit:<class 'ValueError'>"]
        uow.verify()

    async def test_async_cm_default_exit_outcome_returns_none(self) -> None:
        # Arrange
        uow = DeclarativeMock(AsyncUnitOfWork)
        uow.expect(AsyncUnitOfWork.__aenter__).once()
        uow.expect(AsyncUnitOfWork.__aexit__, None, None, None).once()

        # Act
        async with uow as tx:
            assert tx is uow

        # Assert
        uow.verify()

    def test_non_cm_spec_rejects_with_and_expect(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)

        # Act & Assert
        with pytest.raises(AttributeError):
            mock.expect("__enter__")

        with pytest.raises(AttributeError):
            mock.expect("__aenter__")

        with pytest.raises(TypeError), mock:  # type: ignore[attr-defined]
            pass

    def test_sync_cm_custom_resource_enter_error_and_exit_error(self) -> None:
        # Arrange: __enter__ returns a separate resource
        resource = DeclarativeMock(SyncUnitOfWork)
        uow = DeclarativeMock(SyncUnitOfWork)
        uow.expect(SyncUnitOfWork.__enter__).returns(resource).once()
        uow.expect(SyncUnitOfWork.__exit__, None, None, None).once()

        # Act
        with uow as tx:
            assert tx is resource

        # Assert
        uow.verify()

        # Arrange: __enter__ raises (no __exit__ invoked)
        failing_enter = DeclarativeMock(SyncUnitOfWork)
        failing_enter.expect(SyncUnitOfWork.__enter__).raises(ConnectionError).once()

        # Act & Assert
        with pytest.raises(ConnectionError), failing_enter:
            pass  # pragma: no cover
        failing_enter.verify()

        # Arrange: __exit__ raises on commit
        failing_exit = DeclarativeMock(SyncUnitOfWork)
        failing_exit.expect(SyncUnitOfWork.__exit__, None, None, None).raises(
            RuntimeError("commit failed")
        ).once()

        # Act & Assert
        with pytest.raises(RuntimeError, match="commit failed"), failing_exit:
            pass
        failing_exit.verify()

    async def test_async_cm_custom_resource_enter_error_and_exit_error(self) -> None:
        # Arrange: __aenter__ returns a separate resource
        resource = DeclarativeMock(AsyncUnitOfWork)
        uow = DeclarativeMock(AsyncUnitOfWork)
        uow.expect(AsyncUnitOfWork.__aenter__).returns(resource).once()
        uow.expect(AsyncUnitOfWork.__aexit__, None, None, None).once()

        # Act
        async with uow as tx:
            assert tx is resource

        # Assert
        uow.verify()

        # Arrange: __aenter__ raises (no __aexit__ invoked)
        failing_enter = DeclarativeMock(AsyncUnitOfWork)
        failing_enter.expect(AsyncUnitOfWork.__aenter__).raises(ConnectionError).once()

        # Act & Assert
        with pytest.raises(ConnectionError):
            async with failing_enter:
                pass  # pragma: no cover
        failing_enter.verify()

        # Arrange: __aexit__ raises on commit
        failing_exit = DeclarativeMock(AsyncUnitOfWork)
        failing_exit.expect(AsyncUnitOfWork.__aexit__, None, None, None).raises(
            RuntimeError("commit failed")
        ).once()

        # Act & Assert
        with pytest.raises(RuntimeError, match="commit failed"):
            async with failing_exit:
                pass
        failing_exit.verify()


# ---------------------------------------------------------------------------
# Sync & Async Iterable / Iterator protocols
# ---------------------------------------------------------------------------


class TestIteratorProtocols:
    def test_sync_iterable_and_iterator_unhooked_raise_unregistered_call(self) -> None:
        # Arrange
        stream = DeclarativeMock(SyncStream)

        # Act & Assert
        with pytest.raises(UnregisteredCallError, match="__iter__"):
            list(stream)

        with pytest.raises(UnregisteredCallError, match="__next__"):
            next(stream)

    def test_sync_iterable_hooked_iter_and_default_outcome(self) -> None:
        # Arrange
        stream = DeclarativeMock(SyncStream)
        stream.expect(SyncStream.__iter__).returns(iter([10, 20])).once()

        # Act
        items = list(stream)

        # Assert
        assert items == [10, 20]
        stream.verify()

        # Arrange: DefaultOutcome on __iter__
        stream2 = DeclarativeMock(SyncStream)
        stream2.expect(SyncStream.__iter__).once()
        assert list(stream2) == []
        stream2.verify()

    def test_sync_iterator_hooked_next_uses_self_from_iter(self) -> None:
        # Arrange
        stream = DeclarativeMock(SyncStream)
        stream.expect(SyncStream.__next__).returns(1).returns(2).raises(
            StopIteration
        ).times(3)

        # Act
        items = list(stream)

        # Assert
        assert items == [1, 2]
        stream.verify()

        # Arrange: DefaultOutcome on __next__ raises StopIteration
        stream2 = DeclarativeMock(SyncStream)
        stream2.expect(SyncStream.__next__).once()
        with pytest.raises(StopIteration):
            next(stream2)
        stream2.verify()

    async def test_async_iterable_and_iterator_unhooked_raise_unregistered_call(
        self,
    ) -> None:
        # Arrange
        stream = DeclarativeMock(AsyncStream)
        empty = EmptyAsyncIterator()

        # Act & Assert
        assert empty.__aiter__() is empty
        with pytest.raises(UnregisteredCallError, match="__aiter__"):
            _ = [x async for x in stream]

        with pytest.raises(UnregisteredCallError, match="__anext__"):
            await anext(stream)

    async def test_async_iterable_hooked_aiter_and_default_outcome(self) -> None:
        # Arrange
        async def generate() -> AsyncIterator[str]:
            yield "a"
            yield "b"

        stream = DeclarativeMock(AsyncStream)
        stream.expect(AsyncStream.__aiter__).runs(generate).once()

        # Act
        items = [x async for x in stream]

        # Assert
        assert items == ["a", "b"]
        stream.verify()

        # Arrange: DefaultOutcome on __aiter__
        stream2 = DeclarativeMock(AsyncStream)
        stream2.expect(AsyncStream.__aiter__).once()
        assert [x async for x in stream2] == []
        stream2.verify()

    async def test_async_iterator_hooked_anext_uses_self_from_aiter(self) -> None:
        # Arrange
        stream = DeclarativeMock(AsyncStream)
        stream.expect(AsyncStream.__anext__).returns("x").returns("y").raises(
            StopAsyncIteration
        ).times(3)

        # Act
        items = [x async for x in stream]

        # Assert
        assert items == ["x", "y"]
        stream.verify()

        # Arrange: DefaultOutcome on __anext__ raises StopAsyncIteration
        stream2 = DeclarativeMock(AsyncStream)
        stream2.expect(AsyncStream.__anext__).once()
        with pytest.raises(StopAsyncIteration):
            await anext(stream2)
        stream2.verify()

    def test_non_iterable_spec_rejects_iter_and_expect(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)

        # Act & Assert
        with pytest.raises(AttributeError):
            mock.expect("__iter__")

        with pytest.raises(TypeError):
            iter(mock)  # type: ignore[call-overload]

    def test_sync_iterator_hooked_iter_default_outcome_delegates_to_hooked_next(
        self,
    ) -> None:
        # Arrange
        stream = DeclarativeMock(SyncStream)
        stream.expect(SyncStream.__iter__).once()
        stream.expect(SyncStream.__next__).returns(10).raises(StopIteration).times(2)

        # Act
        items = list(stream)

        # Assert
        assert items == [10]
        stream.verify()

    async def test_async_iterator_hooked_aiter_default_outcome_delegates_to_hooked_anext(
        self,
    ) -> None:
        # Arrange
        stream = DeclarativeMock(AsyncStream)
        stream.expect(AsyncStream.__aiter__).once()
        stream.expect(AsyncStream.__anext__).returns("hi").raises(
            StopAsyncIteration
        ).times(2)

        # Act
        items = [x async for x in stream]

        # Assert
        assert items == ["hi"]
        stream.verify()


# ---------------------------------------------------------------------------
# Sync & Async Callable protocols
# ---------------------------------------------------------------------------


class TestCallableProtocols:
    def test_sync_callable_whitelist_and_dispatch(self) -> None:
        # Arrange
        handler = DeclarativeMock(SyncHandler)

        # Act & Assert: unhooked call rejected
        with pytest.raises(UnregisteredCallError, match="__call__"):
            handler(1)

        # Arrange: hooked call
        handler.expect(SyncHandler.__call__, 42).returns("ok").once()
        handler.expect(SyncHandler.__call__, 99).once()

        # Act
        first = handler(42)
        default_res = handler(99)

        # Assert
        assert first == "ok"
        assert isinstance(default_res, Mock)
        handler.verify()

    async def test_async_callable_whitelist_and_dispatch(self) -> None:
        # Arrange
        handler = DeclarativeMock(AsyncHandler)

        # Act & Assert: unhooked call rejected
        with pytest.raises(UnregisteredCallError, match="__call__"):
            await handler(1)

        # Arrange: hooked call with returns and async runs
        async def compute(order_id: int) -> str:
            return f"order-{order_id}"

        handler.expect(AsyncHandler.__call__, 42).returns("ok").once()
        handler.expect(AsyncHandler.__call__, 7).runs(compute).once()

        # Act
        first = await handler(42)
        second = await handler(7)

        # Assert
        assert first == "ok"
        assert second == "order-7"
        handler.verify()

    def test_non_callable_spec_rejects_call_and_expect(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)

        # Act & Assert
        with pytest.raises(AttributeError):
            mock.expect("__call__")

        with pytest.raises(TypeError):
            mock()  # type: ignore[operator]

    def test_sync_callable_with_keyword_arguments(self) -> None:
        # Arrange
        handler = DeclarativeMock(SyncHandler)
        handler.expect(SyncHandler.__call__, order_id=42).returns("kw-ok").once()

        # Act
        result = handler(order_id=42)

        # Assert
        assert result == "kw-ok"
        handler.verify()


# ---------------------------------------------------------------------------
# Unregistering expectations (unexpect)
# ---------------------------------------------------------------------------


class TestUnexpect:
    def test_unexpect_by_string_removes_expectations_and_unhooks(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("do_something").returns("first").once()
        mock.expect("do_something").returns("second").once()

        # Act
        returned = mock.unexpect("do_something")

        # Assert
        assert returned is mock
        mock.verify()
        with pytest.raises(UnregisteredCallError, match="do_something"):
            mock.do_something()

    def test_unexpect_by_method_reference_and_re_expect(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect(MyService.process_order, 1).returns("old").once()

        # Act
        mock.unexpect(MyService.process_order).expect(
            MyService.process_order, 1
        ).returns("new").once()

        # Assert
        assert mock.process_order(1) == "new"
        mock.verify()

    def test_unexpect_leaves_other_method_expectations_intact(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect(MyService.do_something).returns("ignored").once()
        mock.expect(MyService.process_order, 7).returns("kept").once()

        # Act
        mock.unexpect(MyService.do_something)

        # Assert
        assert mock.process_order(7) == "kept"
        mock.verify()

    def test_unexpect_allows_registering_property_afterward(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.expect("do_something").returns("ok").once()

        # Act
        mock.unexpect("do_something")
        mock.property("do_something", "stub")

        # Assert
        assert mock.do_something == "stub"
        mock.verify()

    def test_unexpect_protocol_dunder_restores_passthrough(self) -> None:
        # Arrange
        resource = DeclarativeMock(SyncUnitOfWork)
        uow = DeclarativeMock(SyncUnitOfWork)
        uow.expect(SyncUnitOfWork.__enter__).returns(resource).once()

        # Act
        uow.unexpect(SyncUnitOfWork.__enter__)

        # Assert
        with uow as tx:
            assert tx is uow

        uow.verify()

    @pytest.mark.parametrize("name", ["expect", "unexpect", "property", "verify"])
    def test_unexpect_reserved_dsl_name_raises_configuration_error(
        self, name: str
    ) -> None:
        # Arrange
        class WithReserved:
            def expect(self) -> None: ...
            def unexpect(self) -> None: ...
            def property(self) -> None: ...
            def verify(self) -> None: ...

        mock = DeclarativeMock(WithReserved)

        # Act & Assert
        with pytest.raises(ConfigurationError, match=name):
            mock.unexpect(name)

    def test_unexpect_nonspec_name_raises_attribute_error(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)

        # Act & Assert
        with pytest.raises(AttributeError):
            mock.unexpect("nonexistent")

    def test_unexpect_on_property_stub_raises_configuration_error(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.property("value", 1)

        # Act & Assert
        with pytest.raises(ConfigurationError, match="property stub"):
            mock.unexpect("value")

    def test_unexpect_when_not_registered_raises_configuration_error(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)

        # Act & Assert
        with pytest.raises(ConfigurationError, match="not registered"):
            mock.unexpect(MyService.do_something)

    def test_unexpect_none_clears_all_expectations_and_keeps_properties(self) -> None:
        # Arrange
        mock = DeclarativeMock(MyService)
        mock.property("value", 42)
        mock.expect(MyService.do_something).returns("a").once()
        mock.expect(MyService.process_order, 1).returns("b").once()

        # Act
        returned = mock.unexpect()

        # Assert
        assert returned is mock
        assert mock.value == 42
        mock.verify()
        with pytest.raises(UnregisteredCallError, match="do_something"):
            mock.do_something()

        with pytest.raises(UnregisteredCallError, match="process_order"):
            mock.process_order(1)
