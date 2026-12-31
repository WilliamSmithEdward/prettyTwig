from __future__ import annotations

import pytest

from prettytwig import Settings

from support import stable

SAMPLE = (
    '{% extends "base.html.twig" %}\n'
    "{% block content %}\n"
    "{#a prose comment that describes the order summary section cleanly#}\n"
    "{% set id = order.id %}\n"
    "{% set total = order.total %}\n"
    "{% set items = [1, 2, 3] %}\n"
    "{% set cfg = {'host': \"localhost\", 'port': 3306,} %}\n"
    '<section class="card" id="main" data-id="{{ order.id }}" data-name="{{ order.name }}">\n'
    "<p>{{ order.title|trim|upper ~ '!' }}</p>\n"
    "<p>{{ items[0:2] }}</p>\n"
    "<p>{{ range(1..5) }}</p>\n"
    "<p>{{ ok ? a : b }}</p>\n"
    "<p>{{ a and b and c }}</p>\n"
    "<p>{{ fn(a=1, b=2) }}</p>\n"
    "<br />\n"
    "{% if (order.isPaid) %}\n"
    "<p>Paid</p>\n"
    "{% else %}\n"
    "<p>Pending</p>\n"
    "{% endif %}\n"
    "</section>\n"
    "{% endblock content %}\n"
)


@pytest.mark.parametrize(
    ("key", "values"),
    [
        ("indent_style", ["space", "tab"]),
        ("indent_size", [2, 4]),
        ("max_line_length", [0, 40, 80, 120]),
        ("end_of_line", ["preserve", "lf", "crlf", "cr"]),
        ("charset", ["preserve", "utf-8", "utf-8-bom"]),
        ("insert_final_newline", [True, False]),
        ("trim_trailing_whitespace", [True, False]),
        ("twig_version", ["auto", "latest", "2.15", "3.15"]),
        ("space_inside_delimiters", [True, False]),
        ("continuation_tags", ["blank_line", "new_line", "preserve"]),
        ("blank_lines_around_blocks", [True, False]),
        ("max_blank_lines", [0, 1, 2]),
        ("multiline_tag_closing", ["hug", "own_line", "same_line"]),
        ("endblock_name", ["preserve", "remove", "add"]),
        ("argument_wrap", ["one_per_line", "one_per_line_close_on_last", "fill", "align"]),
        ("chain_break_threshold", [0, 2, 3]),
        ("filter_chain_break_threshold", [0, 2]),
        ("binary_wrap", ["before_operator", "after_operator"]),
        ("ternary_wrap", ["before", "after", "always"]),
        ("initializer_break_threshold", [0, 2]),
        ("simple_lists_inline", [True, False]),
        ("trailing_commas", ["remove", "add", "preserve"]),
        ("space_around_filter", [True, False]),
        ("space_around_concat", [True, False]),
        ("space_around_named_arg", [True, False]),
        ("space_around_range", [True, False]),
        ("space_inside_hashes", [True, False]),
        ("space_inside_parens", [True, False]),
        ("space_inside_brackets", [True, False]),
        ("space_after_colon", [True, False]),
        ("space_before_colon", [True, False]),
        ("align_hash_values", [True, False]),
        ("align_assignments", [True, False]),
        ("quote_style", ["single", "double", "preserve"]),
        ("keyword_case", ["lower", "preserve"]),
        ("parentheses", ["remove_obvious", "remove_redundant", "preserve"]),
        ("hash_key_quotes", ["preserve", "unquote", "quote"]),
        ("html_formatting", ["format", "preserve"]),
        ("html_attribute_wrap", ["one_per_line", "fill"]),
        ("html_attribute_break_threshold", [0, 2]),
        ("html_bracket_same_line", [True, False]),
        ("html_whitespace_sensitivity", ["css", "strict", "ignore"]),
        ("html_void_style", ["html", "xhtml", "preserve"]),
        ("html_quote_style", ["double", "single", "preserve"]),
        ("comment_space", [True, False]),
        ("comment_wrap", [True, False]),
        ("lint_raw_html", ["off", "warn", "error"]),
        ("lint_raw_html_allow", [[], ["br", "twig:*"]]),
        ("syntax_errors", ["skip_file", "format_around"]),
    ],
)
def test_every_option_is_stable(key: str, values: list[object]) -> None:
    for val in values:
        cfg = Settings().with_values({key: val})
        out = stable(SAMPLE, cfg)
        assert out
