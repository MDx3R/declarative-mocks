from __future__ import annotations

import inspect
import re
from dataclasses import dataclass
from functools import wraps
from typing import TYPE_CHECKING, Generic, cast, final, overload

from dmock._dunder import ProtocolBindings, ProtocolProxyBuilder
from dmock._exceptions import (
    BlockedCallError,
    ConfigurationError,
    NoMatchingCallError,
    UnexpectedObservationError,
    UnregisteredCallError,
    UnsatisfiedObservationError,
)
from dmock._interaction import Interaction, Mediator
from dmock._protocols import T
from dmock._registry import SpyRegistry
from dmock._types import (
    ConditionCheck,
    DefaultOutcome,
    RaiseCheck,
    RaiseOutcome,
    RecordedCall,
    ReturnCheck,
    ReturnOutcome,
)


if TYPE_CHECKING:
    from collections.abc import Callable, Coroutine
    from types import TracebackType
    from typing import Any, Concatenate, Never, Self

    from dmock._interaction import Expectation, Observation
    from dmock._matchers import (
        _AnyArgsSentinel,
        _AnyKwargsSentinel,
    )
    from dmock._protocols import P, R
    from dmock._types import (
        Outcome,
    )

    class _Base(Any):
        pass

else:

    class _Base:
        pass


@dataclass(frozen=True, slots=True)
class _ObservationLookup(Generic[T]):
    matched: Observation[T, ..., object] | None
    rejected: tuple[Observation[T, ..., object], ...]


_RESERVED_DSL_NAMES: frozenset[str] = frozenset({"observe", "unobserve", "verify"})


class SpyMediator(Generic[T], Mediator[T]):
    """Mediator that registers chained observations on a :class:`DeclarativeSpy`."""

    def __init__(self, mock: DeclarativeSpy[T]) -> None:
        self._mock = mock

    def mediate(
        self,
        name: str | Callable[..., object],
        /,
        *args: object,
        **kwargs: object,
    ) -> Expectation[T, Any, Any] | Observation[T, Any, Any]:
        """Forward a chained ``observe`` call to the underlying spy."""
        return self._mock.observe(name, *args, **kwargs)


