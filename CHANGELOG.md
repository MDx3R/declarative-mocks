# Changelog

All notable changes to this project are documented in this file.

## [0.5.4] - 2026-12-28

- Add `DeclarativeMock.unexpect(name=None, /)` and `DeclarativeSpy.unobserve(name=None, /)` to remove registered expectations/observations for a specific attribute or clear all of them, returning `self` for chaining.

## [0.5.3] - 2026-12-27

- Add protocol dunder support (`__enter__`/`__exit__`, `__aenter__`/`__aexit__`, `__iter__`/`__next__`, `__aiter__`/`__anext__`, sync and async `__call__`) and `__class__` forwarding (`isinstance`, `callable`, and standard ABC fidelity) to `DeclarativeMock` and `DeclarativeSpy`, and dispatch hooked custom dunders in `DeclarativeMock.__getattr__` before dunder fallthrough.
- Add `Either` (matches when exactly one argument matches; also via `^`) and `Neither` (matches when no argument matches) combinator matchers.
- Add `OneItem` (matches a collection where exactly one item matches) and `NoItems` (matches a collection where no item matches) collection matchers.
- Add `Transform(fn, expected)` matcher and composable `Map(fn)` pipeline builder (`.then(fn)` / `>>`, finalized with `.matches(expected)`).
- Add `PartialSequence(expected, *, contiguous=False)` (sequence containing expected items in order or consecutively), `PartialSet(expected)` (superset check), `SubsetOf(expected)` (subset check), and `When(condition, expected)` (short-circuiting guarded matcher).
- Add `IsException(*exc_types, match=None)` matcher for matching exception instances by type and optional message regex.
- Migrate static type checking from `mypy` / `pyright` to strict `ty`; align Ruff, pre-commit, CI (`main` only), and release checks (`poetry check --strict`).

## [0.5.2] - 2026-12-06

- Type `in_order()`, `.not_before()`, and `.requires` to accept `Any` so expectations and observations from different specs and signatures can be combined under strict type checking.
- Defer reserved DSL name checks (`expect`, `property`, `verify` on `DeclarativeMock`; `observe`, `verify` on `DeclarativeSpy`) to registration time instead of raising at mock/spy construction, allowing specs/objects that define those attributes when they are not registered via the DSL.
- Fix `ANY_ARGS` / `ANY_KWARGS` overloads on `expect()` and `observe()` (including chained calls) so wildcards work cleanly with typed method references without requiring omitted positional or keyword arguments, and support both `(ANY_ARGS, ANY_KWARGS)` and `(ANY_KWARGS, ANY_ARGS)` orderings.
- Align `Interaction.expect(str, ...)` return type with `Expectation.expect(str, ...)`, parameterize `Check` docstring examples for strict type checkers, and document typing notes in `REFERENCE.md`.

## [0.5.1] - 2026-12-05

- **Breaking**: Flatten the public API back into the root `dmock` module; remove the public `dmock.matchers`, `dmock.exceptions`, and `dmock.checks` subpackages.
- **Breaking**: Rename `Attr` to `HasAttrs` and add `Attrs(**expected)` for attribute value matching via `getattr` (supports properties, class attributes, slots, and instance attributes).
- **Breaking**: Remove duplicate `UPPER_CASE` aliases `EMPTY`, `IS_UUID`, and `IS_DATACLASS` in favor of `Empty()`, `IsUUID()`, and `IsDataclass()`.
- Add `UnexpectedObservationError` (subclass of `DeclarativeMockError`) with diagnostic messages and call history when `DeclarativeSpy` `.returns()`, `.raises()`, or `.condition()` checks fail.
- Fix `DeclarativeSpy` dispatch to distinguish return values from raised exceptions (e.g., `.returns(Anything())` now fails when the real method raises, and `.raises(ValueError)` fails when a `ValueError` instance is returned).
- Add `match=` regex parameter to `Observation.raises(exc, *, match=None, condition=None, repeat=1)` and `strict=True` mode to `DeclarativeSpy(obj, *, strict=False)` / `dspy(obj, *, strict=False)`.
- Raise `ConfigurationError` when `ANY_ARGS` is combined with explicit positional arguments or `ANY_KWARGS` is combined with explicit keyword arguments.
- Add `Capture`, `JsonOf`, `PartialJson`, `IsJson`, `IsIsoDatetime`, `AllItems`, `AnyItems`, and `IS_CALLABLE` matchers.
- Restructure and clarify `README.md` usage examples and update the roadmap.

## [0.5.0] - 2026-11-26

