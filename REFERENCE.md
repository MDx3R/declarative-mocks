# REFERENCE - DSL surface (declarative-mocks)

Catalog of the **public** DSL (everything is exported from `dmock`):

- **Core**: `DeclarativeMock`, `DeclarativeSpy`, `Expectation`, `Observation`, `dmock`, `dspy`, `in_order`
- **Checks**: `Check`, `CheckAnd`, `CheckNot`, `CheckOr`
- **Matchers**: `Matcher`, `ANY_ARGS`, `ANY_KWARGS`, and every matcher in the table below
- **Exceptions**: `DeclarativeMockError`, `UnexpectedCallError`, `UnexpectedObservationError`, `UnsatisfiedExpectationError`, `UnsatisfiedObservationError`, `ConfigurationError`

## Main types

### `DeclarativeMock(spec, /, **kwargs)` and `dmock(spec, /, **kwargs)`

Constructs a whitelist mock that wraps `unittest.mock.Mock(spec=spec, **kwargs)` internally (composition, not inheritance). `spec` is positional-only; additional keyword arguments are forwarded to `unittest.mock.Mock`. `dmock(spec)` is a convenience factory equivalent to `DeclarativeMock(spec)`.

Every spec method call must be preceded by a matching `expect()` registration; calls without one raise `UnexpectedCallError`. Unhooked custom dunder methods delegate to the internal Mock (`__repr__` and unhooked `__str__` format the mock itself); see [Protocol dunders and `isinstance`](#protocol-dunders-and-isinstance) for `with`/`async with`, `for`/`async for`, `__call__`, `__str__`, and `isinstance` behavior.

Async methods on the spec are detected automatically: `expect()` and all outcomes (`returns`, `raises`, `runs`, quantifiers) work identically for async methods. The caller must `await` the call. The installed wrapper is a nested `async def`, so `inspect.iscoroutinefunction(mock.async_method)` is true on every supported Python (3.11-3.15).

The names `expect`, `unexpect`, `property`, and `verify` are reserved for the DSL. Attempting to register or unregister an expectation or property for any of them raises `ConfigurationError` (the real attribute would otherwise be shadowed by the DSL method).

**Usage sketch:**

```python
from dmock import DeclarativeMock

mock = DeclarativeMock(MyService)
mock.expect("process_order", 123).returns("processed")
result = mock.process_order(123)  # "processed"
mock.verify()
```

### `DeclarativeSpy(obj, /, *, strict=False)` and `dspy(obj, /, *, strict=False)`

Constructs a pass-through spy wrapping a live object instance `obj` (positional-only). Passing a class/type raises `ConfigurationError`. `dspy(obj, strict=strict)` is a convenience factory equivalent to `DeclarativeSpy(obj, strict=strict)`.

By default (`strict=False`), unhooked attributes and methods delegate directly to `obj`. With `strict=True`, accessing an unhooked callable attribute or calling an unhooked `__call__` raises `UnexpectedCallError`, while non-callable data and other dunder attributes still delegate. Methods registered via `observe()` still execute on `obj` (sync or async), while their arguments, call counts, ordering, and return values or raised exceptions are checked against the declared observations. Calling a hooked method with arguments that match no non-exhausted observation raises `UnexpectedCallError`. See [Protocol dunders and `isinstance`](#protocol-dunders-and-isinstance) for context managers, iterables/iterators, callables, and `isinstance` forwarding.

The names `observe`, `unobserve`, and `verify` are reserved for the DSL. Attempting to register or unregister an observation for any of them raises `ConfigurationError`.

**Usage sketch:**

```python
from dmock import DeclarativeSpy

spy = DeclarativeSpy(MyService())
spy.observe(MyService.process_order, 123).returns("processed").once()
result = spy.process_order(123)  # executes real method, checks return == "processed"
spy.verify()
```

## Protocol dunders and `isinstance`

`DeclarativeMock` and `DeclarativeSpy` dynamically bind only the protocol dunders present on the spec / wrapped object and forward `__class__`, so `isinstance(mock, Spec)`, `isinstance(spy, type(obj))`, `callable(...)`, and standard ABC checks (`AbstractContextManager`, `AbstractAsyncContextManager`, `Iterable`, `Iterator`, `AsyncIterable`, `AsyncIterator`, `Callable`) match the target faithfully.

| Protocol                       | Dunders                                          | `DeclarativeMock` (unhooked)                                          | `DeclarativeMock` (`DefaultOutcome`)          | `DeclarativeSpy` (unhooked)                                   |
| ------------------------------ | ------------------------------------------------ | --------------------------------------------------------------------- | --------------------------------------------- | ------------------------------------------------------------- |
| Context manager (sync / async) | `__enter__`/`__exit__`, `__aenter__`/`__aexit__` | Passthrough (`self` / `None`)                                         | `self` / `None`                               | Delegates to `obj` (keeps `spy` if `obj` returns itself)      |
| Iterable (sync / async)        | `__iter__`, `__aiter__`                          | `UnexpectedCallError` (or `self` if `__next__`/`__anext__` is hooked) | `self` if next hooked, else empty iterator    | Delegates to `obj` (keeps `spy` if `obj` returns itself)      |
| Iterator (sync / async)        | `__next__`, `__anext__`                          | `UnexpectedCallError`                                                 | Raises `StopIteration` / `StopAsyncIteration` | Delegates to `obj`                                            |
| Callable (sync / async)        | `__call__`                                       | `UnexpectedCallError`                                                 | Delegates to internal `Mock`                  | Delegates to `obj` (`UnexpectedCallError` when `strict=True`) |

Additionally, `str(mock)` returns `repr(mock)` when unhooked and dispatches through the expectation table when `"__str__"` is registered via `expect("__str__")`; `str(spy)` always delegates to the wrapped object's `__str__` (and verifies observations when `"__str__"` is registered via `observe("__str__")`). Registering a protocol or representation dunder (`__str__`, `__repr__`) via `mock.property(...)` raises `ConfigurationError` (use `expect()` instead).

**Examples:**

```python
from dmock import Anything, DeclarativeMock, DeclarativeSpy, in_order

# Zero-boilerplate async context manager passthrough on DeclarativeMock
uow = DeclarativeMock(AsyncUnitOfWork)
uow.expect(AsyncUnitOfWork.commit).returns(None).once()
async with uow as tx:
    await tx.commit()

# Explicit enter/exit expectations and exception suppression
uow = DeclarativeMock(SyncUnitOfWork)
entered = uow.expect(SyncUnitOfWork.__enter__).once()
exited = uow.expect(SyncUnitOfWork.__exit__, ValueError, Anything(), Anything()).returns(True).once()
in_order(entered, exited)
with uow:
    raise ValueError("handled")

# Callable mock & iterator mock
handler = DeclarativeMock(AsyncHandler)
handler.expect(AsyncHandler.__call__, 42).returns("ok").once()
assert await handler(42) == "ok"

stream = DeclarativeMock(SyncStream)
stream.expect(SyncStream.__next__).returns(1).returns(2).raises(StopIteration).times(3)
assert list(stream) == [1, 2]

# Spy on a live callable or context manager
spy = DeclarativeSpy(RealAsyncUoW())
spy.observe(RealAsyncUoW.__aenter__).once()
spy.observe(RealAsyncUoW.__aexit__, None, None, None).once()
async with spy as tx:
    assert tx is spy
```

## Expectations

### `mock.expect(name, /, *args, **kwargs)`

Registers an expectation for attribute `name`. `name` is a string or the unbound method or property from the spec class. Absence of `args`/`kwargs` after `name` means **no arguments** to the call, not a wildcard.

A string does not select argument or outcome types: `.returns` accepts `object` and `.runs` accepts `Callable[..., object]`. A method or property lets a type checker check `*args`/`**kwargs` and the chained `.returns` / `.runs` against that attribute. Async methods unwrap the coroutine result in that check. Runtime behavior is the same for both forms: only the attribute's presence on the spec is validated.

> **Note:** `@staticmethod` and `@classmethod` attributes do not bind `self` on class access, so use the string form (`mock.expect("method", ...)`) for them. When combining `ANY_KWARGS` with a method reference and explicit positional arguments, place `ANY_KWARGS` immediately after the method reference (`mock.expect(MyService.fetch, ANY_KWARGS, "a")`).

Raises `AttributeError` if `name` is not on the spec. Raises `ConfigurationError` if a callable or property has no usable name. Returns an `Expectation` for chaining outcomes and quantifiers.

**Examples:**

```python
mock.expect("process_order", 123).returns("processed")
mock.expect(MyService.process_order, 123).returns("processed")
mock.expect("process_order", order_id=123).returns("processed")
```

### `mock.unexpect(name=None, /)`

Removes all registered expectations for attribute `name` (a string or unbound method/callable from the spec class), or clears all expectations when `name` is omitted / `None` (keeping property stubs intact), and returns `self` for chaining. Useful when a shared test fixture registers default expectations that an individual test needs to clear or replace.

When `name` is provided, raises `AttributeError` if `name` is not on the spec, or `ConfigurationError` if `name` is a reserved DSL name, has a property stub registered, has no registered expectation, or cannot be resolved.

**Examples:**

```python
mock.unexpect(MyService.process_order).expect(MyService.process_order, 123).returns("override").once()
mock.unexpect()  # clears all expectations
```

### `… .returns(value, /, *, repeat=1)`

Declares a return value for the next matching call. Returns a single Python object; tuples are returned as tuples without unpacking. `repeat` appends that outcome once per count (default 1). `repeat` less than 1 raises `ConfigurationError`.

### `… .raises(exc, /, *, repeat=1)`

Declares that the next matching call raises `exc`. If `exc` is an exception type (not an instance), it is instantiated with no arguments before raising. `repeat` works as on `returns`.

### `… .runs(func, /, *, repeat=1)`

Calls `func(*args, **kwargs)` with the actual call arguments when this expectation matches. The return value of `func` becomes the result of the call. `repeat` works as on `returns`.

Chaining `runs` then `returns` schedules **two** outcomes for **two** successive calls, not a side effect plus a return on the same call.

On an async spec method, `func` may be sync or `async def`. The dispatcher awaits awaitable results.

### `… .expect(name, /, *args, **kwargs)`

Registers a follow-up expectation on the parent `DeclarativeMock` and automatically chains `.not_before(self)`, so the new expectation cannot match until `self` is satisfied. Returns the new `Expectation`.

## Observations (`DeclarativeSpy`)

### `spy.observe(name, /, *args, **kwargs)`

Registers an observation for callable attribute `name` on the wrapped object. `name` is a string or an unbound method/callable from the wrapped object's class. Absence of `args`/`kwargs` after `name` means **no arguments** to the call, not a wildcard.

A method lets a type checker check `*args`/`**kwargs` and `.returns` / `.raises` against that method. Async methods unwrap the coroutine result in that check.

> **Note:** As with `mock.expect(...)`, use the string form (`spy.observe("method", ...)`) for `@staticmethod` / `@classmethod` attributes, and place `ANY_KWARGS` immediately after a method reference (`spy.observe(MyService.fetch, ANY_KWARGS, "a")`).

Raises `AttributeError` if `name` is not on the wrapped object. Raises `ConfigurationError` if `name` is not callable or cannot be resolved. Returns an `Observation` for chaining checks and quantifiers.

### `spy.unobserve(name=None, /)`

Removes all registered observations for callable attribute `name` (a string or unbound method/callable from the wrapped object's class), or clears all observations when `name` is omitted / `None`, and returns `self` for chaining.

When `name` is provided, raises `AttributeError` if `name` is not on the wrapped object, or `ConfigurationError` if `name` is a reserved DSL name, is not callable, has no registered observation, or cannot be resolved.

**Examples:**

```python
spy.unobserve(MyService.process_order).observe(MyService.process_order, 123).returns("order-123").once()
spy.unobserve()  # clears all observations
```

### `… .returns(value, /, *, condition=None, repeat=1)`

Asserts that the real call returned (and did not raise) a value equal to `value` (`actual == value`). If `condition` is provided, calls `condition(actual)` after `value` matches and asserts it returns truthy. Raises `UnexpectedObservationError` if the real call raised, returned a different value, or `condition` returned falsy; otherwise returns the real value. `repeat` works as on `Expectation.returns`.

### `… .raises(exc, /, *, match=None, condition=None, repeat=1)`

Asserts that the real call raised `exc` (type checked via `isinstance`, or instance checked via matching type and `str(actual) == str(exc)`). If `match` is provided (a regex string or compiled pattern), checks `re.search(match, str(actual_exc))`. If `condition` is provided, calls `condition(actual_exc)` after `exc` and `match` succeed. Raises `UnexpectedObservationError` on mismatch; otherwise re-raises the real exception. `repeat` works as on `Expectation.raises`.

### `… .condition(func, /, *, repeat=1)`

Calls `func(result)` with the real return value or raised exception and asserts it returns truthy. Raises `UnexpectedObservationError` if falsy; otherwise returns the real value or re-raises the real exception. `repeat` works as on `Expectation.returns`.

### `… .observe(name, /, *args, **kwargs)`

Registers a follow-up observation on the parent `DeclarativeSpy` and automatically chains `.not_before(self)`, returning the new `Observation`.

## Checks

Composable predicate wrappers for `Observation` `condition` checks (under strict type checking, pass an explicit type argument when wrapping unannotated lambdas, e.g. `Check[str](lambda s: ...)`):

| Type / Operator                    | Role                                                       |
| ---------------------------------- | ---------------------------------------------------------- |
| `Check(*predicates)`               | True when every predicate returns truthy (AND semantics)   |
| `CheckNot(*predicates)` / `~check` | True when no predicate matches                             |
| `CheckAnd(*predicates)` / `a & b`  | True when all predicates match (supports plain callables)  |
| `CheckOr(*predicates)` / `a \| b`  | True when any predicate matches (supports plain callables) |

## Chaining multiple outcomes

Repeated `returns` / `raises` / `runs` on the same `expect` line define a **sequence** of responses to successive matching calls. Order is significant.

If you omit a quantifier, the count is exactly the number of chained outcomes (minimum 1). The last outcome repeats only when the quantifier allows more calls than outcomes (for example `.at_least(1)` or `.times(n)` with `n` greater than the sequence length).

**Example:**

```python
mock.expect("do_something").returns("ok", repeat=2).returns("fail")
```

## Quantifiers

**One** quantifier per `expect(...)` chain. It applies to the whole expectation, not to the last outcome. A second quantifier on the same chain raises `ConfigurationError`.

| Method               | Meaning                                              |
| -------------------- | ---------------------------------------------------- |
| `once()`             | Exactly one matching call                            |
| `twice()`            | Exactly two                                          |
| `times(n, /)`        | Exactly `n`                                          |
| `at_least(n, /)`     | Minimum `n`, no upper bound                          |
| `at_most(n, /)`      | Between 0 and `n` inclusive                          |
| `between(lo, hi, /)` | Inclusive range                                      |
| `never()`            | Must not match; any matching call raises immediately |

If no quantifier is set, the expectation defaults to `ExactlyN(max(1, len(outcomes)))`.

**Example:**

```python
mock.expect("do_something").returns("ok").times(3)
```

### `… .maybe()`

Not a quantifier. Marks the expectation optional: zero calls still pass `verify()` and count as satisfied for `not_before`. May be combined with a quantifier (`.once().maybe()`).

## Matchers (argument predicates)

Matchers exist to make test expectations **readable and expressive**. Overlapping forms (such as `When` vs `And`, `Contains` vs `Includes`, `NoItems` vs `~AnyItems`, or `Neither` vs `~Or`) are intentional — pick whichever communicates the test's intent most clearly.

Every matcher reads left-to-right from the actual argument: **`value` → `Matcher(expected)`** — e.g. `LessThan(5)` checks `value < 5`, `In(items)` checks `value in items`, `Contains(x)` checks `x in value`, and `StartsWith("a")` checks `value.startswith("a")`.

| Matcher                                          | Role                                                                                                       |
| ------------------------------------------------ | ---------------------------------------------------------------------------------------------------------- |
| `Anything()` / `Anything`                        | Matches any single value where placed                                                                      |
| `Nothing` / `Never`                              | Matches no value                                                                                           |
| `InstanceOf(type)` / `AnythingOfType(type)`      | Instance of `type`. `exact=True` requires that exact type.                                                 |
| `Equals(expected)`                               | Value equals `expected`                                                                                    |
| `Not(expected)`                                  | Value is not equal to `expected`; `~matcher` wraps a matcher                                               |
| `Maybe(expected)`                                | `None` or a value equal to `expected`                                                                      |
| `Is(expected)`                                   | Value is the same object as `expected`                                                                     |
| `MatchedBy(predicate)`                           | Custom predicate on the value                                                                              |
| `Transform(fn, expected)`                        | Applies `fn` to the value and matches the result against `expected`                                        |
| `Map(fn)`                                        | Composable transformation pipeline (`.then(fn)` / `>>`) finished with `.matches(expected)`                 |
| `Capture(matcher=Anything)`                      | Matches `matcher` and records matched values (`.value`, `.values`)                                         |
| `TRUTHY` / `FALSY`                               | Truthy or falsy value                                                                                      |
| `IS_CALLABLE`                                    | Callable value (`callable(value)`)                                                                         |
| `NAIVE_DATETIME` / `AWARE_DATETIME`              | Naive or timezone-aware `datetime`                                                                         |
| `Empty()`                                        | Sized value with length zero                                                                               |
| `HasLen(expected)`                               | Length equals `expected`. `expected` may be a matcher                                                      |
| `In(container)`                                  | Value is a member of `container`                                                                           |
| `Contains(item)`                                 | Container holds `item`                                                                                     |
| `Includes(*items)`                               | Container holds every item                                                                                 |
| `AllItems(expected)`                             | Collection where every item matches `expected`                                                             |
| `AnyItems(expected)`                             | Collection where at least one item matches `expected`                                                      |
| `OneItem(expected)`                              | Collection where exactly one item matches `expected`                                                       |
| `NoItems(expected)`                              | Collection where no item matches `expected`                                                                |
| `CollectionOf(expected)`                         | Same sequence, set, or mapping kind                                                                        |
| `SequenceOf(expected)`                           | Same sequence elements, in order                                                                           |
| `PartialSequence(expected, *, contiguous=False)` | Sequence containing `expected` items in order (or consecutively when `contiguous=True`)                    |
| `SetOf(expected)`                                | Same set elements                                                                                          |
| `PartialSet(expected)`                           | Set containing every item in `expected` (extra items ignored)                                              |
| `SubsetOf(expected)`                             | Set whose every element is allowed by `expected`                                                           |
| `MappingOf(expected)`                            | Same mapping pairs                                                                                         |
| `AnyOrder(items)`                                | Same items in any order, each paired with a distinct element                                               |
| `PartialMapping(expected)`                       | Mapping contains the given pairs.                                                                          |
| `JsonOf(expected)`                               | JSON string/bytes whose decoded value equals `expected`                                                    |
| `PartialJson(expected)`                          | JSON string/bytes partially matching `expected` (`PartialMapping` / `Includes` / `Equals`)                 |
| `IsJson()`                                       | Any valid JSON string, bytes, or bytearray                                                                 |
| `Namespace(**expected)`                          | Slots and instance attributes are exactly these.                                                           |
| `PartialNamespace(**expected)`                   | Slots and instance attributes contain these. Extra ones are ignored.                                       |
| `HasAttrs(*names)`                               | Object has every named attribute                                                                           |
| `Attrs(**expected)`                              | Object attributes equal the given values via `getattr` (extra attributes are ignored)                      |
| `Range(left, right)`                             | Value is strictly inside the interval                                                                      |
| `LessThan` / `GreaterThan`                       | Strict ordering                                                                                            |
| `LessEquals` / `GreaterEquals`                   | Inclusive ordering                                                                                         |
| `Approx(expected)`                               | Number close to `expected` (`math.isclose`)                                                                |
| `IsNow()`                                        | Datetime within `tolerance` of the current time                                                            |
| `IsIsoDatetime()`                                | Valid ISO-8601 datetime string (`datetime.fromisoformat`)                                                  |
| `IsUUID()`                                       | UUID or UUID string. `version` limits the accepted version                                                 |
| `IsDataclass()`                                  | Dataclass instance. `instance=False` matches a class or an instance                                        |
| `IsException(*exc_types, match=None)`            | Exception instance of any `exc_types` (default `BaseException`), optionally matching `str(value)` by regex |
| `StartsWith` / `EndsWith`                        | String prefix or suffix                                                                                    |
| `Regex` / `RegexMatch`                           | `re.match` from the start of a string                                                                      |
| `RegexSearch`                                    | `re.search` anywhere in a string                                                                           |
| `RegexFullmatch`                                 | `re.fullmatch` against the whole string                                                                    |
| `And` / `Or` / `Either` / `Neither` / `Args`     | Every argument matches (`&`), any argument matches (`\|`), exactly one matches (`^`), or none match        |
| `When(condition, expected)`                      | Guarded matcher: checks `expected` only when `condition` matches (short-circuits otherwise)                |
| `ANY_ARGS, ANY_KWARGS`                           | Wildcard matchers for any number of positional and keyword arguments                                       |

`Matcher` is a public protocol with a single `matches(value) -> bool` method. Implement it to add a custom matcher; built-in matchers already satisfy it. `ANY_ARGS` and `ANY_KWARGS` are sentinels, not `Matcher`s. Combining `ANY_ARGS` with explicit positional arguments or `ANY_KWARGS` with explicit keyword arguments raises `ConfigurationError` (use `Anything()` for individual positions or keywords).

**Examples:**

```python
mock.expect("process_order", Anything()).returns("processed").at_least(1)
```

Variadic calls (any `*args` / `**kwargs` shape):

```python
from dmock import ANY_ARGS, ANY_KWARGS

mock.expect("process_order", ANY_ARGS, ANY_KWARGS).returns("processed").at_least(1)
```

## Property stubs

### `mock.property(name, value, /)`

Registers a stub attribute `name` that returns `value` directly on attribute access. No call is needed (no `()`). `name` is a string or the property object from the spec class. A property object checks `value` against the property type; a string does not.

Raises `AttributeError` if `name` is not on the spec. Raises `ConfigurationError` if `name` is already registered via `expect()` (and `expect()` raises `ConfigurationError` if the name is already registered as a property stub), or if a property object has no getter name.

Property stubs have no quantifiers and are not tracked by `verify()`.

**Example:**

```python
from dmock import DeclarativeMock

mock = DeclarativeMock(MyService)
mock.property("value", 123)
mock.property(MyService.value, 123)
val = mock.value  # no call needed
assert val == 123
```

## Global call ordering

### `… .not_before(*expectations)`

Declares that this expectation must not be consumed until every listed expectation is satisfied (its quantifier constraint is met, including `maybe()` when never called). Returns `Self` for chaining.

Raises `ConfigurationError` if adding the dependency would create a cycle.

**Example - explicit prerequisite:**

```python
from dmock import DeclarativeMock

mock = DeclarativeMock(MyService)
init = mock.expect("do_something").returns("init").once()
work = mock.expect("process_order", 1).returns("done").not_before(init)

mock.do_something()       # satisfies init
mock.process_order(1)     # now allowed
```

### `in_order(*expectations)`

Top-level function that chains expectations so each one requires the previous to be satisfied first. Equivalent to calling `.not_before(prev)` on each expectation except the first. Zero or one argument is a no-op.

```python
from dmock import DeclarativeMock, in_order

mock = DeclarativeMock(MyService)
a = mock.expect("do_something").returns("a").once()
b = mock.expect("process_order", 1).returns("b").once()
c = mock.expect("greet", "world").returns("c").once()
in_order(a, b, c)

mock.do_something()
mock.process_order(1)
mock.greet("world")
mock.verify()
```

Calling expectations out of order raises `UnexpectedCallError`.

## Assertions

### `mock.verify()` / `spy.verify()`

Final verification: all registered expectations or observations must be satisfied according to their quantifiers. `mock.verify()` raises `UnsatisfiedExpectationError` and `spy.verify()` raises `UnsatisfiedObservationError`, each with a message listing every unmet item as `Expectation(...) - expected <constraint>, got <n>` or `Observation(...) - expected <constraint>, got <n>`. Items marked `.maybe()` that were never called do not contribute to failures. When any calls were dispatched, the message also includes a call history.

Under pytest this check runs when the test finishes for both mocks and spies. An unmet expectation or observation fails the test. An exception the test already raised is left in place. Mocks and spies created while fixtures finalize are checked after teardown and do not leak into the next test. Calling `verify()` yourself still works. Other runners do not do this.

## Errors

| Exception                     | When raised                                                                                                                                                                                                                        |
| ----------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `DeclarativeMockError`        | Base type for all public errors below                                                                                                                                                                                              |
| `UnexpectedCallError`         | A method is called without a matching registered interaction, or a `never()` interaction matches, or all matching interactions are exhausted                                                                                       |
| `UnexpectedObservationError`  | `DeclarativeSpy` real call violates a `.returns()`, `.raises()`, or `.condition()` observation check                                                                                                                               |
| `UnsatisfiedExpectationError` | `DeclarativeMock.verify()` finds one or more expectations not satisfied                                                                                                                                                            |
| `UnsatisfiedObservationError` | `DeclarativeSpy.verify()` finds one or more observations not satisfied                                                                                                                                                             |
| `ConfigurationError`          | Invalid setup: conflicting quantifiers, reserved DSL names, `expect`/`property` clash, cycles in `not_before`, `repeat < 1`, non-instance/non-callable on spy, `ANY_ARGS`/`ANY_KWARGS` mixed with explicit positional/keyword args |

`UnexpectedCallError` for a dispatched call includes the actual `args`/`kwargs`, then a **Candidates** list of registered expectations for that name with a reason for each: `args mismatch`, `exhausted (n/max calls)`, or `blocked by <method> (expected …, got …)`. Out-of-order calls use the `blocked by` form. Messages also include a **Call history** of prior (and the failing) dispatches. Matching and ordering rules are unchanged; only the text is richer. The public type to catch is `UnexpectedCallError`; the raised instance is a more specific subclass so the traceback names the case (unregistered, no match, blocked, exceeded). Those subclasses are not part of the public DSL.

`UnsatisfiedExpectationError` lists each unmet expectation as `Expectation(...) - expected <constraint>, got <n>`, where `<constraint>` is the quantifier description (`exactly 2 call(s)`, `at least 3 call(s)`, `between 1 and 4 call(s)`, `never`).

---

For behavioral rules (ordering, edge cases, errors), see [SPEC.md](SPEC.md).
