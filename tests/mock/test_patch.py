"""Tests for DeclarativePatch and dpatch."""

from __future__ import annotations

import inspect
import sys

import pytest

from dmock import (
    ANY_ARGS,
    ANY_KWARGS,
    Anything,
    ConfigurationError,
    DeclarativeMock,
    DeclarativePatch,
    GreaterThan,
    UnexpectedCallError,
    UnsatisfiedExpectationError,
    dpatch,
    in_order,
)
from dmock._exceptions import BlockedCallError, NoMatchingCallError


# ---------------------------------------------------------------------------
# Module-level targets for patching
# ---------------------------------------------------------------------------


def _sample_add(a: int, b: int) -> int:
    return a + b


def _sample_mul(a: int, b: int) -> int:
    return a * b


async def _sample_async_fetch(key: str) -> str:
    return f"real:{key}"


class _SampleClient:
    def __init__(self, *, timeout: int = 10) -> None:
        self.timeout = timeout

    def fetch(self, item_id: int) -> str:
        return f"item-{item_id}"

    def helper(self, value: str) -> str:
        return f"helper:{value}"

    def run_flow(self, item_id: int) -> str:
        return self.helper(self.fetch(item_id))

    @property
    def label(self) -> str:
        return f"client({self.timeout})"


_SAMPLE_SINGLETON = _SampleClient(timeout=30)
_SAMPLE_TIMEOUT = 10


# ---------------------------------------------------------------------------
# Patching module functions, constructors, and attributes
# ---------------------------------------------------------------------------


class TestDeclarativePatchModule:
    def test_dpatch_returns_declarative_patch(self) -> None:
        # Arrange
        current_module = sys.modules[__name__]

        # Act & Assert
        assert isinstance(dpatch(current_module), DeclarativePatch)
        assert isinstance(dpatch(_SampleClient), DeclarativePatch)

    def test_patch_multiple_module_functions_and_restore(self) -> None:
        # Arrange
        current_module = sys.modules[__name__]

        # Act
        with DeclarativePatch(current_module) as patched:
            patched.expect(_sample_add, 1, 2).returns(100).once()
            patched.expect(_sample_add, 3, 4).runs(lambda a, b: a * b).once()
            patched.expect(_sample_mul, 0, 0).raises(ValueError("zero")).once()

            first = _sample_add(1, 2)
            second = _sample_add(3, 4)
            with pytest.raises(ValueError, match="zero"):
                _sample_mul(0, 0)

        # Assert
        assert first == 100
        assert second == 12
        assert _sample_add(1, 2) == 3
        assert _sample_mul(2, 3) == 6

    def test_patch_module_function_with_matchers_and_wildcards(self) -> None:
        # Arrange
        current_module = sys.modules[__name__]

        # Act
        with DeclarativePatch(current_module) as patched:
            patched.expect(_sample_add, 2, GreaterThan(0)).returns(42).once()
            patched.expect("_sample_mul", ANY_ARGS, ANY_KWARGS).returns(99).once()
            r1 = _sample_add(2, 5)
            r2 = _sample_mul(10, 20)

        # Assert
        assert r1 == 42
        assert r2 == 99

    def test_patch_class_constructor_returning_declarative_mock(self) -> None:
        # Arrange
        current_module = sys.modules[__name__]
        client_mock = DeclarativeMock(_SampleClient)
        client_mock.expect(_SampleClient.fetch, 7).returns("mocked-7").once()

        # Act
        with DeclarativePatch(current_module) as patched:
            patched.expect(_SampleClient, timeout=5).returns(client_mock).once()
            instance = _SampleClient(timeout=5)
            result = instance.fetch(7)

        # Assert
        assert result == "mocked-7"
        assert _SampleClient(timeout=5).fetch(7) == "item-7"

    def test_patch_module_singleton_and_constant_via_property(self) -> None:
        # Arrange
        current_module = sys.modules[__name__]
        client_mock = DeclarativeMock(_SampleClient)
        client_mock.expect(_SampleClient.fetch, 1).returns("from-mock").once()

        # Act
        with DeclarativePatch(current_module) as patched:
            patched.property("_SAMPLE_SINGLETON", client_mock)
            patched.property("_SAMPLE_TIMEOUT", 99)
            result = _SAMPLE_SINGLETON.fetch(1)
            timeout_inside = _SAMPLE_TIMEOUT

        # Assert
        assert result == "from-mock"
        assert timeout_inside == 99
        assert _SAMPLE_SINGLETON.fetch(1) == "item-1"
        assert _SAMPLE_TIMEOUT == 10

    def test_expect_registered_before_with(self) -> None:
        # Arrange
        current_module = sys.modules[__name__]
        patched = DeclarativePatch(current_module)
        patched.expect(_sample_add, 2, 3).returns(99).once()

        # Act
        with patched:
            result = _sample_add(2, 3)

        # Assert
        assert result == 99
        assert _sample_add(2, 3) == 5

    def test_repr(self) -> None:
        # Arrange
        client = _SampleClient()
        patched = DeclarativePatch(client)

        # Act & Assert
        assert repr(patched).startswith("DeclarativePatch(target=")


