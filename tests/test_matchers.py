"""Tests for dmock._matchers."""

from __future__ import annotations

import re
from collections import UserDict, UserString
from dataclasses import dataclass, make_dataclass
from datetime import UTC, datetime, timedelta
from types import MappingProxyType, SimpleNamespace
from typing import TYPE_CHECKING, Any, NamedTuple
from uuid import UUID

import pytest

from dmock import (
    ANY_ARGS,
    ANY_KWARGS,
    AWARE_DATETIME,
    FALSY,
    IS_CALLABLE,
    NAIVE_DATETIME,
    TRUTHY,
    AllItems,
    And,
    AnyItems,
    AnyOrder,
    Anything,
    AnythingOfType,
    Approx,
    Args,
    Attrs,
    Capture,
    CollectionOf,
    Contains,
    DeclarativeMock,
    Either,
    Empty,
    EndsWith,
    Equals,
    GreaterEquals,
    GreaterThan,
    HasAttrs,
    HasLen,
    In,
    Includes,
    InstanceOf,
    Is,
    IsDataclass,
    IsException,
    IsIsoDatetime,
    IsJson,
    IsNow,
    IsUUID,
    JsonOf,
    LessEquals,
    LessThan,
    Map,
    MappingOf,
    MatchedBy,
    Matcher,
    Maybe,
    Namespace,
    Neither,
    Never,
    NoItems,
    Not,
    Nothing,
    OneItem,
    Or,
    PartialJson,
    PartialMapping,
    PartialNamespace,
    PartialSequence,
    PartialSet,
    Range,
    Regex,
    RegexFullmatch,
    RegexMatch,
    RegexSearch,
    SequenceOf,
    SetOf,
    StartsWith,
    SubsetOf,
    Transform,
    When,
)
from dmock._matchers import (
    _AnyArgsSentinel,  # pyright: ignore[reportPrivateUsage]
    _AnyKwargsSentinel,  # pyright: ignore[reportPrivateUsage]
)


if TYPE_CHECKING:
    from collections.abc import Collection, Mapping, Sequence, Set

    from dmock._matchers import JsonValue


class TestAnything:
    @pytest.mark.parametrize(
        "value",
        [
            pytest.param(42, id="int"),
            pytest.param("hello", id="str"),
            pytest.param(None, id="none"),
            pytest.param([1, 2, 3], id="list"),
        ],
    )
    def test_matches_any_value(self, value: object) -> None:
        assert Anything.matches(value) is True

    def test_call_returns_same_instance(self) -> None:
        assert Anything() is Anything

    def test_repr(self) -> None:
        assert repr(Anything) == "Anything"

    def test_satisfies_matcher_protocol(self) -> None:
        assert isinstance(Anything, Matcher)


class TestCapture:
    def test_initial_state_before_capture(self) -> None:
        # Arrange
        cap = Capture()

        # Act & Assert
        assert cap.has_value is False
        assert cap.values == ()
        assert repr(cap) == "Capture(Anything, values=[])"
        with pytest.raises(LookupError, match="No value has been captured yet"):
            _ = cap.value

    def test_captures_multiple_matching_values_and_ignores_mismatches(self) -> None:
        # Arrange
        cap = Capture(StartsWith("tok_"))

        # Act
        assert cap.matches("bad") is False
        assert cap.matches("tok_1") is True
        assert cap.matches("tok_2") is True

        # Assert
        assert cap.has_value is True
        assert cap.value == "tok_2"
        assert cap.values == ("tok_1", "tok_2")
        assert repr(cap) == "Capture(StartsWith('tok_'), values=['tok_1', 'tok_2'])"

    def test_works_inside_nested_matchers_and_declarative_mock(self) -> None:
        # Arrange
        class Gateway:
            def send(self, payload: dict[str, object]) -> bool:
                return False

        token = Capture(StartsWith("tok_"))
        mock = DeclarativeMock(Gateway)
        mock.expect(Gateway.send, PartialMapping({"token": token})).returns(True).once()

        # Act
        result = mock.send({"token": "tok_abc", "extra": 1})

        # Assert
        assert result is True
        assert token.value == "tok_abc"
        mock.verify()


class TestAnythingOfType:
    def test_matches_exact_type(self) -> None:
        assert AnythingOfType(int).matches(42) is True

    def test_rejects_wrong_type(self) -> None:
        assert AnythingOfType(int).matches("x") is False

    def test_matches_subclass(self) -> None:
        class Base:
            pass

        class Child(Base):
            pass

        assert AnythingOfType(Base).matches(Child()) is True

    def test_matches_none(self) -> None:
        assert AnythingOfType(type(None)).matches(None) is True

    def test_rejects_none_for_int(self) -> None:
        assert AnythingOfType(int).matches(None) is False

    def test_alias_is_instance_of(self) -> None:
        assert AnythingOfType is InstanceOf

    @pytest.mark.parametrize(
        ("matcher", "value", "matched"),
        [
            pytest.param(AnythingOfType(int), True, True, id="int-accepts-bool"),
            pytest.param(
                AnythingOfType(int, exact=True),
                True,
                False,
                id="exact-int-rejects-bool",
            ),
            pytest.param(
                AnythingOfType(bool, exact=True),
                True,
                True,
                id="exact-bool-accepts-bool",
            ),
            pytest.param(
                AnythingOfType(int, exact=True), 1, True, id="exact-int-accepts-int"
            ),
            pytest.param(InstanceOf(int), True, True, id="alias-accepts-bool"),
            pytest.param(
                InstanceOf(int, exact=True), True, False, id="alias-exact-rejects-bool"
            ),
        ],
    )
    def test_exact_controls_subclass_matching(
        self,
        matcher: Matcher,
        value: object,
        matched: bool,
    ) -> None:
        assert matcher.matches(value) is matched

    def test_exact_rejects_a_subclass(self) -> None:
        class Base:
            pass

        class Child(Base):
            pass

        assert AnythingOfType(Base, exact=True).matches(Child()) is False

    def test_repr(self) -> None:
        assert repr(AnythingOfType(int)) == "AnythingOfType(int, exact=False)"
        assert (
            repr(AnythingOfType(int, exact=True)) == "AnythingOfType(int, exact=True)"
        )

    def test_satisfies_matcher_protocol(self) -> None:
        assert isinstance(AnythingOfType(int), Matcher)
        assert isinstance(AnythingOfType(str), Matcher)


class TestMatchedBy:
    def test_matches_truthy_predicate(self) -> None:
        assert MatchedBy(lambda x: x > 0).matches(5) is True

    def test_rejects_falsy_predicate(self) -> None:
        assert MatchedBy(lambda x: x > 0).matches(-1) is False

    @pytest.mark.parametrize(
        ("value", "expected"),
        [
            pytest.param(4, True, id="even"),
            pytest.param(3, False, id="odd"),
        ],
    )
    def test_with_named_function(self, value: int, expected: bool) -> None:
        def is_even(x: object) -> bool:
            return isinstance(x, int) and x % 2 == 0

        assert MatchedBy(is_even).matches(value) is expected

    def test_repr_contains_predicate(self) -> None:
        def my_pred(x: object) -> bool:
            return True

        assert "my_pred" in repr(MatchedBy(my_pred))

    def test_satisfies_matcher_protocol(self) -> None:
        assert isinstance(MatchedBy(lambda x: True), Matcher)


class TestTransform:
    def test_matches_plain_expected_value(self) -> None:
        matcher = Transform(str.lower, "hello")
        assert matcher.matches("HELLO") is True
        assert matcher.matches("world") is False

    def test_matches_inner_matcher(self) -> None:
        matcher = Transform(str.strip, StartsWith("tok_"))
        assert matcher.matches("  tok_123  ") is True
        assert matcher.matches("  bad_123  ") is False

    def test_composes_with_capture(self) -> None:
        cap = Capture(StartsWith("tok_"))
        matcher = Transform(str.strip, cap)

        assert matcher.matches("  tok_abc  ") is True
        assert cap.value == "tok_abc"

    def test_equality_is_reflected(self) -> None:
        matcher = Transform(str.lower, "hello")
        assert matcher == "HELLO"
        assert "HELLO" == matcher  # noqa: SIM300
        assert matcher != "WORLD"

    def test_propagates_exceptions_from_fn(self) -> None:
        with pytest.raises(TypeError):
            Transform(str.lower, "hello").matches(123)

    def test_can_be_guarded_with_instance_of(self) -> None:
        guarded = InstanceOf(str) & Transform(str.lower, "hello")
        assert guarded.matches("HELLO") is True
        assert guarded.matches(123) is False

    def test_repr(self) -> None:
        assert repr(Transform(len, GreaterThan(2))) == (
            f"Transform({len!r}, GreaterThan(2))"
        )

    def test_satisfies_matcher_protocol(self) -> None:
        assert isinstance(Transform(str.lower, "a"), Matcher)

    def test_works_with_declarative_mock(self) -> None:
        class Service:
            def fetch(self, key: str) -> str:
                return ""

        mock = DeclarativeMock(Service)
        mock.expect(Service.fetch, Transform(str.lower, "hello")).returns("ok").once()

        assert mock.fetch("HELLO") == "ok"
        mock.verify()


class TestMap:
    def test_chains_steps_with_then(self) -> None:
        matcher = Map(str.strip).then(str.lower).matches(Equals("ok"))
        assert isinstance(matcher, Transform)
        assert matcher.matches("  OK  ") is True
        assert matcher.matches("  no  ") is False

    def test_chains_steps_with_rshift_operator(self) -> None:
        matcher = (Map(str.strip) >> len).matches(GreaterThan(3))
        assert matcher.matches("  abcd  ") is True
        assert matcher.matches("  ab  ") is False

    def test_prepends_step_with_reflected_rshift_operator(self) -> None:
        pipeline = str.strip >> Map(str.lower) >> len
        assert repr(pipeline) == f"Map({str.strip!r} >> {str.lower!r} >> {len!r})"
        assert pipeline("  OK  ") == 2
        assert pipeline.matches(2).matches("  OK  ") is True
        assert pipeline.matches(2).matches("  abc  ") is False

    def test_matches_plain_value_of_final_step_type(self) -> None:
        matcher = Map(str.strip).then(len).matches(2)
        assert matcher.matches("  ok  ") is True
        assert matcher.matches("  abc  ") is False

    def test_is_immutable_when_branching(self) -> None:
        base = Map(str.strip)
        lowered = base.then(str.lower).matches("ok")
        uppered = (base >> str.upper).matches("OK")

        assert lowered.matches("  OK  ") is True
        assert uppered.matches("  ok  ") is True
        assert base("  Ok  ") == "Ok"

    def test_is_callable_and_works_inside_transform(self) -> None:
        pipeline = Map(str.strip) >> str.lower
        assert pipeline("  OK  ") == "ok"
        assert Transform(pipeline, "ok").matches("  OK  ") is True

    def test_is_not_a_matcher_until_matches_is_called(self) -> None:
        pipeline = Map(str.strip)
        assert isinstance(pipeline, Matcher) is False
        assert isinstance(pipeline.matches("ok"), Matcher) is True

    def test_propagates_exceptions_from_steps(self) -> None:
        with pytest.raises(TypeError):
            Map(str.strip).then(str.lower).matches("ok").matches(123)

    def test_repr(self) -> None:
        pipeline = Map(str.strip) >> str.lower
        assert repr(pipeline) == f"Map({str.strip!r} >> {str.lower!r})"
        assert repr(pipeline.matches("ok")) == (
            f"Transform(Map({str.strip!r} >> {str.lower!r}), 'ok')"
        )

    def test_works_with_declarative_mock(self) -> None:
        class Service:
            def fetch(self, key: str) -> str:
                return ""

        mock = DeclarativeMock(Service)
        mock.expect(
            Service.fetch, Map(str.strip).then(str.lower).matches("ok")
        ).returns("done").once()

        assert mock.fetch("  OK  ") == "done"
        mock.verify()


class TestSentinels:
    def test_any_args_repr(self) -> None:
        assert repr(ANY_ARGS) == "ANY_ARGS"

    def test_any_kwargs_repr(self) -> None:
        assert repr(ANY_KWARGS) == "ANY_KWARGS"

    def test_any_args_is_sentinel_instance(self) -> None:
        assert type(ANY_ARGS) is _AnyArgsSentinel

    def test_any_args_not_matcher(self) -> None:
        assert isinstance(ANY_ARGS, Matcher) is False

    def test_any_kwargs_not_matcher(self) -> None:
        assert isinstance(ANY_KWARGS, Matcher) is False

    def test_any_args_is_sentinel_type(self) -> None:
        assert isinstance(ANY_ARGS, _AnyArgsSentinel)

    def test_any_kwargs_is_sentinel_type(self) -> None:
        assert isinstance(ANY_KWARGS, _AnyKwargsSentinel)


