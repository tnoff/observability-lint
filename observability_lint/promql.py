"""A selector-level reader for PromQL: which series a query selects, with which label matchers, and which labels it groups by.

This is not a PromQL parser. It finds the metric names, the ``{label="value"}`` matchers and the ``by``/``without``/
``on``/``ignoring`` label lists, which is all the checks need, and it is deliberately forgiving: anything it does not
understand is skipped rather than reported. Grafana variables (``$name``, ``${name}``, ``[[name]]``) are replaced by a
placeholder first, and a name or value that holds one is treated as unknown.
"""
import re
from typing import NamedTuple

PLACEHOLDER = "__VAR__"
_VARIABLE = re.compile(r"\$\{[^}]*\}|\$\w+|\[\[\w+\]\]")
_TOKEN = re.compile(
    r"""\s*(?:(?P<string>"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|`[^`]*`)"""
    r"""|(?P<range>\[[^\]]*\])"""
    r"""|(?P<ident>[A-Za-z_:][A-Za-z0-9_:]*)"""
    r"""|(?P<number>\d[\w.]*)"""
    r"""|(?P<op>=~|!~|!=|==|<=|>=|.))""")
# `by (a) (x)`, `x / on (a) y`: the label lists. Only the first four say which labels the result carries.
_CHECKED_LISTS = {"by", "without", "on", "ignoring"}
_LISTS = _CHECKED_LISTS | {"group_left", "group_right"}
_WORDS = {"and", "or", "unless", "bool", "offset", "inf", "nan", "atan2"}
_MATCH_OPS = {"=", "!=", "=~", "!~"}
# A template variable's query: `label_values(metric{...}, label)` or `label_values(label)`. The label is not a series.
_LABEL_VALUES = re.compile(r"\s*label_values\(\s*(?:(?P<series>.*),)?\s*(?P<label>[A-Za-z_]\w*)\s*\)\s*")


class Selector(NamedTuple):
    """A series selector: its metric name (``None`` when absent or built from a variable) and its matchers."""
    name: str | None
    matchers: tuple[tuple[str, str, str], ...]


class Parsed(NamedTuple):
    """What a query selects, and the labels its ``by``/``without``/``on``/``ignoring`` clauses name."""
    selectors: list[Selector]
    grouping: list[str]


def _tokens(text: str) -> list[tuple[str, str]]:
    return [(match.lastgroup, match.group(match.lastgroup)) for match in _TOKEN.finditer(_VARIABLE.sub(PLACEHOLDER, text))]


def _label_list(tokens: list, start: int) -> tuple[list[str], int]:
    """The identifiers of a ``(a, b)`` list whose ``(`` is at ``start``, and the index after its ``)``."""
    labels = []
    index = start + 1
    while index < len(tokens) and tokens[index][1] != ")":
        if tokens[index][0] == "ident":
            labels.append(tokens[index][1])
        index += 1
    return labels, index + 1


def _matchers(tokens: list, start: int) -> tuple[tuple, int]:
    """The ``label op "value"`` matchers of a ``{...}`` whose ``{`` is at ``start``, and the index after its ``}``."""
    found = []
    index = start + 1
    while index < len(tokens) and tokens[index][1] != "}":
        triple = tokens[index:index + 3]
        if len(triple) == 3 and triple[0][0] == "ident" and triple[1][1] in _MATCH_OPS and triple[2][0] == "string":
            found.append((triple[0][1], triple[1][1], triple[2][1][1:-1]))
            index += 3
        else:
            index += 1
    return tuple(found), index + 1


def _next(tokens: list, index: int) -> str:
    return tokens[index + 1][1] if index + 1 < len(tokens) else ""


def _is_aggregator(tokens: list, index: int) -> bool:
    """``sum by (a) (x)``: the word before ``by``/``without`` names a function, not a series."""
    return _next(tokens, index) in {"by", "without"} and index + 2 < len(tokens) and tokens[index + 2][1] == "("


def parse(text: str) -> Parsed:
    """Read the selectors and grouping labels out of a PromQL expression."""
    variable = _LABEL_VALUES.fullmatch(text)
    if variable:
        inner = parse(variable["series"]) if variable["series"] else Parsed([], [])
        return Parsed(inner.selectors, inner.grouping + [variable["label"]])
    tokens = _tokens(text)
    selectors: list[Selector] = []
    grouping: list[str] = []
    index = 0
    while index < len(tokens):
        kind, value = tokens[index]
        following = _next(tokens, index)
        if kind == "ident" and value in _LISTS and following == "(":
            labels, index = _label_list(tokens, index + 1)
            grouping += labels if value in _CHECKED_LISTS else []
        elif kind == "ident" and (following == "(" or value in _WORDS or _is_aggregator(tokens, index)):
            index += 1
        elif kind == "ident":
            matchers, index = _matchers(tokens, index + 1) if following == "{" else ((), index + 1)
            selectors.append(Selector(None if PLACEHOLDER in value else value, matchers))
        elif value == "{":
            matchers, index = _matchers(tokens, index)
            selectors.append(Selector(None, matchers))
        else:
            index += 1
    return Parsed(selectors, grouping)
