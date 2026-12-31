from __future__ import annotations

from prettytwig import PRESETS, Settings

from support import check, stable


def test_all_presets_exist_and_format_stably() -> None:
    sample = (
        "{% extends 'base.html.twig' %}\n"
        "{% block content %}\n"
        "{% if order.isPaid %}\n"
        "<p>{{ order.title|trim|upper }}</p>\n"
        "{% else %}\n"
        "<p>{{ 'pending'|trans }}</p>\n"
        "{% endif %}\n"
        "{% set cfg = {a: 1, b: 2} %}\n"
        "{% endblock %}\n"
    )
    for preset in PRESETS:
        out = stable(sample, Settings.from_preset(preset))
        assert out


def test_symfony_preset() -> None:
    src = (
        "{% if ok %}\n"
        "<twig:Alert type=\"success\">{{ title | trim | upper }}</twig:Alert>\n"
        "{% else %}\n"
        "{% set cfg = {a: 1, b: 2} %}\n"
        "{% endif %}\n"
    )
    expected = (
        "{% if ok %}\n"
        '    <twig:Alert type="success">{{ title|trim|upper }}</twig:Alert>\n'
        "{% else %}\n"
        "    {% set cfg = {\n"
        "        a: 1,\n"
        "        b: 2,\n"
        "    } %}\n"
        "{% endif %}\n"
    )
    check(src, expected, Settings.from_preset("symfony"))


def test_drupal_preset() -> None:
    src = (
        "{#\n"
        " /**\n"
        "  * @file\n"
        "  * Theme template.\n"
        "  */\n"
        "#}\n"
        "<article{{ attributes.addClass('order') }}>\n"
        "{% if items %}\n"
        "<p>{{ title | t }}</p>\n"
        "{% endif %}\n"
        "</article>\n"
    )
    expected = (
        "{#\n"
        " /**\n"
        "  * @file\n"
        "  * Theme template.\n"
        "  */\n"
        "#}\n"
        "<article{{ attributes.addClass('order') }}>\n"
        "  {% if items %}\n"
        "    <p>{{ title|t }}</p>\n"
        "  {% endif %}\n"
        "</article>\n"
    )
    check(src, expected, Settings.from_preset("drupal"))


def test_craft_preset() -> None:
    src = (
        "{% cache using key 'posts' %}\n"
        "{% set posts = craft.entries().section('news').limit(10).all() %}\n"
        "{% switch entry.type.handle %}\n"
        "{% case 'article' %}\n"
        "<h1>{{ entry.title | striptags }}</h1>\n"
        "{% default %}\n"
        "<p>{{ entry.title }}</p>\n"
        "{% endswitch %}\n"
        "{% endcache %}\n"
    )
    out = stable(src, Settings.from_preset("craft"))
    assert "    {% set posts = craft.entries()\n" in out
    assert "{{ entry.title|striptags }}" in out


def test_timber_preset() -> None:
    src = (
        "{% if (post.thumbnail) %}\n"
        "<img src=\"{{ post.thumbnail.src|resize(800, 400) }}\" alt=\"{{ post.title }}\">\n"
        "{% else %}\n"
        "<p>{{ post.title }}</p>\n"
        "{% endif %}\n"
    )
    expected = (
        "{% if post.thumbnail %}\n"
        '\t<img src="{{ post.thumbnail.src|resize( 800, 400 ) }}" alt="{{ post.title }}">\n'
        "{% else %}\n"
        "\t<p>{{ post.title }}</p>\n"
        "{% endif %}\n"
    )
    check(src, expected, Settings.from_preset("timber"))


def test_shopware_preset() -> None:
    src = (
        "{% sw_extends '@Storefront/storefront/page/index.html.twig' %}\n"
        "{% block page_name %}\n"
        "<h1>{{ page.name | raw }}</h1>\n"
        "{% endblock %}\n"
    )
    expected = (
        "{% sw_extends '@Storefront/storefront/page/index.html.twig' %}\n"
        "\n"
        "{% block page_name %}\n"
        "    <h1>{{ page.name|raw }}</h1>\n"
        "{% endblock %}\n"
    )
    check(src, expected, Settings.from_preset("shopware"))