class TestNever:
    @pytest.mark.parametrize(
        "value",
        [
            pytest.param(0, id="zero"),
            pytest.param("", id="empty-str"),
            pytest.param(None, id="none"),
            pytest.param(Never, id="never"),
        ],
    )
    def test_matches_nothing(self, value: object) -> None:
        assert Never.matches(value) is False

    def test_nothing_is_same_singleton(self) -> None:
        assert Nothing is Never
        assert Never() is Never
        assert Nothing() is Nothing

    def test_repr(self) -> None:
        assert repr(Never) == "Never"

    def test_satisfies_matcher_protocol(self) -> None:
        assert isinstance(Never, Matcher)


class TestEquals:
    def test_matches_equal_value(self) -> None:
        assert Equals("a").matches("a") is True

    def test_rejects_unequal_value(self) -> None:
        assert Equals("a").matches("b") is False

    def test_equality_is_symmetric(self) -> None:
        assert Equals("a") == "a"
        assert "a" == Equals("a")  # noqa: SIM300

    def test_repr(self) -> None:
        assert repr(Equals("a")) == "Equals('a')"

    def test_satisfies_matcher_protocol(self) -> None:
        assert isinstance(Equals("a"), Matcher)


class TestNot:
    def test_matches_different_value(self) -> None:
        assert Not("a").matches("b") is True

    def test_rejects_equal_value(self) -> None:
        assert Not("a").matches("a") is False

    def test_invert_matches_different_value(self) -> None:
        assert (~Equals("a")) == "b"

    def test_invert_rejects_equal_value(self) -> None:
        assert (~Equals("a")) != "a"

    def test_invert_repr(self) -> None:
        assert repr(~Equals("a")) == "Not(Equals('a'))"

    def test_repr(self) -> None:
        assert repr(Not("a")) == "Not('a')"

    def test_satisfies_matcher_protocol(self) -> None:
        assert isinstance(Not("a"), Matcher)


class TestMaybe:
    def test_matches_none(self) -> None:
        assert Maybe("a").matches(None) is True

    def test_matches_expected_value(self) -> None:
        assert Maybe("a").matches("a") is True

    def test_rejects_other_value(self) -> None:
        assert Maybe("a").matches("b") is False

    def test_repr(self) -> None:
        assert repr(Maybe("a")) == "Maybe('a')"

    def test_satisfies_matcher_protocol(self) -> None:
        assert isinstance(Maybe("a"), Matcher)


class TestIs:
    def test_matches_same_object(self) -> None:
        value = [1]
        assert Is(value).matches(value) is True

    def test_rejects_equal_copy(self) -> None:
        assert Is([1]).matches([1]) is False

    def test_repr(self) -> None:
        assert repr(Is(None)) == "Is(None)"

    def test_satisfies_matcher_protocol(self) -> None:
        assert isinstance(Is(None), Matcher)


class TestTruthyAndFalsy:
    @pytest.mark.parametrize(
        "value",
        [
            pytest.param("a", id="str"),
            pytest.param(1, id="int"),
            pytest.param([0], id="list"),
        ],
    )
    def test_truthy_matches(self, value: object) -> None:
        assert TRUTHY.matches(value) is True

    @pytest.mark.parametrize(
        "value",
        [
            pytest.param("", id="empty-str"),
            pytest.param(0, id="zero"),
            pytest.param(None, id="none"),
            pytest.param([], id="empty-list"),
        ],
    )
    def test_truthy_rejects_falsy(self, value: object) -> None:
        assert TRUTHY.matches(value) is False

    @pytest.mark.parametrize(
        "value",
        [
            pytest.param("", id="empty-str"),
            pytest.param(0, id="zero"),
            pytest.param(None, id="none"),
            pytest.param([], id="empty-list"),
        ],
    )
    def test_falsy_matches(self, value: object) -> None:
        assert FALSY.matches(value) is True

    @pytest.mark.parametrize(
        "value",
        [
            pytest.param("a", id="str"),
            pytest.param(1, id="int"),
            pytest.param([0], id="list"),
        ],
    )
    def test_falsy_rejects_truthy(self, value: object) -> None:
        assert FALSY.matches(value) is False

    def test_truthy_repr(self) -> None:
        assert repr(TRUTHY) == "MatchedBy(<class 'bool'>)"


class TestDatetimeMatchers:
    def test_naive_matches_naive_datetime(self) -> None:
        assert NAIVE_DATETIME.matches(datetime(2020, 1, 1)) is True

    def test_naive_rejects_aware_datetime(self) -> None:
        assert NAIVE_DATETIME.matches(datetime(2020, 1, 1, tzinfo=UTC)) is False

    def test_naive_rejects_non_datetime(self) -> None:
        assert NAIVE_DATETIME.matches("2020-01-01") is False

    def test_aware_matches_aware_datetime(self) -> None:
        assert AWARE_DATETIME.matches(datetime(2020, 1, 1, tzinfo=UTC)) is True

    def test_aware_rejects_naive_datetime(self) -> None:
        assert AWARE_DATETIME.matches(datetime(2020, 1, 1)) is False

    def test_aware_rejects_non_datetime(self) -> None:
        assert AWARE_DATETIME.matches(None) is False


class TestIsCallable:
    @pytest.mark.parametrize(
        ("value", "matched"),
        [
            pytest.param(len, True, id="builtin-fn"),
            pytest.param(lambda: True, True, id="lambda"),
            pytest.param(int, True, id="class"),
            pytest.param(42, False, id="int"),
            pytest.param("fn", False, id="str"),
            pytest.param(None, False, id="none"),
        ],
    )
    def test_matches_callable_values(self, value: object, matched: bool) -> None:
        assert IS_CALLABLE.matches(value) is matched


class TestEmpty:
    @pytest.mark.parametrize(
        "value",
        [
            pytest.param("", id="str"),
            pytest.param([], id="list"),
            pytest.param({}, id="dict"),
            pytest.param((), id="tuple"),
        ],
    )
    def test_matches_empty_sized(self, value: object) -> None:
        assert Empty().matches(value) is True

    @pytest.mark.parametrize(
        "value",
        [
            pytest.param("a", id="str"),
            pytest.param([1], id="list"),
            pytest.param(None, id="none"),
            pytest.param(0, id="int"),
        ],
    )
    def test_rejects_non_empty_or_unsized(self, value: object) -> None:
        assert Empty().matches(value) is False

    def test_repr(self) -> None:
        assert repr(Empty()) == "Empty()"


class TestHasLen:
    @pytest.mark.parametrize(
        ("value", "expected", "matched"),
        [
            pytest.param([1, 2, 3], 3, True, id="three-items"),
            pytest.param([1], 3, False, id="too-short"),
            pytest.param([1], GreaterThan(2), False, id="length-below-matcher"),
            pytest.param([1, 2, 3], GreaterThan(2), True, id="length-above-matcher"),
            pytest.param("ab", 2, True, id="str"),
            pytest.param(b"ab", 2, True, id="bytes"),
            pytest.param([], 0, True, id="empty-list"),
            pytest.param({"a": 1}, 1, True, id="dict"),
            pytest.param(None, 0, False, id="none"),
            pytest.param(1, 0, False, id="int"),
        ],
    )
    def test_matches(
        self, value: object, expected: int | Matcher, matched: bool
    ) -> None:
        assert HasLen(expected).matches(value) is matched

    def test_equality_uses_matches(self) -> None:
        assert [1, 2, 3] == HasLen(3)  # noqa: SIM300
        assert HasLen(GreaterThan(2)) == [1, 2, 3]

    def test_repr(self) -> None:
        assert repr(HasLen(3)) == "HasLen(3)"
        assert repr(HasLen(GreaterThan(2))) == "HasLen(GreaterThan(2))"

    def test_satisfies_matcher_protocol(self) -> None:
        assert isinstance(HasLen(0), Matcher)


class TestIn:
    def test_matches_member(self) -> None:
        assert In(("a", "b")).matches("a") is True

    def test_rejects_missing_member(self) -> None:
        assert In(("a", "b")).matches("c") is False

    def test_repr(self) -> None:
        assert repr(In(("a", "b"))) == "In(('a', 'b'))"

    def test_satisfies_matcher_protocol(self) -> None:
        assert isinstance(In(("a",)), Matcher)


class TestContains:
    def test_matches_list_member(self) -> None:
        assert Contains(1).matches([1, 2]) is True

    def test_matches_substring(self) -> None:
        assert Contains("k").matches("key") is True

    def test_rejects_missing_member(self) -> None:
        assert Contains(1).matches([2]) is False

    def test_rejects_non_container(self) -> None:
        assert Contains(1).matches(1) is False

    def test_repr(self) -> None:
        assert repr(Contains("k")) == "Contains('k')"


class TestIncludes:
    def test_matches_when_every_item_is_present(self) -> None:
        assert Includes("a", "b").matches(["a", "b", "c"]) is True

    def test_rejects_when_an_item_is_missing(self) -> None:
        assert Includes("a", "b").matches(["a"]) is False

    def test_empty_items_match_any_container(self) -> None:
        assert Includes().matches([]) is True

    def test_rejects_non_container(self) -> None:
        assert Includes("a").matches(None) is False

    def test_repr(self) -> None:
        assert repr(Includes("a", "b")) == "Includes('a', 'b')"


class TestAllItems:
    @pytest.mark.parametrize(
        ("expected", "value"),
        [
            pytest.param(GreaterThan(0), [1, 2, 3], id="list-matcher"),
            pytest.param(GreaterThan(0), (1, 2), id="tuple-matcher"),
            pytest.param(GreaterThan(0), {1, 2}, id="set-matcher"),
            pytest.param(GreaterThan(0), [], id="empty-collection"),
            pytest.param(1, [1, 1, 1], id="plain-value"),
            pytest.param(
                PartialMapping({"active": True}),
                [{"active": True, "id": 1}, {"active": True, "id": 2}],
                id="nested-partial-mapping",
            ),
        ],
    )
    def test_matches_collections_where_every_item_matches(
        self, expected: object, value: object
    ) -> None:
        assert AllItems(expected).matches(value) is True

    @pytest.mark.parametrize(
        ("expected", "value"),
        [
            pytest.param(GreaterThan(0), [1, -1, 3], id="one-mismatch"),
            pytest.param(1, [1, 2], id="plain-mismatch"),
            pytest.param(GreaterThan(0), (x for x in [1, 2]), id="generator"),
            pytest.param(GreaterThan(0), 123, id="int"),
            pytest.param(GreaterThan(0), None, id="none"),
        ],
    )
    def test_rejects_mismatches_and_non_collections(
        self, expected: object, value: object
    ) -> None:
        assert AllItems(expected).matches(value) is False

    def test_repr(self) -> None:
        assert repr(AllItems(GreaterThan(0))) == "AllItems(GreaterThan(0))"


class TestAnyItems:
    @pytest.mark.parametrize(
        ("expected", "value"),
        [
            pytest.param(GreaterThan(0), [-1, 0, 2], id="list-matcher"),
            pytest.param(GreaterThan(0), (-1, 2), id="tuple-matcher"),
            pytest.param(GreaterThan(0), {-1, 2}, id="set-matcher"),
            pytest.param(1, [0, 1, 2], id="plain-value"),
            pytest.param(
                PartialMapping({"active": True}),
                [{"active": False, "id": 1}, {"active": True, "id": 2}],
                id="nested-partial-mapping",
            ),
        ],
    )
    def test_matches_collections_with_at_least_one_matching_item(
        self, expected: object, value: object
    ) -> None:
        assert AnyItems(expected).matches(value) is True

    @pytest.mark.parametrize(
        ("expected", "value"),
        [
            pytest.param(GreaterThan(0), [-2, -1, 0], id="no-match"),
            pytest.param(GreaterThan(0), [], id="empty-collection"),
            pytest.param(1, [2, 3], id="plain-mismatch"),
            pytest.param(GreaterThan(0), (x for x in [1, 2]), id="generator"),
            pytest.param(GreaterThan(0), 123, id="int"),
            pytest.param(GreaterThan(0), None, id="none"),
        ],
    )
    def test_rejects_non_matching_and_non_collections(
        self, expected: object, value: object
    ) -> None:
        assert AnyItems(expected).matches(value) is False

    def test_repr(self) -> None:
        assert repr(AnyItems(GreaterThan(0))) == "AnyItems(GreaterThan(0))"


