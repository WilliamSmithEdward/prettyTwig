from __future__ import annotations

from prettytwig import Settings
from prettytwig.ignore import is_html_template

from support import check


def test_non_html_template_detection() -> None:
    assert is_html_template("page.html.twig")
    assert is_html_template("card.twig")
    assert not is_html_template("email.txt.twig")
    assert not is_html_template("feed.xml.twig")
    assert not is_html_template("app.js.twig")
    assert not is_html_template("theme.css.twig")
    assert not is_html_template("data.json.twig")
    assert not is_html_template("readme.md.twig")
    assert not is_html_template("icon.svg.twig")
    assert not is_html_template("config.yaml.twig")


def test_text_email_template_preserves_host_text_verbatim() -> None:
    src = (
        "Hello {{user.name|trim}},\n"
        "\n"
        "  Indent   preserved   exactly!\n"
        "{% if (order.isPaid) %}\n"
        "Total: {{order.total|number_format(2)}}\n"
        "{% endif %}\n"
    )
    expected = (
        "Hello {{ user.name | trim }},\n"
        "\n"
        "  Indent   preserved   exactly!\n"
        "{% if order.isPaid %}\n"
        "Total: {{ order.total | number_format(2) }}\n"
        "{% endif %}\n"
    )
    check(src, expected, is_html=False)


def test_xml_template_keeps_self_closing_and_formatting_verbatim() -> None:
    src = '<?xml version="1.0"?>\n<feed><entry id="{{item.id}}"/><title>{{title|escape}}</title></feed>\n'
    expected = '<?xml version="1.0"?>\n<feed><entry id="{{ item.id }}"/><title>{{ title | escape }}</title></feed>\n'
    check(src, expected, is_html=False)


def test_html_formatting_preserve_mode() -> None:
    src = "<div   class='raw'>\n<h1>{{title|upper}}</h1>\n</div>\n"
    expected = "<div   class='raw'>\n<h1>{{ title | upper }}</h1>\n</div>\n"
    check(src, expected, Settings().with_values({"html_formatting": "preserve"}))
