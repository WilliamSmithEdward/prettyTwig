# prettytwig

[![PyPI version](https://img.shields.io/pypi/v/prettytwig)](https://pypi.org/project/prettytwig/)
[![Python versions](https://img.shields.io/pypi/pyversions/prettytwig)](https://pypi.org/project/prettytwig/)
[![Downloads](https://static.pepy.tech/badge/prettytwig/month)](https://pepy.tech/projects/prettytwig)
[![CI](https://github.com/WilliamSmithEdward/prettyTwig/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/WilliamSmithEdward/prettyTwig/actions/workflows/ci.yml)
[![Security](https://github.com/WilliamSmithEdward/prettyTwig/actions/workflows/security.yml/badge.svg?branch=main)](https://github.com/WilliamSmithEdward/prettyTwig/actions/workflows/security.yml)
[![Malware scan](https://github.com/WilliamSmithEdward/prettyTwig/actions/workflows/malware-scan.yml/badge.svg?branch=main)](https://github.com/WilliamSmithEdward/prettyTwig/actions/workflows/malware-scan.yml)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/WilliamSmithEdward/prettyTwig/badge)](https://scorecard.dev/viewer/?uri=github.com/WilliamSmithEdward/prettyTwig)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](https://github.com/WilliamSmithEdward/prettyTwig/blob/main/LICENSE)

An opinionated, fully configurable formatter for Twig templates, written in
pure Python with zero third-party runtime dependencies, in the spirit of
Prettier. It parses each template with a unified Twig 1/2/3 and
template-aware HTML parser and reprints it in one consistent layout:
indentation, line breaks, blank lines, filter and method chains, HTML
attributes, spacing, and configurable syntax rewrites. It needs no PHP or
Node.js runtime.

Before:

```twig
{% extends "base.html.twig" %}
{% import "macros.html.twig" as ui %}
{% block content %}
{#order summary section#}
{% set tags = ["priority", "paid"] %}
{% set cfg = {'host': "localhost", 'port': 3306,} %}
<section   class='order-card'  id="order-summary"  data-order-id='{{order.id}}'  data-status="{{order.status}}"  {% if order.isUrgent %}data-urgent="true"{% endif %} >
<h1>{{order.title|trim|upper}}</h1>
<hr />
{% if (order.isPaid AND order.total > 0) %}
<p>View <a href='{{path("order_show", {id: order.id})}}'>order #{{order.number}}</a>.</p>
{% elseif order.isPending %}
<p>{{ order.summary|slice(start=0, length=40) }}</p>
{% else %}
<p>Cancelled</p>
{% endif %}
{% set recent = craft.entries().section("orders").limit(5).all() %}
</section>
{% endblock content %}
```

After `prettytwig format`:

```twig
{% extends 'base.html.twig' %}
{% import 'macros.html.twig' as ui %}
{% block content %}
    {# order summary section #}
    {% set tags = ['priority', 'paid'] %}
    {% set cfg = {
        'host': 'localhost',
        'port': 3306
    } %}
    <section
        class="order-card"
        id="order-summary"
        data-order-id="{{ order.id }}"
        data-status="{{ order.status }}"
        {% if order.isUrgent %}data-urgent="true"{% endif %}
    >
        <h1>{{ order.title | trim | upper }}</h1>
        <hr>
        {% if order.isPaid and order.total > 0 %}
            <p>View <a href="{{ path('order_show', {id: order.id}) }}">order #{{ order.number }}</a>.</p>
        {% elseif order.isPending %}
            <p>{{ order.summary | slice(start=0, length=40) }}</p>
        {% else %}
            <p>Cancelled</p>
        {% endif %}
        {% set recent = craft.entries()
            .section('orders')
            .limit(5)
            .all()
        %}
    </section>
{% endblock content %}
```

## Install

Python 3.11 or later. Zero runtime dependencies.

```bash
pip install prettytwig
```

## Use

```bash
prettytwig format templates/
prettytwig check templates/
prettytwig diff templates/order.html.twig
prettytwig lint templates/
prettytwig config templates/order.html.twig
prettytwig init
```

`format` rewrites files in place, `check` exits 1 when any file would
change, `diff` prints a unified diff, and `lint` runs enabled lint checks
(honoring `lint_raw_html` and per-folder `[[overrides]]` in config, and
defaulting to `"error"` when `lint_raw_html` is not configured). `--write`,
`--check`, and `--diff` are aliases. Given one file and no command, the
formatted file goes to stdout; `-` reads stdin (supporting stdout, `check`,
`diff`, and `lint`), with `--stdin-filepath` naming the path whose settings
and template type apply.

A target can be a Twig file (`.twig` or configured extensions), a folder, or
a `composer.json` (discovering conventional project template directories).

| Option | Meaning |
| --- | --- |
| `--preset NAME` | Start from a preset (`default`, `symfony`, `drupal`, `craft`, `timber`, `shopware`). |
| `-o KEY=VALUE`, `--option` | Set one setting, over every settings file. Repeatable. |
| `--config FILE` | Use this settings file instead of searching for one. |
| `--no-ignore` | Do not skip what `.gitignore`, `.prettytwigignore`, or default framework skips list. |
| `--stdin-filepath PATH` | The path stdin stands for. |

Exit status: 0 when nothing needs to change, 1 when `check` or `diff` found
a file that would change or `lint` / `lint_raw_html = "error"` reported
diagnostics, 2 when a file could not be read, parsed, or formatted, or a
setting is wrong.

From Python:

```python
from prettytwig import FormattingError, Settings, TwigSyntaxError, format_details, format_source, lint_source

formatted = format_source(source)
symfony_style = format_source(source, Settings.from_preset("symfony"))
narrow = format_source(source, Settings().with_values({"max_line_length": 100}))

# format_details also reports kept_lines (under format_around) and lint diagnostics.
result = format_details(source, Settings().with_values({"syntax_errors": "format_around"}))
print(result.text, result.kept_lines)

# Optional raw-HTML linting directly from Python.
diagnostics = lint_source(source, Settings().with_values({"lint_raw_html": "error"}))
```

## Presets and ecosystem support

Every rule is configurable on/off/`preserve`, and built-in presets cover
major Twig ecosystems out of the box:

- `default`: 4 spaces, 120 cols, no blank lines (`max_blank_lines = 0`),
  `space_around_filter = true`, tight `{id: 1}` hashes,
  `trailing_commas = "remove"`, single quotes in Twig, double quotes and
  HTML5 void tags in HTML, safe CSS inline whitespace sensitivity without
  split closing tags.
- `symfony`: Twig / Symfony coding standards (4 spaces, tight `|`, tight
  `elseif`/`else`, `trailing_commas = "add"`).
- `drupal`: Drupal Twig standards (2 spaces, 80 cols, tight `|`, preserves
  `{# /** @file ... */ #}` docblocks, `{% trans %}`/`{% plural %}`).
- `craft`: Craft CMS conventions (4 spaces, tight `|`, `trailing_commas = "add"`,
  Craft tags and Element Query method-chain wrapping).
- `timber`: WordPress Timber conventions (tabs, tight `|`, spaces inside
  parens, brackets, and hashes).
- `shopware`: Shopware 6 storefront conventions (4 spaces, tight `|`,
  `{% sw_extends %}` / `{% sw_include %}`).

HTML templates format both HTML and Twig together (preserving `<pre>`,
`<textarea>`, `<script>`, `<style>`, and `{% verbatim %}` verbatim).
Non-HTML templates (`.txt.twig`, `.xml.twig`, `.js.twig`, `.css.twig`,
`.json.twig`, `.md.twig`, `.svg.twig`, `.yaml.twig`, `.yml.twig`)
automatically format Twig tags and expressions while keeping host text
verbatim.

## Configuration

Settings come from, highest precedence first:

1. Command-line options (`--preset`, `-o KEY=VALUE`);
2. Matching `[[overrides]]` in the active config file;
3. The nearest `.prettytwig.toml`, `prettytwig.toml`, or `[tool.prettytwig]`
   in `pyproject.toml` (following `extend` if set);
4. `.editorconfig`;
5. The selected preset and built-in defaults.

```toml
# .prettytwig.toml
preset = "default"
max_line_length = 120
space_around_filter = true

[[overrides]]
files = ["templates/emails/**/*.txt.twig"]
html_formatting = "preserve"
```

Every setting, its default, and its alternatives are documented in
[DESIGN.md](https://github.com/WilliamSmithEdward/prettyTwig/blob/main/DESIGN.md).
For a step-by-step adoption guide tailored for AI coding agents integrating
`prettytwig` into another repository, see
[AgentImplementation.md](https://github.com/WilliamSmithEdward/prettyTwig/blob/main/AgentImplementation.md).

## Skipping files and code

`vendor/`, `node_modules/`, hidden folders, common framework cache/generated
directories (`var/cache/`, `var/log/`, `storage/runtime/`,
`storage/framework/`, `bootstrap/cache/`, `web/cpresources/`, `cache/`,
`generated/`, `pub/static/`), and files marked `@generated` or
`<auto-generated` are skipped by default, along with `.gitignore` and
`.prettytwigignore`.

Inside a file, `{# prettytwig-ignore #}` leaves the next statement, tag, or
HTML element as written, and `{# prettytwig-ignore-start #}` ...
`{# prettytwig-ignore-end #}` leaves everything between them as written.

## Optional raw-HTML lint

Set `lint_raw_html = "warn"` or `"error"`, run `prettytwig lint`, or opt
individual templates in with comment directives to flag any raw HTML inside
Twig templates:

- `{# prettytwig-no-raw-html #}` (or `{# prettytwig-no-raw-html-file #}`)
  enforces no raw HTML across that template even when `lint_raw_html = "off"`
  in config (defaults to `"error"`; accepts optional `: warn` or `: error`);
- `{# prettytwig-no-raw-html-start #}` ... `{# prettytwig-no-raw-html-end #}`
  enforces no raw HTML inside a region (also accepts `: warn` or `: error`).

Suppress selectively with:

- `{# prettytwig-allow-raw-html #}` or `{# prettytwig-allow-raw-html: br, strong #}`
  for the next element or block (or at the end of a line for that line);
- `{# prettytwig-allow-raw-html-start #}` ... `{# prettytwig-allow-raw-html-end #}`
  for a region (with optional `: tag1, tag2`);
- `{# prettytwig-allow-raw-html-file #}` for a whole file (with optional `: tag1, tag2`);
- `lint_raw_html_allow = ["twig:*", "br"]` and per-glob `[[overrides]]` in config.

## Safety

Every formatted output is parsed again and compared with the input as
canonical syntax trees, accounting only for the rewrites allowed by the
settings, while verifying that Twig comment words, HTML text words, HTML
attribute values, and verbatim blocks are unchanged. Any mismatch leaves the
file untouched and reports an error.

## License

[MIT](https://github.com/WilliamSmithEdward/prettyTwig/blob/main/LICENSE)
