# SPEC - behavioral specification (declarative-mocks)

This document describes **what** the library must do from a tester's perspective. It does not prescribe internal implementation.

## Purpose

The library provides a **declarative** layer over `unittest.mock` (typically `Mock` with `spec=…`) and live objects (`DeclarativeSpy`) so tests can express **ordered expectations and observations**, **return values**, **exceptions**, **side effects**, **result checks**, and **call-count constraints** in a fluent API.

## Core principles

1. **Order matters (per-name)** - interactions (expectations or observations) for the same attribute name are consumed in the order they were registered. Interactions for different method names are independent and may be called in any order unless linked with `not_before` / `in_order` or chained `.expect()` / `.observe()`.
2. **Whitelist proxy (`DeclarativeMock`)** - any call to a spec method without a prior `expect()` registration raises `UnexpectedCallError`. The mock is strict by default; regular methods do not fall through to `unittest.mock` defaults. Exception: unhooked custom dunder methods delegate to the internal Mock (`__repr__` and unhooked `__str__` format the mock itself), and unhooked context manager protocols (`__enter__`/`__exit__`, `__aenter__`/`__aexit__`) pass through (returning `self` on enter and `None` on exit). Registered dunders are dispatched through the expectation table before dunder fallthrough. The DSL names `expect`, `unexpect`, `property`, and `verify` are reserved on `DeclarativeMock`; attempting to register or unregister an expectation or property for any of them raises `ConfigurationError`.
3. **Pass-through spy (`DeclarativeSpy`)** - wraps a live object instance (passing a class/type raises `ConfigurationError`). By default (`strict=False`), unhooked attributes and methods delegate directly to the wrapped object; when `strict=True`, accessing an unhooked callable attribute or calling an unhooked `__call__` raises `UnexpectedCallError`, while non-callable data and other dunder attributes still delegate. Methods registered via `observe()` still execute on the real object, while their arguments, ordering, call counts, and return values or raised exceptions are checked against the declared observations. A call to a hooked method whose arguments match no non-exhausted observation raises `UnexpectedCallError`. The DSL names `observe`, `unobserve`, and `verify` are reserved on `DeclarativeSpy`; attempting to register or unregister an observation for any of them raises `ConfigurationError`.
4. **Explicit beats implicit** - an expectation or observation without arguments means "called with no arguments", not "any arguments". To accept arbitrary values, matchers such as `Anything` / `Anything()`, or variadic wildcards `ANY_ARGS` / `ANY_KWARGS`, must be used explicitly.
5. **Positional vs keyword** - matching distinguishes positional-only, keyword-only, and mixed call shapes as in Python: the same value passed positionally vs by keyword is not interchangeable unless the DSL explicitly allows it.
6. **Sync and async** - async methods on the spec or wrapped object are detected automatically. The installed wrapper is a nested `async def`, so `inspect.iscoroutinefunction` is true on every supported Python. The same DSL (`returns`, `raises`, `runs`, `condition`, quantifiers) applies to both sync and async methods. On `DeclarativeMock`, `runs()` accepts a sync callable or an `async def`; when the spec method is async, an awaitable result is awaited.

## Expectation and observation registration

