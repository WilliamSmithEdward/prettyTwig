from __future__ import annotations

from prettytwig import Settings

from support import check, stable


def test_default_full_example() -> None:
    src = (
        '{% extends "base.html.twig" %}\n'
        '{% import "macros.html.twig" as ui %}\n'
        "{% block content %}\n"
        "{#order summary section#}\n"
        '{% set tags = ["priority", "paid"] %}\n'
        "{% set cfg = {'host': \"localhost\", 'port': 3306,} %}\n"
        "<section   class='order-card'  id=\"order-summary\"  data-order-id='{{order.id}}'  data-status=\"{{order.status}}\"  {% if order.isUrgent %}data-urgent=\"true\"{% endif %} >\n"
        "<h1>{{order.title|trim|upper}}</h1>\n"
        "<hr />\n"
        "{% if (order.isPaid AND order.total > 0) %}\n"
        "<p>View <a href='{{path(\"order_show\", {id: order.id})}}'>order #{{order.number}}</a>.</p>\n"
        "{% elseif order.isPending %}\n"
        "<p>{{ order.summary|slice(start=0, length=40) }}</p>\n"
        "{% else %}\n"
        "<p>Cancelled</p>\n"
        "{% endif %}\n"
        '{% set recent = craft.entries().section("orders").limit(5).all() %}\n'
        "</section>\n"
        "{% endblock content %}\n"
    )
    expected = (
        "{% extends 'base.html.twig' %}\n"
        "{% import 'macros.html.twig' as ui %}\n"
        "{% block content %}\n"
        "    {# order summary section #}\n"
        "    {% set tags = ['priority', 'paid'] %}\n"
        "    {% set cfg = {\n"
        "        'host': 'localhost',\n"
        "        'port': 3306\n"
        "    } %}\n"
        "    <section\n"
        '        class="order-card"\n'
        '        id="order-summary"\n'
        '        data-order-id="{{ order.id }}"\n'
        '        data-status="{{ order.status }}"\n'
        '        {% if order.isUrgent %}data-urgent="true"{% endif %}\n'
        "    >\n"
        "        <h1>{{ order.title | trim | upper }}</h1>\n"
        "        <hr>\n"
        "        {% if order.isPaid and order.total > 0 %}\n"
        '            <p>View <a href="{{ path(\'order_show\', {id: order.id}) }}">order #{{ order.number }}</a>.</p>\n'
        "        {% elseif order.isPending %}\n"
        "            <p>{{ order.summary | slice(start=0, length=40) }}</p>\n"
        "        {% else %}\n"
        "            <p>Cancelled</p>\n"
        "        {% endif %}\n"
        "        {% set recent = craft.entries()\n"
        "            .section('orders')\n"
        "            .limit(5)\n"
        "            .all()\n"
        "        %}\n"
        "    </section>\n"
        "{% endblock content %}\n"
    )
    check(src, expected)

    # Blank lines around blocks and before elseif/else remain opt-in.
    spaced = Settings().with_values(
        {
            "max_blank_lines": 1,
            "blank_lines_around_blocks": True,
            "continuation_tags": "blank_line",
        }
    )
    out_spaced = stable(src, spaced)
    assert "\n\n{% block content %}\n" in out_spaced
    assert "\n\n        {% elseif order.isPending %}\n" in out_spaced
    assert "\n\n        {% else %}\n" in out_spaced


def test_filter_chains_and_method_chains() -> None:
    short = "<h1>{{ title|trim|upper }}</h1>\n"
    check(short, "<h1>{{ title | trim | upper }}</h1>\n")

    long_src = "<p>{{ article.summary|striptags|replace({'\\n': ' '})|u.truncate(120, '...', false) }}</p>\n"
    narrow = Settings().with_values({"max_line_length": 50})
    out = stable(long_src, narrow)
    assert "| striptags\n" in out
    assert "| u.truncate" in out

    # Explicit filter chain break threshold.
    thresh = Settings().with_values({"filter_chain_break_threshold": 2})
    out_t = stable(short, thresh)
    assert "| trim\n" in out_t

    # Method chain threshold = 0 keeps short chain inline.
    chain_src = "{% set posts = craft.entries().section('news').limit(10).all() %}\n"
    check(
        chain_src,
        "{% set posts = craft.entries().section('news').limit(10).all() %}\n",
        Settings().with_values({"chain_break_threshold": 0}),
    )


