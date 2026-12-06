from __future__ import annotations

import inspect
import unittest.mock
from dataclasses import dataclass
from functools import wraps
from typing import TYPE_CHECKING, Generic, cast, final, overload
from unittest.mock import AsyncMock, Mock

from dmock._exceptions import (
    BlockedCallError,
    ConfigurationError,
    NoMatchingCallError,
    UnsatisfiedExpectationError,
)
from dmock._interaction import Interaction, Mediator
from dmock._protocols import T
from dmock._types import (
    DefaultOutcome,
    RaiseOutcome,
    RecordedCall,
    ReturnOutcome,
    RunOutcome,
)


if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine
    from types import TracebackType
    from typing import Any, Concatenate, Self
    from unittest.mock import _patch  # pyright: ignore[reportPrivateUsage]

    from dmock._interaction import Expectation, Observation
    from dmock._matchers import (
        _AnyArgsSentinel,  # pyright: ignore[reportPrivateUsage]
        _AnyKwargsSentinel,  # pyright: ignore[reportPrivateUsage]
    )
    from dmock._protocols import ClassOf, P, PropertyOf, R
    from dmock._types import Outcome


@dataclass(frozen=True, slots=True)
class _ExpectationLookup(Generic[T]):
    matched: Expectation[T, ..., object] | None
    rejected: tuple[Expectation[T, ..., object], ...]


class PatchMediator(Generic[T], Mediator[T]):
    """Mediator that registers chained expectations on a :class:`DeclarativePatch`."""

    def __init__(self, patch: DeclarativePatch[T]) -> None:
        self._patch = patch

    def mediate(
        self,
        name: str | Callable[..., object],
        /,
        *args: object,
        **kwargs: object,
    ) -> Expectation[T, Any, Any] | Observation[T, Any, Any]:
        """Forward a chained ``expect`` call to the underlying patch."""
        return self._patch.expect(name, *args, **kwargs)