- `expect(name, …)` registers an expectation for an attribute on `DeclarativeMock`. `name` is a string or the unbound method or property from the spec class (`Service.fetch`). A string does not select argument or outcome types. A method or property lets a type checker check the expected arguments and the chained outcomes against that attribute. At runtime both forms only check that the attribute exists on the spec.
- `unexpect(name=None)` removes all registered expectations for `name` (or clears all expectations when `name` is omitted / `None`, keeping property stubs intact) on `DeclarativeMock` and returns `self` for chaining. When `name` is provided, raises `AttributeError` if `name` is not on the spec, or `ConfigurationError` if `name` is a reserved DSL name, has a property stub registered, or has no registered expectation.
- `observe(name, …)` registers an observation for a callable attribute on `DeclarativeSpy`. `name` is a string or an unbound method/callable from the wrapped object's class. Registering an observation for a non-callable attribute raises `ConfigurationError`.
- `unobserve(name=None)` removes all registered observations for `name` (or clears all observations when `name` is omitted / `None`) on `DeclarativeSpy` and returns `self` for chaining. When `name` is provided, raises `AttributeError` if `name` is not on the wrapped object, or `ConfigurationError` if `name` is a reserved DSL name, is not callable, or has no registered observation.
- Chaining `.expect(name, …)` on an `Expectation` or `.observe(name, …)` on an `Observation` registers a follow-up interaction on the parent mock/spy and automatically applies `.not_before(self)`.
- Arguments after the name describe **expected** call arguments (positional and keyword), possibly using matchers.
- Multiple `returns(…)`, `raises(…)`, `runs(…)`, or `condition(…)` on one interaction define a **sequence** of outcomes/checks for successive matching calls. Order of chained outcomes matters. On `DeclarativeMock`, `.runs(fn).returns(value)` is two calls, not a side effect plus a return on the same call. Each of those methods takes a keyword-only `repeat` (default 1). `repeat=n` appends that same outcome `n` times, which is the same sequence as chaining the call `n` times. `repeat` less than 1 raises `ConfigurationError`.

## Quantifiers and call counts

There is **one** quantifier per `expect(...)` chain. It constrains how many times that whole expectation may match, not an individual `.returns()` / `.runs()` / `.raises()`. A second quantifier on the same chain raises `ConfigurationError` at configuration time.

- **Implicit** - if not specified, the count is exactly the number of chained outcomes (minimum 1). A lone `.runs(fn)` is therefore one call; a second match is unexpected.
- **once(), twice(), times(n)** - exact counts.
- **at_least(n), at_most(n), between(min, max)** - bounds. `at_most(n)` allows zero calls.
- **never()** - matching this expectation must not occur; any matching call raises `UnexpectedCallError` immediately.

When the quantifier allows more calls than there are outcomes, the **last** outcome repeats.

`maybe()` is not a quantifier. It marks the expectation optional: zero calls still pass `verify()` (and count as satisfied for `not_before`). It may be combined with a quantifier (e.g. `.once().maybe()`).

## Outcomes

### Mock outcomes (`Expectation`)

- **returns(value, \*, repeat=1)** - return a single Python value for a matching call. Tuples are returned as tuples; no unpacking is performed. `repeat` appends this outcome that many times.
- **raises(exc, \*, repeat=1)** - raise an exception instance or type. If a type is passed, it is instantiated with no arguments before raising. `repeat` appends this outcome that many times.
- **runs(func, \*, repeat=1)** - call `func(*args, **kwargs)` with the actual call arguments; the return value of `func` becomes the call result. `repeat` appends this outcome that many times.
- **No explicit outcome** - delegates to the internal `unittest.mock.Mock` child (returns a `Mock` object).

### Spy observation checks (`Observation`)

`DeclarativeSpy` executes the real method first, then checks the observed return value or raised exception against the next slot:

- **returns(value, \*, condition=None, repeat=1)** - asserts that the real call returned (and did not raise) a value equal to `value` (`actual == value`) and, if `condition` is given, that `condition(actual)` returns truthy. Raises `UnexpectedObservationError` on mismatch; otherwise returns the real value.
- **raises(exc, \*, match=None, condition=None, repeat=1)** - asserts that the real call raised `exc` (checked with `isinstance` for a type, or matching type and `str(actual) == str(exc)` for an instance), optionally matches `str(actual)` against regex `match` via `re.search`, and if `condition` is given asserts `condition(actual)` returns truthy. Raises `UnexpectedObservationError` on mismatch; otherwise re-raises the original exception.
- **condition(func, \*, repeat=1)** - calls `func(result)` with the real return value or raised exception and asserts it returns truthy. Raises `UnexpectedObservationError` if falsy; otherwise returns the real value or re-raises the original exception.
- **No explicit check** - records the call and counts toward the quantifier without checking the return value or exception.