class TestOneItem:
    @pytest.mark.parametrize(
        ("expected", "value"),
        [
            pytest.param(GreaterThan(0), [-1, 0, 2], id="list-matcher"),
            pytest.param(GreaterThan(0), (-1, 2), id="tuple-matcher"),
            pytest.param(GreaterThan(0), {-1, 2}, id="set-matcher"),
            pytest.param(1, [0, 1, 2], id="plain-value"),
            pytest.param(
                PartialMapping({"active": True}),
                [{"active": False, "id": 1}, {"active": True, "id": 2}],
                id="nested-partial-mapping",
            ),
        ],
    )
    def test_matches_collections_with_exactly_one_matching_item(
        self, expected: object, value: object
    ) -> None:
        assert OneItem(expected).matches(value) is True

    @pytest.mark.parametrize(
        ("expected", "value"),
        [
            pytest.param(GreaterThan(0), [-2, -1, 0], id="no-match"),
            pytest.param(GreaterThan(0), [1, 2], id="two-matches"),
            pytest.param(GreaterThan(0), [1, 2, 3], id="three-matches"),
            pytest.param(GreaterThan(0), [], id="empty-collection"),
            pytest.param(1, [1, 1], id="plain-duplicate-match"),
            pytest.param(1, [2, 3], id="plain-mismatch"),
            pytest.param(GreaterThan(0), (x for x in [-1, 2]), id="generator"),
            pytest.param(GreaterThan(0), 123, id="int"),
            pytest.param(GreaterThan(0), None, id="none"),
        ],
    )
    def test_rejects_wrong_count_and_non_collections(
        self, expected: object, value: object
    ) -> None:
        assert OneItem(expected).matches(value) is False

    def test_repr(self) -> None:
        assert repr(OneItem(GreaterThan(0))) == "OneItem(GreaterThan(0))"

    def test_works_with_declarative_mock(self) -> None:
        class Service:
            def process(self, ids: list[int]) -> str:
                return ""

        mock = DeclarativeMock(Service)
        mock.expect(Service.process, OneItem(GreaterThan(0))).returns("ok").once()

        assert mock.process([-1, 0, 5]) == "ok"
        mock.verify()


class TestNoItems:
    @pytest.mark.parametrize(
        ("expected", "value"),
        [
            pytest.param(GreaterThan(0), [-2, -1, 0], id="list-matcher"),
            pytest.param(GreaterThan(0), (-1, 0), id="tuple-matcher"),
            pytest.param(GreaterThan(0), {-1, 0}, id="set-matcher"),
            pytest.param(GreaterThan(0), [], id="empty-collection"),
            pytest.param(1, [2, 3], id="plain-value"),
            pytest.param(
                PartialMapping({"active": True}),
                [{"active": False, "id": 1}, {"active": False, "id": 2}],
                id="nested-partial-mapping",
            ),
        ],
    )
    def test_matches_collections_with_no_matching_items(
        self, expected: object, value: object
    ) -> None:
        assert NoItems(expected).matches(value) is True

    @pytest.mark.parametrize(
        ("expected", "value"),
        [
            pytest.param(GreaterThan(0), [-1, 2], id="one-match"),
            pytest.param(GreaterThan(0), [1, 2], id="all-match"),
            pytest.param(1, [0, 1, 2], id="plain-match"),
            pytest.param(GreaterThan(0), (x for x in [-1, 0]), id="generator"),
            pytest.param(GreaterThan(0), 123, id="int"),
            pytest.param(GreaterThan(0), None, id="none"),
        ],
    )
    def test_rejects_matching_items_and_non_collections(
        self, expected: object, value: object
    ) -> None:
        assert NoItems(expected).matches(value) is False

    def test_repr(self) -> None:
        assert repr(NoItems(GreaterThan(0))) == "NoItems(GreaterThan(0))"

    def test_works_with_declarative_mock(self) -> None:
        class Service:
            def process(self, ids: list[int]) -> str:
                return ""

        mock = DeclarativeMock(Service)
        mock.expect(Service.process, NoItems(GreaterThan(0))).returns("ok").once()

        assert mock.process([-2, -1, 0]) == "ok"
        mock.verify()


class TestCollectionOf:
    @pytest.mark.parametrize(
        ("value", "expected", "matched"),
        [
            pytest.param((1, 2, 3), [1, 2, 3], True, id="tuple-list"),
            pytest.param([1, 2, 3], (1, 2, 3), True, id="list-tuple"),
            pytest.param([1, 2], [1, 2], True, id="same-list"),
            pytest.param([1, 2], [2, 1], False, id="reversed-list"),
            pytest.param((1, 2), [2, 1], False, id="reversed-tuple"),
            pytest.param([1, 2], [1, 2, 3], False, id="shorter-list"),
            pytest.param(range(3), [0, 1, 2], True, id="range"),
            pytest.param((1, 2, 3), {1, 2, 3}, False, id="tuple-vs-set"),
            pytest.param([1, 2], {1, 2}, False, id="list-vs-set"),
            pytest.param({1, 2}, {2, 1}, True, id="same-set"),
            pytest.param({1, 2}, frozenset({2, 1}), True, id="set-frozenset"),
            pytest.param(frozenset({1}), {1}, True, id="frozenset-set"),
            pytest.param({1, 2}, frozenset({1, 3}), False, id="different-set"),
            pytest.param({"b": 1, "a": 2}, {"a": 2, "b": 1}, True, id="dict-order"),
            pytest.param({"a": 1}, {"a": 2}, False, id="dict-value"),
            pytest.param({"a": 1, "b": 2}, {"a": 1}, False, id="dict-extra-key"),
            pytest.param(UserDict({"a": 1}), {"a": 1}, True, id="user-dict"),
            pytest.param(
                MappingProxyType({"b": 1, "a": 2}),
                {"a": 2, "b": 1},
                True,
                id="mapping-proxy",
            ),
            pytest.param({"a": 1}, [("a", 1)], False, id="dict-vs-pairs"),
            pytest.param({1: "a", 2: "b"}.keys(), {1, 2}, True, id="dict-keys"),
            pytest.param({1: "a"}.items(), {(1, "a")}, True, id="dict-items"),
            pytest.param({1: "a"}.values(), ["a"], False, id="dict-values"),
            pytest.param("ab", ["a", "b"], True, id="str-chars"),
            pytest.param(["a", "b"], "ab", True, id="chars-str"),
            pytest.param("ab", ("a", "b"), True, id="str-tuple"),
            pytest.param("ab", "ab", True, id="same-str"),
            pytest.param("ab", ["b", "a"], False, id="reversed-chars"),
            pytest.param("ab", ["a"], False, id="short-str"),
            pytest.param("", [], True, id="empty-str-list"),
            pytest.param([], "", True, id="empty-list-str"),
            pytest.param("", {}, False, id="empty-str-dict"),
            pytest.param("", set[object](), False, id="empty-str-set"),
            pytest.param("ab", {"a", "b"}, False, id="str-vs-set"),
            pytest.param(b"ab", bytearray(b"ab"), True, id="bytes-bytearray"),
            pytest.param(bytearray(b"ab"), b"ab", True, id="bytearray-bytes"),
            pytest.param(b"ab", [97, 98], True, id="bytes-ints"),
            pytest.param([97, 98], b"ab", True, id="ints-bytes"),
            pytest.param(
                bytearray(b"ab"), memoryview(b"ab"), True, id="bytearray-memoryview"
            ),
            pytest.param(memoryview(b"ab"), b"ab", True, id="memoryview-bytes"),
            pytest.param(memoryview(b"ab"), [97, 98], True, id="memoryview-ints"),
            pytest.param(b"ab", memoryview(b"ab"), True, id="bytes-memoryview"),
            pytest.param(b"", [], True, id="empty-bytes"),
            pytest.param(b"ab", ["a", "b"], False, id="bytes-vs-chars"),
            pytest.param("ab", b"ab", False, id="str-vs-bytes"),
            pytest.param(b"ab", "ab", False, id="bytes-vs-str"),
            pytest.param(UserString("ab"), "ab", True, id="userstring-str"),
            pytest.param("ab", UserString("ab"), True, id="str-userstring"),
            pytest.param(UserString("ab"), ["a", "b"], True, id="userstring-chars"),
            pytest.param(["a", "b"], UserString("ab"), True, id="chars-userstring"),
            pytest.param(
                UserString("ab"), UserString("ab"), True, id="same-userstring"
            ),
            pytest.param(1, [1], False, id="int"),
            pytest.param(None, [], False, id="none"),
        ],
    )
    def test_matches(
        self,
        value: object,
        expected: Collection[object],
        matched: bool,
    ) -> None:
        assert CollectionOf(expected).matches(value) is matched

    @pytest.mark.parametrize(
        ("expected", "text"),
        [
            pytest.param([1, 2, 3], "CollectionOf([1, 2, 3])", id="list"),
            pytest.param("ab", "CollectionOf('ab')", id="str"),
            pytest.param(b"ab", "CollectionOf(b'ab')", id="bytes"),
            pytest.param({1, 2}, "CollectionOf({1, 2})", id="set"),
        ],
    )
    def test_repr(self, expected: Collection[object], text: str) -> None:
        assert repr(CollectionOf(expected)) == text

    def test_satisfies_matcher_protocol(self) -> None:
        assert isinstance(CollectionOf([]), Matcher)


class TestSequenceOf:
    @pytest.mark.parametrize(
        ("value", "expected", "matched"),
        [
            pytest.param((1, 2, 3), [1, 2, 3], True, id="tuple-list"),
            pytest.param([1, 2, 3], (1, 2, 3), True, id="list-tuple"),
            pytest.param([1, 2], [2, 1], False, id="reversed-list"),
            pytest.param([1, 2], [1, 2, 3], False, id="shorter-list"),
            pytest.param(range(3), [0, 1, 2], True, id="range"),
            pytest.param({1, 2, 3}, [1, 2, 3], False, id="set-of-three"),
            pytest.param({1, 2}, [1, 2], False, id="set"),
            pytest.param("ab", ["a", "b"], True, id="str-chars"),
            pytest.param(["a", "b"], "ab", True, id="chars-str"),
            pytest.param("ab", ["b", "a"], False, id="reversed-chars"),
            pytest.param("", [], True, id="empty-str"),
            pytest.param({"a", "b"}, ["a", "b"], False, id="set-of-chars"),
            pytest.param(b"ab", [97, 98], True, id="bytes-ints"),
            pytest.param(bytearray(b"ab"), b"ab", True, id="bytearray-bytes"),
            pytest.param(memoryview(b"ab"), [97, 98], True, id="memoryview-ints"),
            pytest.param("ab", b"ab", False, id="str-vs-bytes"),
            pytest.param(UserString("ab"), "ab", True, id="userstring-str"),
            pytest.param("ab", UserString("ab"), True, id="str-userstring"),
            pytest.param(1, [1], False, id="int"),
            pytest.param(None, [], False, id="none"),
        ],
    )
    def test_matches(
        self,
        value: object,
        expected: Sequence[object],
        matched: bool,
    ) -> None:
        assert SequenceOf(expected).matches(value) is matched

    def test_satisfies_matcher_protocol(self) -> None:
        assert isinstance(SequenceOf([]), Matcher)


class TestPartialSequence:
    @pytest.mark.parametrize(
        ("value", "expected", "matched"),
        [
            pytest.param([1, 2, 3, 4], [1, 3], True, id="subsequence-with-gaps"),
            pytest.param((1, 2, 3, 4), [2, 3], True, id="tuple-contiguous"),
            pytest.param([1, 2, 3, 4], [3, 1], False, id="wrong-order"),
            pytest.param([1, 2, 3], [1, 1], False, id="duplicate-needed"),
            pytest.param([1, 2, 1], [1, 1], True, id="duplicate-present"),
            pytest.param([1, 2], [1, 2, 3], False, id="too-short"),
            pytest.param([1, 2], [], True, id="empty-expected"),
            pytest.param([], [], True, id="both-empty"),
            pytest.param("abcd", ["a", "c"], True, id="str-sequence"),
            pytest.param({1, 2, 3}, [1, 2], False, id="set-rejected"),
            pytest.param({1: "a", 2: "b"}, [1, 2], False, id="dict-rejected"),
            pytest.param(123, [1], False, id="int-rejected"),
        ],
    )
    def test_matches_non_contiguous_by_default(
        self,
        value: object,
        expected: Sequence[object],
        matched: bool,
    ) -> None:
        assert PartialSequence(expected).matches(value) is matched

    @pytest.mark.parametrize(
        ("value", "expected", "matched"),
        [
            pytest.param([1, 2, 3, 4], [2, 3], True, id="middle-slice"),
            pytest.param([1, 2, 3, 4], [1, 2], True, id="prefix-slice"),
            pytest.param([1, 2, 3, 4], [3, 4], True, id="suffix-slice"),
            pytest.param([1, 2, 3, 4], [1, 3], False, id="gap-rejected"),
            pytest.param([1, 2, 3, 4], [3, 2], False, id="wrong-order"),
            pytest.param([1, 2], [1, 2, 3], False, id="too-short"),
            pytest.param([1, 2], [], True, id="empty-expected"),
            pytest.param({1, 2, 3}, [1, 2], False, id="set-rejected"),
        ],
    )
    def test_matches_contiguous_slice(
        self,
        value: object,
        expected: Sequence[object],
        matched: bool,
    ) -> None:
        assert PartialSequence(expected, contiguous=True).matches(value) is matched

    def test_matches_nested_matchers(self) -> None:
        assert PartialSequence([StartsWith("a"), GreaterThan(5)]).matches(
            ["xx", "ab", 1, 10]
        )
        assert (
            PartialSequence([StartsWith("a"), GreaterThan(5)], contiguous=True).matches(
                ["xx", "ab", 1, 10]
            )
            is False
        )
        assert PartialSequence(
            [StartsWith("a"), GreaterThan(5)], contiguous=True
        ).matches(["xx", "ab", 10])

    def test_repr(self) -> None:
        assert (
            repr(PartialSequence([1, 2])) == "PartialSequence([1, 2], contiguous=False)"
        )
        assert (
            repr(PartialSequence([1, 2], contiguous=True))
            == "PartialSequence([1, 2], contiguous=True)"
        )

    def test_satisfies_matcher_protocol(self) -> None:
        assert isinstance(PartialSequence([]), Matcher)

    def test_works_with_declarative_mock(self) -> None:
        class Service:
            def log(self, steps: list[str]) -> str:
                return ""

        mock = DeclarativeMock(Service)
        mock.expect(Service.log, PartialSequence(["start", "done"])).returns(
            "ok"
        ).once()

        assert mock.log(["start", "work", "done"]) == "ok"
        mock.verify()