- **Breaking**: Split the public API into `dmock` (`DeclarativeMock`, `DeclarativeSpy`, `Expectation`, `Observation`, `dmock`, `dspy`, `in_order`), `dmock.checks` (`Check`, `CheckAnd`, `CheckNot`, `CheckOr`), `dmock.matchers` (`Matcher`, `ANY_ARGS`, `ANY_KWARGS`, and all matchers), and `dmock.exceptions` (`DeclarativeMockError`, `UnexpectedCallError`, `UnsatisfiedExpectationError`, `UnsatisfiedObservationError`, `ConfigurationError`).
- **Breaking**: Make public API parameters strictly positional-only (before `/`) or keyword-only (after `*`) on `Expectation` / `Observation` (`returns`, `raises`, `runs`, `condition`, `times`, `at_least`, `at_most`, `between`) and on `Approx`, `RegexMatch`, `RegexSearch`, and `RegexFullmatch`.
- Add `DeclarativeSpy` and `dspy(obj)` to wrap live object instances, pass through unhooked attributes and methods, and observe hooked sync or async calls via `.observe()` and `.verify()` (with automatic pytest verification).
- Add `Observation` outcome checks: `.returns(value, *, condition=None, repeat=1)`, `.raises(exc, *, condition=None, repeat=1)`, and `.condition(func, *, repeat=1)`, plus quantifiers, `.maybe()`, `.not_before()`, `in_order()`, and `UnsatisfiedObservationError`.
- Add `dmock.checks` (`Check`, `CheckNot`, `CheckAnd`, `CheckOr`) with `~`, `&`, and `|` operators for composing predicate checks.
- Add chained interactions: `Expectation.expect(...)` and `Observation.observe(...)` register a follow-up interaction ordered with `.not_before(self)`.
- `Attr` accepts several attribute names and matches only when the object has every one.
- `Namespace` matches an object whose slots and instance attributes are exactly the given attributes. Class attributes and properties do not count.
- `PartialNamespace` matches an object that has the given slots and instance attributes. Class attributes and properties do not count. Extra attributes are ignored.
- Add Python 3.15 support.

## [0.4.2] - 2026-10-31

- Fix the README quantifier example. `.returns()` takes `repeat`. `.times(n)` is the quantifier.

## [0.4.1] - 2026-10-31

- `CollectionOf` matches the same sequence, set, or mapping kind. Order matters for sequences only. `SequenceOf`, `SetOf`, and `MappingOf` match one kind.
- `AnythingOfType` matches an instance of a type. `exact=True` requires that exact type. `InstanceOf` is an alias.
- `HasLen` matches a sized value by its length. The length may be a matcher.
- `AnyOrder` matches the same items in any order. Each expected item is paired with a distinct element.
- `PartialMapping` matches a mapping that contains the given pairs. Extra keys are ignored.
- `IsNow` matches a datetime within `tolerance` of the current time.
- `IsUUID` matches a UUID or a UUID string, optionally of one version. `IS_UUID` accepts any version.
- `IsDataclass` matches a dataclass instance. `instance=False` matches a dataclass class or instance. `IS_DATACLASS` matches an instance.

## [0.4.0] - 2026-10-23

- pytest calls `verify()` when a test finishes. An unmet expectation fails that test. An exception the test already raised is kept. Mocks created while fixtures finalize are checked after teardown and do not leak into the next test.
- `.returns()`, `.raises()`, and `.runs()` take a keyword-only `repeat` (default 1). `repeat=n` queues that outcome n times. `repeat` less than 1 raises `ConfigurationError`.

## [0.3.0] - 2026-10-18

- `expect` and `property` accept an unbound spec attribute (such as `Directory.lookup`, `Directory.value`) or a string name. The attribute form lets a type checker check the arguments and `.returns` / `.runs`. A string leaves the expectation lenient.
- `DeclarativeMock` is generic over the spec. Abstract classes and protocols are valid specs.
- `dmock(spec)` constructs a `DeclarativeMock`.
- Fix: a call stops at the first matching expectation that is not exhausted. A later expectation for the same name, including a matcher that would raise on the actual arguments, is tried only after the earlier one is exhausted.

## [0.2.0] - 2026-10-18

- Value, container, ordering, and text matchers, including `Equals`, `Contains`, `Range`, `LessThan`, `GreaterThan`, `Approx`, `StartsWith`, `Regex`, `TRUTHY`, `And`, and `Or`.
- Matcher operators: `==` and `!=` compare through `matches`, `~` is `Not`, and `&` / `|` build `And` / `Or`.
- README usage examples and the REFERENCE matcher catalog.

## [0.1.1] - 2026-09-13

- Document PyPI installation (`pip install declarative-mocks`) and add a version badge. This is a docs-only release so the project page matches GitHub.

## [0.1.0] - 2026-09-13

First release: a typed, gomock-inspired expectation DSL over `unittest.mock`.

- `DeclarativeMock(spec)` you construct and pass in; unregistered calls fail immediately.
- Fluent `expect` with positional vs keyword matching, matchers (`Anything`, `ANY_ARGS` / `ANY_KWARGS`, `MatchedBy`, …), and chained `.returns()` / `.raises()` / `.runs()`.
- One quantifier per expectation (`.once()`, `.times(n)`, `.at_least(n)`, `.maybe()`, `.never()`, …); call order via `.not_before()` and `in_order()`.
- Same DSL for sync and async spec methods; `verify()` checks counts at the end.
- Strict typing (`py.typed`), Python 3.11-3.14, no runtime dependencies.