## Protocol dunders and `isinstance`

Both `DeclarativeMock` and `DeclarativeSpy` expose only the Python protocol dunders declared by the `spec` or wrapped object:

- **Context managers:** `__enter__`/`__exit__` and `__aenter__`/`__aexit__` (bound only when both entry and exit methods exist on the target).
- **Iterables & iterators:** `__iter__`, `__next__`, `__aiter__`, `__anext__`.
- **Callables:** sync or `async def` `__call__` (detected without false positives from `type.__call__`).

Both proxies forward `__class__` to the underlying spec / wrapped object's class, so `isinstance(mock, Spec)`, `isinstance(spy, type(obj))`, `callable(...)`, and ABC checks (`AbstractContextManager`, `AbstractAsyncContextManager`, `Iterable`, `Iterator`, `AsyncIterable`, `AsyncIterator`, `Callable`) match the target faithfully while `isinstance(mock, DeclarativeMock)` / `isinstance(spy, DeclarativeSpy)` remain true.

### `DeclarativeMock` protocol behavior

- **Context managers (`with` / `async with`):** unhooked `__enter__`/`__aenter__` returns `self` and unhooked `__exit__`/`__aexit__` returns `None` (zero-boilerplate passthrough). When registered via `expect()`, `DefaultOutcome` (no explicit `.returns()`/`.raises()`/`.runs()`) also returns `self` on enter and `None` on exit.
- **Iterables & iterators (`for` / `async for`, `next` / `anext`):** unhooked calls raise `UnexpectedCallError` (whitelist semantics), except unhooked `__iter__`/`__aiter__` returns `self` when `__next__`/`__anext__` is hooked so iteration drives the registered step expectations. With `DefaultOutcome`, `__iter__` returns `self` if `__next__` is hooked else an empty iterator; `__aiter__` returns `self` if `__anext__` is hooked else an empty async iterator; `__next__` raises `StopIteration`; `__anext__` raises `StopAsyncIteration`.
- **Callables (`mock(...)` / `await mock(...)`):** unhooked calls raise `UnexpectedCallError`. With `DefaultOutcome`, delegates to the internal `unittest.mock.Mock`.
- **String representation (`str(mock)`):** unhooked `str(mock)` returns `repr(mock)`. When `"__str__"` is registered via `expect("__str__")`, `str(mock)` dispatches through the expectation table.

### `DeclarativeSpy` protocol behavior

- Unhooked protocol dunders delegate directly to the wrapped object (including in `strict=True` mode, except unhooked `__call__` which raises `UnexpectedCallError` under `strict=True`).
- When `__enter__`, `__aenter__`, `__iter__`, or `__aiter__` on the wrapped object returns the wrapped object itself, the spy returns `self` instead so method calls inside `with`/`async with` or iteration steps remain observed by the spy. If a distinct resource or iterator is returned, it is returned as-is.
- Registered observations on any protocol dunder (`spy.observe(Cls.__aenter__)`, `spy.observe(Cls.__next__)`, `spy.observe("__call__", ...)`, etc.) execute the real dunder and verify arguments, ordering, call counts, and outcomes as with regular methods.
- `str(spy)` delegates to the wrapped object's `__str__` (pass-through when unhooked, and observed when `"__str__"` is registered via `observe("__str__")`), while `repr(spy)` always formats the spy itself.

## Property stubs

- `property(name, value)` registers a **stub attribute** that returns `value` directly when the attribute is accessed on the mock (no call required). `name` is a string or the property (or other spec attribute) object. A property object lets a type checker check `value` against the property's type. A string leaves `value` unchecked.
- Same spec-validation as `expect()`: raises `AttributeError` if `name` is not on the spec.
- Property stubs have no quantifier tracking and are always considered satisfied; `verify()` ignores them.
- Registering a property stub for a name that already has an `expect()` registration (or vice versa), or for a protocol / representation dunder (`__enter__`, `__exit__`, `__aenter__`, `__aexit__`, `__iter__`, `__next__`, `__aiter__`, `__anext__`, `__call__`, `__str__`, `__repr__`), raises `ConfigurationError` immediately at configuration time.