# ---------------------------------------------------------------------------
# Patching live instances and classes (partial mocking)
# ---------------------------------------------------------------------------


class TestDeclarativePatchObjectAndClass:
    def test_partial_mock_single_method_on_live_instance(self) -> None:
        # Arrange
        client = _SampleClient()

        # Act
        with DeclarativePatch(client) as patched:
            patched.expect(_SampleClient.fetch, 7).returns("stubbed").once()
            result = client.run_flow(7)

        # Assert
        assert result == "helper:stubbed"
        assert client.run_flow(7) == "helper:item-7"

    def test_patch_property_on_class(self) -> None:
        # Arrange
        client = _SampleClient(timeout=10)

        # Act
        with DeclarativePatch(_SampleClient) as patched:
            patched.property(_SampleClient.label, "patched-label")
            inside = client.label

        # Assert
        assert inside == "patched-label"
        assert client.label == "client(10)"

    def test_patch_method_on_class(self) -> None:
        # Arrange
        client = _SampleClient()

        # Act
        with DeclarativePatch(_SampleClient) as patched:
            patched.expect("fetch", Anything()).returns("cls-patched").once()
            result = client.fetch(42)

        # Assert
        assert result == "cls-patched"
        assert client.fetch(42) == "item-42"


# ---------------------------------------------------------------------------
# Async targets
# ---------------------------------------------------------------------------


class TestDeclarativePatchAsync:
    async def test_patch_async_function_returns_and_runs_sync_and_async(self) -> None:
        # Arrange
        current_module = sys.modules[__name__]

        async def async_handler(key: str) -> str:
            return f"async:{key}"

        # Act
        with DeclarativePatch(current_module) as patched:
            patched.expect(_sample_async_fetch, "a").returns("A").once()
            patched.expect(_sample_async_fetch, "b").runs(
                lambda key: f"sync:{key}"
            ).once()
            patched.expect(_sample_async_fetch, "c").runs(async_handler).once()

            assert inspect.iscoroutinefunction(_sample_async_fetch)
            r1 = await _sample_async_fetch("a")
            r2 = await _sample_async_fetch("b")
            r3 = await _sample_async_fetch("c")

        # Assert
        assert r1 == "A"
        assert r2 == "sync:b"
        assert r3 == "async:c"
        assert await _sample_async_fetch("x") == "real:x"


# ---------------------------------------------------------------------------
# Verification, ordering, and errors
# ---------------------------------------------------------------------------


