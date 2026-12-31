from __future__ import annotations

from prettytwig import Settings, TwigSyntaxError, format_details


def test_format_around_keeps_broken_line_and_formats_rest() -> None:
    src = (
        "<div>\n"
        "<h1>{{title|upper}}</h1>\n"
        "{{ broken @@@ syntax }}\n"
        "<p>{{subtitle|lower}}</p>\n"
        "</div>\n"
    )
    cfg = Settings().with_values({"syntax_errors": "format_around"})
    res = format_details(src, cfg)
    assert res.kept_lines == (3,)
    assert "    <h1>{{ title | upper }}</h1>\n" in res.text
    assert "    {{ broken @@@ syntax }}\n" in res.text
    assert "    <p>{{ subtitle | lower }}</p>\n" in res.text


def test_skip_file_raises_on_broken_line() -> None:
    src = "<div>\n{{ broken @@@ syntax }}\n</div>\n"
    try:
        format_details(src)
    except TwigSyntaxError as err:
        assert err.line == 2
    else:
        raise AssertionError("expected TwigSyntaxError")


def test_format_around_preserves_placeholders_across_comment_and_delim_options() -> None:
    src = "{% set x = 1 %}\n{{ broken(( }}\n{{ x|upper }}\n"
    for overrides in (
        {"syntax_errors": "format_around", "comment_space": False},
        {"syntax_errors": "format_around", "space_inside_delimiters": False},
        {"syntax_errors": "format_around", "max_line_length": 20},
    ):
        cfg = Settings().with_values(overrides)
        res1 = format_details(src, cfg)
        assert "{{ broken(( }}" in res1.text
        assert "#prettytwig-hidden:" not in res1.text
        res2 = format_details(res1.text, cfg)
        assert res2.text == res1.text