class TestSetOf:
    @pytest.mark.parametrize(
        ("value", "expected", "matched"),
        [
            pytest.param({1, 2}, {2, 1}, True, id="same-set"),
            pytest.param(frozenset({1, 2}), {2, 1}, True, id="frozenset-set"),
            pytest.param({1}, frozenset({1}), True, id="set-frozenset"),
            pytest.param({1, 2}, frozenset({1, 3}), False, id="different-set"),
            pytest.param([1, 2], {1, 2}, False, id="list"),
            pytest.param((1, 2), {1, 2}, False, id="tuple"),
            pytest.param({"a": 1}, {1}, False, id="dict"),
            pytest.param({1: "a", 2: "b"}.keys(), {1, 2}, True, id="dict-keys"),
            pytest.param(1, {1}, False, id="int"),
        ],
    )
    def test_matches(
        self,
        value: object,
        expected: Set[object],
        matched: bool,
    ) -> None:
        assert SetOf(expected).matches(value) is matched

    def test_satisfies_matcher_protocol(self) -> None:
        assert isinstance(SetOf({1}), Matcher)


class TestPartialSet:
    @pytest.mark.parametrize(
        ("value", "expected", "matched"),
        [
            pytest.param({1, 2, 3}, {1, 2}, True, id="superset"),
            pytest.param({1, 2}, {1, 2}, True, id="equal-set"),
            pytest.param(frozenset[int]({1, 2, 3}), {1, 2}, True, id="frozenset"),
            pytest.param({1, 2}, set[Any](), True, id="empty-expected"),
            pytest.param({1}, {1, 2}, False, id="missing-item"),
            pytest.param([1, 2, 3], {1, 2}, False, id="list-rejected"),
            pytest.param({1: "a", 2: "b"}, {1, 2}, False, id="dict-rejected"),
            pytest.param(123, {1}, False, id="int-rejected"),
        ],
    )
    def test_matches_plain_values(
        self,
        value: object,
        expected: Collection[object],
        matched: bool,
    ) -> None:
        assert PartialSet(expected).matches(value) is matched

    @pytest.mark.parametrize(
        ("value", "expected", "matched"),
        [
            pytest.param(
                {"ab", "bc", "cd"},
                [StartsWith("a"), StartsWith("b")],
                True,
                id="matcher-items",
            ),
            pytest.param(
                {"ab"},
                [StartsWith("a"), EndsWith("b")],
                True,
                id="single-item-can-satisfy-multiple-matchers",
            ),
            pytest.param(
                {"ab", "cd"},
                [StartsWith("a"), "cd"],
                True,
                id="mixed-matcher-and-plain-item",
            ),
            pytest.param(
                {"cd", "ef"},
                [StartsWith("a")],
                False,
                id="no-matching-item",
            ),
        ],
    )
    def test_matches_with_nested_matchers(
        self,
        value: object,
        expected: Collection[object],
        matched: bool,
    ) -> None:
        assert PartialSet(expected).matches(value) is matched

    def test_repr(self) -> None:
        assert repr(PartialSet({1, 2})) == "PartialSet({1, 2})"

    def test_satisfies_matcher_protocol(self) -> None:
        assert isinstance(PartialSet({1}), Matcher)

    def test_works_with_declarative_mock(self) -> None:
        class Service:
            def save(self, tags: set[str]) -> str:
                return ""

        mock = DeclarativeMock(Service)
        mock.expect(Service.save, PartialSet({"a", "b"})).returns("ok").once()

        assert mock.save({"a", "b", "c"}) == "ok"
        mock.verify()


class TestSubsetOf:
    @pytest.mark.parametrize(
        ("value", "expected", "matched"),
        [
            pytest.param({1, 2}, {1, 2, 3}, True, id="strict-subset"),
            pytest.param({1, 2}, {1, 2}, True, id="equal-set"),
            pytest.param(set[Any](), {1, 2}, True, id="empty-set"),
            pytest.param(frozenset[int]({1, 2}), {1, 2, 3}, True, id="frozenset"),
            pytest.param({1, 4}, {1, 2, 3}, False, id="unexpected-item"),
            pytest.param([1, 2], {1, 2, 3}, False, id="list-rejected"),
            pytest.param({1: "a"}, {1, 2}, False, id="dict-rejected"),
            pytest.param(123, {1, 2}, False, id="int-rejected"),
        ],
    )
    def test_matches_plain_values(
        self,
        value: object,
        expected: Collection[object],
        matched: bool,
    ) -> None:
        assert SubsetOf(expected).matches(value) is matched

    def test_matches_with_nested_matchers(self) -> None:
        matcher = SubsetOf([StartsWith("a"), "ok"])
        assert matcher.matches({"a1", "a2", "ok"}) is True
        assert matcher.matches({"a1", "bad"}) is False

    def test_repr(self) -> None:
        assert repr(SubsetOf({1, 2})) == "SubsetOf({1, 2})"

    def test_satisfies_matcher_protocol(self) -> None:
        assert isinstance(SubsetOf({1}), Matcher)

    def test_works_with_declarative_mock(self) -> None:
        class Service:
            def grant(self, perms: set[str]) -> str:
                return ""

        mock = DeclarativeMock(Service)
        mock.expect(Service.grant, SubsetOf({"read", "write"})).returns("ok").once()

        assert mock.grant({"read"}) == "ok"
        mock.verify()


class TestMappingOf:
    @pytest.mark.parametrize(
        ("value", "expected", "matched"),
        [
            pytest.param({"b": 1, "a": 2}, {"a": 2, "b": 1}, True, id="same-pairs"),
            pytest.param({"a": 1}, {"a": 2}, False, id="different-value"),
            pytest.param({"a": 1, "b": 2}, {"a": 1}, False, id="extra-key"),
            pytest.param({"a": 1}, {"a": 1, "b": 2}, False, id="missing-key"),
            pytest.param(UserDict({"a": 1}), {"a": 1}, True, id="user-dict"),
            pytest.param(
                MappingProxyType({"b": 1, "a": 2}),
                {"a": 2, "b": 1},
                True,
                id="mapping-proxy",
            ),
            pytest.param([("a", 1)], {"a": 1}, False, id="list"),
            pytest.param((("a", 1),), {"a": 1}, False, id="tuple"),
            pytest.param(1, {"a": 1}, False, id="int"),
        ],
    )
    def test_matches(
        self,
        value: object,
        expected: Mapping[object, object],
        matched: bool,
    ) -> None:
        assert MappingOf(expected).matches(value) is matched

    def test_satisfies_matcher_protocol(self) -> None:
        assert isinstance(MappingOf({"a": 1}), Matcher)


class TestAnyOrder:
    @pytest.mark.parametrize(
        ("value", "expected", "matched"),
        [
            pytest.param([1, 2, 3], [3, 1, 2], True, id="permuted"),
            pytest.param([1, 2, 3], [1, 2, 3], True, id="same-order"),
            pytest.param((1, 2, 3), [3, 2, 1], True, id="tuple"),
            pytest.param([2, 0, 1], range(3), True, id="range"),
            pytest.param([1], [1], True, id="single"),
            pytest.param([], [], True, id="empty-lists"),
            pytest.param((), [], True, id="empty-tuple"),
            pytest.param([1, 2], [1, 2, 3], False, id="shorter-value"),
            pytest.param([1, 2, 3], [1, 2], False, id="shorter-expected"),
            pytest.param([1, 2, 3], [1, 2, 4], False, id="different-item"),
            pytest.param([1, 2], [1, 1], False, id="duplicate-expected"),
            pytest.param([1.0, 2.0], [2, 1], True, id="floats"),
            pytest.param([[2], [1]], [[1], [2]], True, id="nested-lists"),
            pytest.param([{2}, {1}], [{1}, {2}], True, id="nested-sets"),
            pytest.param([1], [True], True, id="bool-equals-int"),
            pytest.param([1, 2], [True, 2], True, id="bool-with-int"),
            pytest.param([1, 2], [1, True], False, id="bool-takes-the-only-one"),
            pytest.param([float("nan")], [float("nan")], False, id="nan"),
        ],
    )
    def test_matches_same_items_in_any_order(
        self,
        value: object,
        expected: Collection[object],
        matched: bool,
    ) -> None:
        assert AnyOrder(expected).matches(value) is matched

    @pytest.mark.parametrize(
        ("value", "expected", "matched"),
        [
            pytest.param([1, 1], [1, 1], True, id="two-ones"),
            pytest.param([1, 1, 1], [1, 1, 1], True, id="three-ones"),
            pytest.param([2, 1, 2], [1, 2, 2], True, id="two-twos"),
            pytest.param([1, 2], [1, 1], False, id="one-extra-one"),
            pytest.param([1, 1], [1, 2], False, id="missing-two"),
            pytest.param([1, 1, 2], [1, 1, 1], False, id="three-vs-two"),
            pytest.param("aa", ["a", "a"], True, id="repeated-char"),
            pytest.param("ab", ["a", "a"], False, id="different-chars"),
            pytest.param(b"aa", [97, 97], True, id="repeated-byte"),
            pytest.param(b"ab", [97, 97], False, id="different-bytes"),
            pytest.param({1, 2}, [1, 1], False, id="set-collapses-duplicate"),
        ],
    )
    def test_pairs_each_item_with_a_distinct_element(
        self,
        value: object,
        expected: Collection[object],
        matched: bool,
    ) -> None:
        assert AnyOrder(expected).matches(value) is matched

    @pytest.mark.parametrize(
        ("value", "expected", "matched"),
        [
            pytest.param(
                [11, -1], [GreaterThan(10), LessThan(0)], True, id="greater-and-less"
            ),
            pytest.param(
                [-1, 11],
                [GreaterThan(10), LessThan(0)],
                True,
                id="swapped-greater-and-less",
            ),
            pytest.param(
                [11, 12], [GreaterThan(10), LessThan(0)], False, id="both-greater"
            ),
            pytest.param(
                [1, 2], [GreaterThan(0), GreaterThan(0)], True, id="two-positive"
            ),
            pytest.param(
                [15, 5],
                [GreaterThan(0), GreaterThan(10)],
                True,
                id="backtrack-large-first",
            ),
            pytest.param(
                [5, 15],
                [GreaterThan(10), GreaterThan(0)],
                True,
                id="backtrack-large-second",
            ),
            pytest.param(
                [5, 6], [GreaterThan(0), GreaterThan(10)], False, id="no-large-enough"
            ),
            pytest.param(
                [15, 5],
                [GreaterThan(10), GreaterThan(10)],
                False,
                id="both-need-the-large-one",
            ),
            pytest.param(
                [15, -1, 5],
                [GreaterThan(0), GreaterThan(10), LessThan(0)],
                True,
                id="three-with-greater",
            ),
            pytest.param(
                [15, -1, 5],
                [GreaterThan(0), LessThan(10), LessThan(0)],
                True,
                id="three-with-less",
            ),
            pytest.param([2, 1], [Equals(1), Equals(2)], True, id="equals-swapped"),
            pytest.param([1, 1], [Equals(1), Equals(1)], True, id="equals-duplicates"),
            pytest.param(
                [1, 2], [Equals(1), Equals(1)], False, id="equals-missing-duplicate"
            ),
            pytest.param([1, "x"], [Anything(), Anything()], True, id="two-anything"),
            pytest.param([1], [Anything(), Anything()], False, id="anything-too-short"),
            pytest.param(
                ["x", 1], [Anything(), Equals(1)], True, id="anything-then-equals"
            ),
            pytest.param(
                ["x", 2],
                [Anything(), Equals(1)],
                False,
                id="anything-then-wrong-equals",
            ),
        ],
    )
    def test_applies_matcher_items(
        self,
        value: object,
        expected: Collection[object],
        matched: bool,
    ) -> None:
        assert AnyOrder(expected).matches(value) is matched

    @pytest.mark.parametrize(
        ("value", "expected", "matched"),
        [
            pytest.param("ba", ["a", "b"], True, id="str-chars"),
            pytest.param(["a", "b"], "ba", True, id="chars-str"),
            pytest.param("ab", ["b", "a"], True, id="reversed-chars"),
            pytest.param("ab", "ba", True, id="str-str"),
            pytest.param("ab", ["a"], False, id="short-expected"),
            pytest.param("ab", ["a", "b", "c"], False, id="long-expected"),
            pytest.param("", [], True, id="empty-str"),
            pytest.param([], "", True, id="empty-list"),
            pytest.param(UserString("ba"), ["a", "b"], True, id="userstring-chars"),
            pytest.param(["a", "b"], UserString("ba"), True, id="chars-userstring"),
            pytest.param(b"ba", [98, 97], True, id="bytes-ints"),
            pytest.param([97, 98], b"ab", True, id="ints-bytes"),
            pytest.param(bytearray(b"ba"), [98, 97], True, id="bytearray-ints"),
            pytest.param(memoryview(b"ba"), [98, 97], True, id="memoryview-ints"),
            pytest.param([97, 98], bytearray(b"ba"), True, id="ints-bytearray"),
            pytest.param("ab", b"ab", False, id="str-vs-bytes"),
            pytest.param(b"ab", ["a", "b"], False, id="bytes-vs-chars"),
        ],
    )
    def test_compares_string_like_values_by_elements(
        self,
        value: object,
        expected: Collection[object],
        matched: bool,
    ) -> None:
        assert AnyOrder(expected).matches(value) is matched

    @pytest.mark.parametrize(
        ("value", "expected", "matched"),
        [
            pytest.param({1, 2}, [2, 1], True, id="set-list"),
            pytest.param([1, 2], {2, 1}, True, id="list-set"),
            pytest.param(frozenset({1, 2}), [2, 1], True, id="frozenset"),
            pytest.param({1, 2}, [1, 3], False, id="different-set"),
            pytest.param("ba", {"a", "b"}, True, id="str-set"),
            pytest.param({"b": 1, "a": 2}, ["a", "b"], True, id="dict-keys-as-list"),
            pytest.param(["a", "b"], {"b": 1, "a": 2}, True, id="list-dict-keys"),
            pytest.param({"a": 1, "b": 2}.keys(), ["b", "a"], True, id="keys-view"),
            pytest.param({"a": 1, "b": 2}.values(), [2, 1], True, id="values-view"),
            pytest.param(
                {"a": 1, "b": 2}.items(), [("b", 2), ("a", 1)], True, id="items-view"
            ),
            pytest.param(set[object](), [], True, id="empty-set"),
            pytest.param({}, [], True, id="empty-dict"),
            pytest.param([], {}, True, id="empty-list-dict"),
            pytest.param({"a": 1}, ["a", "b"], False, id="missing-key"),
        ],
    )
    def test_matches_non_sequence_collections_by_iteration(
        self,
        value: object,
        expected: Collection[object],
        matched: bool,
    ) -> None:
        assert AnyOrder(expected).matches(value) is matched

    @pytest.mark.parametrize(
        "value",
        [
            pytest.param(1, id="int"),
            pytest.param(None, id="none"),
            pytest.param(True, id="bool"),
        ],
    )
    def test_rejects_a_non_collection(self, value: object) -> None:
        assert AnyOrder([1]).matches(value) is False

    def test_equality_uses_matches(self) -> None:
        assert [2, 1] == AnyOrder([1, 2])  # noqa: SIM300
        assert AnyOrder([1, 2]) == [2, 1]
        assert [1, 2] != AnyOrder([1, 1])  # noqa: SIM300

    def test_repr_lists_the_items(self) -> None:
        assert repr(AnyOrder([3, 1, 2])) == "AnyOrder([3, 1, 2])"
        assert repr(AnyOrder((2, 1))) == "AnyOrder([2, 1])"
        assert repr(AnyOrder("ba")) == "AnyOrder(['b', 'a'])"

    def test_satisfies_matcher_protocol(self) -> None:
        assert isinstance(AnyOrder([]), Matcher)


