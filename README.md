![Checks](https://github.com/MDx3R/declarative-mocks/actions/workflows/ci.yml/badge.svg)
![PyPI](https://img.shields.io/pypi/v/declarative-mocks.svg)
![Python 3.11+](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13%20%7C%203.14%20%7C%203.15-blue.svg)
![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)

# declarative-mocks

**Declare mock behavior as ordered expectations**. Write readable and maintainable tests with explicit call patterns, return sequences, and side effects using **dmock**.

It is fully documented. Public methods and matchers ship with docstring examples, and pretty much everything about API and behavior is described in [REFERENCE.md](REFERENCE.md) and [SPEC.md](SPEC.md).

## Installation

```bash
pip install declarative-mocks
```

_dmock_ requires Python 3.11+.

## Usage

Normally you would set a return value, then check the object field by field and assert the call separately:

```python
from dataclasses import dataclass, field
from datetime import datetime
from unittest.mock import Mock

@dataclass
class User:
    id: int
    name: str
    email: str
    created_at: datetime = field(default_factory=datetime.now)

class Directory:
    def lookup(self, name: str) -> User: ...

service = Mock(spec=Directory)
service.lookup.return_value = User(id=1, name="Ada", email="ada@example.com")

user = service.lookup("ada")
assert user.id == 1
assert user.name == "Ada"
assert user.email == "ada@example.com"
assert abs((datetime.now() - user.created_at).total_seconds()) < 5
name = service.lookup.call_args.args[0]
assert isinstance(name, str)
assert name.startswith("a")
```

Here's an example of how **dmock** improves your tests:

```python
from dmock import DeclarativeMock, IsNow, StartsWith

service = DeclarativeMock(Directory)
service.expect(Directory.lookup, StartsWith("a")).returns(
    User(id=1, name="Ada", email="ada@example.com")
)

assert service.lookup("ada") == User(
    id=1,
    name="Ada",
    email="ada@example.com",
    created_at=IsNow(),
)

# verify is automatic with pytest
service.verify()
```

That's not all! **dmock** can do so much more than that, for example:

```python
from dmock import DeclarativeMock

# dmock(ApiClient) is a shorthand for DeclarativeMock(ApiClient)
api = DeclarativeMock(ApiClient)

# Use a method reference to help type checkers validate expected arguments
# and the values passed to .returns() and .runs()
api.expect(ApiClient.next_page).returns({"items": [1]}).returns({"items": [2]})
# Or use the string form to produce a lenient expectation without static type checking
api.expect("next_page").raises(TimeoutError)

assert api.next_page() == {"items": [1]}
assert api.next_page() == {"items": [2]}
# Third call raises TimeoutError

# Successive outcomes apply to the next matching call, in order:
# first .runs(), then .returns()
calc = DeclarativeMock(Calculator)
calc.expect("price", 100).runs(lambda x: x - 1).returns(99)
assert calc.price(100) == 99  # computed by the lambda
assert calc.price(100) == 99  # returned by .returns(99)
```

Same args follow registration order; different args or methods match in any order unless explicitly linked:

```python
from dmock import DeclarativeMock, in_order

api = DeclarativeMock(ApiClient)

# Each call matches the first non-exhausted expectation with matching args:
# same args are consumed in registration order, different args match in any order
api.expect("fetch", 1).returns("one")
api.expect("fetch", 2).returns("two")
api.expect("fetch", 1).returns("one x2")
assert api.fetch(2) == "two"
assert api.fetch(1) == "one"
assert api.fetch(1) == "one x2"

# Chain .expect(...) to require strict order (close cannot be called before connect)
api.expect("connect").returns(True).once().expect("close").returns(None).once()

# Or link expectations explicitly with in_order(...)
cache = DeclarativeMock(Cache)
fetched = api.expect("fetch", 10).returns("data").once()
cached = cache.expect("set", 10, "data").once()
in_order(fetched, cached)  # works across different mocks and spies
```

Argument matching is strictly explicit; positional, keyword, and wildcard shapes are distinct and must match how the call is made:

```python
from dmock import ANY_ARGS, ANY_KWARGS, Anything, DeclarativeMock

m = DeclarativeMock(Worker)
m.expect("run")  # matches only a call with no arguments
m.expect("run", Anything()).returns(0)  # matches any single positional argument
m.expect("run", job_id=123).returns("queued")  # matches only when passed by keyword
# ANY_ARGS / ANY_KWARGS skip all positional / keyword checks, including none;
# use Anything() to match a specific position or keyword
m.expect("run", ANY_ARGS, ANY_KWARGS).returns(0)
```

Only one quantifier per expectation is allowed, and `verify()` checks the counts:

```python
from dmock import DeclarativeMock

calc = DeclarativeMock(Calculator)
calc.expect("price", 100).returns(99).once()
assert calc.price(100) == 99

# repeat=2 queues "warmup" twice; because times(4) expects 4 calls,
# the last outcome ("ready") repeats for the remaining two calls
calc.expect("status").returns("warmup", repeat=2).returns("ready").times(4)
assert [calc.status() for _ in range(4)] == ["warmup", "warmup", "ready", "ready"]

calc.expect("price", 300).returns(99).between(1, 3)
assert calc.price(300) == 99

# Must not be called; any matching call raises UnexpectedCallError immediately
calc.expect("price", 400).never()
# Optional expectation: zero calls still pass verify()
calc.expect("price", 500).returns(0).maybe()
calc.verify()
```

Async methods and properties use the same DSL:

```python
from dmock import Anything, DeclarativeMock

mock = DeclarativeMock(MyService)

# Stub attribute access directly (no call needed, not tracked by verify())
mock.property(MyService.timeout, 30)
assert mock.timeout == 30

# Async methods are detected automatically and awaited as usual
mock.expect(MyService.aprocess_order, Anything()).returns("ok")
assert await mock.aprocess_order(1) == "ok"

# runs() accepts both regular functions and async def callables
mock.expect(MyService.aprocess_order, Anything()).runs(
    lambda order_id: f"sync-{order_id}"
)
assert await mock.aprocess_order(7) == "sync-7"

async def async_fn(order_id: int) -> str:
    return f"async-{order_id}"

mock.expect(MyService.aprocess_order, Anything()).runs(async_fn)
assert await mock.aprocess_order(9) == "async-9"
```

The matcher set is rich enough that even the most complicated call stays as **one declarative expectation**:

```python
from dmock import (
    AnyOrder,
    DeclarativeMock,
    GreaterThan,
    HasLen,
    IsUUID,
    PartialMapping,
    StartsWith,
)

bus = DeclarativeMock(EventBus)
bus.expect(
    "publish",
    topic=StartsWith("orders.events."),
    # PartialMapping checks only the listed keys and ignores any extra ones
    headers=PartialMapping(
        {
            "x-correlation-id": IsUUID(),
            "x-origin-service": "checkout-service",
        }
    ),
    payload=PartialMapping(
        {
            "order_id": GreaterThan(0),
            # Matchers compose with &, |, and ~
            "items": (
                HasLen(GreaterThan(0))
                & AnyOrder(
                    [
                        PartialMapping({"sku": "SKU-AAA", "qty": 1}),
                        PartialMapping({"sku": "SKU-BBB", "qty": 2}),
                    ]
                )
            ),
        }
    ),
).returns(True)

assert bus.publish(
    topic="orders.events.completed",
    headers={
        "x-correlation-id": "12345678-1234-4234-8234-123456789abc",
        "x-origin-service": "checkout-service",
        "x-extra": "ignored",
    },
    payload={
        "order_id": 884,
        "items": [
            {"sku": "SKU-BBB", "qty": 2, "note": "second"},
            {"sku": "SKU-AAA", "qty": 1},
        ],
        "currency": "USD",
    },
)
bus.verify()
```

**dmock** also supports pass-through spies using the same declarative DSL:

```python
from dmock import Check, DeclarativeSpy

class Store:
    def __init__(self) -> None:
        self.items: dict[str, str] = {}
        self.dirty = True

    def save(self, key: str, value: str) -> bool:
        self.items[key] = value
        self.dirty = False
        return True

    def fetch(self, key: str) -> str:
        return self.items[key]

store = Store()
# dspy(store) is a shorthand for DeclarativeSpy(store)
spy = DeclarativeSpy(store)

# Real methods still execute on store; unhooked attributes delegate directly
(
    spy.observe(Store.save, "a", "A")
    .returns(
        True,
        # Check verifies external state right after the real call returns
        condition=Check[bool](
            lambda _: store.items.get("a") == "A",
            lambda _: not store.dirty,
        ),
    )
    .once()
    # Chaining .observe(...) enforces call order, just like .expect(...)
    .observe(Store.fetch, "a")
    .returns("A")
    .once()
)

assert spy.save("a", "A") is True
assert spy.fetch("a") == "A"
spy.verify()
```

And scoped patching for modules, classes, and live instances via `with`:

```python
import math
from dmock import AnythingOfType, DeclarativePatch

# dpatch(target) is a shorthand for DeclarativePatch(target)
with DeclarativePatch(math) as patched:
    patched.expect(math.sqrt, AnythingOfType(int)).returns(99.0).once()
    assert math.sqrt(9) == 99.0

# Restored and verified automatically on exit
assert math.sqrt(9) == 3.0
```

**dmock** is built on `unittest.mock` and has zero runtime dependencies. Unregistered mock calls fail immediately. Nothing on live modules or instances is rewritten when mocking or spying. Scoped patches restore and verify automatically when leaving `with`.

Look up the dmock source code and tests yourself, it's full of examples!

## Limitations & non-goals

- **No signature binding at runtime.** `expect("method", …)` and `observe("method", …)` check that `method` exists on the spec or object, not that the argument list matches the real signature at runtime.
- **No automatic** `verify()` **outside pytest.** The pytest plugin checks every mock and spy when the test finishes (`DeclarativePatch` verifies on normal `with` exit). Other runners still need an explicit `verify()` for mocks and spies.
- **Not thread-safe.** Concurrent use of one mock, spy, or patch from multiple threads is out of scope.

## Roadmap

Planned and under consideration for 0.6.0+:

- **Partial mocking on spies** - `spy.mock("method", *args, **kwargs)` to override specific methods on a `DeclarativeSpy` without executing the real implementation.
- **Async observation checks** - `async def` predicates / `AsyncCheck` in `condition=` for `async def` methods on `DeclarativeSpy`.
- **Detailed argument mismatch diffs** - pinpoint which argument or nested matcher key failed inside `UnexpectedCallError` candidates.
- **Property observations on spies** - `spy.property(...)` to observe real property reads on `DeclarativeSpy`.
- **Context manager & generator shortcuts** - `with` / `async with` and `yield` already work by returning an explicit context manager or generator object from `.returns(...)` / `.runs(...)`, but have no dedicated DSL shortcuts yet.
- **Other test runners (low priority)** - unittest and similar runners do not verify mocks on teardown the way the pytest plugin does.

Other ideas belong in GitHub Issues.

## Development

```bash
poetry install
ruff check .
ruff format --check .
mypy src tests
pytest
coverage run -m pytest
coverage report
```

See **[CONTRIBUTING.md](CONTRIBUTING.md)** for setup, commits, and tests. Agents follow **[AGENTS.md](AGENTS.md)**.

## License

MIT
