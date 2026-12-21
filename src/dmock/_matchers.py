from __future__ import annotations

import dataclasses
import json
import math
import re
from abc import ABC, abstractmethod
from collections.abc import (
    Collection,
    Container,
    Iterable,
    Mapping,
    Sequence,
    Set,
    Sized,
)
from datetime import datetime, timedelta
from typing import (
    TYPE_CHECKING,
    Generic,
    Protocol,
    SupportsFloat,
    TypeAlias,
    cast,
    overload,
)
from uuid import UUID

from dmock._protocols import R, T


if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import Any

    from dmock._protocols import T2

    Predicate = Callable[[Any], bool]
    TransformFn = Callable[[T], R]


class _AnyArgsSentinel:
    """Sentinel type for :data:`~dmock.ANY_ARGS`."""

    def __repr__(self) -> str:
        return "ANY_ARGS"


class _AnyKwargsSentinel:
    """Sentinel type for :data:`~dmock.ANY_KWARGS`."""

    def __repr__(self) -> str:
        return "ANY_KWARGS"


ANY_ARGS = _AnyArgsSentinel()
"""Sentinel matching any number of positional arguments (including none).

Pass :data:`~dmock.ANY_ARGS` among the positional arguments of
:meth:`~dmock.DeclarativeMock.expect` or :meth:`~dmock.DeclarativeSpy.observe`.

Examples:
    >>> from dmock import ANY_ARGS, ANY_KWARGS, DeclarativeMock
    >>> class Service:
    ...     def fetch(self, *args: object, **kwargs: object) -> str: ...
    >>> mock = DeclarativeMock(Service)
    >>> mock.expect("fetch", ANY_ARGS, ANY_KWARGS).returns("ok")
    Expectation(fetch(ANY_ARGS, ANY_KWARGS))
    >>> mock.fetch("a", "b", extra=1)
    'ok'
"""

ANY_KWARGS = _AnyKwargsSentinel()
"""Sentinel matching any keyword arguments (including none).

Pass :data:`~dmock.ANY_KWARGS` among the positional arguments of
:meth:`~dmock.DeclarativeMock.expect` or :meth:`~dmock.DeclarativeSpy.observe`
(it is a sentinel, not a keyword). When `name` is a typed method reference,
pass :data:`~dmock.ANY_KWARGS` immediately after the method reference (before
positional arguments); the string form accepts it in any positional slot.

Examples:
    >>> from dmock import ANY_KWARGS, DeclarativeMock
    >>> class Service:
    ...     def fetch(self, key: str, **kwargs: object) -> str: ...
    >>> mock = DeclarativeMock(Service)
    >>> mock.expect(Service.fetch, ANY_KWARGS, "a").returns("ok")
    Expectation(fetch('a', ANY_KWARGS))
    >>> mock.fetch("a", extra=1)
    'ok'
"""

if TYPE_CHECKING:
    from typing import Any

    class _Base(Any):  # type: ignore[misc]
        pass

else:

    class _Base:
        pass


class Matcher(ABC, _Base):
    """Predicate used in expectation arguments.

    Implement :meth:`matches` to add a custom matcher. Built-in matchers already
    satisfy this protocol. Use ``&``, ``|``, ``^``, and ``~`` to combine matchers.

    Examples:
        >>> from dmock import DeclarativeMock
        >>> from dmock import Matcher
        >>> class Prefix(Matcher):
        ...     def __init__(self, prefix: str, /) -> None:
        ...         self.prefix = prefix
        ...
        ...     def matches(self, value: object, /) -> bool:
        ...         return isinstance(value, str) and value.startswith(self.prefix)
        ...
        ...     def __repr__(self) -> str:
        ...         return f"Prefix({self.prefix!r})"
        >>> class Service:
        ...     def fetch(self, key: str) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("fetch", Prefix("k")).returns("ok")
        Expectation(fetch(Prefix('k')))
        >>> mock.fetch("key")
        'ok'
    """

    @abstractmethod
    def matches(self, value: object, /) -> bool:
        """Return whether `value` satisfies this matcher."""

    def __eq__(self, value: object, /) -> bool:
        """Return whether `value` satisfies this matcher.

        Args:
            value: Object to test. Positional-only.

        Returns:
            Result of :meth:`matches`.

        Examples:
            >>> from dmock import Anything
            >>> Anything == "key"
            True
            >>> "key" == Anything
            True
        """
        return self.matches(value)

    def __ne__(self, value: object, /) -> bool:
        """Return whether `value` does not satisfy this matcher.

        Args:
            value: Object to test. Positional-only.

        Returns:
            The inverse of :meth:`matches`.

        Examples:
            >>> from dmock import Equals
            >>> Equals("a") != "b"
            True
            >>> "a" != Equals("b")
            True
        """
        return not self.matches(value)

    def __hash__(self) -> int:
        """Return ``0`` so every matcher shares a hash.

        Equality follows :meth:`matches`, which is not tied to identity, so a
        value-based hash would be inconsistent.

        Returns:
            The constant ``0``.

        Examples:
            >>> from dmock import Anything
            >>> hash(Anything)
            0
        """
        return 0

    def __invert__(self) -> Matcher:
        """Return a matcher that matches when this one does not.

        ``~matcher`` is :class:`Not` of this matcher.

        Returns:
            A :class:`Not` wrapping this matcher.

        Examples:
            >>> from dmock import Equals
            >>> ~Equals("a")
            Not(Equals('a'))
            >>> (~Equals("a")) == "b"
            True
        """
        return Not(self)

    def __and__(self, other: object) -> Matcher:
        """Return a matcher that requires both sides to match.

        A non-matcher `other` is wrapped in :class:`Equals`. ``left & right``
        is :class:`And`.

        Args:
            other: Matcher, or a plain object compared with ``==``.

        Returns:
            An :class:`And` matcher.

        Examples:
            >>> from dmock import GreaterThan, LessThan
            >>> GreaterThan(0) & LessThan(10)
            And(GreaterThan(0), LessThan(10))
            >>> (GreaterThan(0) & LessThan(10)) == 5
            True
        """
        if not isinstance(other, Matcher):
            other = Equals(other)

        return And(self, other)

    def __rand__(self, other: object) -> Matcher:
        """Return a matcher that requires both sides to match.

        Used when the left operand is not a :class:`Matcher`. A matcher on
        the left is handled by :meth:`__and__`.

        Args:
            other: Plain object compared with ``==``.

        Returns:
            An :class:`And` matcher, or ``NotImplemented`` when `other` is
            already a :class:`Matcher`.

        Examples:
            >>> from dmock import Equals
            >>> 1 & Equals(1)
            And(Equals(1), Equals(1))
            >>> (1 & Equals(1)) == 1
            True
        """
        if not isinstance(other, Matcher):
            return And(Equals(other), self)

        return NotImplemented

    def __or__(self, other: object) -> Matcher:
        """Return a matcher that requires either side to match.

        A non-matcher `other` is wrapped in :class:`Equals`. ``left | right``
        is :class:`Or`.

        Args:
            other: Matcher, or a plain object compared with ``==``.

        Returns:
            An :class:`Or` matcher.

        Examples:
            >>> from dmock import Equals
            >>> Equals(1) | 2
            Or(Equals(1), Equals(2))
            >>> (Equals(1) | 2) == 2
            True
        """
        if not isinstance(other, Matcher):
            other = Equals(other)

        return Or(self, other)

    def __ror__(self, other: object) -> Matcher:
        """Return a matcher that requires either side to match.

        Used when the left operand is not a :class:`Matcher`. A matcher on
        the left is handled by :meth:`__or__`.

        Args:
            other: Plain object compared with ``==``.

        Returns:
            An :class:`Or` matcher, or ``NotImplemented`` when `other` is
            already a :class:`Matcher`.

        Examples:
            >>> from dmock import Equals
            >>> 1 | Equals(2)
            Or(Equals(1), Equals(2))
            >>> (1 | Equals(2)) == 1
            True
        """
        if not isinstance(other, Matcher):
            return Or(Equals(other), self)

        return NotImplemented

    def __xor__(self, other: object) -> Matcher:
        """Return a matcher that requires exactly one side to match.

        A non-matcher `other` is wrapped in :class:`Equals`. ``left ^ right``
        is :class:`Either`.

        Args:
            other: Matcher, or a plain object compared with ``==``.

        Returns:
            An :class:`Either` matcher.

        Examples:
            >>> from dmock import Includes, StartsWith
            >>> StartsWith("a") ^ Includes("b")
            Either(StartsWith('a'), Includes('b'))
            >>> (StartsWith("a") ^ Includes("b")) == "ac"
            True
            >>> (StartsWith("a") ^ Includes("b")) == "ab"
            False
        """
        if not isinstance(other, Matcher):
            other = Equals(other)

        return Either(self, other)

    def __rxor__(self, other: object) -> Matcher:
        """Return a matcher that requires exactly one side to match.

        Used when the left operand is not a :class:`Matcher`. A matcher on
        the left is handled by :meth:`__xor__`.

        Args:
            other: Plain object compared with ``==``.

        Returns:
            An :class:`Either` matcher, or ``NotImplemented`` when `other` is
            already a :class:`Matcher`.

        Examples:
            >>> from dmock import Equals
            >>> 1 ^ Equals(2)
            Either(Equals(1), Equals(2))
            >>> (1 ^ Equals(2)) == 1
            True
        """
        if not isinstance(other, Matcher):
            return Either(Equals(other), self)

        return NotImplemented


class _AnythingMatcher(Matcher):
    """Matcher type for the :data:`~dmock.Anything` singleton."""

    def matches(self, value: object, /) -> bool:
        """Return True for every `value`."""
        return True

    def __call__(self) -> _AnythingMatcher:
        """Return this matcher so ``Anything`` and ``Anything()`` both work."""
        return self

    def __repr__(self) -> str:
        return "Anything"


Anything = _AnythingMatcher()
"""Matches any single value.

``Anything`` and ``Anything()`` are equivalent.

Examples:
    >>> from dmock import Anything, DeclarativeMock
    >>> class Service:
    ...     def fetch(self, key: str) -> str: ...
    >>> mock = DeclarativeMock(Service)
    >>> mock.expect("fetch", Anything).returns("ok")
    Expectation(fetch(Anything))
    >>> mock.fetch("whatever")
    'ok'
"""


class _NeverMatcher(Matcher):
    """Matcher type for the :data:`~dmock.Nothing` and :data:`~dmock.Never` singletons."""

    def matches(self, value: object, /) -> bool:
        """Return False for every `value`."""
        return False

    def __call__(self) -> _NeverMatcher:
        """Return this matcher so ``Never`` and ``Never()`` both work."""
        return self

    def __repr__(self) -> str:
        return "Never"