def test_multiline_tag_closing_modes() -> None:
    src = (
        "{% set cfg = {host: 'localhost', port: 3306} %}\n"
        "{% set posts = craft.entries().section('news').limit(10).all() %}\n"
    )
    check(
        src,
        "{% set cfg = {\n"
        "    host: 'localhost',\n"
        "    port: 3306\n"
        "} %}\n"
        "{% set posts = craft.entries()\n"
        "    .section('news')\n"
        "    .limit(10)\n"
        "    .all()\n"
        "%}\n",
    )
    check(
        src,
        "{% set cfg = {\n"
        "    host: 'localhost',\n"
        "    port: 3306\n"
        "}\n"
        "%}\n"
        "{% set posts = craft.entries()\n"
        "    .section('news')\n"
        "    .limit(10)\n"
        "    .all()\n"
        "%}\n",
        Settings().with_values({"multiline_tag_closing": "own_line"}),
    )
    check(
        src,
        "{% set cfg = {\n"
        "    host: 'localhost',\n"
        "    port: 3306\n"
        "} %}\n"
        "{% set posts = craft.entries()\n"
        "    .section('news')\n"
        "    .limit(10)\n"
        "    .all() %}\n",
        Settings().with_values({"multiline_tag_closing": "same_line"}),
    )


def test_html_whitespace_sensitivity_no_split_closing_tags() -> None:
    src = (
        '<p>Please review your <a href="{{ orderUrl }}" class="order-link">order #{{ order.number }}</a>.</p>\n'
        '<p>Welcome back, <span class="user">{{ user.name }}</span>!</p>\n'
        "<div><span>{{ first }}</span><span>{{ second }}</span></div>\n"
    )
    out = stable(src, Settings().with_values({"max_line_length": 60}))
    # Never split `</a>.` across lines like Prettier's `</a\n>.`!
    assert "</a>." in out
    assert "</span>!" in out
    assert "</span><span>" in out
    assert "</a\n" not in out


def test_html_raw_and_foreign_elements_preserved() -> None:
    src = (
        "<pre>  keep   spacing\n    exact\n</pre>\n"
        "<textarea>  keep  spaces </textarea>\n"
        "<script>const x = 1 < 2 ? {{ val }} : 0;</script>\n"
        '<svg viewBox="0 0 24 24"><path d="M0 0" /></svg>\n'
        '<twig:Alert type="info" />\n'
    )
    out = stable(src)
    assert "  keep   spacing\n    exact\n" in out
    assert "  keep  spaces " in out
    assert "const x = 1 < 2 ? {{ val }} : 0;" in out
    assert '<path d="M0 0" />' in out
    assert '<twig:Alert type="info" />' in out


def test_drupal_attributes_without_space() -> None:
    src = "<article{{ attributes.addClass('node') }}>\n<p>{{ title }}</p>\n</article>\n"
    check(
        src,
        "<article{{ attributes.addClass('node') }}>\n    <p>{{ title }}</p>\n</article>\n",
    )


def test_split_html_across_twig_branches() -> None:
    src = (
        "{% if link %}\n"
        '<a href="{{ link }}">\n'
        "{% else %}\n"
        "<div>\n"
        "{% endif %}\n"
        "<p>Body</p>\n"
        "{% if link %}\n"
        "</a>\n"
        "{% else %}\n"
        "</div>\n"
        "{% endif %}\n"
    )
    out = stable(src)
    assert '<a href="{{ link }}">' in out
    assert "</a>" in out


def test_comments_docblocks_and_ignore_directives() -> None:
    src = (
        "{#tight comment#}\n"
        "{#\n"
        " /**\n"
        "  * @file\n"
        "  * Drupal docblock stays untouched.\n"
        "  */\n"
        "#}\n"
        "{# prettytwig-ignore #}\n"
        "<div   class='raw'>{{  a|b  }}</div>\n"
        "{# prettytwig-ignore-start #}\n"
        "<span   id='x'>{{  c|d  }}</span>\n"
        "{# prettytwig-ignore-end #}\n"
        "<p>{{  e|f  }}</p>\n"
    )
    out = stable(src)
    assert "{# tight comment #}" in out
    assert " * @file" in out
    assert "<div   class='raw'>{{  a|b  }}</div>" in out
    assert "<span   id='x'>{{  c|d  }}</span>" in out
    assert "<p>{{ e | f }}</p>" in out


def test_alignment_knobs() -> None:
    hash_src = "{% set m = {'a': 1, 'longer_key': 2} %}\n"
    check(
        hash_src,
        "{% set m = {\n    'a':          1,\n    'longer_key': 2\n} %}\n",
        Settings().with_values({"align_hash_values": True}),
    )

    set_src = "{% set id = order.id %}\n{% set customer = order.customer %}\n"
    check(
        set_src,
        "{% set id       = order.id %}\n{% set customer = order.customer %}\n",
        Settings().with_values({"align_assignments": True}),
    )

    # align_hash_values stays idempotent when breaking only via line-width overflow.
    overflow_cfg = Settings().with_values(
        {
            "align_hash_values": True,
            "initializer_break_threshold": 0,
            "max_line_length": 30,
            "argument_wrap": "one_per_line_close_on_last",
        }
    )
    stable("{% set x = {a: 1234567890, longer_key: 9876543210} %}\n", overflow_cfg)


