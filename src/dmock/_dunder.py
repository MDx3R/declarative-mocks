"""Protocol detection and per-spec dunder proxy builder for mocks and spies."""

from __future__ import annotations

import inspect
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypeVar, cast


C = TypeVar("C")

PROTOCOL_DUNDERS: frozenset[str] = frozenset(
    {
        "__enter__",
        "__exit__",
        "__aenter__",
        "__aexit__",
        "__iter__",
        "__next__",
        "__aiter__",
        "__anext__",
        "__call__",
    }
)


class EmptyAsyncIterator:
    """Empty async iterator returned by ``DefaultOutcome`` on ``__aiter__``."""

    def __aiter__(self) -> EmptyAsyncIterator:
        return self

    async def __anext__(self) -> Any:
        raise StopAsyncIteration


@dataclass(frozen=True, slots=True)
class ProtocolBindings:
    """Private dunder implementations supplied by ``DeclarativeMock`` / ``DeclarativeSpy``."""

    sync_cm: tuple[Callable[..., Any], Callable[..., Any]]
    async_cm: tuple[Callable[..., Any], Callable[..., Any]]
    sync_iterable: Callable[..., Any]
    sync_iterator: Callable[..., Any]
    async_iterable: Callable[..., Any]
    async_iterator: Callable[..., Any]
    sync_callable: Callable[..., Any]
    async_callable: Callable[..., Any]


class ProtocolInspector:
    """Inspects protocol dunders and callability on a target class or instance."""

    @classmethod
    def has_dunder(cls, target: object, name: str) -> bool:
        """Return ``True`` when `target` (or its class) defines non-``None`` `name` in its MRO."""
        target_type = target if isinstance(target, type) else type(target)
        for base in target_type.__mro__:
            if name in base.__dict__:
                return base.__dict__[name] is not None

        return False

    @classmethod
    def is_callable(cls, target: object) -> bool:
        """Return ``True`` when instances of `target` (or `target` itself) are callable."""
        if isinstance(target, type):
            return issubclass(target, Callable)

        return callable(target)

    @classmethod
    def is_async_callable(cls, target: object) -> bool:
        """Return ``True`` when `target` is an async function or its class has async ``__call__``."""
        if inspect.iscoroutinefunction(target):
            return True

        if not cls.is_callable(target):
            return False

        target_type = target if isinstance(target, type) else type(target)
        call_attr = getattr(target_type, "__call__", None)  # noqa: B004
        return inspect.iscoroutinefunction(call_attr) or inspect.iscoroutinefunction(
            getattr(type(call_attr), "__call__", None)  # noqa: B004
        )


class ProtocolProxyBuilder:
    """Builds a proxy subclass exposing only the dunder protocols present on `target`."""

    @classmethod
    def build(
        cls,
        base: type[C],
        target: object,
        bindings: ProtocolBindings,
    ) -> type[C]:
        """Return a subclass of `base` binding only dunder protocols supported by `target`."""
        attrs: dict[str, Any] = {}
        groups: tuple[tuple[tuple[str, ...], tuple[Callable[..., Any], ...]], ...] = (
            (("__enter__", "__exit__"), bindings.sync_cm),
            (("__aenter__", "__aexit__"), bindings.async_cm),
            (("__iter__",), (bindings.sync_iterable,)),
            (("__next__",), (bindings.sync_iterator,)),
            (("__aiter__",), (bindings.async_iterable,)),
            (("__anext__",), (bindings.async_iterator,)),
        )
        for names, funcs in groups:
            if all(ProtocolInspector.has_dunder(target, name) for name in names):
                attrs.update(zip(names, funcs, strict=True))

        if ProtocolInspector.is_callable(target):
            attrs["__call__"] = (
                bindings.async_callable
                if ProtocolInspector.is_async_callable(target)
                else bindings.sync_callable
            )

        if not attrs:
            return base

        attrs["__module__"] = base.__module__
        return cast("type[C]", type(base.__name__, (base,), attrs))