Nothing = _NeverMatcher()
"""Matches no value.

``Nothing``, ``Nothing()``, ``Never``, and ``Never()`` are equivalent.
An expectation argument of ``Nothing`` does not match any call.

Examples:
    >>> from dmock import DeclarativeMock, Never, Nothing
    >>> Nothing is Never
    True
    >>> Nothing() is Nothing
    True
    >>> class Service:
    ...     def fetch(self, key: str) -> str: ...
    >>> mock = DeclarativeMock(Service)
    >>> mock.expect("fetch", Nothing).returns("ok").maybe()
    Expectation(fetch(Never))
    >>> Nothing.matches("a")
    False
"""

Never = Nothing
"""Alias for :data:`~dmock.Nothing`; matches no value.

Examples:
    >>> from dmock import Never, Nothing
    >>> Never is Nothing
    True
    >>> Never.matches("a")
    False
"""


class Capture(Matcher):
    """Captures matched values for later inspection in assertions.

    Wraps an optional inner `matcher` (default :data:`~dmock.Anything`). Every
    time :meth:`matches` returns ``True``, the matched value is appended to
    :attr:`values`. Because ``Capture`` is a :class:`Matcher`, it can be used
    directly in ``expect`` / ``observe``, nested inside matchers such as
    :class:`PartialMapping`, or combined with ``&`` and ``|``.

    Note:
        When an expectation has multiple arguments and ``Capture`` appears
        before an argument that later mismatches, the value may still be
        recorded while evaluating that expectation.

    Args:
        matcher: Inner value or matcher that must match for the value to be
            captured. Defaults to :data:`~dmock.Anything`.

    Examples:
        >>> from dmock import Capture, DeclarativeMock, StartsWith
        >>> cap = Capture(StartsWith("tok_"))
        >>> class Service:
        ...     def auth(self, token: str) -> bool: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("auth", cap).returns(True)
        Expectation(auth(Capture(StartsWith('tok_'), values=[])))
        >>> mock.auth("tok_123")
        True
        >>> cap.value
        'tok_123'
        >>> cap.values
        ('tok_123',)
    """

    def __init__(self, matcher: object = Anything, /) -> None:
        self._matcher = matcher
        self._values: list[object] = []

    def matches(self, value: object, /) -> bool:
        """Return whether `value` matches the inner matcher, recording it if so."""
        if not bool(self._matcher == value):
            return False

        self._values.append(value)
        return True

    @property
    def value(self) -> object:
        """Return the most recently captured value.

        Raises:
            LookupError: No value has been captured yet.
        """
        if not self._values:
            raise LookupError("No value has been captured yet.")

        return self._values[-1]

    @property
    def values(self) -> tuple[object, ...]:
        """Return all captured values in capture order."""
        return tuple(self._values)

    @property
    def has_value(self) -> bool:
        """Return whether at least one value has been captured."""
        return bool(self._values)

    def __repr__(self) -> str:
        return f"Capture({self._matcher!r}, values={self._values!r})"


class AnythingOfType(Matcher):
    """Matches a value that is an instance of the given type.

    Args:
        expected: Type accepted by ``isinstance``.
        exact: When True, the value's type must be `expected` itself.

    Examples:
        >>> from dmock import DeclarativeMock
        >>> from dmock import AnythingOfType
        >>> True == AnythingOfType(int)
        True
        >>> True == AnythingOfType(int, exact=True)
        False
        >>> class Service:
        ...     def fetch(self, key: str) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("fetch", AnythingOfType(str)).returns("ok")
        Expectation(fetch(AnythingOfType(str, exact=False)))
        >>> mock.fetch("a")
        'ok'
    """

    def __init__(self, expected: type, /, *, exact: bool = False) -> None:
        self._expected = expected
        self._exact = exact

    def matches(self, value: object, /) -> bool:
        """Return whether `value` is an instance of the expected type."""
        return (
            type(value) is self._expected
            if self._exact
            else isinstance(value, self._expected)
        )

    def __repr__(self) -> str:
        return f"AnythingOfType({self._expected.__name__}, exact={self._exact})"


InstanceOf = AnythingOfType
"""Alias of :class:`AnythingOfType`.

``InstanceOf(expected)`` constructs that matcher. ``exact`` defaults to
False, so a subclass matches. ``exact=True`` requires
``type(value) is expected``.

Examples:
    >>> from dmock import AnythingOfType, InstanceOf
    >>> InstanceOf is AnythingOfType
    True
    >>> True == InstanceOf(int)
    True
    >>> True == InstanceOf(int, exact=True)
    False
    >>> class Base:
    ...     pass
    >>> class Child(Base):
    ...     pass
    >>> Child() == InstanceOf(Base)
    True
    >>> Child() == InstanceOf(Base, exact=True)
    False
"""


class Equals(Matcher):
    """Matches a value equal to `expected`.

    Comparison uses ``==``.

    Args:
        expected: Object the value is compared with.

    Examples:
        >>> from dmock import DeclarativeMock
        >>> from dmock import Equals
        >>> class Service:
        ...     def fetch(self, key: str) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("fetch", Equals("a")).returns("ok")
        Expectation(fetch(Equals('a')))
        >>> mock.fetch("a")
        'ok'
    """

    def __init__(self, expected: object, /) -> None:
        self._expected = expected

    def matches(self, value: object, /) -> bool:
        """Return whether `value` equals `expected`."""
        return value == self._expected

    def __repr__(self) -> str:
        return f"Equals({self._expected!r})"


class Not(Matcher):
    """Matches a value that is not equal to `expected`.

    Comparison uses ``!=``.

    Args:
        expected: Object the value must differ from.

    Examples:
        >>> from dmock import DeclarativeMock
        >>> from dmock import Not
        >>> class Service:
        ...     def fetch(self, key: str) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("fetch", Not("b")).returns("ok")
        Expectation(fetch(Not('b')))
        >>> mock.fetch("a")
        'ok'
    """

    def __init__(self, expected: object, /) -> None:
        self._expected = expected

    def matches(self, value: object, /) -> bool:
        """Return whether `value` is not equal to `expected`."""
        return value != self._expected

    def __repr__(self) -> str:
        return f"Not({self._expected!r})"


class Maybe(Matcher):
    """Matches ``None`` or a value equal to `expected`.

    Args:
        expected: Object accepted in addition to ``None``. Compared with ``==``.

    Examples:
        >>> from dmock import DeclarativeMock
        >>> from dmock import Maybe
        >>> class Service:
        ...     def fetch(self, key: str | None) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("fetch", Maybe("a")).returns("ok")
        Expectation(fetch(Maybe('a')))
        >>> mock.fetch(None)
        'ok'
    """

    def __init__(self, expected: object, /) -> None:
        self._expected = expected

    def matches(self, value: object, /) -> bool:
        """Return whether `value` is ``None`` or equals `expected`."""
        return value is None or value == self._expected

    def __repr__(self) -> str:
        return f"Maybe({self._expected!r})"


class Is(Matcher):
    """Matches a value that is the same object as `expected`.

    Comparison uses ``is``.

    Args:
        expected: Object the value must be identical to.

    Examples:
        >>> from dmock import DeclarativeMock
        >>> from dmock import Is
        >>> class Service:
        ...     def fetch(self, key: str | None) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("fetch", Is(None)).returns("ok")
        Expectation(fetch(Is(None)))
        >>> mock.fetch(None)
        'ok'
    """

    def __init__(self, expected: object, /) -> None:
        self._expected = expected

    def matches(self, value: object, /) -> bool:
        """Return whether `value` is `expected`."""
        return value is self._expected

    def __repr__(self) -> str:
        return f"Is({self._expected!r})"


class MatchedBy(Matcher):
    """Matches when a user-supplied predicate returns `True`.

    Args:
        predicate: Called with the actual argument; a true result is a match.

    Examples:
        >>> from dmock import DeclarativeMock
        >>> from dmock import MatchedBy
        >>> class Service:
        ...     def fetch(self, key: str) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> def is_short(value: object) -> bool:
        ...     return isinstance(value, str) and len(value) == 1
        >>> _ = mock.expect("fetch", MatchedBy(is_short)).returns("ok")
        >>> mock.fetch("a")
        'ok'
    """

    def __init__(self, predicate: Predicate, /) -> None:
        self._predicate = predicate

    def matches(self, value: object, /) -> bool:
        """Return whether `predicate` accepts `value`."""
        return self._predicate(value)

    def __repr__(self) -> str:
        return f"MatchedBy({self._predicate!r})"


class Transform(Matcher):
    """Applies `fn` to the value and matches the result against `expected`.

    Exceptions raised by `fn` are not caught. Combine with :class:`InstanceOf`
    (for example ``InstanceOf(str) & Transform(str.lower, "ok")``) when values
    of other types should fail to match instead of raising.

    Args:
        fn: Callable applied to the actual argument.
        expected: Value or :class:`Matcher` compared against ``fn(value)`` with ``==``.

    Examples:
        >>> from dmock import DeclarativeMock, StartsWith, Transform
        >>> Transform(str.lower, "hello") == "HELLO"
        True
        >>> Transform(str.strip, StartsWith("tok_")) == "  tok_123  "
        True
        >>> class Service:
        ...     def fetch(self, key: str) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> _ = mock.expect("fetch", Transform(str.lower, "hello")).returns("ok")
        >>> mock.fetch("HELLO")
        'ok'
    """

    def __init__(self, fn: TransformFn[Any, Any], expected: object, /) -> None:
        self._fn = fn
        self._expected = expected

    def matches(self, value: object, /) -> bool:
        """Return whether `fn(value)` matches `expected`."""
        return bool(self._expected == self._fn(value))

    def __repr__(self) -> str:
        return f"Transform({self._fn!r}, {self._expected!r})"


