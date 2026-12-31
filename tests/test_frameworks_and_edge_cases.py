from __future__ import annotations

from prettytwig import Settings

from support import check, stable


def test_twig3_features_arrows_spread_shorthand_guard_props_types() -> None:
    src = (
        "{% props title = 'Default', active = true %}\n"
        "{% types {title: 'string', count?: 'int'} %}\n"
        "{% set merged = [...a, ...b] %}\n"
        "{% set obj = {title, active, ...extra} %}\n"
        "{% set names = users|filter(u => u.active)|map((u, i) => \"#{i}: #{u.name}\") %}\n"
        "{% guard function custom_fn %}\n"
        "<p>{{ custom_fn(names) }}</p>\n"
        "{% else %}\n"
        "<p>Missing</p>\n"
        "{% endguard %}\n"
    )
    out = stable(src)
    assert "u => u.active" in out
    assert "(u, i) =>" in out
    assert "[...a, ...b]" in out
    assert "{% guard function custom_fn %}" in out


def test_twig12_legacy_for_if_filter_spaceless_and_apply() -> None:
    src = (
        "{% spaceless %}\n"
        "{% filter upper|escape %}\n"
        "{% for item in items if item.active %}\n"
        "<span>{{ item.name }}</span>\n"
        "{% endfor %}\n"
        "{% endfilter %}\n"
        "{% endspaceless %}\n"
        "{% apply lower | trim %}\n"
        "<p>HELLO</p>\n"
        "{% endapply %}\n"
    )
    out = stable(src)
    assert "{% for item in items if item.active %}" in out
    assert "{% filter upper | escape %}" in out
    assert "{% apply lower | trim %}" in out


def test_short_block_use_from_import_embed_macro_with_autoescape() -> None:
    src = (
        "{% use 'blocks.html.twig' with sidebar as base_sidebar %}\n"
        "{% from 'forms.html.twig' import input as input_field, textarea %}\n"
        "{% block title 'Home Page' %}\n"
        "{% macro badge(label, tone='info') %}\n"
        "<span class=\"badge badge-{{ tone }}\">{{ label }}</span>\n"
        "{% endmacro %}\n"
        "{% embed 'box.html.twig' ignore missing with {title: 'Hi'} only %}\n"
        "{% block body %}<p>Inside</p>{% endblock %}\n"
        "{% endembed %}\n"
        "{% autoescape 'html' %}<p>{{ msg }}</p>{% endautoescape %}\n"
        "{% with {a: 1} only %}<p>{{ a }}</p>{% endwith %}\n"
    )
    out = stable(src)
    assert "{% block title 'Home Page' %}" in out
    assert "{% macro badge(label, tone='info') %}" in out
    assert "{% embed 'box.html.twig' ignore missing with {title: 'Hi'} only %}" in out


def test_custom_block_tags_and_dual_form_craft_tags() -> None:
    src = (
        "{% css '/app.css' %}\n"
        "{% css %}\n"
        ".hero { color: {{ color }}; }\n"
        "{% endcss %}\n"
        "{% mybox 'featured' %}\n"
        "<p>Inside</p>\n"
        "{% myalt %}\n"
        "<p>Alt</p>\n"
        "{% endmybox %}\n"
    )
    cfg = Settings().with_values({"custom_block_tags": ["mybox:myalt:endmybox"]})
    out = stable(src, cfg)
    assert "{% css '/app.css' %}" in out
    assert ".hero { color: {{ color }}; }" in out
    assert "    <p>Inside</p>" in out
    assert "    <p>Alt</p>" in out


def test_whitespace_control_delimiters_preserved() -> None:
    src = "{%- if ok -%}\n{{~ title|upper ~}}\n{#- note -#}\n{%- endif -%}\n"
    check(
        src,
        "{%- if ok -%}\n    {{~ title | upper ~}}\n    {#- note -#}\n{%- endif -%}\n",
    )


def test_unicode_content_preserved() -> None:
    src = "<p>Caf\u00e9 \u2014 {{ user.name | upper }} \u2713</p>\n"
    check(src, "<p>Caf\u00e9 \u2014 {{ user.name | upper }} \u2713</p>\n")