class TestPartialMapping:
    @pytest.mark.parametrize(
        ("value", "expected", "matched"),
        [
            pytest.param({"a": 1, "b": 2}, {"a": 1}, True, id="extra-key"),
            pytest.param(
                {"status": "ok", "id": 1}, {"status": "ok"}, True, id="status-with-id"
            ),
            pytest.param({"a": 1}, {"a": 1, "b": 2}, False, id="missing-key"),
            pytest.param({"a": 1}, {"b": 1}, False, id="wrong-key"),
            pytest.param({"a": 1}, {}, True, id="empty-expected"),
            pytest.param({}, {}, True, id="empty-mapping"),
            pytest.param(UserDict({"a": 1, "b": 2}), {"b": 2}, True, id="user-dict"),
            pytest.param(
                MappingProxyType({"a": 1, "extra": 9}),
                {"a": 1},
                True,
                id="mapping-proxy",
            ),
            pytest.param([("a", 1)], {"a": 1}, False, id="list"),
            pytest.param(None, {"a": 1}, False, id="none"),
            pytest.param(1, {}, False, id="int"),
        ],
    )
    def test_matches(
        self,
        value: object,
        expected: Mapping[object, object],
        matched: bool,
    ) -> None:
        assert PartialMapping(expected).matches(value) is matched

    def test_applies_a_matcher_value(self) -> None:
        assert PartialMapping({"a": GreaterThan(0)}).matches({"a": 1, "b": 2}) is True
        assert PartialMapping({"a": GreaterThan(0)}).matches({"a": 0}) is False

    def test_nested_partial_mapping(self) -> None:
        value = {"user": {"name": "a", "age": 1}}
        assert (
            PartialMapping({"user": PartialMapping({"name": "a"})}).matches(value)
            is True
        )

    def test_equality_uses_matches(self) -> None:
        assert {"a": 1, "b": 2} == PartialMapping({"a": 1})  # noqa: SIM300
        assert PartialMapping({"b": 1}) != {"a": 1}

    def test_repr(self) -> None:
        assert (
            repr(PartialMapping({"status": "ok"})) == "PartialMapping({'status': 'ok'})"
        )

    def test_satisfies_matcher_protocol(self) -> None:
        assert isinstance(PartialMapping({}), Matcher)


class TestJsonOf:
    @pytest.mark.parametrize(
        "payload",
        [
            pytest.param('{"b": "two", "a": 1}', id="str"),
            pytest.param(b'{"a": 1, "b": "two"}', id="bytes"),
            pytest.param(bytearray(b'{"a": 1, "b": "two"}'), id="bytearray"),
        ],
    )
    def test_matches_json_object_str_bytes_and_bytearray(self, payload: object) -> None:
        assert JsonOf({"a": 1, "b": "two"}).matches(payload) is True

    @pytest.mark.parametrize(
        ("expected", "payload"),
        [
            pytest.param([1, 2, 3], "[1, 2, 3]", id="array"),
            pytest.param("hello", '"hello"', id="string"),
            pytest.param(42, "42", id="int"),
            pytest.param(True, "true", id="bool"),
            pytest.param(None, "null", id="null"),
            pytest.param(
                {"id": GreaterThan(0), "tags": AnyOrder(["a", "b"])},
                '{"id": 5, "tags": ["b", "a"]}',
                id="nested-matchers",
            ),
        ],
    )
    def test_matches_arrays_scalars_and_nested_matchers(
        self, expected: JsonValue, payload: str
    ) -> None:
        assert JsonOf(expected).matches(payload) is True

    @pytest.mark.parametrize(
        "payload",
        [
            pytest.param('{"a": 1, "extra": 2}', id="extra-key"),
            pytest.param("not json", id="invalid-json"),
            pytest.param(b"\xff\xfe", id="invalid-utf8"),
            pytest.param({"a": 1}, id="already-decoded-dict"),
            pytest.param(123, id="non-str-int"),
        ],
    )
    def test_rejects_mismatched_values_extra_keys_and_invalid_json(
        self, payload: object
    ) -> None:
        assert JsonOf({"a": 1}).matches(payload) is False

    def test_repr(self) -> None:
        assert repr(JsonOf({"a": 1})) == "JsonOf({'a': 1})"


class TestPartialJson:
    @pytest.mark.parametrize(
        "payload",
        [
            pytest.param('{"id": 7, "status": "ok", "extra": 123}', id="str-extra-key"),
            pytest.param(b'{"id": 1, "status": "ok"}', id="bytes"),
            pytest.param(bytearray(b'{"id": 2, "status": "ok"}'), id="bytearray"),
        ],
    )
    def test_matches_json_object_ignoring_extra_keys(self, payload: object) -> None:
        assert (
            PartialJson({"id": GreaterThan(0), "status": "ok"}).matches(payload) is True
        )

    @pytest.mark.parametrize(
        ("expected", "payload"),
        [
            pytest.param([1, 3], "[1, 2, 3]", id="array-subset"),
            pytest.param(
                [GreaterThan(0), "a"],
                '[5, "a", "extra"]',
                id="array-with-matcher",
            ),
            pytest.param("hello", '"hello"', id="string"),
            pytest.param(42, "42", id="int"),
            pytest.param(True, "true", id="bool"),
            pytest.param(None, "null", id="null"),
            pytest.param(GreaterThan(10), "42", id="top-level-matcher"),
        ],
    )
    def test_matches_arrays_scalars_and_matchers(
        self, expected: JsonValue, payload: str
    ) -> None:
        assert PartialJson(expected).matches(payload) is True

    @pytest.mark.parametrize(
        ("expected", "payload"),
        [
            pytest.param({"id": 1}, '{"other": 1}', id="missing-key"),
            pytest.param({"id": 1}, '{"id": 2}', id="wrong-value"),
            pytest.param({"id": 1}, "[1, 2]", id="object-vs-array"),
            pytest.param({"id": 1}, '"id"', id="object-vs-string"),
            pytest.param([1, 4], "[1, 2, 3]", id="array-missing-element"),
            pytest.param(["a"], '"abc"', id="array-vs-string"),
            pytest.param(["a"], '{"a": 1}', id="array-vs-object"),
            pytest.param(42, "43", id="scalar-mismatch"),
            pytest.param({"id": 1}, "not json", id="invalid-json"),
            pytest.param({"id": 1}, b"\xff\xfe", id="invalid-utf8"),
            pytest.param({"id": 1}, {"id": 1}, id="already-decoded-dict"),
        ],
    )
    def test_rejects_mismatches_wrong_kinds_and_invalid_json(
        self, expected: JsonValue, payload: object
    ) -> None:
        assert PartialJson(expected).matches(payload) is False

    def test_repr(self) -> None:
        assert repr(PartialJson({"a": 1})) == "PartialJson({'a': 1})"


class TestIsJson:
    @pytest.mark.parametrize(
        "payload",
        [
            pytest.param('{"a": 1}', id="object-str"),
            pytest.param("[1, 2, 3]", id="array-str"),
            pytest.param('"hello"', id="string-str"),
            pytest.param("42", id="int-str"),
            pytest.param("true", id="bool-str"),
            pytest.param("null", id="null-str"),
            pytest.param(b'{"a": 1}', id="bytes"),
            pytest.param(bytearray(b"[1]"), id="bytearray"),
        ],
    )
    def test_matches_valid_json(self, payload: object) -> None:
        assert IsJson().matches(payload) is True

    @pytest.mark.parametrize(
        "payload",
        [
            pytest.param("", id="empty-str"),
            pytest.param("not json", id="invalid-json"),
            pytest.param('{"a": }', id="malformed-json"),
            pytest.param(b"\xff\xfe", id="invalid-utf8"),
            pytest.param({"a": 1}, id="dict"),
            pytest.param([1, 2], id="list"),
            pytest.param(123, id="int"),
            pytest.param(None, id="none"),
        ],
    )
    def test_rejects_invalid_json_and_non_strings(self, payload: object) -> None:
        assert IsJson().matches(payload) is False

    def test_repr(self) -> None:
        assert repr(IsJson()) == "IsJson()"