class Map(Generic[T, R]):
    """Composable transformation pipeline that builds a :class:`Transform` matcher.

    Chain steps with :meth:`then` or ``>>``, then finish with :meth:`matches` to
    produce a :class:`Transform` matcher. ``Map`` itself is a callable pipeline,
    not a :class:`Matcher`.

    Args:
        fn: Initial transformation callable.
        *fns: Optional additional transformation callables applied in order.

    Examples:
        >>> from dmock import DeclarativeMock, Equals, GreaterThan, Map
        >>> m = Map(str.strip).then(str.lower).matches(Equals("ok"))
        >>> m == "  OK  "
        True
        >>> (Map(str.strip) >> len).matches(GreaterThan(3)) == "  abcd  "
        True
        >>> class Service:
        ...     def fetch(self, key: str) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> _ = mock.expect(
        ...     "fetch", Map(str.strip).then(str.lower).matches("ok")
        ... ).returns("done")
        >>> mock.fetch("  OK  ")
        'done'
    """

    _fns: tuple[TransformFn[Any, Any], ...]

    @overload
    def __new__(cls, fn: TransformFn[T, R], /) -> Map[T, R]: ...

    @overload
    def __new__(
        cls, fn1: TransformFn[T, T2], fn2: TransformFn[T2, R], /
    ) -> Map[T, R]: ...

    @overload
    def __new__(
        cls, fn: TransformFn[T, Any], /, *fns: TransformFn[Any, Any]
    ) -> Map[T, Any]: ...

    def __new__(
        cls, fn: TransformFn[Any, Any], /, *fns: TransformFn[Any, Any]
    ) -> Map[Any, Any]:
        instance = super().__new__(cls)
        instance._fns = (fn, *fns)
        return instance

    def matches(self, expected: R, /) -> Transform:
        """Return a :class:`Transform` matching the pipeline output against `expected`."""
        return Transform(self, expected)

    def then(self, fn: TransformFn[R, T2], /) -> Map[T, T2]:
        """Return a new :class:`Map` with `fn` appended to the pipeline."""
        return Map(self._fns[0], *self._fns[1:], fn)

    def __rshift__(self, fn: TransformFn[R, T2]) -> Map[T, T2]:
        """Return a new :class:`Map` with `fn` appended (``pipeline >> fn``)."""
        return self.then(fn)

    def __call__(self, value: T, /) -> R:
        """Apply all transformation steps to `value` in order."""
        result = value
        for fn in self._fns:
            result = fn(result)

        return cast("R", result)

    def __repr__(self) -> str:
        return f"Map({' >> '.join(map(repr, self._fns))})"


TRUTHY = MatchedBy(bool)
"""Matches a truthy value.

Examples:
    >>> from dmock import DeclarativeMock
    >>> from dmock import TRUTHY
    >>> class Service:
    ...     def fetch(self, key: str) -> str: ...
    >>> mock = DeclarativeMock(Service)
    >>> mock.expect("fetch", TRUTHY).returns("ok")
    Expectation(fetch(MatchedBy(<class 'bool'>)))
    >>> mock.fetch("a")
    'ok'
    >>> TRUTHY.matches("")
    False
"""
FALSY = MatchedBy(lambda x: not x)
"""Matches a falsy value.

Examples:
    >>> from dmock import DeclarativeMock
    >>> from dmock import FALSY
    >>> FALSY.matches("")
    True
    >>> FALSY.matches("a")
    False
    >>> class Service:
    ...     def fetch(self, key: str) -> str: ...
    >>> mock = DeclarativeMock(Service)
    >>> _ = mock.expect("fetch", FALSY).returns("ok")
    >>> mock.fetch("")
    'ok'
"""
NAIVE_DATETIME = MatchedBy(lambda x: isinstance(x, datetime) and x.tzinfo is None)
"""Matches a naive :class:`datetime.datetime`.

Returns `True` when ``tzinfo is None``. Aware datetimes and other types do not match.

Examples:
    >>> from datetime import datetime, timezone
    >>> from dmock import DeclarativeMock
    >>> from dmock import NAIVE_DATETIME
    >>> NAIVE_DATETIME.matches(datetime(2020, 1, 1))
    True
    >>> NAIVE_DATETIME.matches(datetime(2020, 1, 1, tzinfo=timezone.utc))
    False
    >>> class Service:
    ...     def fetch(self, when: datetime) -> str: ...
    >>> mock = DeclarativeMock(Service)
    >>> _ = mock.expect("fetch", NAIVE_DATETIME).returns("ok")
    >>> mock.fetch(datetime(2020, 1, 1))
    'ok'
"""
AWARE_DATETIME = MatchedBy(lambda x: isinstance(x, datetime) and x.tzinfo is not None)
"""Matches an aware :class:`datetime.datetime`.

Returns `True` when ``tzinfo is not None``. Naive datetimes and other types do not match.

Examples:
    >>> from datetime import datetime, timezone
    >>> from dmock import DeclarativeMock
    >>> from dmock import AWARE_DATETIME
    >>> AWARE_DATETIME.matches(datetime(2020, 1, 1, tzinfo=timezone.utc))
    True
    >>> AWARE_DATETIME.matches(datetime(2020, 1, 1))
    False
    >>> class Service:
    ...     def fetch(self, when: datetime) -> str: ...
    >>> mock = DeclarativeMock(Service)
    >>> _ = mock.expect("fetch", AWARE_DATETIME).returns("ok")
    >>> mock.fetch(datetime(2020, 1, 1, tzinfo=timezone.utc))
    'ok'
"""

IS_CALLABLE = MatchedBy(callable)
"""Matches any callable value (``callable(value)`` is ``True``).

Examples:
    >>> from dmock import DeclarativeMock, IS_CALLABLE
    >>> IS_CALLABLE.matches(len)
    True
    >>> IS_CALLABLE.matches(42)
    False
    >>> class Service:
    ...     def register(self, hook: object) -> str: ...
    >>> mock = DeclarativeMock(Service)
    >>> _ = mock.expect("register", IS_CALLABLE).returns("ok")
    >>> mock.register(lambda: None)
    'ok'
"""


class Empty(Matcher):
    """Matches a sized value whose length is zero.

    A value that is not :class:`collections.abc.Sized` does not match.

    Examples:
        >>> from dmock import DeclarativeMock, Empty
        >>> class Service:
        ...     def fetch(self, key: str) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("fetch", Empty()).returns("ok")
        Expectation(fetch(Empty()))
        >>> mock.fetch("")
        'ok'
    """

    def matches(self, value: object, /) -> bool:
        """Return whether `value` has length zero."""
        if not isinstance(value, Sized):
            return False

        return len(value) == 0

    def __repr__(self) -> str:
        return "Empty()"


class HasLen(Matcher):
    """Matches a sized value whose length equals `expected`.

    `expected` may be an integer or a :class:`Matcher` applied to ``len``.
    A value that is not :class:`collections.abc.Sized` does not match.

    Args:
        expected: Length, or a matcher for the length.

    Examples:
        >>> from dmock import DeclarativeMock
        >>> from dmock import GreaterThan, HasLen
        >>> [1, 2, 3] == HasLen(3)
        True
        >>> [1] == HasLen(GreaterThan(2))
        False
        >>> class Service:
        ...     def fetch(self, items: list[int]) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("fetch", HasLen(1)).returns("ok")
        Expectation(fetch(HasLen(1)))
        >>> mock.fetch([1])
        'ok'
    """

    def __init__(self, expected: int | Matcher, /) -> None:
        self._expected = expected

    def matches(self, value: object, /) -> bool:
        """Return whether `value` has the expected length."""
        if not isinstance(value, Sized):
            return False

        return len(value) == self._expected

    def __repr__(self) -> str:
        return f"HasLen({self._expected!r})"


class In(Matcher):
    """Matches a value that is a member of `expected`.

    Args:
        expected: Container the value must belong to.

    Examples:
        >>> from dmock import DeclarativeMock
        >>> from dmock import In
        >>> class Service:
        ...     def fetch(self, key: str) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("fetch", In(("a", "b"))).returns("ok")
        Expectation(fetch(In(('a', 'b'))))
        >>> mock.fetch("a")
        'ok'
    """

    def __init__(self, expected: Container[object], /) -> None:
        self._expected = expected

    def matches(self, value: object, /) -> bool:
        """Return whether `value` is a member of `expected`."""
        return value in self._expected

    def __repr__(self) -> str:
        return f"In({self._expected!r})"


class Contains(Matcher):
    """Matches a container that holds `expected`.

    A value that is not a :class:`collections.abc.Container` does not match.
    Strings are containers of substrings.

    Args:
        expected: Member that must be present.

    Examples:
        >>> from dmock import DeclarativeMock
        >>> from dmock import Contains
        >>> class Service:
        ...     def fetch(self, key: str) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("fetch", Contains("k")).returns("ok")
        Expectation(fetch(Contains('k')))
        >>> mock.fetch("key")
        'ok'
    """

    def __init__(self, expected: object, /) -> None:
        self._expected = expected

    def matches(self, value: object, /) -> bool:
        """Return whether `value` contains `expected`."""
        if not isinstance(value, Container):
            return False

        return self._expected in value

    def __repr__(self) -> str:
        return f"Contains({self._expected!r})"


class Includes(Matcher):
    """Matches a container that holds every given item.

    A value that is not a :class:`collections.abc.Container` does not match.

    Args:
        *items: Members that must all be present.

    Examples:
        >>> from dmock import DeclarativeMock
        >>> from dmock import Includes
        >>> class Service:
        ...     def fetch(self, keys: list[str]) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("fetch", Includes("a", "b")).returns("ok")
        Expectation(fetch(Includes('a', 'b')))
        >>> mock.fetch(["a", "b", "c"])
        'ok'
    """

    def __init__(self, /, *items: object) -> None:
        self._items = items

    def matches(self, value: object, /) -> bool:
        """Return whether `value` contains every item."""
        if not isinstance(value, Container):
            return False

        return all(item in value for item in self._items)

    def __repr__(self) -> str:
        return f"Includes({', '.join(map(repr, self._items))})"


class AllItems(Matcher):
    """Matches a collection whose every item matches `expected`.

    A value that is not a :class:`collections.abc.Collection` does not match.

    Args:
        expected: Value or :class:`Matcher` every item must match.

    Examples:
        >>> from dmock import AllItems, DeclarativeMock, GreaterThan
        >>> [1, 2, 3] == AllItems(GreaterThan(0))
        True
        >>> [1, -1, 3] == AllItems(GreaterThan(0))
        False
        >>> class Service:
        ...     def process(self, ids: list[int]) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("process", AllItems(GreaterThan(0))).returns("ok")
        Expectation(process(AllItems(GreaterThan(0))))
        >>> mock.process([1, 2, 3])
        'ok'
    """

    def __init__(self, expected: object, /) -> None:
        self._expected = expected

    def matches(self, value: object, /) -> bool:
        """Return whether `value` is a collection whose every item matches `expected`."""
        if not isinstance(value, Collection):
            return False

        value = cast("Collection[object]", value)
        return all(self._expected == item for item in value)

    def __repr__(self) -> str:
        return f"AllItems({self._expected!r})"


class AnyItems(Matcher):
    """Matches a collection where at least one item matches `expected`.

    A value that is not a :class:`collections.abc.Collection` does not match.

    Args:
        expected: Value or :class:`Matcher` at least one item must match.

    Examples:
        >>> from dmock import AnyItems, DeclarativeMock, GreaterThan
        >>> [-1, 0, 5] == AnyItems(GreaterThan(0))
        True
        >>> [-1, 0] == AnyItems(GreaterThan(0))
        False
        >>> class Service:
        ...     def process(self, ids: list[int]) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("process", AnyItems(GreaterThan(0))).returns("ok")
        Expectation(process(AnyItems(GreaterThan(0))))
        >>> mock.process([-1, 2])
        'ok'
    """

    def __init__(self, expected: object, /) -> None:
        self._expected = expected

    def matches(self, value: object, /) -> bool:
        """Return whether `value` is a collection with at least one matching item."""
        if not isinstance(value, Collection):
            return False

        value = cast("Collection[object]", value)
        return any(self._expected == item for item in value)

    def __repr__(self) -> str:
        return f"AnyItems({self._expected!r})"


