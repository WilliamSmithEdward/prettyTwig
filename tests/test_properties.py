from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from prettytwig import PRESETS, Settings, format_source

_VAR = st.sampled_from(["a", "b", "c", "order.id", "user.name"])
_LIT = st.sampled_from(["0", "1", "42", "'ok'", '"plain"', "true", "false", "null"])
_OP = st.sampled_from(["+", "-", "*", "~", "==", "!=", "and", "or", "??"])


@st.composite
def _twig_expr(draw: st.DrawFn) -> str:
    kind = draw(st.integers(0, 7))
    if kind == 0:
        return draw(_VAR)
    if kind == 1:
        return draw(_LIT)
    if kind == 2:
        left = draw(st.one_of(_VAR, _LIT))
        op = draw(_OP)
        right = draw(st.one_of(_VAR, _LIT))
        expr = f"{left} {op} {right}"
        return f"(({expr}))" if draw(st.booleans()) else expr
    if kind == 3:
        items = draw(st.lists(st.one_of(_VAR, _LIT), min_size=0, max_size=4))
        trailing = "," if items and draw(st.booleans()) else ""
        return "[" + ", ".join(items) + trailing + "]"
    if kind == 4:
        k = draw(st.sampled_from(["host", "'port'", "'my-key'"]))
        v = draw(st.one_of(_VAR, _LIT))
        return "{" + f"{k}: {v}" + "}"
    if kind == 5:
        v = draw(_VAR)
        return f"{v} | trim | upper"
    if kind == 6:
        return f"not ({draw(_VAR)} == {draw(_LIT)})"
    return f"path('show', id={draw(_VAR)})"


@st.composite
def _twig_stmt(draw: st.DrawFn) -> str:
    kind = draw(st.integers(0, 5))
    if kind == 0:
        return f"{{% set x = {draw(_twig_expr())} %}}"
    if kind == 1:
        cond = f"{draw(_VAR)} == {draw(_LIT)}"
        return f"{{% if ({cond}) %}}<p>{{{{ {draw(_twig_expr())} }}}}</p>{{% else %}}<p>none</p>{{% endif %}}"
    if kind == 2:
        return f"<div class='box'>{{{{ {draw(_twig_expr())} }}}}</div>"
    if kind == 3:
        return f"{{# {draw(st.sampled_from(['note', 'check value', 'step one']))} #}}\n<p>hi</p>"
    if kind == 4:
        return f"{{% block b %}}<p>{{{{ {draw(_VAR)} }}}}</p>{{% endblock b %}}"
    return "<br /><hr>"


@settings(max_examples=120, deadline=None)
@given(
    preset=st.sampled_from(PRESETS),
    parens=st.sampled_from(["preserve", "remove_obvious", "remove_redundant"]),
    quotes=st.sampled_from(["preserve", "single", "double"]),
    ws=st.sampled_from(["css", "strict", "ignore"]),
    stmts=st.lists(_twig_stmt(), min_size=1, max_size=5),
)
def test_generated_twig_safe_and_idempotent(
    preset: str,
    parens: str,
    quotes: str,
    ws: str,
    stmts: list[str],
) -> None:
    source = "\n".join(stmts) + "\n"
    cfg = Settings.from_preset(preset).with_values(
        {"parentheses": parens, "quote_style": quotes, "html_whitespace_sensitivity": ws}
    )
    first = format_source(source, cfg)
    second = format_source(first, cfg)
    assert second == first