@final
class DeclarativePatch(Generic[T]):
    """Scoped patcher over ``unittest.mock.patch.object`` with a fluent DSL.

    Wraps a module, class, or live object instance `target` for the duration of
    a ``with`` block. Attributes registered via :meth:`expect` are patched with
    a declarative dispatcher and validated against the target's spec; attributes
    registered via :meth:`property` are replaced directly with a value. All
    patches are restored in LIFO order on exit, and :meth:`verify` runs
    automatically when the block exits without an exception.

    Args:
        target: Module, class, or live object instance to patch. Positional-only.

    Examples:
        >>> import math
        >>> from dmock import AnythingOfType, DeclarativePatch
        >>> with DeclarativePatch(math) as patched:
        ...     patched.expect(math.sqrt, AnythingOfType(int)).returns(99.0).once()
        ...     math.sqrt(9)
        Expectation(sqrt(AnythingOfType(int, exact=False)))
        99.0
        >>> math.sqrt(9)
        3.0
        >>> DeclarativePatch(math)
        DeclarativePatch(target=<module 'math' ...>)
    """

    @overload
    def __init__(self, target: type[T], /) -> None: ...

    @overload
    def __init__(self, target: ClassOf[T], /) -> None: ...

    @overload
    def __init__(self, target: T, /) -> None: ...

    def __init__(self, target: T | type[T] | ClassOf[T], /) -> None:
        self.__target = target
        self.__mock: Mock = Mock(spec=target)
        self.__expectations: list[Expectation[T, ..., object]] = []
        self.__hooked: set[str] = set()
        self.__properties: dict[str, object] = {}
        self.__calls: list[RecordedCall] = []
        self.__patchers: dict[str, _patch[object]] = {}
        self.__started: list[_patch[object]] = []
        self.__active = False

    # -- Public DSL --

    @overload
    def expect(
        self,
        name: Callable[Concatenate[T, P], Coroutine[Any, Any, R]],
        any_args: _AnyArgsSentinel,
        any_kwargs: _AnyKwargsSentinel,
        /,
    ) -> Expectation[T, P, R]: ...

    @overload
    def expect(
        self,
        name: Callable[Concatenate[T, P], Coroutine[Any, Any, R]],
        any_args: _AnyArgsSentinel,
        /,
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> Expectation[T, P, R]: ...

    @overload
    def expect(
        self,
        name: Callable[Concatenate[T, P], Coroutine[Any, Any, R]],
        any_kwargs: _AnyKwargsSentinel,
        /,
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> Expectation[T, P, R]: ...

    @overload
    def expect(
        self,
        name: Callable[Concatenate[T, P], Coroutine[Any, Any, R]],
        /,
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> Expectation[T, P, R]: ...

    @overload
    def expect(
        self,
        name: Callable[Concatenate[T, P], R],
        any_args: _AnyArgsSentinel,
        any_kwargs: _AnyKwargsSentinel,
        /,
    ) -> Expectation[T, P, R]: ...

    @overload
    def expect(
        self,
        name: Callable[Concatenate[T, P], R],
        any_args: _AnyArgsSentinel,
        /,
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> Expectation[T, P, R]: ...

    @overload
    def expect(
        self,
        name: Callable[Concatenate[T, P], R],
        any_kwargs: _AnyKwargsSentinel,
        /,
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> Expectation[T, P, R]: ...

    @overload
    def expect(
        self,
        name: Callable[Concatenate[T, P], R],
        /,
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> Expectation[T, P, R]: ...

    @overload
    def expect(
        self,
        name: Callable[P, Coroutine[Any, Any, R]],
        any_args: _AnyArgsSentinel,
        any_kwargs: _AnyKwargsSentinel,
        /,
    ) -> Expectation[T, P, R]: ...

    @overload
    def expect(
        self,
        name: Callable[P, Coroutine[Any, Any, R]],
        any_args: _AnyArgsSentinel,
        /,
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> Expectation[T, P, R]: ...

    @overload
    def expect(
        self,
        name: Callable[P, Coroutine[Any, Any, R]],
        any_kwargs: _AnyKwargsSentinel,
        /,
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> Expectation[T, P, R]: ...

    @overload
    def expect(
        self,
        name: Callable[P, Coroutine[Any, Any, R]],
        /,
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> Expectation[T, P, R]: ...

    @overload
    def expect(
        self,
        name: Callable[P, R],
        any_args: _AnyArgsSentinel,
        any_kwargs: _AnyKwargsSentinel,
        /,
    ) -> Expectation[T, P, R]: ...

    @overload
    def expect(
        self,
        name: Callable[P, R],
        any_args: _AnyArgsSentinel,
        /,
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> Expectation[T, P, R]: ...

    @overload
    def expect(
        self,
        name: Callable[P, R],
        any_kwargs: _AnyKwargsSentinel,
        /,
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> Expectation[T, P, R]: ...

    @overload
    def expect(
        self,
        name: Callable[P, R],
        /,
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> Expectation[T, P, R]: ...

    @overload
    def expect(
        self,
        name: str,
        /,
        *args: object,
        **kwargs: object,
    ) -> Expectation[T, ..., Any]: ...

    def expect(
        self,
        name: str | Callable[..., object],
        /,
        *args: object,
        **kwargs: object,
    ) -> Expectation[T, Any, Any]:
        """Patch callable attribute `name` on `target` and register an expectation.

        `name` is an attribute name or a callable taken from `target`. Absence
        of `*args` and `**kwargs` means a call with no arguments, not a
        wildcard. Use matchers such as :data:`~dmock.Anything` or
        :data:`~dmock.ANY_ARGS` to accept varying values.

        Args:
            name: Attribute name or callable on `target`. Positional-only.
            *args: Expected positional arguments, possibly matchers.
            **kwargs: Expected keyword arguments, possibly matchers.

        Returns:
            An :class:`~dmock.Expectation` for chaining outcomes and
            quantifiers.

        Raises:
            AttributeError: If `name` is not on `target`.
            ConfigurationError: If `name` is already a :meth:`property` stub,
                or cannot be resolved.

        Examples:
            >>> import math
            >>> from dmock import DeclarativePatch
            >>> with DeclarativePatch(math) as patched:
            ...     patched.expect(math.sqrt, 9).returns(99.0).once()
            ...     math.sqrt(9)
            Expectation(sqrt(9))
            99.0
        """
        resolved = self.__resolve_attr_name(name)
        mock_attr = getattr(self.__mock, resolved)  # spec validation
        if resolved in self.__properties:
            raise ConfigurationError(
                f"Cannot register expectation for {resolved!r}: "
                "a property stub is already registered for this name."
            )

        exp: Expectation[T, ..., object] = Interaction[T, ..., object].expectation(
            PatchMediator(self), resolved, args, kwargs
        )
        self.__expectations.append(exp)
        self.__hooked.add(resolved)

        if resolved not in self.__patchers:
            original = getattr(self.__target, resolved)
            wrapped = wraps(original)(self.__make_dispatcher(resolved, mock_attr))
            replacement: object = (
                staticmethod(wrapped) if isinstance(self.__target, type) else wrapped
            )
            self.__install_patch(resolved, replacement)

        return exp

    @overload
    def property(self, name: PropertyOf[T, R], value: R, /) -> None: ...

    @overload
    def property(self, name: str, value: object, /) -> None: ...

    def property(self, name: str | object, value: object, /) -> None:
        """Patch attribute `name` on `target` directly with `value`.

        No call is required. Property patches have no quantifiers and are not
        checked by :meth:`verify`.

        Args:
            name: Attribute name or property on `target`. Positional-only.
            value: Replacement value (constant, singleton, mock, or spy).
                Positional-only.

        Raises:
            AttributeError: If `name` is not on `target`.
            ConfigurationError: If `name` is already registered via
                :meth:`expect`, or cannot be resolved.

        Examples:
            >>> from dmock import DeclarativePatch
            >>> class Config:
            ...     timeout = 10
            >>> with DeclarativePatch(Config) as patched:
            ...     patched.property("timeout", 99)
            ...     Config.timeout
            99
            >>> Config.timeout
            10
        """
        resolved = self.__resolve_attr_name(name)
        getattr(self.__mock, resolved)  # spec validation
        if resolved in self.__hooked:
            raise ConfigurationError(
                f"Cannot register property {resolved!r}: "
                "an expectation is already registered for this name."
            )

        self.__properties[resolved] = value
        self.__install_patch(resolved, value)

    def verify(self) -> None:
        """Verify that every registered expectation meets its quantifier.

        Called automatically on normal exit from a ``with`` block.

        Raises:
            UnsatisfiedExpectationError: One or more expectations are unmet.
                The message lists each as ``expected <constraint>, got <n>``
                and includes the call history when any calls were dispatched.

        Examples:
            >>> import math
            >>> from dmock import DeclarativePatch, UnsatisfiedExpectationError
            >>> patched = DeclarativePatch(math)
            >>> patched.expect(math.sqrt, 9).returns(99.0).once()
            Expectation(sqrt(9))
            >>> try:
            ...     patched.verify()
            ... except UnsatisfiedExpectationError as exc:
            ...     "expected exactly 1 call(s), got 0" in str(exc)
            True
        """
        unsatisfied = [e for e in self.__expectations if not e.is_satisfied()]
        if not unsatisfied:
            return

        raise UnsatisfiedExpectationError(unsatisfied, self.__calls)

    # -- Context manager --

    def __enter__(self) -> Self:
        if self.__active:
            raise ConfigurationError("DeclarativePatch is already active.")

        self.__active = True
        for patcher in self.__patchers.values():
            patcher.start()
            self.__started.append(patcher)

        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self.__active = False
        while self.__started:
            self.__started.pop().stop()

        if exc_type is None:
            self.verify()

    # -- Internal dispatch --

    def __make_dispatcher(
        self,
        name: str,
        mock_attr: object,
    ) -> Callable[..., object]:
        if isinstance(mock_attr, AsyncMock):

            async def async_dispatcher(*args: object, **kwargs: object) -> object:
                result = self.__dispatch(name, *args, **kwargs)
                if inspect.isawaitable(result):
                    return await result

                return result

            return async_dispatcher

        def dispatcher(*args: object, **kwargs: object) -> object:
            return self.__dispatch(name, *args, **kwargs)

        return dispatcher

    def __dispatch(self, name: str, /, *args: object, **kwargs: object) -> object:
        call = RecordedCall(name, args, dict(kwargs))
        self.__calls.append(call)

        lookup = self.__lookup_expectation(name, args, kwargs)
        if lookup.matched is None:
            raise NoMatchingCallError(call, lookup.rejected, self.__calls)

        exp = lookup.matched
        blocked = [req for req in exp.requires if not req.is_satisfied()]
        if blocked:
            raise BlockedCallError(call, exp, blocked, self.__calls)

        return self.__apply_outcome(exp.consume(), name, args, kwargs)

    def __lookup_expectation(
        self,
        name: str,
        args: tuple[object, ...],
        kwargs: dict[str, object],
    ) -> _ExpectationLookup[T]:
        candidates = tuple(e for e in self.__expectations if e.method_name == name)
        for exp in candidates:
            if not exp.is_exhausted() and exp.matches(args, kwargs):
                return _ExpectationLookup(exp, ())

        return _ExpectationLookup(None, candidates)

    def __apply_outcome(
        self,
        outcome: Outcome,
        name: str,
        args: tuple[object, ...],
        kwargs: dict[str, object],
    ) -> object:
        match outcome:
            case ReturnOutcome():
                return outcome.value
            case RaiseOutcome():
                exc = outcome.exception
                raise (exc() if isinstance(exc, type) else exc)
            case RunOutcome():
                return outcome.func(*args, **kwargs)
            case DefaultOutcome():
                return getattr(self.__mock, name)(*args, **kwargs)
            case _:
                raise AssertionError(
                    f"Expected code to be unreachable, but got: {outcome}"
                )

    # -- Internal helpers --

    def __resolve_attr_name(self, name: object) -> str:
        if isinstance(name, str):
            return name

        target = name.fget if isinstance(name, property) else name
        attr_name = getattr(target, "__name__", None)
        if not isinstance(attr_name, str):
            raise ConfigurationError(f"Cannot resolve attribute name from {name!r}.")

        return attr_name

    def __install_patch(self, attr_name: str, replacement: object) -> None:
        patcher = unittest.mock.patch.object(self.__target, attr_name, new=replacement)
        self.__patchers[attr_name] = patcher
        if self.__active:
            patcher.start()
            self.__started.append(patcher)

    def __repr__(self) -> str:
        return f"DeclarativePatch(target={self.__target!r})"


@overload
def dpatch(target: type[T], /) -> DeclarativePatch[T]: ...
@overload
def dpatch(target: ClassOf[T], /) -> DeclarativePatch[T]: ...
@overload
def dpatch(target: T, /) -> DeclarativePatch[T]: ...
def dpatch(target: T | type[T] | ClassOf[T], /) -> DeclarativePatch[T]:
    """Create a :class:`DeclarativePatch` for `target`.

    Convenience factory equivalent to ``DeclarativePatch(target)``.

    Args:
        target: Module, class, or live object instance to patch. Positional-only.

    Returns:
        A new :class:`DeclarativePatch` bound to `target`.

    Examples:
        >>> import math
        >>> from dmock import dpatch
        >>> with dpatch(math) as patched:
        ...     patched.expect(math.sqrt, 9).returns(99.0).once()
        ...     math.sqrt(9)
        Expectation(sqrt(9))
        99.0
        >>> math.sqrt(9)
        3.0
    """
    return DeclarativePatch(cast("T", target))