class OneItem(Matcher):
    """Matches a collection where exactly one item matches `expected`.

    A value that is not a :class:`collections.abc.Collection` does not match.

    Args:
        expected: Value or :class:`Matcher` that exactly one item must match.

    Examples:
        >>> from dmock import DeclarativeMock, GreaterThan, OneItem
        >>> [-1, 0, 5] == OneItem(GreaterThan(0))
        True
        >>> [-1, 2, 5] == OneItem(GreaterThan(0))
        False
        >>> [-1, 0] == OneItem(GreaterThan(0))
        False
        >>> class Service:
        ...     def process(self, ids: list[int]) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("process", OneItem(GreaterThan(0))).returns("ok")
        Expectation(process(OneItem(GreaterThan(0))))
        >>> mock.process([-1, 2])
        'ok'
    """

    def __init__(self, expected: object, /) -> None:
        self._expected = expected

    def matches(self, value: object, /) -> bool:
        """Return whether `value` is a collection with exactly one matching item."""
        if not isinstance(value, Collection):
            return False

        value = cast("Collection[object]", value)
        it = (self._expected == item for item in value)
        return any(it) and not any(it)

    def __repr__(self) -> str:
        return f"OneItem({self._expected!r})"


class NoItems(Matcher):
    """Matches a collection where no item matches `expected`.

    A value that is not a :class:`collections.abc.Collection` does not match.

    Args:
        expected: Value or :class:`Matcher` that no item may match.

    Examples:
        >>> from dmock import DeclarativeMock, GreaterThan, NoItems
        >>> [-2, -1, 0] == NoItems(GreaterThan(0))
        True
        >>> [-1, 2] == NoItems(GreaterThan(0))
        False
        >>> class Service:
        ...     def process(self, ids: list[int]) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("process", NoItems(GreaterThan(0))).returns("ok")
        Expectation(process(NoItems(GreaterThan(0))))
        >>> mock.process([-1, 0])
        'ok'
    """

    def __init__(self, expected: object, /) -> None:
        self._expected = expected

    def matches(self, value: object, /) -> bool:
        """Return whether `value` is a collection with no matching items."""
        if not isinstance(value, Collection):
            return False

        value = cast("Collection[object]", value)
        return not any(self._expected == item for item in value)

    def __repr__(self) -> str:
        return f"NoItems({self._expected!r})"


class CollectionOf(Matcher):
    """Matches a sequence, set, or mapping of the same kind as `expected`.

    Order matters for sequences. Sets and mappings ignore order. A different
    kind does not match. Values of the same kind match when their elements
    are equal, including when the concrete types differ.

    ``str``, ``bytes``, ``bytearray``, ``memoryview``, and
    :class:`collections.UserString` are sequences and are valid `expected`
    values. They match any sequence of the same elements in the same order.
    A ``str`` or :class:`collections.UserString` yields characters. ``bytes``,
    ``bytearray``, and a ``memoryview`` of a bytes buffer yield integers, so
    they match each other and a list of those integers.

    Args:
        expected: Sequence, set, or mapping to compare against.

    Examples:
        >>> from dmock import DeclarativeMock
        >>> from dmock import CollectionOf
        >>> (1, 2, 3) == CollectionOf([1, 2, 3])
        True
        >>> (1, 2, 3) == CollectionOf({1, 2, 3})
        False
        >>> "ab" == CollectionOf(["a", "b"])
        True
        >>> ["a", "b"] == CollectionOf("ab")
        True
        >>> b"ab" == CollectionOf(bytearray(b"ab"))
        True
        >>> [97, 98] == CollectionOf(b"ab")
        True
        >>> bytearray(b"ab") == CollectionOf(memoryview(b"ab"))
        True
        >>> from collections import UserString
        >>> UserString("ab") == CollectionOf("ab")
        True
        >>> "ab" == CollectionOf(UserString("ab"))
        True
        >>> "ab" == CollectionOf(b"ab")
        False
        >>> class Service:
        ...     def fetch(self, items: tuple[int, ...]) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("fetch", CollectionOf([1, 2, 3])).returns("ok")
        Expectation(fetch(CollectionOf([1, 2, 3])))
        >>> mock.fetch((1, 2, 3))
        'ok'
    """

    def __init__(self, expected: Collection[object], /) -> None:
        self._expected = expected

    def matches(self, value: object, /) -> bool:  # noqa: PLR0911
        """Return whether `value` has the same kind and the same contents."""
        if not isinstance(value, Collection):
            return False

        value = cast("Collection[object]", value)
        if len(value) != len(self._expected):
            return False

        if type(value) is type(self._expected):
            return value == self._expected

        if isinstance(value, Sequence) and isinstance(self._expected, Sequence):
            return all(v == e for v, e in zip(value, self._expected, strict=True))

        if isinstance(value, Set) and isinstance(self._expected, Set):
            return all(v in self._expected for v in value)

        if isinstance(value, Mapping) and isinstance(self._expected, Mapping):
            value, self._expected = (
                cast("Mapping[object, object]", value),
                cast("Mapping[object, object]", self._expected),
            )
            return all(
                k in self._expected and value[k] == self._expected[k] for k in value
            )

        return False

    def __repr__(self) -> str:
        return f"CollectionOf({self._expected!r})"


class AnyOrder(Matcher):
    """Matches a collection that has the same items in any order.

    Each expected item is paired with a distinct element. A matcher item is
    compared with ``==``, so it is applied to that element. The collection
    must have the same length. A ``str``, ``bytes``, ``bytearray``,
    ``memoryview``, or :class:`collections.UserString` is a sequence of its
    elements.

    Args:
        items: Expected items. A string is a sequence of characters.

    Examples:
        >>> from dmock import DeclarativeMock
        >>> from dmock import AnyOrder
        >>> [1, 2, 3] == AnyOrder([3, 1, 2])
        True
        >>> [1, 2] == AnyOrder([1, 2, 3])
        False
        >>> class Service:
        ...     def fetch(self, items: list[int]) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("fetch", AnyOrder([1, 2])).returns("ok")
        Expectation(fetch(AnyOrder([1, 2])))
        >>> mock.fetch([2, 1])
        'ok'
    """

    def __init__(self, items: Collection[object], /) -> None:
        self._items = items

    def matches(self, value: object, /) -> bool:
        """Return whether `value` has the same items in any order."""
        if not isinstance(value, Collection):
            return False

        actual = list(cast("Collection[object]", value))
        expected = list(self._items)
        if len(actual) != len(expected):
            return False

        candidates = [
            [index for index, candidate in enumerate(actual) if wanted == candidate]
            for wanted in expected
        ]
        if any(not options for options in candidates):
            return False

        used = [False] * len(actual)

        def assign(start: int) -> bool:
            if start == len(expected):
                return True

            for index in candidates[start]:
                if used[index]:
                    continue

                used[index] = True
                if assign(start + 1):
                    return True

                used[index] = False

            return False

        return assign(0)

    def __repr__(self) -> str:
        return f"AnyOrder({list(self._items)!r})"


class SequenceOf(Matcher):
    """Matches a sequence with the same elements in the same order.

    A set or mapping does not match. ``str``, ``bytes``, ``bytearray``,
    ``memoryview``, and :class:`collections.UserString` are sequences of
    their elements, as with :class:`CollectionOf`.

    Args:
        expected: Sequence to compare against.

    Examples:
        >>> from dmock import DeclarativeMock
        >>> from dmock import SequenceOf
        >>> (1, 2) == SequenceOf([1, 2])
        True
        >>> "ab" == SequenceOf(["a", "b"])
        True
        >>> {1, 2} == SequenceOf([1, 2])
        False
        >>> class Service:
        ...     def fetch(self, items: tuple[int, ...]) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("fetch", SequenceOf([1, 2])).returns("ok")
        Expectation(fetch(SequenceOf([1, 2])))
        >>> mock.fetch((1, 2))
        'ok'
    """

    def __init__(self, expected: Sequence[object], /) -> None:
        self._expected = expected

    def matches(self, value: object, /) -> bool:
        """Return whether `value` is a sequence of the same elements."""
        if not isinstance(value, Sequence):
            return False

        return CollectionOf(self._expected).matches(cast("Sequence[object]", value))

    def __repr__(self) -> str:
        return f"SequenceOf({self._expected!r})"


class PartialSequence(Matcher):
    """Matches a sequence that contains the items of `expected` in order.

    A set or mapping does not match. By default (`contiguous=False`), extra
    items may appear before, between, or after the expected items. When
    `contiguous=True`, the expected items must appear consecutively as a slice.

    Args:
        expected: Sequence of values or :class:`Matcher`s that must appear in
            order.
        contiguous: When True, require `expected` to match a contiguous slice.

    Examples:
        >>> from dmock import DeclarativeMock, GreaterThan, PartialSequence
        >>> [1, 2, 3, 4] == PartialSequence([1, 3])
        True
        >>> [1, 2, 3, 4] == PartialSequence([3, 1])
        False
        >>> [1, 2, 3, 4] == PartialSequence([2, 3], contiguous=True)
        True
        >>> [1, 2, 3, 4] == PartialSequence([1, 3], contiguous=True)
        False
        >>> class Service:
        ...     def log(self, steps: list[str]) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("log", PartialSequence(["start", "done"])).returns("ok")
        Expectation(log(PartialSequence(['start', 'done'], contiguous=False)))
        >>> mock.log(["start", "work", "done"])
        'ok'
    """

    def __init__(
        self, expected: Sequence[object], /, *, contiguous: bool = False
    ) -> None:
        self._expected = expected
        self._contiguous = contiguous

    def matches(self, value: object, /) -> bool:
        """Return whether `value` is a sequence containing `expected` in order."""
        if not isinstance(value, Sequence):
            return False

        value = cast("Sequence[object]", value)
        expected = self._expected
        if not expected:
            return True

        if len(value) < len(expected):
            return False

        if self._contiguous:
            width = len(expected)
            return any(
                all(expected[j] == value[i + j] for j in range(width))
                for i in range(len(value) - width + 1)
            )

        it = iter(value)
        return all(any(exp == act for act in it) for exp in expected)

    def __repr__(self) -> str:
        return f"PartialSequence({self._expected!r}, contiguous={self._contiguous})"