@final
class DeclarativeSpy(Generic[T], _Base):
    """Pass-through spy proxy over a live object with an observation DSL.

    Unhooked attributes and methods delegate directly to the wrapped object.
    Methods registered via :meth:`observe` still execute on the real object,
    while their arguments, call counts, ordering, and results or exceptions are
    checked against the declared expectations.

    The names ``observe``, ``unobserve``, and ``verify`` are reserved:
    attempting to register or unregister an observation for any of them raises
    :class:`~dmock.ConfigurationError`.

    Args:
        obj: Live object instance to wrap (not a class). Positional-only.

    Raises:
        ConfigurationError: If `obj` is a class/type.

    Examples:
        >>> from dmock import AnythingOfType, DeclarativeSpy
        >>> class Service:
        ...     def fetch(self, key: str) -> str:
        ...         return key.upper()
        ...
        ...     def close(self) -> None:
        ...         pass
        >>> spy = DeclarativeSpy(Service())
        >>> spy.observe("fetch", "a").returns("A").once()
        Observation(fetch('a'))
        >>> spy.fetch("a")
        'A'
        >>> (
        ...     spy.observe(Service.fetch, AnythingOfType(str))
        ...     .returns("B")
        ...     .once()
        ...     .observe(Service.close)
        ...     .returns(None)
        ...     .once()
        ... )
        Observation(close())
        >>> spy.fetch("b")
        'B'
        >>> spy.close()
        >>> spy.verify()
        >>> spy
        DeclarativeSpy(obj=<...Service object...>)
    """

    @overload
    def __new__(cls, obj: type[T], /, *, strict: bool = False) -> Never: ...
    @overload
    def __new__(cls, obj: T, /, *, strict: bool = False) -> Self: ...
    def __new__(cls, obj: T | type[T], /, *, strict: bool = False) -> Self:
        if isinstance(obj, type):
            return object.__new__(cls)

        target_cls = ProtocolProxyBuilder.build(
            cls,
            obj,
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

    def __init__(self, obj: T, /, *, strict: bool = False) -> None:
        if isinstance(obj, type):
            raise ConfigurationError(f"Object {obj!r} has to be an instance, not type.")

        self.__obj = obj
        self.__strict = strict
        self.__observations: list[Observation[T, ..., object]] = []
        self.__hooked: set[str] = set()
        self.__calls: list[RecordedCall] = []
        SpyRegistry.add(self)

    @property
    def __class__(self) -> type[Any]:
        obj = self.__dict__.get("_DeclarativeSpy__obj")
        if obj is None:
            return type(self)

        return obj.__class__

    # -- Public DSL --

    @overload
    def observe(
        self,
        name: Callable[Concatenate[T, P], Coroutine[Any, Any, R]],
        any_args: _AnyArgsSentinel,
        any_kwargs: _AnyKwargsSentinel,
        /,
    ) -> Observation[T, P, R]: ...

    @overload
    def observe(
        self,
        name: Callable[Concatenate[T, P], Coroutine[Any, Any, R]],
        any_kwargs: _AnyKwargsSentinel,
        any_args: _AnyArgsSentinel,
        /,
    ) -> Observation[T, P, R]: ...

    @overload
    def observe(
        self,
        name: Callable[Concatenate[T, P], Coroutine[Any, Any, R]],
        any_args: _AnyArgsSentinel,
        /,
        **kwargs: object,
    ) -> Observation[T, P, R]: ...

    @overload
    def observe(
        self,
        name: Callable[Concatenate[T, P], Coroutine[Any, Any, R]],
        any_kwargs: _AnyKwargsSentinel,
        /,
        *args: object,
    ) -> Observation[T, P, R]: ...

    @overload
    def observe(
        self,
        name: Callable[Concatenate[T, P], Coroutine[Any, Any, R]],
        /,
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> Observation[T, P, R]: ...

    @overload
    def observe(
        self,
        name: Callable[Concatenate[T, P], R],
        any_args: _AnyArgsSentinel,
        any_kwargs: _AnyKwargsSentinel,
        /,
    ) -> Observation[T, P, R]: ...

    @overload
    def observe(
        self,
        name: Callable[Concatenate[T, P], R],
        any_kwargs: _AnyKwargsSentinel,
        any_args: _AnyArgsSentinel,
        /,
    ) -> Observation[T, P, R]: ...

    @overload
    def observe(
        self,
        name: Callable[Concatenate[T, P], R],
        any_args: _AnyArgsSentinel,
        /,
        **kwargs: object,
    ) -> Observation[T, P, R]: ...

    @overload
    def observe(
        self,
        name: Callable[Concatenate[T, P], R],
        any_kwargs: _AnyKwargsSentinel,
        /,
        *args: object,
    ) -> Observation[T, P, R]: ...

    @overload
    def observe(
        self,
        name: Callable[Concatenate[T, P], R],
        /,
        *args: P.args,
        **kwargs: P.kwargs,
    ) -> Observation[T, P, R]: ...

    @overload
    def observe(
        self,
        name: str,
        /,
        *args: object,
        **kwargs: object,
    ) -> Observation[T, ..., Any]: ...

    def observe(
        self,
        name: str | Callable[..., object],
        /,
        *args: object,
        **kwargs: object,
    ) -> Observation[T, Any, Any]:
        """Register an observation for callable attribute `name` on the wrapped object.

        `name` is a method name or an unbound method/callable taken from the
        wrapped object's class. Absence of `*args` and `**kwargs` means a call
        with no arguments, not a wildcard. Use matchers such as
        :data:`~dmock.Anything` or :data:`~dmock.ANY_ARGS` to accept varying
        values.

        Args:
            name: Callable attribute on the wrapped object. Positional-only.
            *args: Expected positional arguments, possibly matchers.
            **kwargs: Expected keyword arguments, possibly matchers.

        Returns:
            An :class:`~dmock.Observation` for chaining outcome checks and
            quantifiers.

        Raises:
            AttributeError: If `name` is not on the wrapped object.
            ConfigurationError: If `name` is a reserved DSL name, is not
                callable, or cannot be resolved.

        Examples:
            >>> from dmock import DeclarativeSpy
            >>> class Service:
            ...     def fetch(self, key: str) -> str:
            ...         return key.upper()
            >>> spy = DeclarativeSpy(Service())
            >>> spy.observe("fetch", "a").returns("A")
            Observation(fetch('a'))
            >>> spy.fetch("a")
            'A'
        """
        resolved = self.__spec_attribute_name(name)
        if resolved in _RESERVED_DSL_NAMES:
            raise ConfigurationError(
                f"Cannot register observation for reserved DSL name {resolved!r}."
            )

        attr = getattr(self.__obj, resolved)  # spec validation
        # TODO: add something similar to dmock
        if not callable(attr):
            raise ConfigurationError(
                f"Cannot register observation for non-callable attribute "
                f"'{resolved}' of {type(self.__obj).__name__!r} "
                f"(got {type(attr).__name__}: {attr!r})"
            )

        exp: Observation[T, ..., object] = Interaction[T, ..., object].observation(
            SpyMediator(self), resolved, args, kwargs
        )
        self.__observations.append(exp)
        self.__hooked.add(resolved)
        return exp

    @overload
    def unobserve(self, name: None = None, /) -> Self: ...

    @overload
    def unobserve(self, name: Callable[Concatenate[T, P], object], /) -> Self: ...

    @overload
    def unobserve(self, name: str, /) -> Self: ...

    def unobserve(self, name: str | Callable[..., object] | None = None, /) -> Self:
        """Remove registered observations for `name`, or all observations when omitted.

        Useful when a shared test fixture registers default observations on a
        spy and a specific test needs to drop or replace them.

        Args:
            name: Callable attribute name as a string, an unbound
                method/callable from the wrapped object's class, or ``None``
                to clear all observations. Positional-only.

        Returns:
            ``self`` for chaining.

        Raises:
            AttributeError: If `name` is not on the wrapped object.
            ConfigurationError: If `name` is a reserved DSL name, is not
                callable, has no registered observation, or cannot be resolved.

        Examples:
            >>> from dmock import DeclarativeSpy
            >>> class Service:
            ...     def fetch(self, key: str) -> str:
            ...         return key.upper()
            >>> spy = DeclarativeSpy(Service())
            >>> _ = spy.observe(Service.fetch, "a").returns("A").once()
            >>> _ = spy.unobserve(Service.fetch)
            >>> spy.verify()
            >>> _ = spy.observe(Service.fetch, "b").returns("B").once()
            >>> _ = spy.unobserve()
            >>> spy.verify()
        """
        if name is None:
            self.__observations.clear()
            self.__hooked.clear()
            return self

        resolved = self.__spec_attribute_name(name)
        if resolved in _RESERVED_DSL_NAMES:
            raise ConfigurationError(
                f"Cannot unregister observation for reserved DSL name {resolved!r}."
            )

        attr = getattr(self.__obj, resolved)  # spec validation
        if not callable(attr):
            raise ConfigurationError(
                f"Cannot unregister observation for non-callable attribute "
                f"'{resolved}' of {type(self.__obj).__name__!r} "
                f"(got {type(attr).__name__}: {attr!r})"
            )

        if resolved not in self.__hooked:
            raise ConfigurationError(
                f"Cannot unregister observation for {resolved!r}: "
                "an observation is not registered for this name."
            )

        self.__observations = [
            obs for obs in self.__observations if obs.method_name != resolved
        ]
        self.__hooked.remove(resolved)
        return self

    def verify(self) -> None:
        """Verify that every registered observation meets its quantifier.

        Raises:
            UnsatisfiedObservationError: One or more observations are unmet.
                The message lists each as ``expected <constraint>, got <n>``
                and includes the call history when any calls were dispatched.

        Examples:
            >>> from dmock import DeclarativeSpy, UnsatisfiedObservationError
            >>> class Service:
            ...     def fetch(self, key: str) -> str:
            ...         return key.upper()
            >>> spy = DeclarativeSpy(Service())
            >>> spy.observe("fetch", "a").returns("A").once()
            Observation(fetch('a'))
            >>> try:
            ...     spy.verify()
            ... except UnsatisfiedObservationError as exc:
            ...     "expected exactly 1 call(s), got 0" in str(exc)
            True
            >>> spy.fetch("a")
            'A'
        """
        unsatisfied = [e for e in self.__observations if not e.is_satisfied()]
        if not unsatisfied:
            return

        raise UnsatisfiedObservationError(unsatisfied, self.__calls)

    # -- Interception --

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self.__obj, name)  # AttributeError if not on spec
        if name not in self.__hooked:
            return self.__unhooked_attr(name, attr)

        if inspect.iscoroutinefunction(attr) or inspect.iscoroutinefunction(
            getattr(attr, "__call__", None)  # noqa: B004
        ):

            @wraps(attr)
            async def async_dispatcher(*args: object, **kwargs: object) -> object:
                try:
                    result = await attr(*args, **kwargs)
                except BaseException as exc:
                    self.__dispatch(name, exc, True, args, kwargs)
                    raise
                else:
                    self.__dispatch(name, result, False, args, kwargs)
                    return result

            return async_dispatcher

        if callable(attr):

            @wraps(attr)
            def dispatcher(*args: object, **kwargs: object) -> object:
                try:
                    result = attr(*args, **kwargs)
                except BaseException as exc:
                    self.__dispatch(name, exc, True, args, kwargs)
                    raise
                else:
                    self.__dispatch(name, result, False, args, kwargs)
                    return result

            return dispatcher

        # NOTE: should be unreachable as long as observe raises on a non-callable
        return attr  # pragma: no cover

    # -- Protocol dunder implementations (bound onto type(self) by __new__) --

    def __enter(self) -> object:
        result = self.__call_sync_dunder("__enter__")
        return self if result is self.__obj else result

    def __exit(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> object:
        return self.__call_sync_dunder("__exit__", exc_type, exc_val, exc_tb)

    async def __aenter(self) -> object:
        result = await self.__call_async_dunder("__aenter__")
        return self if result is self.__obj else result

    async def __aexit(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> object:
        return await self.__call_async_dunder("__aexit__", exc_type, exc_val, exc_tb)

    def __iter(self) -> object:
        result = self.__call_sync_dunder("__iter__")
        return self if result is self.__obj else result

    def __next(self) -> object:
        return self.__call_sync_dunder("__next__")

    def __aiter(self) -> object:
        result = self.__call_sync_dunder("__aiter__")
        return self if result is self.__obj else result

    async def __anext(self) -> object:
        return await self.__call_async_dunder("__anext__")

    def __call(self, *args: object, **kwargs: object) -> object:
        if "__call__" not in self.__hooked and self.__strict:
            raise UnregisteredCallError("__call__", self.__calls)

        return self.__call_sync_dunder("__call__", *args, **kwargs)

    async def __acall(self, *args: object, **kwargs: object) -> object:
        if "__call__" not in self.__hooked and self.__strict:
            raise UnregisteredCallError("__call__", self.__calls)

        return await self.__call_async_dunder("__call__", *args, **kwargs)

    def __bind_dunder(self, name: str, /) -> Callable[..., Any]:
        obj_type = type(self.__obj)
        raw = inspect.getattr_static(obj_type, name)
        getter = getattr(raw, "__get__", None)
        if callable(getter):
            return cast("Callable[..., Any]", getter(self.__obj, obj_type))

        return cast("Callable[..., Any]", raw)

    def __call_sync_dunder(
        self,
        name: str,
        /,
        *args: object,
        **kwargs: object,
    ) -> object:
        method = self.__bind_dunder(name)
        if name not in self.__hooked:
            return method(*args, **kwargs)

        try:
            result = method(*args, **kwargs)
        except BaseException as exc:
            self.__dispatch(name, exc, True, args, kwargs)
            raise
        else:
            self.__dispatch(name, result, False, args, kwargs)
            return result

    async def __call_async_dunder(
        self,
        name: str,
        /,
        *args: object,
        **kwargs: object,
    ) -> object:
        method = self.__bind_dunder(name)
        if name not in self.__hooked:
            return await method(*args, **kwargs)

        try:
            result = await method(*args, **kwargs)
        except BaseException as exc:
            self.__dispatch(name, exc, True, args, kwargs)
            raise
        else:
            self.__dispatch(name, result, False, args, kwargs)
            return result

    # -- Internal dispatch --

    def __unhooked_attr(self, name: str, attr: Any) -> Any:
        if (
            self.__strict
            and callable(attr)
            and not (name.startswith("__") and name.endswith("__"))
        ):
            raise UnregisteredCallError(name, self.__calls)

        return attr

    def __dispatch(
        self,
        name: str,
        result: object,
        raised: bool,
        args: tuple[object, ...],
        kwargs: dict[str, object],
    ) -> None:
        call = RecordedCall(name, args, dict(kwargs))
        self.__calls.append(call)

        lookup = self.__lookup_observation(name, args, kwargs)
        if lookup.matched is None:
            raise NoMatchingCallError(call, lookup.rejected, self.__calls)

        exp = lookup.matched
        blocked = [req for req in exp.requires if not req.is_satisfied()]
        if blocked:
            raise BlockedCallError(call, exp, blocked, self.__calls)

        self.__apply_outcome(exp.consume(), call, result, raised=raised)

    def __lookup_observation(
        self,
        name: str,
        args: tuple[object, ...],
        kwargs: dict[str, object],
    ) -> _ObservationLookup[T]:
        candidates = tuple(e for e in self.__observations if e.method_name == name)
        for exp in candidates:
            if not exp.is_exhausted() and exp.matches(args, kwargs):
                return _ObservationLookup(exp, ())

        return _ObservationLookup(None, candidates)

    def __apply_outcome(
        self,
        outcome: Outcome,
        call: RecordedCall,
        result: object,
        *,
        raised: bool,
    ) -> None:
        condition: Callable[[object], bool]
        match outcome:
            case ReturnOutcome():
                self.__check_return(call, outcome.value, result, raised=raised)
                return
            case RaiseOutcome():
                self.__check_raise(call, outcome.exception, result, raised=raised)
                return
            case ReturnCheck():
                self.__check_return(call, outcome.value, result, raised=raised)
                if outcome.func is None:  # pragma: no cover
                    # NOTE: should be unreachable because .returns() without
                    # condition constructs ReturnOutcome instead.
                    raise AssertionError("Expected condition callable to be set")

                condition = outcome.func
            case RaiseCheck():
                self.__check_raise(
                    call,
                    outcome.exception,
                    result,
                    raised=raised,
                    match=outcome.match,
                )
                if outcome.func is None:
                    return

                condition = outcome.func
            case ConditionCheck():
                condition = outcome.func
            case DefaultOutcome():
                return
            case _:  # pragma: no cover
                raise AssertionError(
                    f"Expected code to be unreachable, but got: {outcome}"
                )

        if condition(result):
            return

        raise UnexpectedObservationError(
            call,
            f"condition failed for {result!r}",
            self.__calls,
        )

    def __check_return(
        self,
        call: RecordedCall,
        expected: object,
        result: object,
        *,
        raised: bool,
    ) -> None:
        if raised:
            raise UnexpectedObservationError(
                call,
                f"expected return {expected!r}, but raised {result!r}",
                self.__calls,
            )

        if not result == expected:
            raise UnexpectedObservationError(
                call,
                f"expected return {expected!r}, got {result!r}",
                self.__calls,
            )

    def __check_raise(
        self,
        call: RecordedCall,
        expected: BaseException | type[BaseException],
        result: object,
        *,
        raised: bool,
        match: str | re.Pattern[str] | None = None,
    ) -> None:
        if not raised:
            raise UnexpectedObservationError(
                call,
                f"expected raise {expected!r}, but returned {result!r}",
                self.__calls,
            )

        if isinstance(expected, type):
            if not isinstance(result, expected):
                raise UnexpectedObservationError(
                    call,
                    f"expected raise {expected.__name__}, got {result!r}",
                    self.__calls,
                )
        elif not (isinstance(result, type(expected)) and str(result) == str(expected)):
            raise UnexpectedObservationError(
                call,
                f"expected raise {expected!r}, got {result!r}",
                self.__calls,
            )

        if match is not None and re.search(match, str(result)) is None:
            raise UnexpectedObservationError(
                call,
                f"expected raise matching {match!r}, got {result!r}",
                self.__calls,
            )

    def __spec_attribute_name(self, name: object) -> str:
        """Return the spec attribute name for a string or callable."""
        if isinstance(name, str):
            return name

        attr_name = getattr(name, "__name__", None)
        if isinstance(attr_name, str):
            return attr_name

        raise ConfigurationError(f"Cannot resolve a spec attribute name from {name!r}.")

    def __str__(self) -> str:
        return cast("str", self.__call_sync_dunder("__str__"))

    def __repr__(self) -> str:
        return f"DeclarativeSpy(obj={self.__obj!r})"


@overload
def dspy(spec: type[T], /, *, strict: bool = False) -> Never: ...
@overload
def dspy(spec: T, /, *, strict: bool = False) -> DeclarativeSpy[T]: ...
def dspy(spec: T, /, *, strict: bool = False) -> DeclarativeSpy[T]:
    """Create a :class:`DeclarativeSpy` wrapping `spec`.

    Convenience factory equivalent to ``DeclarativeSpy(spec, strict=strict)``.

    Args:
        spec: Live object instance to spy on (not a class). Positional-only.
        strict: If ``True``, calling any unhooked callable attribute on the
            spy raises :class:`~dmock.UnexpectedCallError`. Defaults to
            ``False`` (pass-through).

    Returns:
        A new :class:`DeclarativeSpy` wrapping `spec`.

    Raises:
        ConfigurationError: If `spec` is a class/type or defines a reserved
            DSL name.

    Examples:
        >>> from dmock import dspy
        >>> class Service:
        ...     def fetch(self, key: str) -> str:
        ...         return key.upper()
        >>> spy = dspy(Service())
        >>> spy.observe("fetch", "a").returns("A").once()
        Observation(fetch('a'))
        >>> spy.fetch("a")
        'A'
        >>> spy.verify()
    """
    return DeclarativeSpy(spec, strict=strict)