class TestDeclarativePatchVerificationAndErrors:
    def test_unmet_expectation_raises_on_exit_and_restores_target(self) -> None:
        # Arrange
        current_module = sys.modules[__name__]

        # Act & Assert
        with (
            pytest.raises(UnsatisfiedExpectationError, match="_sample_add"),
            DeclarativePatch(current_module) as patched,
        ):
            patched.expect(_sample_add, 1, 2).returns(10).once()

        assert _sample_add(1, 2) == 3

    def test_body_exception_is_not_masked_by_unmet_expectation(self) -> None:
        # Arrange
        current_module = sys.modules[__name__]

        def _run() -> None:
            with DeclarativePatch(current_module) as patched:
                patched.expect(_sample_add, 1, 2).returns(10).once()
                raise RuntimeError("boom")

        # Act & Assert
        with pytest.raises(RuntimeError, match="boom"):
            _run()

        assert _sample_add(1, 2) == 3

    def test_unexpected_call_raises_no_matching_call_error(self) -> None:
        # Arrange
        current_module = sys.modules[__name__]

        # Act & Assert
        with DeclarativePatch(current_module) as patched:
            patched.expect(_sample_add, 1, 2).returns(10).once()
            with pytest.raises(NoMatchingCallError, match="_sample_add"):
                _sample_add(9, 9)

            _sample_add(1, 2)

    def test_ordering_across_patch_and_mock(self) -> None:
        # Arrange
        current_module = sys.modules[__name__]
        client = DeclarativeMock(_SampleClient)

        # Act & Assert
        with DeclarativePatch(current_module) as patched:
            step1 = patched.expect(_sample_add, 1, 2).returns(3).once()
            step2 = client.expect(_SampleClient.fetch, 3).returns("done").once()
            in_order(step1, step2)

            with pytest.raises(BlockedCallError):
                client.fetch(3)

            assert _sample_add(1, 2) == 3
            assert client.fetch(3) == "done"

        client.verify()

    def test_reentering_active_patch_raises_configuration_error(self) -> None:
        # Arrange
        p = DeclarativePatch(_SampleClient())

        # Act & Assert
        with p, pytest.raises(ConfigurationError, match="already active"):
            p.__enter__()

    def test_property_and_expect_clash_raises_configuration_error(self) -> None:
        # Arrange
        client = _SampleClient()

        # Act & Assert
        with DeclarativePatch(client) as patched:
            patched.property("fetch", lambda: "x")
            with pytest.raises(ConfigurationError):
                patched.expect("fetch", 1)

    def test_missing_attribute_raises_attribute_error(self) -> None:
        # Arrange
        client = _SampleClient()

        # Act & Assert
        with DeclarativePatch(client) as patched, pytest.raises(AttributeError):
            patched.expect("nonexistent")

    def test_unexpected_call_error_is_public_base(self) -> None:
        # Arrange
        current_module = sys.modules[__name__]

        # Act & Assert
        with DeclarativePatch(current_module) as patched:
            patched.expect(_sample_add, 1, 1).returns(2).once()
            with pytest.raises(UnexpectedCallError):
                _sample_add(2, 2)

            assert _sample_add(1, 1) == 2

    def test_unresolvable_attribute_name_raises_configuration_error(self) -> None:
        # Arrange
        class _CallableWithoutName:
            def __call__(self) -> None:
                pass

        client = _SampleClient()

        # Act & Assert
        with (
            DeclarativePatch(client) as patched,
            pytest.raises(ConfigurationError, match="Cannot resolve attribute name"),
        ):
            patched.expect(_CallableWithoutName())

    def test_chained_expect_patches_second_target_and_enforces_order(self) -> None:
        # Arrange
        current_module = sys.modules[__name__]

        # Act & Assert
        with DeclarativePatch(current_module) as patched:
            (
                patched.expect(_sample_add, 1, 2)
                .returns(10)
                .once()
                .expect("_sample_mul", 2, 3)
                .returns(20)
                .once()
            )
            with pytest.raises(BlockedCallError):
                _sample_mul(2, 3)

            assert _sample_add(1, 2) == 10
            assert _sample_mul(2, 3) == 20

        assert _sample_add(1, 2) == 3
        assert _sample_mul(2, 3) == 6

    def test_expect_then_property_clash_raises_configuration_error(self) -> None:
        # Arrange
        client = _SampleClient()

        # Act & Assert
        with DeclarativePatch(client) as patched:
            patched.expect(_SampleClient.fetch, 1).returns("x").maybe()
            with pytest.raises(ConfigurationError):
                patched.property("fetch", lambda: "y")

    def test_default_outcome_returns_mock_result(self) -> None:
        # Arrange
        current_module = sys.modules[__name__]

        # Act
        with DeclarativePatch(current_module) as patched:
            patched.expect(_sample_add, 1, 2).once()
            result = _sample_add(1, 2)

        # Assert
        assert result is not None
        assert _sample_add(1, 2) == 3

    def test_patch_target_with_dsl_named_method(self) -> None:
        # Arrange
        class _Auth:
            def verify(self, token: str) -> bool:
                return token == "real"

        auth = _Auth()

        # Act
        with DeclarativePatch(auth) as patched:
            patched.expect(_Auth.verify, "fake").returns(True).once()
            inside = auth.verify("fake")

        # Assert
        assert inside is True
        assert auth.verify("fake") is False
