"""The selector-level PromQL reader."""
import pytest

from observability_lint import promql
from observability_lint.promql import Selector


def names(text):
    return [selector.name for selector in promql.parse(text).selectors]


def test_selectors_matchers_and_grouping_are_read():
    parsed = promql.parse('sum by (service_name, le) (rate(m_calls{service_name="eastbay", span_kind=~"A|B"}[$__rate_interval]))')
    assert parsed.selectors == [Selector("m_calls", (("service_name", "=", "eastbay"), ("span_kind", "=~", "A|B")))]
    assert parsed.grouping == ["service_name", "le"]


def test_functions_aggregators_and_keywords_are_not_series():
    assert names("sum(x) by (a)") == ["x"]
    assert names("histogram_quantile(0.9, sum without (a) (rate(y[5m]))) offset 5m") == ["y"]
    assert names("a and b or c unless d") == ["a", "b", "c", "d"]


def test_on_and_ignoring_are_grouping_and_group_left_is_not():
    parsed = promql.parse("a / on(job) group_left(extra) b / ignoring(x) c")
    assert parsed.grouping == ["job", "x"]
    assert names("a / on(job) group_left(extra) b") == ["a", "b"]


def test_a_selector_without_a_name_and_one_built_from_a_variable_have_no_name():
    parsed = promql.parse('{__name__="m", a!="b"} + $metric{c="$v"} + ${prefix}_x')
    assert parsed.selectors == [
        Selector(None, (("__name__", "=", "m"), ("a", "!=", "b"))),
        Selector(None, (("c", "=", promql.PLACEHOLDER),)),
        Selector(None, ()),
    ]


def test_matchers_skip_what_is_not_a_matcher():
    assert promql.parse('m{a="1", ,b=2, c=~"x"}').selectors == [Selector("m", (("a", "=", "1"), ("c", "=~", "x")))]
    assert promql.parse("m{").selectors == [Selector("m", ())]
    assert promql.parse("sum by (a").grouping == ["a"]


def test_an_aggregator_at_the_end_is_a_series_name():
    assert names("sum by") == ["sum", "by"]


@pytest.mark.parametrize("text, series, grouping", [
    ("label_values(up{job=\"x\"}, instance)", ["up"], ["instance"]),
    ("label_values(up, job)", ["up"], ["job"]),
    ("label_values(job)", [], ["job"]),
])
def test_label_values_names_a_label_not_a_series(text, series, grouping):
    parsed = promql.parse(text)
    assert [selector.name for selector in parsed.selectors] == series
    assert parsed.grouping == grouping
