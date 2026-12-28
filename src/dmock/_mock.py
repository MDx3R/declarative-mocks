from __future__ import annotations

import inspect
from dataclasses import dataclass
from typing import TYPE_CHECKING, Generic, cast, final, overload
from unittest.mock import AsyncMock, Mock

from dmock._dunder import (
    PROTOCOL_DUNDERS,
    EmptyAsyncIterator,
    ProtocolBindings,
    ProtocolProxyBuilder,
)
from dmock._exceptions import (
    BlockedCallError,
    ConfigurationError,
    NoMatchingCallError,
    UnregisteredCallError,
    UnsatisfiedExpectationError,
)
from dmock._interaction import Interaction, Mediator
from dmock._protocols import T
from dmock._registry import MockRegistry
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

    from dmock._interaction import Expectation, Observation
    from dmock._matchers import (
        _AnyArgsSentinel,
        _AnyKwargsSentinel,
    )
    from dmock._protocols import ClassOf, P, PropertyOf, R
    from dmock._types import Outcome

    class _Base(Any):
        pass

else:

    class _Base:
        pass


@dataclass(frozen=True, slots=True)
class _ExpectationLookup(Generic[T]):
    matched: Expectation[T, ..., object] | None
    rejected: tuple[Expectation[T, ..., object], ...]


_RESERVED_DSL_NAMES: frozenset[str] = frozenset(
    {"expect", "unexpect", "property", "verify"}
)


class MockMediator(Generic[T], Mediator[T]):
    """Mediator that registers chained expectations on a :class:`DeclarativeMock`."""

    def __init__(self, mock: DeclarativeMock[T]) -> None:
        self._mock = mock

    def mediate(
        self,
        name: str | Callable[..., object],
        /,
        *args: object,
        **kwargs: object,
    ) -> Expectation[T, Any, Any] | Observation[T, Any, Any]:
        """Forward a chained ``expect`` call to the underlying mock."""
        return self._mock.expect(name, *args, **kwargs)