class SetOf(Matcher):
    """Matches a set with the same elements.

    Order is ignored. A sequence or mapping does not match.

    Args:
        expected: Set to compare against.

    Examples:
        >>> from dmock import DeclarativeMock
        >>> from dmock import SetOf
        >>> frozenset({1, 2}) == SetOf({2, 1})
        True
        >>> [1, 2] == SetOf({1, 2})
        False
        >>> class Service:
        ...     def fetch(self, items: set[int]) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("fetch", SetOf({1, 2})).returns("ok")
        Expectation(fetch(SetOf({1, 2})))
        >>> mock.fetch({2, 1})
        'ok'
    """

    def __init__(self, expected: Set[object], /) -> None:
        self._expected = expected

    def matches(self, value: object, /) -> bool:
        """Return whether `value` is a set of the same elements."""
        if not isinstance(value, Set):
            return False

        return CollectionOf(self._expected).matches(cast("Set[object]", value))

    def __repr__(self) -> str:
        return f"SetOf({self._expected!r})"


class PartialSet(Matcher):
    """Matches a set that contains every expected item.

    Extra items in the matched set are ignored. A sequence or mapping does not
    match.

    Args:
        expected: Items (values or :class:`Matcher`s) that must be present in
            the matched set.

    Examples:
        >>> from dmock import DeclarativeMock, PartialSet
        >>> {1, 2, 3} == PartialSet({1, 2})
        True
        >>> {1} == PartialSet({1, 2})
        False
        >>> [1, 2, 3] == PartialSet({1, 2})
        False
        >>> class Service:
        ...     def save(self, tags: set[str]) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> _ = mock.expect("save", PartialSet({"a", "b"})).returns("ok")
        >>> mock.save({"a", "b", "c"})
        'ok'
    """

    def __init__(self, expected: Collection[object], /) -> None:
        self._expected = expected

    def matches(self, value: object, /) -> bool:
        """Return whether `value` is a set containing every expected item."""
        if not isinstance(value, Set):
            return False

        value = cast("Set[object]", value)
        return all(
            any(item == actual for actual in value)
            if isinstance(item, Matcher)
            else item in value
            for item in self._expected
        )

    def __repr__(self) -> str:
        return f"PartialSet({self._expected!r})"


class SubsetOf(Matcher):
    """Matches a set whose every element is allowed by `expected`.

    A sequence or mapping does not match. An empty set always matches.

    Args:
        expected: Allowed elements (values or :class:`Matcher`s).

    Examples:
        >>> from dmock import DeclarativeMock, SubsetOf
        >>> {1, 2} == SubsetOf({1, 2, 3})
        True
        >>> {1, 4} == SubsetOf({1, 2, 3})
        False
        >>> [1, 2] == SubsetOf({1, 2, 3})
        False
        >>> class Service:
        ...     def grant(self, perms: set[str]) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> _ = mock.expect("grant", SubsetOf({"read", "write"})).returns("ok")
        >>> mock.grant({"read"})
        'ok'
    """

    def __init__(self, expected: Collection[object], /) -> None:
        self._expected = expected

    def matches(self, value: object, /) -> bool:
        """Return whether `value` is a set whose every item is in `expected`."""
        if not isinstance(value, Set):
            return False

        value = cast("Set[object]", value)
        if not any(isinstance(item, Matcher) for item in self._expected):
            return all(item in self._expected for item in value)

        return all(any(allowed == item for allowed in self._expected) for item in value)

    def __repr__(self) -> str:
        return f"SubsetOf({self._expected!r})"


class MappingOf(Matcher):
    """Matches a mapping with the same keys and values.

    Key order is ignored. A sequence does not match. Extra keys do not match.

    Args:
        expected: Mapping to compare against.

    Examples:
        >>> from dmock import DeclarativeMock
        >>> from dmock import MappingOf
        >>> {"b": 1, "a": 2} == MappingOf({"a": 2, "b": 1})
        True
        >>> {"a": 1, "b": 2} == MappingOf({"a": 1})
        False
        >>> class Service:
        ...     def save(self, item: dict[str, int]) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("save", MappingOf({"a": 1})).returns("ok")
        Expectation(save(MappingOf({'a': 1})))
        >>> mock.save({"a": 1})
        'ok'
    """

    def __init__(self, expected: Mapping[object, object], /) -> None:
        self._expected = expected

    def matches(self, value: object, /) -> bool:
        """Return whether `value` is a mapping of the same pairs."""
        if not isinstance(value, Mapping):
            return False

        return CollectionOf(self._expected).matches(
            cast("Mapping[object, object]", value)
        )

    def __repr__(self) -> str:
        return f"MappingOf({self._expected!r})"


class PartialMapping(Matcher):
    """Matches a mapping that contains every given pair.

    Keys that are not listed are ignored. A value that is a :class:`Matcher`
    is applied to the mapped value. Other values use ``==``.

    Args:
        expected: Pairs the mapping must contain.

    Examples:
        >>> from dmock import DeclarativeMock
        >>> from dmock import GreaterThan, PartialMapping
        >>> {"a": 1, "b": 2} == PartialMapping({"a": GreaterThan(0)})
        True
        >>> {"a": 1} == PartialMapping({"b": 1})
        False
        >>> class Service:
        ...     def save(self, item: dict[str, int]) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("save", PartialMapping({"status": "ok"})).returns("ok")
        Expectation(save(PartialMapping({'status': 'ok'})))
        >>> mock.save({"status": "ok", "id": 1})
        'ok'
    """

    def __init__(self, expected: Mapping[object, object], /) -> None:
        self._expected = expected

    def matches(self, value: object, /) -> bool:
        """Return whether `value` contains every expected pair."""
        if not isinstance(value, Mapping):
            return False

        value = cast("Mapping[object, object]", value)
        return all(
            key in value and expected == value[key]
            for key, expected in self._expected.items()
        )

    def __repr__(self) -> str:
        return f"PartialMapping({self._expected!r})"


JsonValue: TypeAlias = (
    None
    | bool
    | int
    | float
    | str
    | Matcher
    | Sequence["JsonValue"]
    | Mapping[str, "JsonValue"]
)


class _JsonParserMixin:
    """Shared JSON decoding for JSON matchers."""

    def _parse_json(self, value: object, /) -> tuple[object, bool]:
        """Decode a JSON string or bytes value, returning ``(parsed, ok)``."""
        if not isinstance(value, (str, bytes, bytearray)):
            return None, False

        try:
            return json.loads(value), True
        except (json.JSONDecodeError, UnicodeDecodeError):
            return None, False


class JsonOf(_JsonParserMixin, Matcher):
    """Matches a JSON string or bytes whose decoded value equals `expected`.

    Supports JSON objects, arrays, scalars, and nested :class:`Matcher`
    instances. Values that are not ``str``, ``bytes``, or ``bytearray``, or
    that are not valid JSON, do not match.

    Args:
        expected: Decoded JSON value or matcher to compare against.

    Examples:
        >>> from dmock import DeclarativeMock, GreaterThan, JsonOf
        >>> '{"a": 1, "b": [2, 3]}' == JsonOf({"a": GreaterThan(0), "b": [2, 3]})
        True
        >>> "[1, 2]" == JsonOf([1, 2])
        True
        >>> "42" == JsonOf(42)
        True
        >>> "not-json" == JsonOf({})
        False
        >>> class Service:
        ...     def send(self, body: str) -> None: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("send", JsonOf({"ok": True})).returns(None)
        Expectation(send(JsonOf({'ok': True})))
        >>> mock.send('{"ok": true}')
    """

    def __init__(self, expected: JsonValue, /) -> None:
        self._expected = expected

    def matches(self, value: object, /) -> bool:
        """Return whether `value` decodes as JSON equal to `expected`."""
        parsed, ok = self._parse_json(value)
        if not ok:
            return False

        return bool(self._expected == parsed)

    def __repr__(self) -> str:
        return f"JsonOf({self._expected!r})"


class PartialJson(_JsonParserMixin, Matcher):
    """Matches a JSON string or bytes partially against `expected`.

    Dispatches by the kind of `expected`:

    - :class:`~collections.abc.Mapping` delegates to :class:`PartialMapping`
      (matches a JSON object containing every given pair; extra keys are
      ignored).
    - :class:`~collections.abc.Sequence` (other than ``str`` / ``bytes``)
      delegates to :class:`Includes` on a JSON array (every expected element
      must be present; extra elements are ignored).
    - Scalars and :class:`Matcher` instances delegate to :class:`Equals`.

    Args:
        expected: Mapping, sequence, scalar, or matcher to partially match
            against the decoded JSON value.

    Examples:
        >>> from dmock import DeclarativeMock, GreaterThan, PartialJson
        >>> '{"id": 7, "extra": true}' == PartialJson({"id": GreaterThan(0)})
        True
        >>> "[1, 2, 3]" == PartialJson([1, 3])
        True
        >>> "42" == PartialJson(42)
        True
        >>> "[1, 2]" == PartialJson({"id": 1})
        False
        >>> class Service:
        ...     def send(self, body: str) -> None: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("send", PartialJson({"id": 7})).returns(None)
        Expectation(send(PartialJson({'id': 7})))
        >>> mock.send('{"id": 7, "status": "ok"}')
    """

    def __init__(self, expected: JsonValue, /) -> None:
        self._expected = expected

    def matches(self, value: object, /) -> bool:
        """Return whether `value` decodes as JSON partially matching `expected`."""
        parsed, ok = self._parse_json(value)
        if not ok:
            return False

        if isinstance(self._expected, Mapping):
            return PartialMapping(
                cast("Mapping[object, object]", self._expected),
            ).matches(parsed)

        if isinstance(self._expected, Sequence) and not isinstance(
            self._expected, (str, bytes, bytearray)
        ):
            return isinstance(parsed, list) and Includes(
                *(cast("Sequence[object]", self._expected)),
            ).matches(cast("list[object]", parsed))

        return Equals(self._expected).matches(parsed)

    def __repr__(self) -> str:
        return f"PartialJson({self._expected!r})"


class IsJson(_JsonParserMixin, Matcher):
    """Matches any valid JSON string, bytes, or bytearray.

    Values that are not ``str``, ``bytes``, or ``bytearray``, or that fail to
    decode as valid JSON, do not match.

    Examples:
        >>> from dmock import DeclarativeMock, IsJson
        >>> '{"a": 1}' == IsJson()
        True
        >>> "[1, 2]" == IsJson()
        True
        >>> "not-json" == IsJson()
        False
        >>> class Service:
        ...     def send(self, body: str) -> None: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("send", IsJson()).returns(None)
        Expectation(send(IsJson()))
        >>> mock.send('{"ok": true}')
    """

    def matches(self, value: object, /) -> bool:
        """Return whether `value` decodes as valid JSON."""
        _, ok = self._parse_json(value)
        return ok

    def __repr__(self) -> str:
        return "IsJson()"


