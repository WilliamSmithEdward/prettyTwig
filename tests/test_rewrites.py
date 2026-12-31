from __future__ import annotations

from prettytwig import Settings

from support import check


def test_quote_style_and_html_attribute_collision_safety() -> None:
    # Default: Twig single quotes + HTML double quotes harmonize cleanly.
    check('<a href=\'{{ path("home") }}\'>Home</a>\n', '<a href="{{ path(\'home\') }}">Home</a>\n')

    # Interpolated strings and escaped strings stay double-quoted, so outer HTML attr keeps single quotes.
    interp = '<p data-msg=\'{{ "hello #{name}" }}\'>Hi</p>\n'
    check(interp, interp)

    # Under quote_style="double" + html_quote_style="double", inner Twig string stays single to avoid invalid HTML!
    check(
        '<a href="{{ path(\'home\') }}">Home</a>\n',
        '<a href="{{ path(\'home\') }}">Home</a>\n',
        Settings().with_values({"quote_style": "double", "html_quote_style": "double"}),
    )

    # Standalone Twig double-quote conversion works outside double-quoted HTML attrs.
    check(
        "{% set x = 'plain' %}\n",
        '{% set x = "plain" %}\n',
        Settings().with_values({"quote_style": "double"}),
    )
    check(
        '{% set x = "plain" %}\n',
        '{% set x = "plain" %}\n',
        Settings().with_values({"quote_style": "preserve"}),
    )

    # hash_key_quotes="quote" with quote_style="preserve" avoids HTML attribute quote collisions.
    check(
        "<div data-x='{{ {foo: 1} | json_encode }}'></div>\n",
        '<div data-x=\'{{ {"foo": 1} | json_encode }}\'></div>\n',
        Settings().with_values(
            {"quote_style": "preserve", "hash_key_quotes": "quote", "html_quote_style": "preserve"}
        ),
    )
    check(
        '<div data-x="{{ {foo: 1} | json_encode }}"></div>\n',
        '<div data-x=\'{{ {"foo": 1} | json_encode }}\'></div>\n',
        Settings().with_values(
            {"quote_style": "preserve", "hash_key_quotes": "quote", "html_quote_style": "single"}
        ),
    )


def test_keyword_case() -> None:
    src = "{% IF a AND NOT b OR c == TRUE OR d == NULL %}<p>x</p>{% ENDIF %}\n"
    check(src, "{% if a and not b or c == true or d == null %}\n    <p>x</p>\n{% endif %}\n")
    check(
        src,
        "{% IF a AND NOT b OR c == TRUE OR d == NULL %}\n    <p>x</p>\n{% ENDIF %}\n",
        Settings().with_values({"keyword_case": "preserve"}),
    )


def test_parentheses_precedence_safety() -> None:
    # Obvious parens dropped, precedence-required parens ALWAYS kept!
    check("{% if (a and b) %}<p>{{ (x) }}</p>{% endif %}\n", "{% if a and b %}\n    <p>{{ x }}</p>\n{% endif %}\n")
    # `not (a == b)` MUST keep parens (Twig `not` prec 50 > `==` prec 20).
    check("{{ not (a == b) }}\n", "{{ not (a == b) }}\n", Settings().with_values({"parentheses": "remove_redundant"}))
    # `a ?? (b + c)` MUST keep parens (`??` prec 300 > `+` prec 30).
    check("{{ a ?? (b + c) }}\n", "{{ a ?? (b + c) }}\n", Settings().with_values({"parentheses": "remove_redundant"}))
    # `(-1) | abs` MUST keep parens.
    check("{{ (-1) | abs }}\n", "{{ (-1) | abs }}\n", Settings().with_values({"parentheses": "remove_redundant"}))
    # `(a * b) + c` can drop parens under remove_redundant, kept under remove_obvious.
    check("{{ (a * b) + c }}\n", "{{ (a * b) + c }}\n", Settings().with_values({"parentheses": "remove_obvious"}))
    check("{{ (a * b) + c }}\n", "{{ a * b + c }}\n", Settings().with_values({"parentheses": "remove_redundant"}))
    # Computed hash key `{(k): 1}` MUST keep parens in every mode!
    check("{{ {(k): 1} }}\n", "{{ {(k): 1} }}\n", Settings().with_values({"parentheses": "remove_redundant"}))
    # `(-a) ** 2` MUST keep parens (`-a ** 2` means `-(a ** 2)` in Twig).
    check("{{ (-a) ** 2 }}\n", "{{ (-a) ** 2 }}\n", Settings().with_values({"parentheses": "remove_redundant"}))
    # `(1).foo` MUST keep parens so it does not become invalid `1.foo`.
    check("{{ (1).foo }}\n", "{{ (1).foo }}\n", Settings().with_values({"parentheses": "remove_obvious"}))
    check("{{ (1).foo }}\n", "{{ (1).foo }}\n", Settings().with_values({"parentheses": "remove_redundant"}))
    # Right-nested same-precedence binary ops keep parens so AST/evaluation order stays exact.
    for expr in ("{{ a + (b + c) }}\n", "{{ a * (b * c) }}\n", "{{ a and (b and c) }}\n", "{{ a ~ (b ~ c) }}\n"):
        check(expr, expr, Settings().with_values({"parentheses": "remove_redundant"}))
    # Left-nested left-associative and right-nested right-associative ops unwrap cleanly.
    check("{{ (a + b) + c }}\n", "{{ a + b + c }}\n", Settings().with_values({"parentheses": "remove_redundant"}))
    check("{{ a ** (b ** c) }}\n", "{{ a ** b ** c }}\n", Settings().with_values({"parentheses": "remove_redundant"}))
    check("{{ a ?? (b ?? c) }}\n", "{{ a ?? b ?? c }}\n", Settings().with_values({"parentheses": "remove_redundant"}))


def test_endblock_name_and_hash_key_quotes() -> None:
    src = "{% block body %}<p>hi</p>{% endblock body %}\n"
    check(src, "{% block body %}\n    <p>hi</p>\n{% endblock body %}\n")
    check(
        src,
        "{% block body %}\n    <p>hi</p>\n{% endblock %}\n",
        Settings().with_values({"endblock_name": "remove"}),
    )
    check(
        "{% block body %}<p>hi</p>{% endblock %}\n",
        "{% block body %}\n    <p>hi</p>\n{% endblock body %}\n",
        Settings().with_values({"endblock_name": "add"}),
    )

    hsrc = "{% set h = {'host': 'a', 'my-key': 'b'} %}\n"
    check(
        hsrc,
        "{% set h = {\n    host: 'a',\n    'my-key': 'b'\n} %}\n",
        Settings().with_values({"hash_key_quotes": "unquote"}),
    )
    check(
        "{% set h = {host: 'a', port: 80} %}\n",
        "{% set h = {\n    'host': 'a',\n    'port': 80\n} %}\n",
        Settings().with_values({"hash_key_quotes": "quote"}),
    )


def test_html_void_style() -> None:
    src = "<br><hr />\n"
    check(src, "<br>\n<hr>\n", Settings().with_values({"html_void_style": "html"}))
    check(src, "<br />\n<hr />\n", Settings().with_values({"html_void_style": "xhtml"}))
    check(src, "<br>\n<hr />\n", Settings().with_values({"html_void_style": "preserve"}))