class TestNamespace:
    @pytest.mark.parametrize(
        ("value", "matched"),
        [
            pytest.param(SimpleNamespace(name="n", qty=2), True, id="exact"),
            pytest.param(SimpleNamespace(qty=2, name="n"), True, id="different-order"),
            pytest.param(SimpleNamespace(name="n", qty=2, extra=1), False, id="extra"),
            pytest.param(SimpleNamespace(name="n"), False, id="missing"),
            pytest.param(SimpleNamespace(name="x", qty=2), False, id="wrong-value"),
            pytest.param(SimpleNamespace(), False, id="empty"),
            pytest.param(object(), False, id="object"),
            pytest.param(1, False, id="int"),
            pytest.param(None, False, id="none"),
        ],
    )
    def test_matches(self, value: object, matched: bool) -> None:
        assert Namespace(name="n", qty=2).matches(value) is matched

    def test_matches_a_plain_instance(self) -> None:
        class Item:
            def __init__(self) -> None:
                self.name = "n"
                self.qty = 2

        assert Namespace(name="n", qty=2).matches(Item()) is True

    def test_empty_matches_an_instance_with_no_attributes(self) -> None:
        class Item:
            pass

        assert Namespace().matches(Item()) is True
        assert Namespace().matches(SimpleNamespace(name="n")) is False
        assert Namespace().matches(object()) is True
        assert Namespace().matches(1) is True
        assert Namespace().matches(None) is True
        assert Namespace(name="n").matches(object()) is False

    def test_ignores_class_attributes(self) -> None:
        class Item:
            kind = "book"

            def __init__(self) -> None:
                self.name = "n"

        assert Namespace(name="n").matches(Item()) is True
        assert Namespace(name="n", kind="book").matches(Item()) is False

    def test_matches_slotted_attributes(self) -> None:
        class Item:
            __slots__ = ("name",)

            def __init__(self) -> None:
                self.name = "n"

        assert Namespace(name="n").matches(Item()) is True
        assert Namespace(name="x").matches(Item()) is False
        assert Namespace().matches(Item()) is False

    def test_matches_a_string_slot(self) -> None:
        class Item:
            __slots__ = "name"  # noqa: PLC0205

            def __init__(self) -> None:
                self.name = "n"

        assert Namespace(name="n").matches(Item()) is True

    def test_matches_a_slot_and_instance_attributes(self) -> None:
        class Item:
            __slots__ = ("__dict__", "name")

            def __init__(self) -> None:
                self.name = "n"
                self.extra = 1

        assert Namespace(name="n", extra=1).matches(Item()) is True
        assert Namespace(name="n").matches(Item()) is False
        assert Namespace(extra=1).matches(Item()) is False

    def test_matches_inherited_slots(self) -> None:
        class Base:
            __slots__ = ("name",)

        class Child(Base):
            __slots__ = ("qty",)

            def __init__(self) -> None:
                self.name = "n"
                self.qty = 2

        assert Namespace(name="n", qty=2).matches(Child()) is True
        assert Namespace(name="n").matches(Child()) is False

    def test_ignores_an_uninitialized_slot(self) -> None:
        class Item:
            __slots__ = ("name", "qty")

            def __init__(self) -> None:
                self.name = "n"

        assert Namespace(name="n").matches(Item()) is True
        assert Namespace(name="n", qty=1).matches(Item()) is False

    def test_matches_when_every_slot_is_uninitialized(self) -> None:
        class Item:
            __slots__ = ("name",)

        assert Namespace().matches(Item()) is True
        assert Namespace(name="n").matches(Item()) is False

    def test_prefers_a_slot_over_a_dict_entry(self) -> None:
        class Base:
            __slots__ = ("name",)
            name: str

        class Child(Base):
            pass

        item = Child()
        item.name = "slot"
        item.__dict__["name"] = "dict"

        assert item.name == "slot"
        assert Namespace(name="slot").matches(item) is True
        assert Namespace(name="dict").matches(item) is False

    def test_empty_matches_an_object_without_instance_attributes(self) -> None:
        class Item:
            __slots__ = ()

        class Point(NamedTuple):
            name: str

        assert Namespace().matches(Item()) is True
        assert Namespace(name="n").matches(Point("n")) is False
        assert Namespace().matches(Point("n")) is True

    def test_ignores_properties(self) -> None:
        class Item:
            def __init__(self) -> None:
                self.name = "n"

            @property
            def kind(self) -> str:
                return "book"

        assert Namespace(name="n").matches(Item()) is True
        assert Namespace(name="n", kind="book").matches(Item()) is False

    def test_rejects_a_non_mapping_dict(self) -> None:
        class Item:
            def __getattribute__(self, name: str, /) -> object:
                if name == "__dict__":
                    return "no"
                return object.__getattribute__(self, name)

        assert Namespace(name="n").matches(Item()) is False

    def test_applies_a_matcher_value(self) -> None:
        class Qty:
            def __init__(self, value: int) -> None:
                self.value = value

            def __eq__(self, other: object) -> bool:
                return isinstance(other, Qty) and self.value == other.value

            def __hash__(self) -> int:
                return hash(self.value)

        class Item:
            def __init__(self) -> None:
                self.qty = Qty(2)

        assert Namespace(qty=Anything()).matches(Item()) is True
        assert Namespace(qty=GreaterThan(0)).matches(SimpleNamespace(qty=2)) is True
        assert Namespace(qty=GreaterThan(0)).matches(SimpleNamespace(qty=0)) is False

    def test_nested_namespace(self) -> None:
        value = SimpleNamespace(user=SimpleNamespace(name="a", age=1))
        assert Namespace(user=PartialNamespace(name="a")).matches(value) is True

    def test_equality_uses_matches(self) -> None:
        value = SimpleNamespace(name="n", qty=2)
        assert value == Namespace(name="n", qty=2)
        assert Namespace(name="n") != value

    def test_repr(self) -> None:
        assert repr(Namespace(name="n", qty=2)) == "Namespace(name='n', qty=2)"
        assert repr(Namespace()) == "Namespace()"

    def test_satisfies_matcher_protocol(self) -> None:
        assert isinstance(Namespace(), Matcher)


class TestPartialNamespace:
    @pytest.mark.parametrize(
        ("value", "matched"),
        [
            pytest.param(SimpleNamespace(name="n", qty=2), True, id="extra"),
            pytest.param(SimpleNamespace(name="n"), True, id="exact"),
            pytest.param(SimpleNamespace(qty=1, name="n"), True, id="different-order"),
            pytest.param(SimpleNamespace(name="x"), False, id="wrong-value"),
            pytest.param(SimpleNamespace(), False, id="missing"),
            pytest.param(SimpleNamespace(qty=2), False, id="wrong-key"),
            pytest.param(object(), False, id="object"),
            pytest.param(1, False, id="int"),
            pytest.param(None, False, id="none"),
        ],
    )
    def test_matches(self, value: object, matched: bool) -> None:
        assert PartialNamespace(name="n").matches(value) is matched

    def test_empty_matches_any_object(self) -> None:
        assert PartialNamespace().matches(SimpleNamespace(name="n")) is True
        assert PartialNamespace().matches(object()) is True
        assert PartialNamespace().matches(1) is True

    def test_ignores_class_attributes(self) -> None:
        class Item:
            kind = "book"

            def __init__(self) -> None:
                self.name = "n"

        assert PartialNamespace(name="n").matches(Item()) is True
        assert PartialNamespace(kind="book").matches(Item()) is False

    def test_matches_slotted_attributes(self) -> None:
        class Item:
            __slots__ = ("name",)

            def __init__(self) -> None:
                self.name = "n"

        assert PartialNamespace(name="n").matches(Item()) is True
        assert PartialNamespace(name="x").matches(Item()) is False

    def test_matches_a_slot_and_instance_attributes(self) -> None:
        class Item:
            __slots__ = ("__dict__", "name")

            def __init__(self) -> None:
                self.name = "n"
                self.extra = 1

        assert PartialNamespace(name="n", extra=1).matches(Item()) is True
        assert PartialNamespace(name="x").matches(Item()) is False

    def test_ignores_a_property(self) -> None:
        class Item:
            @property
            def name(self) -> str:
                return "n"

        assert PartialNamespace(name="n").matches(Item()) is False

    def test_missing_attribute_does_not_satisfy_a_matcher(self) -> None:
        assert PartialNamespace(name=Anything()).matches(object()) is False

    def test_applies_a_matcher_value(self) -> None:
        present = SimpleNamespace(name="n", qty=2)
        absent = SimpleNamespace(qty=0)
        assert PartialNamespace(qty=GreaterThan(0)).matches(present) is True
        assert PartialNamespace(qty=GreaterThan(0)).matches(absent) is False

    def test_nested_partial_namespace(self) -> None:
        value = SimpleNamespace(user=SimpleNamespace(name="a", age=1))
        assert PartialNamespace(user=PartialNamespace(name="a")).matches(value) is True

    def test_equality_uses_matches(self) -> None:
        value = SimpleNamespace(name="n", qty=2)
        assert value == PartialNamespace(name="n")
        assert PartialNamespace(qty=1) != value

    def test_repr(self) -> None:
        assert repr(PartialNamespace(name="n")) == "PartialNamespace(name='n')"
        assert repr(PartialNamespace()) == "PartialNamespace()"

    def test_satisfies_matcher_protocol(self) -> None:
        assert isinstance(PartialNamespace(), Matcher)


class TestHasAttrs:
    def test_matches_existing_attribute(self) -> None:
        class Item:
            name = "n"

        assert HasAttrs("name").matches(Item()) is True

    def test_matches_every_attribute(self) -> None:
        class Item:
            name = "n"
            kind = "book"

        assert HasAttrs("name", "kind").matches(Item()) is True

    def test_rejects_when_any_attribute_is_missing(self) -> None:
        class Item:
            name = "n"

        assert HasAttrs("name").matches(object()) is False
        assert HasAttrs("name", "kind").matches(Item()) is False

    def test_repr(self) -> None:
        assert repr(HasAttrs("name")) == "HasAttrs('name')"
        assert repr(HasAttrs("name", "kind")) == "HasAttrs('name', 'kind')"

    def test_satisfies_matcher_protocol(self) -> None:
        assert isinstance(HasAttrs("name"), Matcher)


class TestAttrs:
    def test_matches_properties_class_attrs_slots_and_instance_attrs(self) -> None:
        class Item:
            kind = "book"

            def __init__(self) -> None:
                self.name = "n"
                self.note = None

            @property
            def price(self) -> int:
                return 10

        assert (
            Attrs(
                kind="book",
                name="n",
                note=None,
                price=GreaterThan(0),
            ).matches(Item())
            is True
        )

    def test_rejects_missing_or_mismatched_attributes(self) -> None:
        class Item:
            name = "n"

        assert Attrs(name="other").matches(Item()) is False
        assert Attrs(missing=1).matches(Item()) is False
        assert Attrs(missing=None).matches(Item()) is False

    def test_repr(self) -> None:
        assert repr(Attrs(name="n", qty=2)) == "Attrs(name='n', qty=2)"

    def test_satisfies_matcher_protocol(self) -> None:
        assert isinstance(Attrs(name="n"), Matcher)


class TestOrdering:
    @pytest.mark.parametrize(
        ("matcher", "value", "expected"),
        [
            pytest.param(LessThan(3), 2, True, id="less-than"),
            pytest.param(LessThan(3), 3, False, id="less-than-equal"),
            pytest.param(GreaterThan(3), 4, True, id="greater-than"),
            pytest.param(GreaterThan(3), 3, False, id="greater-than-equal"),
            pytest.param(LessEquals(3), 3, True, id="less-equals"),
            pytest.param(LessEquals(3), 4, False, id="less-equals-above"),
            pytest.param(GreaterEquals(3), 3, True, id="greater-equals"),
            pytest.param(GreaterEquals(3), 2, False, id="greater-equals-below"),
            pytest.param(Range(0, 10), 5, True, id="inside-range"),
            pytest.param(Range(0, 10), 0, False, id="range-left-edge"),
            pytest.param(Range(0, 10), 10, False, id="range-right-edge"),
        ],
    )
    def test_matches(self, matcher: Matcher, value: int, expected: bool) -> None:
        assert matcher.matches(value) is expected

    @pytest.mark.parametrize(
        ("matcher", "text"),
        [
            pytest.param(LessThan(3), "LessThan(3)", id="less-than"),
            pytest.param(GreaterThan(3), "GreaterThan(3)", id="greater-than"),
            pytest.param(LessEquals(3), "LessEquals(3)", id="less-equals"),
            pytest.param(GreaterEquals(3), "GreaterEquals(3)", id="greater-equals"),
            pytest.param(Range(0, 10), "Range(left=0, right=10)", id="range"),
        ],
    )
    def test_repr(self, matcher: Matcher, text: str) -> None:
        assert repr(matcher) == text

    def test_incomparable_value_raises(self) -> None:
        with pytest.raises(TypeError):
            LessThan(3).matches("a")