class _InstanceAttributesMixin:
    """Shared lookup of slots and attributes stored on an instance."""

    def _instance_attributes(self, value: object) -> Mapping[object, object]:
        """Return assigned slots and instance attributes.

        An uninitialized slot is omitted. An object with no assigned instance
        attributes returns an empty mapping. A slot hides a same-named entry in
        the instance dictionary.
        """
        names: set[object] = set()
        for cls in type(value).__mro__:
            names.update(self._slot_names(cls))

        namespace = self._namespace(value)
        names.update(namespace)

        if not names:
            return {}

        missing = object()
        attributes: dict[object, object] = {}
        for name in names:
            if not isinstance(name, str):
                if namespace:
                    attributes[name] = namespace[name]

                continue

            actual = getattr(value, name, missing)
            if actual is missing:
                continue

            attributes[name] = actual

        return attributes

    def _slot_names(self, class_: type[object]) -> Iterable[str]:
        """Yield slot names declared on `class_`, skipping dictionary and weakref slots."""
        slots = getattr(class_, "__slots__", ())
        if isinstance(slots, str):
            return (slots,)

        if not isinstance(slots, Iterable):
            return ()

        return (
            slot
            for slot in cast("Iterable[object]", slots)
            if isinstance(slot, str) and slot not in {"__dict__", "__weakref__"}
        )

    def _namespace(self, value: object) -> Mapping[object, object]:
        """Return the instance dictionary, or an empty mapping when there is none."""
        namespace = getattr(value, "__dict__", None)
        if not isinstance(namespace, Mapping):
            return {}

        return cast("Mapping[object, object]", namespace)


class Namespace(_InstanceAttributesMixin, Matcher):
    """Matches an object whose instance attributes are exactly the given pairs.

    Attribute order is ignored. A missing or extra attribute does not match.
    Slots and attributes stored on the instance match. Class attributes and
    properties do not. An object with no instance attributes, including
    ``int``, ``None``, and ``object``, matches an empty :class:`Namespace`.
    A value that is a :class:`Matcher` is applied to the attribute. Other
    values use ``==``.

    Args:
        **expected: Instance attributes the object must have, and no others.

    Examples:
        >>> from types import SimpleNamespace
        >>> from dmock import DeclarativeMock
        >>> from dmock import GreaterThan, Namespace
        >>> SimpleNamespace(name="n", qty=2) == Namespace(name="n", qty=GreaterThan(0))
        True
        >>> SimpleNamespace(name="n", qty=2) == Namespace(name="n")
        False
        >>> object() == Namespace()
        True
        >>> class Item:
        ...     __slots__ = ("name",)
        ...
        ...     def __init__(self) -> None:
        ...         self.name = "n"
        >>> Item() == Namespace(name="n")
        True
        >>> class Service:
        ...     def fetch(self, item: SimpleNamespace) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("fetch", Namespace(name="n")).returns("ok")
        Expectation(fetch(Namespace(name='n')))
        >>> mock.fetch(SimpleNamespace(name="n"))
        'ok'
    """

    def __init__(self, /, **expected: object) -> None:
        self._expected = expected

    def matches(self, value: object, /) -> bool:
        """Return whether the instance attributes are exactly the expected pairs."""
        attributes = self._instance_attributes(value)
        if attributes.keys() != self._expected.keys():
            return False

        return all(
            expected == attributes[name] for name, expected in self._expected.items()
        )

    def __repr__(self) -> str:
        return f"Namespace({', '.join(f'{name}={item!r}' for name, item in self._expected.items())})"


class PartialNamespace(_InstanceAttributesMixin, Matcher):
    """Matches an object that has every given instance attribute.

    Extra attributes are ignored. Slots and attributes stored on the instance
    match. Class attributes and properties do not. A missing attribute does
    not match. A value that is a :class:`Matcher` is applied to the attribute.
    Other values use ``==``.

    Args:
        **expected: Attributes the object must have.

    Examples:
        >>> from types import SimpleNamespace
        >>> from dmock import DeclarativeMock
        >>> from dmock import GreaterThan, PartialNamespace
        >>> SimpleNamespace(name="n", qty=2) == PartialNamespace(qty=GreaterThan(0))
        True
        >>> SimpleNamespace(name="n") == PartialNamespace(qty=1)
        False
        >>> class Service:
        ...     def fetch(self, item: SimpleNamespace) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("fetch", PartialNamespace(name="n")).returns("ok")
        Expectation(fetch(PartialNamespace(name='n')))
        >>> mock.fetch(SimpleNamespace(name="n", qty=2))
        'ok'
    """

    def __init__(self, /, **expected: object) -> None:
        self._expected = expected

    def matches(self, value: object, /) -> bool:
        """Return whether every expected instance attribute is present and equal."""
        attributes = self._instance_attributes(value)
        return all(
            name in attributes and expected == attributes[name]
            for name, expected in self._expected.items()
        )

    def __repr__(self) -> str:
        return f"PartialNamespace({', '.join(f'{name}={item!r}' for name, item in self._expected.items())})"


class HasAttrs(Matcher):
    """Matches an object that has every given attribute.

    A missing attribute does not match.

    Args:
        *attrs: Attribute names that must all be present.

    Examples:
        >>> from dmock import DeclarativeMock, HasAttrs
        >>> class Item:
        ...     name = "n"
        ...     kind = "book"
        >>> class Service:
        ...     def fetch(self, item: Item) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("fetch", HasAttrs("name", "kind")).returns("ok")
        Expectation(fetch(HasAttrs('name', 'kind')))
        >>> mock.fetch(Item())
        'ok'
    """

    def __init__(self, /, *attrs: str) -> None:
        self._attrs = attrs

    def matches(self, value: object, /) -> bool:
        """Return whether `value` has every attribute."""
        return all(hasattr(value, attr) for attr in self._attrs)

    def __repr__(self) -> str:
        return f"HasAttrs({', '.join(map(repr, self._attrs))})"


class Attrs(Matcher):
    """Matches an object whose attributes equal the given values.

    Looks up attributes via ``getattr``, so properties, class attributes,
    slots, and instance attributes all match. Extra attributes are ignored.
    A missing attribute does not match.

    Args:
        **expected: Attribute name-value pairs (values may be matchers).

    Examples:
        >>> from dmock import Attrs, DeclarativeMock, GreaterThan
        >>> class Item:
        ...     kind = "book"
        ...
        ...     @property
        ...     def price(self) -> int:
        ...         return 10
        >>> Item() == Attrs(kind="book", price=GreaterThan(0))
        True
        >>> class Service:
        ...     def fetch(self, item: Item) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("fetch", Attrs(kind="book")).returns("ok")
        Expectation(fetch(Attrs(kind='book')))
        >>> mock.fetch(Item())
        'ok'
    """

    def __init__(self, /, **expected: object) -> None:
        self._expected = expected

    def matches(self, value: object, /) -> bool:
        """Return whether every expected attribute is present and equal."""
        missing = object()
        for name, expected in self._expected.items():
            actual = getattr(value, name, missing)
            if actual is missing or not bool(expected == actual):
                return False

        return True

    def __repr__(self) -> str:
        return f"Attrs({', '.join(f'{name}={item!r}' for name, item in self._expected.items())})"


if TYPE_CHECKING:
    from typing import Any

    class _SupportsLT(Protocol):
        """Object that supports ``<``."""

        def __lt__(self, value: Any, /) -> bool:
            """Return whether `self` is strictly less than `value`."""
            ...

    class _SupportsGT(Protocol):
        """Object that supports ``>``."""

        def __gt__(self, value: Any, /) -> bool:
            """Return whether `self` is strictly greater than `value`."""
            ...

    class _SupportsLE(Protocol):
        """Object that supports ``<=``."""

        def __le__(self, value: Any, /) -> bool:
            """Return whether `self` is less than or equal to `value`."""
            ...

    class _SupportsGE(Protocol):
        """Object that supports ``>=``."""

        def __ge__(self, value: Any, /) -> bool:
            """Return whether `self` is greater than or equal to `value`."""
            ...


class Range(Matcher):
    """Matches a value strictly inside an interval.

    The interval is open: ``left < value < right``. Incomparable values raise
    ``TypeError``.

    Args:
        left: Exclusive lower bound.
        right: Exclusive upper bound.

    Examples:
        >>> from dmock import DeclarativeMock
        >>> from dmock import Range
        >>> class Service:
        ...     def fetch(self, key: int) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("fetch", Range(0, 10)).returns("ok")
        Expectation(fetch(Range(left=0, right=10)))
        >>> mock.fetch(5)
        'ok'
    """

    def __init__(self, left: _SupportsLT, right: _SupportsGT, /) -> None:
        self._left = left
        self._right = right

    def matches(self, value: Any, /) -> bool:
        """Return whether `value` is strictly inside the interval."""
        return bool(self._left < value < self._right)

    def __repr__(self) -> str:
        return f"Range(left={self._left!r}, right={self._right!r})"


class LessThan(Matcher):
    """Matches a value less than `expected`.

    Comparison uses ``<``. Incomparable values raise ``TypeError``.

    Args:
        expected: Exclusive upper bound that implements ``__gt__``.

    Examples:
        >>> from dmock import DeclarativeMock
        >>> from dmock import LessThan
        >>> class Service:
        ...     def fetch(self, key: int) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("fetch", LessThan(3)).returns("ok")
        Expectation(fetch(LessThan(3)))
        >>> mock.fetch(2)
        'ok'
    """

    def __init__(self, expected: _SupportsGT, /) -> None:
        """Accept an exclusive upper bound that supports ``>``.

        ``matches`` evaluates ``value < expected``. When `value` does not
        implement that comparison, Python calls ``expected.__gt__(value)``.

        Args:
            expected: Exclusive upper bound. Must implement ``__gt__``.
        """
        self._expected = expected

    def matches(self, value: object, /) -> bool:
        """Return whether `value` is less than `expected`."""
        return value < self._expected

    def __repr__(self) -> str:
        return f"LessThan({self._expected!r})"


class GreaterThan(Matcher):
    """Matches a value greater than `expected`.

    Comparison uses ``>``. Incomparable values raise ``TypeError``.

    Args:
        expected: Exclusive lower bound that implements ``__lt__``.

    Examples:
        >>> from dmock import DeclarativeMock
        >>> from dmock import GreaterThan
        >>> class Service:
        ...     def fetch(self, key: int) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("fetch", GreaterThan(3)).returns("ok")
        Expectation(fetch(GreaterThan(3)))
        >>> mock.fetch(4)
        'ok'
    """

    def __init__(self, expected: _SupportsLT, /) -> None:
        """Accept an exclusive lower bound that supports ``<``.

        ``matches`` evaluates ``expected < value``, so `expected` must
        implement ``__lt__``.

        Args:
            expected: Exclusive lower bound. Must implement ``__lt__``.
        """
        self._expected = expected

    def matches(self, value: object, /) -> bool:
        """Return whether `value` is greater than `expected`."""
        return self._expected < value

    def __repr__(self) -> str:
        return f"GreaterThan({self._expected!r})"