def test_raw_script_style_textarea_and_twig_html_comments() -> None:
    # HTML strings and `<` comparisons inside <script>, <style>, and <textarea> stay verbatim.
    script_src = (
        "<script>\n"
        "const tpl = '<div class=\"card\"><br/><span>' + name + '</span></div>';\n"
        "if (x <a && b> c) { console.log(1); }\n"
        "const data = {{ items|json_encode|raw }};\n"
        "</script>\n"
    )
    out = stable(script_src, Settings().with_values({"html_void_style": "html", "html_quote_style": "single"}))
    assert '<div class="card"><br/><span>' in out
    assert "if (x <a && b> c)" in out
    assert "{{ items | json_encode | raw }}" in out

    style_src = '<style>\n.card > span::before { content: "<br/>"; }\n</style>\n'
    out_style = stable(style_src, Settings().with_values({"html_void_style": "html"}))
    assert 'content: "<br/>";' in out_style

    ta_src = "<textarea>hello <br/> {{ name|trim }}</textarea>\n"
    out_ta = stable(ta_src, Settings().with_values({"html_void_style": "html"}))
    assert "hello <br/> {{ name | trim }}" in out_ta

    # HTML comments containing Twig expressions keep inner HTML tags inside the comment.
    hc = "<!-- Rendered for {{user.name}} with <b>bold</b> -->\n<div>hi</div>\n"
    check(hc, "<!-- Rendered for {{ user.name }} with <b>bold</b> -->\n<div>hi</div>\n")


def test_delimiter_spacing_and_trim_collision_safety() -> None:
    no_space = Settings().with_values({"space_inside_delimiters": False})
    check("{{ foo | upper }}\n", "{{foo | upper}}\n", no_space)
    # Never merge `{{` + `-` into `{{-` (whitespace trim modifier)!
    check("{{ -1 }}\n", "{{ -1}}\n", no_space)
    check("{{ -a + b }}\n", "{{ -a + b}}\n", no_space)
    check("{# -note #}\n", "{# -note#}\n", no_space)
    check("{# note- #}\n", "{#note- #}\n", no_space)
    check("{# ~note~ #}\n", "{# ~note~ #}\n", no_space)

    # Own-line multiline closing with space_inside_delimiters = False still breaks cleanly.
    own_no_space = Settings().with_values(
        {"space_inside_delimiters": False, "multiline_tag_closing": "own_line", "max_line_length": 35}
    )
    out = stable("{{ very_long_variable | filter_one | filter_two }}\n", own_no_space)
    assert out.startswith("{{\n")
    assert out.endswith("\n}}\n")


def test_trailing_comma_preserve_ignore_inline_and_fill_twig_attr() -> None:
    # Single-line trailing comma stays preserved under trailing_commas = "preserve".
    preserve_tc = Settings().with_values({"trailing_commas": "preserve"})
    check("{{ [1,] }}\n", "{{ [1,] }}\n", preserve_tc)
    check("{{ {a: 1,} }}\n", "{{ {a: 1,} }}\n", preserve_tc)

    # prettytwig-ignore on an inline run inside an HTML element stays idempotent.
    ig_src = "<div>\n{# prettytwig-ignore #}\nHello   {{  a|b  }}   world\n</div>\n"
    out_ig = stable(ig_src)
    assert "Hello   {{  a|b  }}   world" in out_ig
    stable("<article>\n    text {# prettytwig-ignore #} more {% trans %}\n</article>\n")
    stable("{% if ok %}\n    {# prettytwig-ignore-start #}  <span>hi</span>\n{% endif %}\n")

    # Compact inline Twig block boundary stays idempotent across lengths.
    for pad_len in range(15, 26):
        v = "v" * pad_len
        stable(f"<p>Hi {{% if {v}|upper %}}x{{% endif %}}!</p>\n")

    # html_attribute_wrap = "fill" keeps `<article{{ attributes }}` attached when no leading space.
    fill_cfg = Settings().with_values({"html_attribute_wrap": "fill", "max_line_length": 40})
    out_fill = stable(
        '<article{{ attributes }} class="foo" id="bar" data-x="1" data-y="2"></article>\n',
        fill_cfg,
    )
    assert out_fill.startswith("<article{{ attributes }}\n")

    # Standalone Twig tags and comments next to long prose stay idempotent even when prose wraps.
    prose_tag = (
        "<div>\n"
        "    Some very long prose text exceeding the narrow line width before a tag {% trans %}\n"
        "    One item {% plural count %} {{ count }} items {# trailing note #}\n"
        "</div>\n"
    )
    stable(prose_tag, Settings().with_values({"max_line_length": 40}))
    stable(
        "<p>Long text before <span>inline</span> {% if flag %}yes{% endif %} trailing words here</p>\n",
        Settings().with_values({"max_line_length": 35}),
    )