class TestApprox:
    def test_matches_exact_value(self) -> None:
        assert Approx(1.0).matches(1.0) is True

    def test_matches_int(self) -> None:
        assert Approx(1.0).matches(1) is True

    def test_matches_within_relative_tolerance(self) -> None:
        assert Approx(1.0).matches(1.0 + 1e-12) is True

    def test_rejects_outside_relative_tolerance(self) -> None:
        assert Approx(1.0).matches(1.0 + 1e-6) is False

    def test_absolute_tolerance(self) -> None:
        assert Approx(1.0, rel_tol=0, abs_tol=0.1).matches(1.05) is True

    def test_rejects_outside_absolute_tolerance(self) -> None:
        assert Approx(1.0, rel_tol=0, abs_tol=0.1).matches(1.2) is False

    def test_rejects_non_float(self) -> None:
        assert Approx(1.0).matches("1") is False

    def test_repr(self) -> None:
        assert repr(Approx(1.0)) == "Approx(1.0, rel_tol=1e-09, abs_tol=0)"

    def test_satisfies_matcher_protocol(self) -> None:
        assert isinstance(Approx(1.0), Matcher)


class TestStartsWith:
    def test_matches_prefix(self) -> None:
        assert StartsWith("k").matches("key") is True

    def test_rejects_other_prefix(self) -> None:
        assert StartsWith("k").matches("eye") is False

    def test_rejects_non_string(self) -> None:
        assert StartsWith("k").matches(None) is False

    def test_repr(self) -> None:
        assert repr(StartsWith("k")) == "StartsWith('k')"


class TestEndsWith:
    def test_matches_suffix(self) -> None:
        assert EndsWith("ey").matches("key") is True

    def test_rejects_other_suffix(self) -> None:
        assert EndsWith("ey").matches("kid") is False

    def test_rejects_non_string(self) -> None:
        assert EndsWith("ey").matches(1) is False

    def test_repr(self) -> None:
        assert repr(EndsWith("ey")) == "EndsWith('ey')"


class TestRegex:
    def test_regex_alias(self) -> None:
        assert Regex is RegexMatch

    def test_match_from_start(self) -> None:
        assert RegexMatch(r"k.*").matches("key") is True

    def test_match_rejects_pattern_past_the_start(self) -> None:
        assert RegexMatch(r"ey").matches("key") is False

    def test_search_anywhere(self) -> None:
        assert RegexSearch("ey").matches("key") is True

    def test_fullmatch_whole_string(self) -> None:
        assert RegexFullmatch(r"k.y").matches("key") is True

    def test_fullmatch_rejects_extra_characters(self) -> None:
        assert RegexFullmatch(r"k.y").matches("key!") is False

    @pytest.mark.parametrize(
        ("matcher", "value"),
        [
            pytest.param(RegexMatch("a"), 1, id="match-int"),
            pytest.param(RegexSearch("a"), None, id="search-none"),
            pytest.param(RegexFullmatch("a"), b"a", id="fullmatch-bytes"),
        ],
    )
    def test_rejects_non_string(self, matcher: Matcher, value: object) -> None:
        assert matcher.matches(value) is False

    def test_ignore_case_flag(self) -> None:
        assert RegexMatch("a", flags=re.IGNORECASE).matches("A") is True

    def test_match_is_case_sensitive(self) -> None:
        assert RegexMatch("a").matches("A") is False

    def test_compiled_pattern(self) -> None:
        assert RegexSearch(re.compile(r"ey")).matches("key") is True

    def test_compiled_pattern_with_flags_raises(self) -> None:
        matcher = RegexMatch(re.compile("a"), flags=re.IGNORECASE)
        with pytest.raises(ValueError, match="flags"):
            matcher.matches("A")

    @pytest.mark.parametrize(
        ("matcher", "text"),
        [
            pytest.param(
                RegexMatch(r"k.*"),
                "RegexMatch(expected='k.*', flags=re.NOFLAG)",
                id="match",
            ),
            pytest.param(
                RegexSearch("ey"),
                "RegexSearch(expected='ey', flags=re.NOFLAG)",
                id="search",
            ),
            pytest.param(
                RegexFullmatch(r"k.y"),
                "RegexFullmatch(expected='k.y', flags=re.NOFLAG)",
                id="fullmatch",
            ),
        ],
    )
    def test_repr(self, matcher: Matcher, text: str) -> None:
        assert repr(matcher) == text


class TestIsNow:
    def test_matches_naive_now(self) -> None:
        assert IsNow().matches(datetime.now()) is True

    def test_matches_aware_now(self) -> None:
        assert IsNow().matches(datetime.now(UTC)) is True

    @pytest.mark.parametrize(
        "value",
        [
            pytest.param(datetime(2020, 1, 1), id="naive"),
            pytest.param(datetime(2020, 1, 1, tzinfo=UTC), id="aware"),
            pytest.param("now", id="str"),
            pytest.param(None, id="none"),
        ],
    )
    def test_rejects_distant_or_non_datetime(self, value: object) -> None:
        assert IsNow().matches(value) is False

    def test_timedelta_tolerance(self) -> None:
        moment = datetime.now() - timedelta(seconds=30)
        assert IsNow(tolerance=timedelta(seconds=120)).matches(moment) is True
        assert IsNow(tolerance=timedelta(seconds=1)).matches(moment) is False

    def test_negative_tolerance_matches_nothing(self) -> None:
        assert IsNow(tolerance=-1).matches(datetime.now()) is False
        assert IsNow(tolerance=timedelta(seconds=-1)).matches(datetime.now()) is False

    def test_equality_uses_matches(self) -> None:
        assert datetime.now(UTC) == IsNow()
        assert IsNow() != datetime(2020, 1, 1)

    def test_repr(self) -> None:
        assert repr(IsNow()) == "IsNow(tolerance=5.0)"
        assert repr(IsNow(tolerance=timedelta(seconds=10))) == "IsNow(tolerance=10.0)"

    def test_satisfies_matcher_protocol(self) -> None:
        assert isinstance(IsNow(), Matcher)


class TestIsIsoDatetime:
    @pytest.mark.parametrize(
        "value",
        [
            pytest.param("2026-12-05T20:00:00Z", id="utc-z"),
            pytest.param("2026-12-05T20:00:00+00:00", id="utc-offset"),
            pytest.param("2026-12-05T20:00:00", id="naive"),
            pytest.param("2026-12-05", id="date-only"),
        ],
    )
    def test_matches_valid_iso_datetime(self, value: str) -> None:
        assert IsIsoDatetime().matches(value) is True

    @pytest.mark.parametrize(
        "value",
        [
            pytest.param("", id="empty"),
            pytest.param("not-a-date", id="invalid-str"),
            pytest.param("2026-13-45", id="out-of-range"),
            pytest.param(datetime.now(UTC), id="datetime-obj"),
            pytest.param(123, id="int"),
            pytest.param(None, id="none"),
        ],
    )
    def test_rejects_invalid_or_non_str(self, value: object) -> None:
        assert IsIsoDatetime().matches(value) is False

    def test_repr(self) -> None:
        assert repr(IsIsoDatetime()) == "IsIsoDatetime()"


class TestIsUUID:
    UUID4 = UUID("12345678-1234-4234-8234-123456789abc")
    UUID1 = UUID("12345678-1234-1234-8234-123456789abc")
    UUID5 = UUID("12345678-1234-5234-8234-123456789abc")

    @pytest.mark.parametrize(
        ("value", "version", "matched"),
        [
            pytest.param(UUID4, 4, True, id="uuid4-version-4"),
            pytest.param(UUID4, 1, False, id="uuid4-version-1"),
            pytest.param(UUID4, 5, False, id="uuid4-version-5"),
            pytest.param(UUID1, 1, True, id="uuid1-version-1"),
            pytest.param(UUID1, 4, False, id="uuid1-version-4"),
            pytest.param(UUID5, 5, True, id="uuid5-version-5"),
            pytest.param(UUID5, 4, False, id="uuid5-version-4"),
            pytest.param(UUID(int=0), 4, False, id="nil-version-4"),
            pytest.param(str(UUID4), 4, True, id="uuid4-string-version-4"),
            pytest.param(str(UUID4), 1, False, id="uuid4-string-version-1"),
            pytest.param(str(UUID1), 4, False, id="uuid1-string-version-4"),
            pytest.param(str(UUID4).upper(), 4, True, id="uppercase-version-4"),
            pytest.param("urn:uuid:" + str(UUID1), 4, False, id="urn-version-4"),
            pytest.param(UUID4.hex, 4, True, id="hex-version-4"),
            pytest.param(str(UUID(int=0)), 4, False, id="nil-string-version-4"),
            pytest.param("123", 4, False, id="invalid-string"),
            pytest.param(None, 4, False, id="none"),
            pytest.param(1, 4, False, id="int"),
            pytest.param(UUID4.bytes, 4, False, id="bytes"),
        ],
    )
    def test_matches_requested_version(
        self, value: object, version: int, matched: bool
    ) -> None:
        assert IsUUID(version=version).matches(value) is matched

    @pytest.mark.parametrize(
        ("value", "matched"),
        [
            pytest.param(UUID4, True, id="uuid4"),
            pytest.param(UUID1, True, id="uuid1"),
            pytest.param(UUID5, True, id="uuid5"),
            pytest.param(UUID(int=0), True, id="nil"),
            pytest.param(str(UUID5), True, id="string"),
            pytest.param("{" + str(UUID4) + "}", True, id="braces"),
            pytest.param("not-a-uuid", False, id="invalid-string"),
            pytest.param("", False, id="empty-string"),
            pytest.param(" " + str(UUID4), False, id="leading-space"),
            pytest.param(None, False, id="none"),
            pytest.param(UUID4.bytes, False, id="bytes"),
        ],
    )
    def test_matches_any_version(self, value: object, matched: bool) -> None:
        assert IsUUID().matches(value) is matched

    def test_default_accepts_any_version(self) -> None:
        assert IsUUID().matches(self.UUID1) is True
        assert IsUUID().matches(str(self.UUID4)) is True

    def test_equality_uses_matches(self) -> None:
        assert self.UUID4 == IsUUID(version=4)  # noqa: SIM300
        assert IsUUID(version=4) == self.UUID4
        assert self.UUID1 != IsUUID(version=4)  # noqa: SIM300
        assert str(self.UUID1) != IsUUID(version=4)

    def test_repr_includes_version(self) -> None:
        assert repr(IsUUID()) == "IsUUID(version=None)"
        assert repr(IsUUID(version=4)) == "IsUUID(version=4)"

    def test_satisfies_matcher_protocol(self) -> None:
        assert isinstance(IsUUID(), Matcher)


class TestIsDataclass:
    @dataclass
    class Item:
        name: str

    @dataclass(frozen=True)
    class FrozenItem:
        name: str

    @dataclass(slots=True)
    class SlotsItem:
        name: str

    class ItemChild(Item):
        pass

    class Plain:
        pass

    class Point(NamedTuple):
        name: str

    Made = make_dataclass("Made", [("name", str)])

    @pytest.mark.parametrize(
        ("value", "matched"),
        [
            pytest.param(Item("n"), True, id="instance"),
            pytest.param(FrozenItem("n"), True, id="frozen-instance"),
            pytest.param(SlotsItem("n"), True, id="slots-instance"),
            pytest.param(ItemChild("n"), True, id="subclass-instance"),
            pytest.param(Made("n"), True, id="made-instance"),
            pytest.param(Item, False, id="class"),
            pytest.param(FrozenItem, False, id="frozen-class"),
            pytest.param(SlotsItem, False, id="slots-class"),
            pytest.param(ItemChild, False, id="subclass"),
            pytest.param(Made, False, id="made-class"),
            pytest.param(Plain(), False, id="plain-instance"),
            pytest.param(Plain, False, id="plain-class"),
            pytest.param(Point("n"), False, id="namedtuple"),
            pytest.param(object(), False, id="object"),
            pytest.param(None, False, id="none"),
            pytest.param("n", False, id="str"),
        ],
    )
    def test_matches_an_instance(self, value: object, matched: bool) -> None:
        assert IsDataclass(instance=True).matches(value) is matched

    @pytest.mark.parametrize(
        ("value", "matched"),
        [
            pytest.param(Item("n"), True, id="instance"),
            pytest.param(Item, True, id="class"),
            pytest.param(FrozenItem("n"), True, id="frozen-instance"),
            pytest.param(FrozenItem, True, id="frozen-class"),
            pytest.param(SlotsItem("n"), True, id="slots-instance"),
            pytest.param(SlotsItem, True, id="slots-class"),
            pytest.param(ItemChild("n"), True, id="subclass-instance"),
            pytest.param(ItemChild, True, id="subclass"),
            pytest.param(Made("n"), True, id="made-instance"),
            pytest.param(Made, True, id="made-class"),
            pytest.param(Plain(), False, id="plain-instance"),
            pytest.param(Plain, False, id="plain-class"),
            pytest.param(Point, False, id="namedtuple"),
            pytest.param(1, False, id="int"),
        ],
    )
    def test_matches_a_class_or_instance(self, value: object, matched: bool) -> None:
        assert IsDataclass(instance=False).matches(value) is matched

    def test_default_matches_an_instance(self) -> None:
        assert IsDataclass().matches(self.Item("n")) is True
        assert IsDataclass().matches(self.Item) is False

    def test_equality_uses_matches(self) -> None:
        assert self.Item("n") == IsDataclass()
        assert IsDataclass() == self.Item("n")
        assert self.Item != IsDataclass()

    def test_repr_includes_instance(self) -> None:
        assert repr(IsDataclass()) == "IsDataclass(instance=True)"
        assert repr(IsDataclass(instance=False)) == "IsDataclass(instance=False)"

    def test_satisfies_matcher_protocol(self) -> None:
        assert isinstance(IsDataclass(), Matcher)