class LessEquals(Matcher):
    """Matches a value less than or equal to `expected`.

    Comparison uses ``<=``. Incomparable values raise ``TypeError``.

    Args:
        expected: Inclusive upper bound that implements ``__ge__``.

    Examples:
        >>> from dmock import DeclarativeMock
        >>> from dmock import LessEquals
        >>> class Service:
        ...     def fetch(self, key: int) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("fetch", LessEquals(3)).returns("ok")
        Expectation(fetch(LessEquals(3)))
        >>> mock.fetch(3)
        'ok'
    """

    def __init__(self, expected: _SupportsGE, /) -> None:
        """Accept an inclusive upper bound that supports ``>=``.

        ``matches`` evaluates ``value <= expected``. When `value` does not
        implement that comparison, Python calls ``expected.__ge__(value)``.

        Args:
            expected: Inclusive upper bound. Must implement ``__ge__``.
        """
        self._expected = expected

    def matches(self, value: object, /) -> bool:
        """Return whether `value` is less than or equal to `expected`."""
        return value <= self._expected

    def __repr__(self) -> str:
        return f"LessEquals({self._expected!r})"


class GreaterEquals(Matcher):
    """Matches a value greater than or equal to `expected`.

    Comparison uses ``>=``. Incomparable values raise ``TypeError``.

    Args:
        expected: Inclusive lower bound that implements ``__le__``.

    Examples:
        >>> from dmock import DeclarativeMock
        >>> from dmock import GreaterEquals
        >>> class Service:
        ...     def fetch(self, key: int) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("fetch", GreaterEquals(3)).returns("ok")
        Expectation(fetch(GreaterEquals(3)))
        >>> mock.fetch(3)
        'ok'
    """

    def __init__(self, expected: _SupportsLE, /) -> None:
        """Accept an inclusive lower bound that supports ``<=``.

        ``matches`` evaluates ``expected <= value``, so `expected` must
        implement ``__le__``.

        Args:
            expected: Inclusive lower bound. Must implement ``__le__``.
        """
        self._expected = expected

    def matches(self, value: object, /) -> bool:
        """Return whether `value` is greater than or equal to `expected`."""
        return self._expected <= value

    def __repr__(self) -> str:
        return f"GreaterEquals({self._expected!r})"


class Approx(Matcher):
    """Matches a number close to `expected`.

    Comparison uses :func:`math.isclose`. Values without ``__float__`` do not
    match.

    Args:
        expected: Target number.
        rel_tol: Relative tolerance. Defaults to ``1e-9``.
        abs_tol: Absolute tolerance. Defaults to ``0``.

    Examples:
        >>> from dmock import DeclarativeMock
        >>> from dmock import Approx
        >>> class Service:
        ...     def fetch(self, key: float) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("fetch", Approx(1.0)).returns("ok")
        Expectation(fetch(Approx(1.0, rel_tol=1e-09, abs_tol=0)))
        >>> mock.fetch(1.0)
        'ok'
    """

    def __init__(
        self,
        expected: SupportsFloat,
        /,
        *,
        rel_tol: SupportsFloat = 1e-9,
        abs_tol: SupportsFloat = 0,
    ) -> None:
        self._expected = expected
        self._rel_tol = rel_tol
        self._abs_tol = abs_tol

    def matches(self, value: object, /) -> bool:
        """Return whether `value` is close to `expected`."""
        if not isinstance(value, SupportsFloat):
            return False

        return math.isclose(
            value,
            self._expected,
            rel_tol=self._rel_tol,
            abs_tol=self._abs_tol,
        )

    def __repr__(self) -> str:
        return (
            f"Approx({self._expected!r}, "
            f"rel_tol={self._rel_tol!r}, "
            f"abs_tol={self._abs_tol!r})"
        )


class IsNow(Matcher):
    """Matches a datetime close to the current time.

    `tolerance` is a number of seconds or a :class:`datetime.timedelta`.
    The window is that wide on either side of now. A naive value is compared
    with :meth:`datetime.datetime.now`. An aware value is compared with
    ``datetime.now(value.tzinfo)``. A negative tolerance matches no datetime.

    Args:
        tolerance: Half-width of the accepted window. Defaults to 5 seconds.

    Examples:
        >>> from datetime import datetime, timezone
        >>> from dmock import DeclarativeMock
        >>> from dmock import IsNow
        >>> datetime.now(timezone.utc) == IsNow()
        True
        >>> class Service:
        ...     def save(self, at: datetime) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("save", IsNow()).returns("ok")
        Expectation(save(IsNow(tolerance=5.0)))
        >>> mock.save(datetime.now(timezone.utc))
        'ok'
    """

    @overload
    def __init__(self, *, tolerance: timedelta = timedelta(seconds=5)) -> None: ...
    @overload
    def __init__(self, *, tolerance: SupportsFloat = 5.0) -> None: ...

    def __init__(self, *, tolerance: SupportsFloat | timedelta = 5.0) -> None:
        if isinstance(tolerance, timedelta):
            self._tolerance = tolerance.total_seconds()
        else:
            self._tolerance = float(tolerance)

    def matches(self, value: object, /) -> bool:
        """Return whether `value` is a datetime inside the window."""
        if not isinstance(value, datetime):
            return False

        now = datetime.now(value.tzinfo)
        return abs((value - now).total_seconds()) <= self._tolerance

    def __repr__(self) -> str:
        return f"IsNow(tolerance={self._tolerance!r})"


class IsIsoDatetime(Matcher):
    """Matches an ISO-8601 datetime string accepted by ``datetime.fromisoformat``.

    A non-string value or invalid ISO-8601 string does not match.

    Examples:
        >>> from dmock import DeclarativeMock, IsIsoDatetime
        >>> "2026-12-05T20:00:00Z" == IsIsoDatetime()
        True
        >>> "not-a-date" == IsIsoDatetime()
        False
        >>> class Service:
        ...     def log(self, ts: str) -> None: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("log", IsIsoDatetime()).returns(None)
        Expectation(log(IsIsoDatetime()))
        >>> mock.log("2026-12-05T20:00:00+00:00")
    """

    def matches(self, value: object, /) -> bool:
        """Return whether `value` is a valid ISO-8601 datetime string."""
        if not isinstance(value, str):
            return False

        try:
            datetime.fromisoformat(value)
        except ValueError:
            return False

        return True

    def __repr__(self) -> str:
        return "IsIsoDatetime()"


class StartsWith(Matcher):
    """Matches a string that starts with `prefix`.

    A non-string value does not match.

    Args:
        prefix: Prefix the value must start with.

    Examples:
        >>> from dmock import DeclarativeMock
        >>> from dmock import StartsWith
        >>> class Service:
        ...     def fetch(self, key: str) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("fetch", StartsWith("k")).returns("ok")
        Expectation(fetch(StartsWith('k')))
        >>> mock.fetch("key")
        'ok'
    """

    def __init__(self, prefix: str, /) -> None:
        self._prefix = prefix

    def matches(self, value: object, /) -> bool:
        """Return whether `value` is a string starting with `prefix`."""
        return isinstance(value, str) and value.startswith(self._prefix)

    def __repr__(self) -> str:
        return f"StartsWith({self._prefix!r})"


class EndsWith(Matcher):
    """Matches a string that ends with `postfix`.

    A non-string value does not match.

    Args:
        postfix: Suffix the value must end with.

    Examples:
        >>> from dmock import DeclarativeMock
        >>> from dmock import EndsWith
        >>> class Service:
        ...     def fetch(self, key: str) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("fetch", EndsWith("ey")).returns("ok")
        Expectation(fetch(EndsWith('ey')))
        >>> mock.fetch("key")
        'ok'
    """

    def __init__(self, postfix: str, /) -> None:
        self._postfix = postfix

    def matches(self, value: object, /) -> bool:
        """Return whether `value` is a string ending with `postfix`."""
        return isinstance(value, str) and value.endswith(self._postfix)

    def __repr__(self) -> str:
        return f"EndsWith({self._postfix!r})"


class RegexMatch(Matcher):
    """Matches a string from the start, using ``re.match``.

    ``Regex`` is an alias of this class. A non-string value does not match.

    Args:
        expected: Pattern string or compiled :class:`re.Pattern`.
        flags: Flags for ``re.match``. Must be ``re.NOFLAG`` when `expected`
            is already compiled.

    Examples:
        >>> from dmock import DeclarativeMock
        >>> from dmock import Regex, RegexMatch
        >>> Regex is RegexMatch
        True
        >>> class Service:
        ...     def fetch(self, key: str) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("fetch", RegexMatch(r"k.*")).returns("ok")
        Expectation(fetch(RegexMatch(expected='k.*', flags=re.NOFLAG)))
        >>> mock.fetch("key")
        'ok'
    """

    def __init__(
        self, expected: str | re.Pattern[str], /, *, flags: re.RegexFlag = re.NOFLAG
    ) -> None:
        self._expected = expected
        self._flags = flags

    def matches(self, value: object, /) -> bool:
        """Return whether `value` matches the pattern from the start."""
        if not isinstance(value, str):
            return False

        return bool(re.match(self._expected, value, self._flags))

    def __repr__(self) -> str:
        return f"RegexMatch(expected={self._expected!r}, flags={self._flags!r})"


Regex: TypeAlias = RegexMatch


class RegexSearch(Matcher):
    """Matches a string that contains a pattern, using ``re.search``.

    A non-string value does not match.

    Args:
        expected: Pattern string or compiled :class:`re.Pattern`.
        flags: Flags for ``re.search``. Must be ``re.NOFLAG`` when `expected`
            is already compiled.

    Examples:
        >>> from dmock import DeclarativeMock
        >>> from dmock import RegexSearch
        >>> class Service:
        ...     def fetch(self, key: str) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("fetch", RegexSearch("ey")).returns("ok")
        Expectation(fetch(RegexSearch(expected='ey', flags=re.NOFLAG)))
        >>> mock.fetch("key")
        'ok'
    """

    def __init__(
        self, expected: str | re.Pattern[str], /, *, flags: re.RegexFlag = re.NOFLAG
    ) -> None:
        self._expected = expected
        self._flags = flags

    def matches(self, value: object, /) -> bool:
        """Return whether the pattern occurs anywhere in `value`."""
        if not isinstance(value, str):
            return False

        return bool(re.search(self._expected, value, self._flags))

    def __repr__(self) -> str:
        return f"RegexSearch(expected={self._expected!r}, flags={self._flags!r})"


