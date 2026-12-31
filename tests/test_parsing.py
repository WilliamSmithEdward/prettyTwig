from __future__ import annotations

import pytest

from prettytwig import TwigSyntaxError, format_source
from prettytwig.parsing import parse


def test_syntax_errors_report_line_and_column() -> None:
    with pytest.raises(TwigSyntaxError) as info:
        parse("<p>{{ unclosed </p>\n")
    assert info.value.line == 1
    assert info.value.column == 4

    with pytest.raises(TwigSyntaxError) as info2:
        parse("<div>\n{% if ok %}\n<p>hi</p>\n")
    assert info2.value.line == 2
    assert info2.value.column == 1

    with pytest.raises(TwigSyntaxError) as info3:
        parse("{% endif %}\n")
    assert info3.value.line == 1

    with pytest.raises(TwigSyntaxError) as info4:
        parse("{# unclosed comment")
    assert info4.value.line == 1

    with pytest.raises(TwigSyntaxError) as info5:
        parse("{{ }}")
    assert info5.value.line == 1


def test_twig_operator_precedence_is_exact() -> None:
    # `??` has precedence 300 > `+` (30), so `a ?? b + c` is `(a ?? b) + c`.
    tree = parse("{{ a ?? b + c }}")
    expr = tree.root.children[0].children[0]
    assert expr.type == "binary_expr" and expr.tag == "+"
    assert expr.children[0].type == "binary_expr" and expr.children[0].tag == "??"

    # `not` has precedence 50 > `==` (20), so `not a == b` is `(not a) == b`.
    tree2 = parse("{{ not a == b }}")
    expr2 = tree2.root.children[0].children[0]
    assert expr2.type == "binary_expr" and expr2.tag == "=="
    assert expr2.children[0].type == "unary_expr" and expr2.children[0].tag == "not"

    # `is` has precedence 100 > `not` (50) and `*` (60).
    tree3 = parse("{{ not a is defined }}")
    expr3 = tree3.root.children[0].children[0]
    assert expr3.type == "unary_expr" and expr3.tag == "not"
    assert expr3.children[0].type == "test_expr"

    # Range `1..10` does not lex as float `1.`.
    tree4 = parse("{{ 1..10 }}")
    expr4 = tree4.root.children[0].children[0]
    assert expr4.type == "binary_expr" and expr4.tag == ".."
    assert expr4.children[0].text == "1"
    assert expr4.children[1].text == "10"


def test_strings_interpolation_and_bitwise_ops() -> None:
    src = '{{ "hello #{user.name | upper}!" }}\n{{ a b-and b b-xor c b-or d }}\n{{ b-android }}\n'
    out = format_source(src)
    assert '"hello #{user.name | upper}!"' in out
    assert "a b-and b b-xor c b-or d" in out
    assert "b - android" in out


def test_verbatim_and_raw_do_not_parse_inner_braces() -> None:
    src = "{% verbatim %}{{ not valid twig {% if %}{% endverbatim %}\n"
    assert format_source(src) == src
    raw_src = "{% raw %}{{ vue_expr }} {% weird %}{% endraw %}\n"
    assert format_source(raw_src) == raw_src