class TestIsException:
    def test_default_matches_any_base_exception(self) -> None:
        assert IsException().matches(ValueError("boom")) is True
        assert IsException().matches(KeyboardInterrupt()) is True
        assert IsException().matches(ValueError) is False
        assert IsException().matches("boom") is False

    def test_matches_type_and_subclasses(self) -> None:
        assert IsException(LookupError).matches(KeyError("k")) is True
        assert IsException(ValueError).matches(KeyError("k")) is False

    def test_matches_multiple_types(self) -> None:
        matcher = IsException(TimeoutError, ConnectionError)
        assert matcher.matches(TimeoutError("t")) is True
        assert matcher.matches(ConnectionError("c")) is True
        assert matcher.matches(ValueError("v")) is False

    def test_matches_regex_string_and_compiled_pattern(self) -> None:
        assert IsException(ValueError, match=r"id=\d+").matches(
            ValueError("invalid id=42!")
        )
        assert (
            IsException(ValueError, match=r"id=\d+").matches(ValueError("invalid id"))
            is False
        )
        pattern = re.compile("BAD", re.IGNORECASE)
        assert IsException(ValueError, match=pattern).matches(ValueError("bad input"))

    def test_repr(self) -> None:
        assert repr(IsException()) == "IsException(BaseException, match=None)"
        assert (
            repr(IsException(ValueError, match="bad"))
            == "IsException(ValueError, match='bad')"
        )
        assert (
            repr(IsException(TimeoutError, ConnectionError))
            == "IsException(TimeoutError, ConnectionError, match=None)"
        )

    def test_satisfies_matcher_protocol(self) -> None:
        assert isinstance(IsException(), Matcher)

    def test_works_with_declarative_mock(self) -> None:
        class Tracker:
            def capture(self, exc: BaseException) -> str:
                return ""

        mock = DeclarativeMock(Tracker)
        mock.expect(Tracker.capture, IsException(ValueError, match=r"invalid")).returns(
            "ok"
        ).once()

        assert mock.capture(ValueError("invalid payload")) == "ok"
        mock.verify()


class TestAnd:
    def test_matches_when_every_argument_matches(self) -> None:
        assert And(GreaterThan(0), LessThan(10)).matches(5) is True

    def test_rejects_when_an_argument_does_not_match(self) -> None:
        assert And(GreaterThan(0), LessThan(10)).matches(0) is False

    def test_equality_is_reflected(self) -> None:
        assert And(1, 1) == 1
        assert 1 == And(1, 1)  # noqa: SIM300
        assert And(1, 2) != 1

    def test_operator_combines_matchers(self) -> None:
        combined = GreaterThan(0) & LessThan(10)
        assert repr(combined) == "And(GreaterThan(0), LessThan(10))"
        assert combined == 5

    def test_operator_wraps_plain_value_on_the_right(self) -> None:
        combined = Equals(1) & 1
        assert repr(combined) == "And(Equals(1), Equals(1))"
        assert combined == 1

    def test_operator_wraps_plain_value_on_the_left(self) -> None:
        combined = 1 & Equals(1)
        assert repr(combined) == "And(Equals(1), Equals(1))"
        assert combined == 1

    def test_reflected_operator_defers_to_matcher_on_the_left(self) -> None:
        assert Equals(1).__rand__(Equals(2)) is NotImplemented

    def test_empty_matches_any_value(self) -> None:
        assert And().matches(1) is True

    def test_repr(self) -> None:
        assert repr(And(1, "a")) == "And(1, 'a')"

    def test_short_circuits_on_first_false(self) -> None:
        called = False

        def fail_if_called(value: object) -> bool:
            nonlocal called
            called = True
            raise AssertionError("should not be evaluated")

        assert And(Equals(1), MatchedBy(fail_if_called)).matches(2) is False
        assert called is False


class TestOr:
    def test_matches_when_any_argument_matches(self) -> None:
        assert Or("a", "b").matches("b") is True

    def test_rejects_when_no_argument_matches(self) -> None:
        assert Or("a", "b").matches("c") is False

    def test_equality_is_reflected(self) -> None:
        assert Or(1, 2) == 1
        assert 1 == Or(1, 2)  # noqa: SIM300
        assert Or(1, 2) != 3

    def test_operator_combines_matchers(self) -> None:
        combined = Equals(1) | Equals(2)
        assert repr(combined) == "Or(Equals(1), Equals(2))"
        assert combined == 2

    def test_operator_wraps_plain_value_on_the_right(self) -> None:
        combined = Equals(1) | 2
        assert repr(combined) == "Or(Equals(1), Equals(2))"
        assert combined == 2

    def test_operator_wraps_plain_value_on_the_left(self) -> None:
        combined = 1 | Equals(2)
        assert repr(combined) == "Or(Equals(1), Equals(2))"
        assert combined == 1

    def test_reflected_operator_defers_to_matcher_on_the_left(self) -> None:
        assert Equals(1).__ror__(Equals(2)) is NotImplemented

    def test_empty_matches_nothing(self) -> None:
        assert Or().matches(1) is False

    def test_repr(self) -> None:
        assert repr(Or(1, 2)) == "Or(1, 2)"

    def test_short_circuits_on_first_true(self) -> None:
        called = False

        def fail_if_called(value: object) -> bool:
            nonlocal called
            called = True
            raise AssertionError("should not be evaluated")

        assert Or(Equals(1), MatchedBy(fail_if_called)).matches(1) is True
        assert called is False


class TestEither:
    @pytest.mark.parametrize(
        ("value", "matched"),
        [
            pytest.param("ac", True, id="only-first-matches"),
            pytest.param("bc", True, id="only-second-matches"),
            pytest.param("ab", False, id="both-match"),
            pytest.param("cd", False, id="neither-matches"),
        ],
    )
    def test_matches_when_exactly_one_argument_matches(
        self, value: str, matched: bool
    ) -> None:
        matcher = Either(StartsWith("a"), Includes("b"))
        assert matcher.matches(value) is matched

    @pytest.mark.parametrize(
        ("value", "matched"),
        [
            pytest.param("a", True, id="one-of-three-matches"),
            pytest.param("ab", False, id="two-of-three-match"),
            pytest.param("abc", False, id="all-three-match"),
            pytest.param("xyz", False, id="none-of-three-match"),
        ],
    )
    def test_three_arguments_require_exactly_one_match(
        self, value: str, matched: bool
    ) -> None:
        matcher = Either(StartsWith("a"), Includes("b"), EndsWith("c"))
        assert matcher.matches(value) is matched

    def test_single_argument_matches_when_it_matches(self) -> None:
        assert Either("a").matches("a") is True
        assert Either("a").matches("b") is False

    def test_equality_is_reflected(self) -> None:
        assert Either(1, 2) == 1
        assert 1 == Either(1, 2)  # noqa: SIM300
        assert Either(1, 1) != 1
        assert Either(1, 2) != 3

    def test_operator_combines_matchers(self) -> None:
        combined = StartsWith("a") ^ Includes("b")
        assert repr(combined) == "Either(StartsWith('a'), Includes('b'))"
        assert combined == "ac"
        assert combined != "ab"

    def test_operator_wraps_plain_value_on_the_right(self) -> None:
        combined = Equals(1) ^ 2
        assert repr(combined) == "Either(Equals(1), Equals(2))"
        assert combined == 2
        assert combined != 3

    def test_operator_wraps_plain_value_on_the_left(self) -> None:
        combined = 1 ^ Equals(2)
        assert repr(combined) == "Either(Equals(1), Equals(2))"
        assert combined == 1
        assert combined != 3

    def test_reflected_operator_defers_to_matcher_on_the_left(self) -> None:
        assert Equals(1).__rxor__(Equals(2)) is NotImplemented

    def test_empty_matches_nothing(self) -> None:
        assert Either().matches(1) is False

    def test_repr(self) -> None:
        assert repr(Either(1, 2)) == "Either(1, 2)"

    def test_works_with_declarative_mock(self) -> None:
        class Service:
            def fetch(self, key: str) -> str:
                return ""

        mock = DeclarativeMock(Service)
        mock.expect(Service.fetch, Either(StartsWith("a"), Includes("b"))).returns(
            "ok"
        ).once()

        assert mock.fetch("ac") == "ok"
        mock.verify()

    def test_short_circuits_on_second_true(self) -> None:
        called = False

        def fail_if_called(value: object) -> bool:
            nonlocal called
            called = True
            raise AssertionError("should not be evaluated")

        assert (
            Either(Equals(1), Equals(1), MatchedBy(fail_if_called)).matches(1) is False
        )
        assert called is False


class TestNeither:
    @pytest.mark.parametrize(
        ("value", "matched"),
        [
            pytest.param("ac", False, id="first-matches"),
            pytest.param("bc", False, id="second-matches"),
            pytest.param("ab", False, id="both-match"),
            pytest.param("cd", True, id="neither-matches"),
        ],
    )
    def test_matches_when_no_argument_matches(self, value: str, matched: bool) -> None:
        matcher = Neither(StartsWith("a"), Includes("b"))
        assert matcher.matches(value) is matched

    def test_single_argument_matches_when_it_does_not_match(self) -> None:
        assert Neither("a").matches("b") is True
        assert Neither("a").matches("a") is False

    def test_equality_is_reflected(self) -> None:
        assert Neither(1, 2) == 3
        assert 3 == Neither(1, 2)  # noqa: SIM300
        assert Neither(1, 2) != 1

    def test_empty_matches_any_value(self) -> None:
        assert Neither().matches(1) is True

    def test_repr(self) -> None:
        assert repr(Neither(1, 2)) == "Neither(1, 2)"

    def test_works_with_declarative_mock(self) -> None:
        class Service:
            def fetch(self, key: str) -> str:
                return ""

        mock = DeclarativeMock(Service)
        mock.expect(Service.fetch, Neither(StartsWith("a"), Includes("b"))).returns(
            "ok"
        ).once()

        assert mock.fetch("cd") == "ok"
        mock.verify()

    def test_short_circuits_on_first_true(self) -> None:
        called = False

        def fail_if_called(value: object) -> bool:
            nonlocal called
            called = True
            raise AssertionError("should not be evaluated")

        assert Neither(Equals(1), MatchedBy(fail_if_called)).matches(1) is False
        assert called is False


class TestWhen:
    def test_matches_when_condition_and_expected_both_match(self) -> None:
        matcher = When(InstanceOf(str), Transform(str.lower, "ok"))
        assert matcher.matches("OK") is True
        assert matcher.matches("no") is False

    def test_short_circuits_when_condition_does_not_match(self) -> None:
        called = False

        def fail_if_called(value: object) -> bool:
            nonlocal called
            called = True
            raise AssertionError("should not be evaluated")

        matcher = When(InstanceOf(str), MatchedBy(fail_if_called))
        assert matcher.matches(123) is False
        assert called is False

    def test_works_inside_or_for_typed_branches(self) -> None:
        matcher = Or(
            When(InstanceOf(str), Transform(str.lower, "ok")),
            When(InstanceOf(int), GreaterThan(0)),
        )
        assert matcher == "OK"
        assert matcher == 5
        assert matcher != "no"
        assert matcher != -1
        assert matcher != None  # noqa: E711

    def test_repr(self) -> None:
        assert repr(When(InstanceOf(int), GreaterThan(0))) == (
            "When(AnythingOfType(int, exact=False), GreaterThan(0))"
        )

    def test_works_with_declarative_mock(self) -> None:
        class Service:
            def handle(self, value: str | int) -> str:
                return ""

        matcher = Or(
            When(InstanceOf(str), Transform(str.lower, "ok")),
            When(InstanceOf(int), GreaterThan(0)),
        )
        mock = DeclarativeMock(Service)
        mock.expect(Service.handle, matcher).returns("accepted").times(2)

        assert mock.handle("OK") == "accepted"
        assert mock.handle(7) == "accepted"
        mock.verify()


class TestArgs:
    def test_is_abstract(self) -> None:
        with pytest.raises(TypeError):
            Args(Anything)  # pyright: ignore[reportAbstractUsage]


class TestMatcher:
    def test_hash_is_constant(self) -> None:
        assert hash(Equals(1)) == 0
        assert hash(Anything) == 0