## Verification

- **verify()** performs a final pass: all registered interactions must be satisfied (call counts as specified). `DeclarativeMock.verify()` raises `UnsatisfiedExpectationError` and `DeclarativeSpy.verify()` raises `UnsatisfiedObservationError`, listing every unsatisfied interaction with expected vs actual call counts. Diagnostic text does not change matching or dispatch rules.
- Under pytest, the installed plugin calls `verify()` on every mock and spy created during the test when the test call finishes. An unsatisfied expectation or observation fails that test. An exception the test already raised stays the failure. Mocks and spies created while fixtures are finalizing are verified afterward; that failure is reported on teardown and does not affect the next test. Other runners do not call `verify()` for you.

## Exhaustion

An expectation is **exhausted** when its quantifier allows no further calls. Further calls that would match an exhausted expectation skip it and look for the next matching non-exhausted expectation. If none exists, `UnexpectedCallError` is raised. The error lists registered candidates for that name and why each was rejected (`args mismatch`, `exhausted`, or `blocked by` a prerequisite). This listing is diagnostic only; it does not change which expectation is selected.

Until the quantifier is exhausted, leftover calls reuse the last outcome.

## Edge cases (must be defined and tested)

- No `expect` registered before a call to a regular method - raises `UnexpectedCallError` (whitelist semantics).
- Duplicate or conflicting quantifiers on the same expectation - raises `ConfigurationError` at configuration time.
- Combining `ANY_ARGS` with explicit positional arguments, or `ANY_KWARGS` with explicit keyword arguments - raises `ConfigurationError` at configuration time (use `Anything()` for individual positions or keywords).
- All expectations exhausted before `verify()` is called - may still pass if all were satisfied within their quantifier bounds.

## Global call ordering

`not_before` and `in_order` add a **dependency graph** between `Expectation` objects. A dependent expectation can only be dispatched once all its prerequisites are satisfied.

- **`exp.not_before(*prerequisites)`** - declares that `exp` must not be consumed until every listed prerequisite satisfies its own constraint (`is_satisfied()` returns `True`). If a prerequisite is not yet satisfied when `exp` would otherwise match, `UnexpectedCallError` is raised immediately (same as any other unexpected call). Cyclic dependencies (A requires B, B requires A) are rejected at configuration time with `ConfigurationError`.
- **`in_order(*expectations)`** - convenience function that links consecutive expectations pairwise: `expectations[i].not_before(expectations[i-1])` for each `i ≥ 1`. Zero or one argument is a no-op.

**Semantics of "satisfied" for dependency purposes** - identical to `verify()`: the expectation's quantifier constraint is met (`is_satisfied()` returns `True`). Specifically:

- A `maybe()` expectation that was never called is considered satisfied.
- A `never()` expectation that was never called is considered satisfied; one that was called (a violation) is not.

Dependencies are a **dispatch-time guard only** and do not add new criteria to `verify()`. Unsatisfied prerequisites at the end of the test are caught by `verify()` through the normal quantifier check, not through dependency tracking.

Cross-mock and cross-spy dependencies (prerequisites on a different `DeclarativeMock` or `DeclarativeSpy` instance) are supported.

## Non-goals

- No signature binding at runtime: `expect` and `observe` check that the attribute exists on the spec or object, not that the argument list matches the real signature. When `name` is a method or property object, type checkers check arguments and outcomes statically.
- No automatic `verify()` outside pytest. Other runners still need an explicit `verify()`.
- No patching of modules or `sys.modules` (spies wrap explicit object instances via `DeclarativeSpy`).
- Not thread-safe.
- Exact class names and internal algorithms.