class RegexFullmatch(Matcher):
    """Matches a string that is the whole pattern, using ``re.fullmatch``.

    A non-string value does not match.

    Args:
        expected: Pattern string or compiled :class:`re.Pattern`.
        flags: Flags for ``re.fullmatch``. Must be ``re.NOFLAG`` when
            `expected` is already compiled.

    Examples:
        >>> from dmock import DeclarativeMock
        >>> from dmock import RegexFullmatch
        >>> class Service:
        ...     def fetch(self, key: str) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("fetch", RegexFullmatch(r"k.y")).returns("ok")
        Expectation(fetch(RegexFullmatch(expected='k.y', flags=re.NOFLAG)))
        >>> mock.fetch("key")
        'ok'
    """

    def __init__(
        self, expected: str | re.Pattern[str], /, *, flags: re.RegexFlag = re.NOFLAG
    ) -> None:
        self._expected = expected
        self._flags = flags

    def matches(self, value: object, /) -> bool:
        """Return whether `value` matches the pattern entirely."""
        if not isinstance(value, str):
            return False

        return bool(re.fullmatch(self._expected, value, self._flags))

    def __repr__(self) -> str:
        return f"RegexFullmatch(expected={self._expected!r}, flags={self._flags!r})"


class IsUUID(Matcher):
    """Matches a :class:`uuid.UUID` or a string that parses as one.

    `version` is checked for a UUID object and for a parsed string. Omit it
    to accept any version.

    Args:
        version: Required UUID version.

    Examples:
        >>> from uuid import uuid4
        >>> from dmock import DeclarativeMock
        >>> from dmock import IsUUID
        >>> uuid4() == IsUUID(version=4)
        True
        >>> "not-a-uuid" == IsUUID()
        False
        >>> class Service:
        ...     def save(self, item_id: str) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("save", IsUUID(version=4)).returns("ok")
        Expectation(save(IsUUID(version=4)))
        >>> mock.save(str(uuid4()))
        'ok'
    """

    def __init__(self, *, version: int | None = None) -> None:
        self._version = version

    def matches(self, value: object, /) -> bool:
        """Return whether `value` is a UUID of the requested version."""
        if isinstance(value, UUID):
            return self._version is None or value.version == self._version

        if not isinstance(value, str):
            return False

        try:
            uid = UUID(value)
        except ValueError:
            return False

        return self._version is None or uid.version == self._version

    def __repr__(self) -> str:
        return f"IsUUID(version={self._version!r})"


class IsDataclass(Matcher):
    """Matches a dataclass instance, or a dataclass type.

    Args:
        instance: When True, match an instance and reject a class. When False,
            match a dataclass class or instance.

    Examples:
        >>> from dataclasses import dataclass
        >>> from dmock import DeclarativeMock
        >>> from dmock import IsDataclass
        >>> @dataclass
        ... class Item:
        ...     name: str
        >>> Item("n") == IsDataclass()
        True
        >>> class Service:
        ...     def save(self, item: Item) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("save", IsDataclass()).returns("ok")
        Expectation(save(IsDataclass(instance=True)))
        >>> mock.save(Item("n"))
        'ok'
    """

    def __init__(self, *, instance: bool = True) -> None:
        self._instance = instance

    def matches(self, value: object, /) -> bool:
        """Return whether `value` is a dataclass instance or class."""
        if self._instance and isinstance(value, type):
            return False

        return dataclasses.is_dataclass(value)

    def __repr__(self) -> str:
        return f"IsDataclass(instance={self._instance})"


class IsException(Matcher):
    r"""Matches an exception instance of any `exc_types`, optionally matching its message.

    Args:
        *exc_types: Exception classes accepted by ``isinstance``. When omitted,
            defaults to :class:`BaseException`.
        match: Optional regex pattern matched against ``str(value)`` using
            ``re.search``.

    Examples:
        >>> from dmock import DeclarativeMock, IsException
        >>> ValueError("bad id") == IsException(ValueError, match=r"bad \w+")
        True
        >>> TimeoutError("t") == IsException(TimeoutError, ConnectionError)
        True
        >>> KeyError("bad id") == IsException(ValueError)
        False
        >>> class Tracker:
        ...     def capture(self, exc: BaseException) -> str: ...
        >>> mock = DeclarativeMock(Tracker)
        >>> mock.expect("capture", IsException(ValueError, match="bad")).returns("ok")
        Expectation(capture(IsException(ValueError, match='bad')))
        >>> mock.capture(ValueError("bad input"))
        'ok'
    """

    def __init__(
        self,
        *exc_types: type[BaseException],
        match: str | re.Pattern[str] | None = None,
    ) -> None:
        self._exc_types: tuple[type[BaseException], ...] = exc_types or (BaseException,)
        self._match = match

    def matches(self, value: object, /) -> bool:
        """Return whether `value` is an instance of `exc_types` matching `match`."""
        if not isinstance(value, self._exc_types):
            return False

        if self._match is None:
            return True

        return bool(re.search(self._match, str(value)))

    def __repr__(self) -> str:
        types = ", ".join(t.__name__ for t in self._exc_types)
        return f"IsException({types}, match={self._match!r})"


class Args(Matcher):
    """Shared constructor for :class:`And`, :class:`Or`, :class:`Either`, and :class:`Neither`.

    Each argument may be a matcher or a plain object. Plain objects are
    compared with ``==``, so ``Or(1, 2)`` matches ``1``, including the
    reflected comparison ``1 == Or(1, 2)``. ``1 | Equals(2)`` builds that
    :class:`Or`.

    Args:
        *args: Values or matchers combined by the subclass.

    Examples:
        >>> from dmock import Equals, Or
        >>> 1 == Or(1, 2)
        True
        >>> (1 | Equals(2)) == 2
        True
    """

    def __init__(self, /, *args: object) -> None:
        self._args = args

    def __repr__(self) -> str:
        return "{}({})".format(type(self).__name__, ", ".join(map(repr, self._args)))


class And(Args):
    """Matches when every argument matches the value.

    ``left & right`` builds an :class:`And`. A non-matcher operand is wrapped
    in :class:`Equals`.

    Args:
        *args: Values or matchers that must all match. Plain objects are
            compared with ``==``.

    Examples:
        >>> from dmock import DeclarativeMock
        >>> from dmock import And, GreaterThan, LessThan
        >>> class Service:
        ...     def fetch(self, key: int) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("fetch", And(GreaterThan(0), LessThan(10))).returns("ok")
        Expectation(fetch(And(GreaterThan(0), LessThan(10))))
        >>> mock.fetch(5)
        'ok'
    """

    def matches(self, value: object, /) -> bool:
        """Return whether every argument matches `value`."""
        return bool(all(a == value for a in self._args))


class Or(Args):
    """Matches when any argument matches the value.

    ``left | right`` builds an :class:`Or`. A non-matcher operand is wrapped
    in :class:`Equals`.

    Args:
        *args: Values or matchers of which at least one must match. Plain objects are
            compared with ``==``.

    Examples:
        >>> from dmock import DeclarativeMock
        >>> from dmock import Or
        >>> class Service:
        ...     def fetch(self, key: str) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("fetch", Or("a", "b")).returns("ok")
        Expectation(fetch(Or('a', 'b')))
        >>> mock.fetch("b")
        'ok'
    """

    def matches(self, value: object, /) -> bool:
        """Return whether any argument matches `value`."""
        return bool(any(a == value for a in self._args))


class Either(Args):
    """Matches when exactly one argument matches the value.

    ``left ^ right`` builds an :class:`Either`. A non-matcher operand is wrapped
    in :class:`Equals`.

    Args:
        *args: Values or matchers of which exactly one must match. Plain objects
            are compared with ``==``.

    Examples:
        >>> from dmock import DeclarativeMock, Either, Contains, StartsWith
        >>> exp = Either(StartsWith("a"), Contains("b"))
        >>> exp == "ac"
        True
        >>> exp == "bc"
        True
        >>> exp == "ab"
        False
        >>> exp == "cd"
        False
        >>> class Service:
        ...     def fetch(self, key: str) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("fetch", exp).returns("ok")
        Expectation(fetch(Either(StartsWith('a'), Contains('b'))))
        >>> mock.fetch("a")
        'ok'
    """

    def matches(self, value: object, /) -> bool:
        """Return whether exactly one argument matches `value`."""
        it = (a == value for a in self._args)
        return bool(any(it) and not any(it))


class Neither(Args):
    """Matches when no argument matches the value.

    Equivalent to ``~Or(*args)`` (negating an :class:`Or` matcher).

    Args:
        *args: Values or matchers of which none must match. Plain objects are
            compared with ``==``.

    Examples:
        >>> from dmock import DeclarativeMock, Contains, Neither, StartsWith
        >>> exp = Neither(StartsWith("a"), Contains("b"))
        >>> exp == "ac"
        False
        >>> exp == "bc"
        False
        >>> exp == "ab"
        False
        >>> exp == "cd"
        True
        >>> class Service:
        ...     def fetch(self, key: str) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> mock.expect("fetch", exp).returns("ok")
        Expectation(fetch(Neither(StartsWith('a'), Contains('b'))))
        >>> mock.fetch("c")
        'ok'
    """

    def matches(self, value: object, /) -> bool:
        """Return whether no argument matches `value`."""
        return bool(not any(a == value for a in self._args))


class When(Matcher):
    """Guarded matcher: matches when `condition` matches and then `expected` matches.

    Short-circuits when `condition` does not match, so `expected` is not
    evaluated. Useful inside :class:`Or` or with :class:`Transform` to guard
    type-specific checks.

    Args:
        condition: Guard value or :class:`Matcher` checked first.
        expected: Value or :class:`Matcher` checked only if `condition` matches.

    Examples:
        >>> from dmock import (
        ...     DeclarativeMock,
        ...     GreaterThan,
        ...     InstanceOf,
        ...     Or,
        ...     Transform,
        ...     When,
        ... )
        >>> matcher = Or(
        ...     When(InstanceOf(str), Transform(str.lower, "ok")),
        ...     When(InstanceOf(int), GreaterThan(0)),
        ... )
        >>> matcher == "OK"
        True
        >>> matcher == 5
        True
        >>> matcher == -1
        False
        >>> class Service:
        ...     def handle(self, value: str | int) -> str: ...
        >>> mock = DeclarativeMock(Service)
        >>> _ = mock.expect("handle", matcher).returns("accepted")
        >>> mock.handle("OK")
        'accepted'
    """

    def __init__(self, condition: object, expected: object, /) -> None:
        self._condition = condition
        self._expected = expected

    def matches(self, value: object, /) -> bool:
        """Return whether `condition` and `expected` both match `value`."""
        return bool(self._condition == value) and bool(self._expected == value)

    def __repr__(self) -> str:
        return f"When({self._condition!r}, {self._expected!r})"