@final
class DeclarativeMock(Generic[T], _Base):
    """Whitelist proxy over ``unittest.mock.Mock`` with a fluent expectation DSL.

    Every spec method must be registered with :meth:`expect` before it is
    called. The names ``expect``, ``unexpect``, ``property``, and ``verify``
    are reserved: attempting to register or unregister an expectation or
    property for any of them raises :class:`~dmock.ConfigurationError`.

    Args:
        spec: Class or protocol whose attributes are allowed. Positional-only.
        **kwargs: Forwarded to ``unittest.mock.Mock``.

    Examples:
        >>> from dmock import AnythingOfType, DeclarativeMock
        >>> class Service:
        ...     def fetch(self, key: str) -> str: ...
        ...     def close(self) -> None: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("fetch", "a").returns("A").once()
        Expectation(fetch('a'))
        >>> mock.fetch("a")
        'A'
        >>> (
        ...     mock.expect(Service.fetch, AnythingOfType(str))
        ...     .returns("B")
        ...     .once()
        ...     .expect(Service.close)
        ...     .returns(None)
        ...     .once()
        ... )
        Expectation(close())
        >>> mock.fetch("b")
        'B'
        >>> mock.close()
        >>> mock.verify()
        >>> mock
        DeclarativeMock(spec=Service)
    """

    # `type[T]` is what callers should see. mypy treats that as a concrete subclass
    # and rejects an abstract class, so the second overload accepts any class object
    # (anything that has `mro`, actually) whose construction returns `T`.
    @overload
    def __new__(cls, spec: type[T], /, **kwargs: object) -> Self: ...

    @overload
    def __new__(cls, spec: ClassOf[T], /, **kwargs: object) -> Self: ...

    def __new__(
        cls,
        spec: type[T] | ClassOf[T],
        /,
        **kwargs: object,
    ) -> Self:
        target_cls = ProtocolProxyBuilder.build(
            cls,
            spec,
            ProtocolBindings(
                sync_cm=(cls.__enter, cls.__exit),
                async_cm=(cls.__aenter, cls.__aexit),
                sync_iterable=cls.__iter,
                sync_iterator=cls.__next,
                async_iterable=cls.__aiter,
                async_iterator=cls.__anext,
                sync_callable=cls.__call,
                async_callable=cls.__acall,
            ),
        )
        return object.__new__(target_cls)

    @overload
    def __init__(self, spec: type[T], /, **kwargs: object) -> None: ...

    @overload
    def __init__(self, spec: ClassOf[T], /, **kwargs: object) -> None: ...

    def __init__(self, spec: type[T] | ClassOf[T], /, **kwargs: object) -> None:
        self.__mock: Mock = Mock(spec=spec, **kwargs)
        self.__expectations: list[Expectation[T, ..., object]] = []
        self.__hooked: set[str] = set()
        self.__properties: dict[str, object] = {}
        self.__calls: list[RecordedCall] = []
        MockRegistry.add(self)

    @property
    def __class__(self) -> type[Any]:
        mock = self.__dict__.get("_DeclarativeMock__mock")
        if mock is None:
            return type(self)

        return mock.__class__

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
        any_kwargs: _AnyKwargsSentinel,
        any_args: _AnyArgsSentinel,
        /,
    ) -> Expectation[T, P, R]: ...

    @overload
    def expect(
        self,
        name: Callable[Concatenate[T, P], Coroutine[Any, Any, R]],
        any_args: _AnyArgsSentinel,
        /,
        **kwargs: object,
    ) -> Expectation[T, P, R]: ...

    @overload
    def expect(
        self,
        name: Callable[Concatenate[T, P], Coroutine[Any, Any, R]],
        any_kwargs: _AnyKwargsSentinel,
        /,
        *args: object,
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
        any_kwargs: _AnyKwargsSentinel,
        any_args: _AnyArgsSentinel,
        /,
    ) -> Expectation[T, P, R]: ...

    @overload
    def expect(
        self,
        name: Callable[Concatenate[T, P], R],
        any_args: _AnyArgsSentinel,
        /,
        **kwargs: object,
    ) -> Expectation[T, P, R]: ...

    @overload
    def expect(
        self,
        name: Callable[Concatenate[T, P], R],
        any_kwargs: _AnyKwargsSentinel,
        /,
        *args: object,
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
        """Register an expectation for attribute `name` on the spec.

        `name` is an attribute name or the unbound method or property taken
        from the spec class. Absence of `*args` and `**kwargs` means a call
        with no arguments, not a wildcard. Use matchers such as
        :data:`~dmock.Anything` or :data:`~dmock.ANY_ARGS` to accept varying
        values.

        Args:
            name: Spec attribute to intercept. Positional-only.
            *args: Expected positional arguments, possibly matchers.
            **kwargs: Expected keyword arguments, possibly matchers.

        Returns:
            An :class:`~dmock.Expectation` for chaining outcomes and
            quantifiers.

        Raises:
            AttributeError: If `name` is not on the spec.
            ConfigurationError: If `name` is a reserved DSL name, is already
                a :meth:`property` stub, or cannot be resolved.

        Examples:
            >>> from dmock import DeclarativeMock
            >>> class Service:
            ...     def fetch(self, key: str) -> str: ...
            >>> mock = DeclarativeMock(Service)
            >>> mock.expect("fetch", "a").returns("A")
            Expectation(fetch('a'))
            >>> mock.fetch("a")
            'A'
        """
        resolved = self.__spec_attribute_name(name)
        if resolved in _RESERVED_DSL_NAMES:
            raise ConfigurationError(
                f"Cannot register expectation for reserved DSL name {resolved!r}."
            )

        self.__validate_spec_attr(resolved)
        if resolved in self.__properties:
            raise ConfigurationError(
                f"Cannot register expectation for {resolved!r}: "
                "a property stub is already registered for this name."
            )

        exp: Expectation[T, ..., object] = Interaction[T, ..., object].expectation(
            MockMediator(self), resolved, args, kwargs
        )
        self.__expectations.append(exp)
        self.__hooked.add(resolved)
        return exp

    @overload
    def unexpect(self, name: None = None, /) -> Self: ...

    @overload
    def unexpect(self, name: Callable[Concatenate[T, P], object], /) -> Self: ...

    @overload
    def unexpect(self, name: str, /) -> Self: ...

    def unexpect(self, name: str | Callable[..., object] | None = None, /) -> Self:
        """Remove registered expectations for `name`, or all expectations when omitted.

        Useful when a shared test fixture registers default expectations on a
        mock and a specific test needs to drop or replace them. Property stubs
        registered via :meth:`property` are kept intact.

        Args:
            name: Attribute name as a string, an unbound method/callable from
                the spec class, or ``None`` to clear all expectations.
                Positional-only.

        Returns:
            ``self`` for chaining.

        Raises:
            AttributeError: If `name` is not on the spec.
            ConfigurationError: If `name` is a reserved DSL name, has a
                property stub registered, has no registered expectation, or
                cannot be resolved.

        Examples:
            >>> from dmock import DeclarativeMock
            >>> class Service:
            ...     def fetch(self, key: str) -> str: ...
            >>> mock = DeclarativeMock(Service)
            >>> _ = mock.expect(Service.fetch, "a").returns("A").once()
            >>> _ = mock.unexpect(Service.fetch)
            >>> mock.verify()
            >>> _ = mock.expect(Service.fetch, "b").returns("B").once()
            >>> _ = mock.unexpect()
            >>> mock.verify()
        """
        if name is None:
            self.__expectations.clear()
            self.__hooked.clear()
            return self

        resolved = self.__spec_attribute_name(name)
        if resolved in _RESERVED_DSL_NAMES:
            raise ConfigurationError(
                f"Cannot unregister expectation for reserved DSL name {resolved!r}."
            )

        self.__validate_spec_attr(resolved)
        if resolved in self.__properties:
            raise ConfigurationError(
                f"Cannot unregister expectation for {resolved!r}: "
                "a property stub is registered for this name. "
                "Set a new value for the property directly."
            )

        if resolved not in self.__hooked:
            raise ConfigurationError(
                f"Cannot unregister expectation for {resolved!r}: "
                "an expectation is not registered for this name."
            )

        self.__expectations = [
            exp for exp in self.__expectations if exp.method_name != resolved
        ]
        self.__hooked.remove(resolved)
        return self

    @overload
    def property(self, name: PropertyOf[T, R], value: R, /) -> None: ...

    @overload
    def property(self, name: str, value: object, /) -> None: ...

    def property(self, name: str | object, value: object, /) -> None:
        """Register a stub attribute `name` that returns `value` on access.

        No call is required. Property stubs have no quantifiers and are not
        checked by :meth:`verify`.

        Args:
            name: Spec attribute to stub. Positional-only.
            value: Object returned on attribute access. Positional-only.

        Raises:
            AttributeError: If `name` is not on the spec.
            ConfigurationError: If `name` is a reserved DSL name, is already
                registered via :meth:`expect`, or cannot be resolved.

        Examples:
            >>> from dmock import DeclarativeMock
            >>> class Service:
            ...     value = 0
            >>> mock = DeclarativeMock(Service)
            >>> mock.property("value", 123)
            >>> mock.value
            123
            >>> mock.verify()
        """
        resolved = self.__spec_attribute_name(name)
        if resolved in _RESERVED_DSL_NAMES:
            raise ConfigurationError(
                f"Cannot register property for reserved DSL name {resolved!r}."
            )

        if resolved in PROTOCOL_DUNDERS or resolved in {"__str__", "__repr__"}:
            raise ConfigurationError(
                f"Cannot register property for dunder {resolved!r}; "
                "use expect() instead."
            )

        self.__validate_spec_attr(resolved)
        if resolved in self.__hooked:
            raise ConfigurationError(
                f"Cannot register property {resolved!r}: "
                "an expectation is already registered for this name."
            )

        self.__properties[resolved] = value

    def verify(self) -> None:
        """Verify that every registered expectation meets its quantifier.

        Raises:
            UnsatisfiedExpectationError: One or more expectations are unmet.
                The message lists each as ``expected <constraint>, got <n>``
                and includes the call history when any calls were dispatched.

        Examples:
            >>> from dmock import DeclarativeMock, UnsatisfiedExpectationError
            >>> class Service:
            ...     def fetch(self, key: str) -> str: ...
            >>> mock = DeclarativeMock(Service)
            >>> mock.expect("fetch", "a").returns("A").once()
            Expectation(fetch('a'))
            >>> try:
            ...     mock.verify()
            ... except UnsatisfiedExpectationError as exc:
            ...     "expected exactly 1 call(s), got 0" in str(exc)
            True
            >>> mock.fetch("a")
            'A'
        """
        unsatisfied = [e for e in self.__expectations if not e.is_satisfied()]
        if not unsatisfied:
            return

        raise UnsatisfiedExpectationError(unsatisfied, self.__calls)

    # -- Interception --

    def __getattr__(self, name: str) -> Any:
        mock_attr = getattr(self.__mock, name)  # AttributeError if not on spec
        if name in self.__properties:
            return self.__properties[name]

        if name in self.__hooked:
            return self.__make_dispatcher(name, mock_attr)

        if name.startswith("__") and name.endswith("__"):
            return mock_attr

        raise UnregisteredCallError(name, self.__calls)

    # -- Protocol dunder implementations (bound onto type(self) by __new__) --

    def __enter(self) -> object:
        if "__enter__" not in self.__hooked:
            return self

        return self.__dispatch("__enter__")

    def __exit(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> object:
        if "__exit__" not in self.__hooked:
            return None

        return self.__dispatch("__exit__", exc_type, exc_val, exc_tb)

    async def __aenter(self) -> object:
        if "__aenter__" not in self.__hooked:
            return self

        return await self.__dispatch_async("__aenter__")

    async def __aexit(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> object:
        if "__aexit__" not in self.__hooked:
            return None

        return await self.__dispatch_async("__aexit__", exc_type, exc_val, exc_tb)

    def __iter(self) -> object:
        if "__iter__" not in self.__hooked:
            if "__next__" in self.__hooked:
                return self

            raise UnregisteredCallError("__iter__", self.__calls)

        return self.__dispatch("__iter__")

    def __next(self) -> object:
        if "__next__" not in self.__hooked:
            raise UnregisteredCallError("__next__", self.__calls)

        return self.__dispatch("__next__")

    def __aiter(self) -> object:
        if "__aiter__" not in self.__hooked:
            if "__anext__" in self.__hooked:
                return self

            raise UnregisteredCallError("__aiter__", self.__calls)

        return self.__dispatch("__aiter__")

    async def __anext(self) -> object:
        if "__anext__" not in self.__hooked:
            raise UnregisteredCallError("__anext__", self.__calls)

        return await self.__dispatch_async("__anext__")

    def __call(self, *args: object, **kwargs: object) -> object:
        if "__call__" not in self.__hooked:
            raise UnregisteredCallError("__call__", self.__calls)

        return self.__dispatch("__call__", *args, **kwargs)

    async def __acall(self, *args: object, **kwargs: object) -> object:
        if "__call__" not in self.__hooked:
            raise UnregisteredCallError("__call__", self.__calls)

        return await self.__dispatch_async("__call__", *args, **kwargs)

    # -- Internal dispatch --

    def __validate_spec_attr(self, name: str) -> None:
        if name in PROTOCOL_DUNDERS:
            if name not in type(self).__dict__:
                raise AttributeError(f"Mock object has no attribute {name!r}")

            return

        getattr(self.__mock, name)

    def __make_dispatcher(self, name: str, mock_attr: object) -> Callable[..., object]:
        if isinstance(mock_attr, AsyncMock):

            async def async_dispatcher(*args: object, **kwargs: object) -> object:
                return await self.__dispatch_async(name, *args, **kwargs)

            return async_dispatcher

        def dispatcher(*args: object, **kwargs: object) -> object:
            return self.__dispatch(name, *args, **kwargs)

        return dispatcher

    async def __dispatch_async(
        self,
        name: str,
        /,
        *args: object,
        **kwargs: object,
    ) -> object:
        result = self.__dispatch(name, *args, **kwargs)
        if inspect.isawaitable(result):
            return await result

        return result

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
                return self.__default_outcome(name, args, kwargs)
            case _:
                raise AssertionError(
                    f"Expected code to be unreachable, but got: {outcome}"
                )

    def __default_outcome(
        self,
        name: str,
        args: tuple[object, ...],
        kwargs: dict[str, object],
    ) -> object:
        match name:
            case "__enter__" | "__aenter__":
                result = self
            case "__exit__" | "__aexit__":
                result = None
            case "__iter__":
                result = self if "__next__" in self.__hooked else iter(())
            case "__aiter__":
                result = self if "__anext__" in self.__hooked else EmptyAsyncIterator()
            case "__next__":
                raise StopIteration
            case "__anext__":
                raise StopAsyncIteration
            case "__call__":
                result = self.__mock(*args, **kwargs)
            case _:
                result = getattr(self.__mock, name)(*args, **kwargs)

        return result

    def __spec_attribute_name(self, name: object) -> str:
        """Return the spec attribute name for a string, property, or callable."""
        if isinstance(name, str):
            return name

        if isinstance(name, property):
            getter_name = (
                None
                if (getter := name.fget) is None
                else getattr(getter, "__name__", None)
            )
            if not isinstance(getter_name, str):
                raise ConfigurationError(
                    "Cannot resolve a property name: the property has no getter."
                )

            return getter_name

        attr_name = getattr(name, "__name__", None)
        if isinstance(attr_name, str):
            return attr_name

        raise ConfigurationError(f"Cannot resolve a spec attribute name from {name!r}.")

    def __str__(self) -> str:
        if "__str__" in self.__hooked:
            return cast("str", self.__dispatch("__str__"))

        return repr(self)

    def __repr__(self) -> str:
        spec_name = getattr(self.__mock, "_spec_class", type(None)).__name__
        return f"DeclarativeMock(spec={spec_name})"


@overload
def dmock(spec: type[T], /, **kwargs: object) -> DeclarativeMock[T]: ...
@overload
def dmock(spec: ClassOf[T], /, **kwargs: object) -> DeclarativeMock[T]: ...
def dmock(spec: type[T] | ClassOf[T], /, **kwargs: object) -> DeclarativeMock[T]:
    """Create a :class:`DeclarativeMock` for `spec`.

    Convenience factory equivalent to ``DeclarativeMock(spec, **kwargs)``.

    Args:
        spec: Class or protocol whose attributes are allowed. Positional-only.
        **kwargs: Forwarded to ``unittest.mock.Mock``.

    Returns:
        A new :class:`DeclarativeMock` bound to `spec`.

    Examples:
        >>> from dmock import dmock
        >>> class Service:
        ...     def fetch(self, key: str) -> str: ...
        >>> mock = dmock(Service)
        >>> mock.expect("fetch", "a").returns("A").once()
        Expectation(fetch('a'))
        >>> mock.fetch("a")
        'A'
        >>> mock.verify()
    """
    return DeclarativeMock(spec, **kwargs)
