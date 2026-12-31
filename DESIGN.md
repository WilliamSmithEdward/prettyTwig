# prettytwig design

An opinionated, fully configurable formatter for Twig templates, written in
Python, in the spirit of Prettier. It parses each template with a pure-Python
zero-dependency Twig and template-aware HTML parser and reprints it in one
consistent layout, supporting HTML/Twig templates, non-HTML Twig templates
(`.txt.twig`, `.xml.twig`, `.js.twig`, `.css.twig`, `.json.twig`, `.md.twig`),
and presets for major Twig ecosystems.

## Foundations

| Decision | Choice |
| --- | --- |
| Package, command, import name | `prettytwig` |
| Python | 3.11+ |
| Parser | Pure-Python zero-dependency unified Twig 1/2/3 + template-aware HTML parser (standard library only). No PHP or Node.js runtime dependency. |
| Model | Prettier-style whole-file AST reprinter with every rule configurable on/off/preserve, plus per-glob `[[overrides]]` and `extend`. |
| Inputs | A `.twig` (or configured template) file, a folder, a `composer.json`, or stdin (`-`). |
| Safety | Every output is reparsed and its canonical AST compared to the input's, ignoring layout whitespace and only the enabled rewrites; Twig comment words, HTML text words, HTML attribute values, and verbatim regions must stay identical. Any mismatch leaves the file untouched and reports an error. |

The printer is an iterative Prettier-style layout engine (`doc.py`): handlers
turn each syntax node into groups, indents, and line breaks, and the engine
fits them to the line width. Twig comments (`{# ... #}`) are preserved as
first-class nodes and trivia, so rearranging or wrapping tokens cannot drop a
comment. Verbatim regions (`{% verbatim %}`, `{% raw %}`, `<pre>`,
`<textarea>`, `<script>`, `<style>`, CDATA, HTML comments, and interpolated
double-quoted strings) keep their contents untouched.

## Command line

Subcommands, with Prettier-style flags as aliases:

```bash
prettytwig format templates/
prettytwig check templates/
prettytwig diff templates/order.html.twig
prettytwig lint templates/
prettytwig config templates/order.html.twig
prettytwig init
```

| Subcommand | Flag alias | Behavior |
| --- | --- | --- |
| `format` | `--write` | Rewrite files in place |
| `check` | `--check` | Exit 1 if any file would change |
| `diff` | `--diff` | Print a unified diff, change nothing |
| `lint` | (none) | Run enabled lint checks (honors `lint_raw_html`, `[[overrides]]`, and `{# prettytwig-no-raw-html #}`; defaults to `"error"` when unconfigured) |
| `config` | (none) | Print the effective resolved settings for a file or folder |
| `init` | (none) | Write a starter `.prettytwig.toml` file |
| (none) | (none) | Print the formatted file to stdout |

`-` formats stdin to stdout. `-o KEY=VALUE` sets one setting over every config
file (repeatable), `--preset NAME` picks a preset, `--config FILE` names a
settings file, `--no-ignore` turns off ignore files and default framework
skips, and `--stdin-filepath` names the path stdin stands for (also used to
detect non-HTML templates such as `email.txt.twig`). Exit status is 0 when
clean, 1 when `check` or `diff` finds changes, and 2 on any error. Writes go
to a temporary file swapped in atomically.

## Configuration and presets

Settings are resolved per source file, highest precedence first:

1. Command-line options (`--preset`, `-o KEY=VALUE`)
2. Matching `[[overrides]]` in the active config file (in order)
3. The nearest `.prettytwig.toml`, `prettytwig.toml`, or `[tool.prettytwig]`
   in `pyproject.toml` (following `extend` if set)
4. `.editorconfig` (standard keys)
5. The chosen `preset` (default: `default`)
6. Built-in defaults (tables below)

Unknown settings, unknown presets, and invalid values are errors.

### Presets

| Preset | Style |
| --- | --- |
| `default` | Owner's style: 4 spaces, 120 cols, no blank lines (`max_blank_lines = 0`, `continuation_tags = "new_line"`, `blank_lines_around_blocks = false`), `space_around_filter = true`, tight `{id: 1}` hashes, `trailing_commas = "remove"`, single quotes in Twig, double quotes and HTML5 void tags in HTML, safe CSS inline whitespace sensitivity without split closing tags. |
| `symfony` | Twig / Symfony coding standards: 4 spaces, 120 cols, `max_blank_lines = 1`, `blank_lines_around_blocks = true`, `continuation_tags = "new_line"`, `space_around_filter = false`, `trailing_commas = "add"`. |
| `drupal` | Drupal Twig standards: 2 spaces, 80 cols, `max_blank_lines = 1`, `continuation_tags = "new_line"`, `space_around_filter = false`, `blank_lines_around_blocks = false`, preserves `{# /** @file ... */ #}` docblocks. |
| `craft` | Craft CMS style: 4 spaces, 120 cols, `max_blank_lines = 1`, `blank_lines_around_blocks = true`, `continuation_tags = "new_line"`, `space_around_filter = false`, `trailing_commas = "add"`, Element Query method-chain wrapping. |
| `timber` | WordPress Timber style: tabs, `max_blank_lines = 1`, `continuation_tags = "new_line"`, `space_around_filter = false`, `space_inside_parens = true`, `space_inside_brackets = true`, `space_inside_hashes = true`. |
| `shopware` | Shopware 6 storefront style: 4 spaces, 120 cols, `max_blank_lines = 1`, `blank_lines_around_blocks = true`, `continuation_tags = "new_line"`, `space_around_filter = false`. |

### .editorconfig mapping

| .editorconfig key | prettytwig setting |
| --- | --- |
| `indent_style`, `indent_size` | `indent_style`, `indent_size` |
| `max_line_length` | `max_line_length` |
| `end_of_line` | `end_of_line` |
| `charset` | `charset` |
| `insert_final_newline` | `insert_final_newline` |
| `trim_trailing_whitespace` | `trim_trailing_whitespace` |

## Defaults

Every rule and behavior below is configurable (on, off, or `preserve`).

### Whitespace and files

| Setting | Default | Alternatives |
| --- | --- | --- |
| `preset` | `default` | `symfony`, `drupal`, `craft`, `timber`, `shopware` |
| `indent_style` | `space` | `tab` |
| `indent_size` | `4` | any positive integer |
| `max_line_length` | `120` | any integer, `0` for no limit |
| `end_of_line` | `preserve` | `lf`, `crlf`, `cr` |
| `charset` | `preserve` | `utf-8`, `utf-8-bom` |
| `insert_final_newline` | `true` | `false` |
| `trim_trailing_whitespace` | `true` | `false` |
| `twig_version` | `auto`: read `require["twig/twig"]` from the nearest `composer.json`; loose files assume latest Twig 3 | `latest`, or a version such as `1.0`, `2.0`, `3.0`, `3.15` |

### Delimiters, tags, and vertical rhythm

| Setting | Default | Alternatives |
| --- | --- | --- |
| `space_inside_delimiters` | `true`: `{{ expr }}`, `{% tag %}`, `{# comment #}`, including `-` and `~` whitespace trimmers | `false` |
| `continuation_tags` | `new_line`: `{% elseif %}`, `{% else %}`, `{% case %}`, and `{% default %}` start on the next line with no blank line | `blank_line`, `preserve` |
| `blank_lines_around_blocks` | `false`: do not insert automatic blank lines around block-level Twig structures | `true` (when `max_blank_lines > 0`, insert blank lines around blocks and after directive groups) |
| `max_blank_lines` | `0`: remove blank lines between lines and blocks | any integer (e.g. `1`) |
| `multiline_tag_closing` | `hug`: hug closing `}`, `)`, or `]` (`} %}`, `) }}`), own line for open-ended chains and conditions | `own_line`, `same_line` |
| `endblock_name` | `preserve`: keep `{% endblock %}` or `{% endblock name %}` as written | `remove`, `add` |

### Expressions, filters, and wrapping

| Setting | Default | Alternatives |
| --- | --- | --- |
| `argument_wrap` | `one_per_line`: each argument, parameter, or list/hash entry on its own line, closing delimiter on its own line | `one_per_line_close_on_last`, `fill`, `align` |
| `chain_break_threshold` | `2`: chains of 2+ method calls (`.foo().bar()`) break before each dot; plain attribute reads stay on the receiver line | any integer, `0` to break only past `max_line_length` |
| `filter_chain_break_threshold` | `0`: filter chains stay inline when they fit and break past `max_line_length` | any integer (e.g. `2` or `3` to break chains of N+ filters) |
| `binary_wrap` | `before_operator`: break before binary operators (`and`, `or`, `~`, `+`, etc.) | `after_operator` |
| `ternary_wrap` | `before`: break before `?` and `:` | `after`, `always` |
| `initializer_break_threshold` | `2`: hash literals and arrays of complex items break at 2+ entries | any integer, `0` to break only past `max_line_length` |
| `simple_lists_inline` | `true`: plain flat array literals of literals/names stay inline when they fit | `false` |
| `trailing_commas` | `remove` | `add`, `preserve` |

### Twig spacing

| Setting | Default | Alternatives |
| --- | --- | --- |
| `space_around_filter` | `true`: `title \| trim \| upper` | `false`: `title\|trim\|upper` |
| `space_around_concat` | `true`: `a ~ b` | `false`: `a~b` |
| `space_around_named_arg` | `false`: `slice(start=0, length=5)` | `true`: `slice(start = 0, length = 5)` |
| `space_around_range` | `false`: `1..10` | `true`: `1 .. 10` |
| `space_inside_hashes` | `false`: `{id: order.id}` | `true`: `{ id: order.id }` |
| `space_inside_parens` | `false`: `foo(a, b)` | `true`: `foo( a, b )` |
| `space_inside_brackets` | `false`: `items[0]`, `[1, 2]` | `true`: `items[ 0 ]`, `[ 1, 2 ]` |
| `space_after_colon` | `true`: `{id: 1}` | `false`: `{id:1}` |
| `space_before_colon` | `false`: `{id: 1}` | `true`: `{id : 1}` |

### Alignment

| Setting | Default | Alternatives |
| --- | --- | --- |
| `align_hash_values` | `false` | `true`: align values across entries in multiline hash literals |
| `align_assignments` | `false` | `true`: align `=` across consecutive single-line `{% set %}` statements |

### Syntax rewrites

Every token-changing rewrite has an explicit off (`preserve`) mode and a
corresponding canonicalization in `verify.py`.

| Setting | Default | Alternatives |
| --- | --- | --- |
| `quote_style` | `single`: rewrite plain double-quoted Twig strings with no `#{...}` interpolation, escapes, or single quotes to single quotes | `double`, `preserve` |
| `keyword_case` | `lower`: lowercase Twig tag keywords, word operators (`and`, `or`, `not`, `in`, `is`), and literals (`true`, `false`, `null`, `none`) | `preserve` |
| `parentheses` | `remove_obvious`: drop parens around whole `if`/`elseif` conditions or lone names/literals | `remove_redundant`, `preserve` |
| `hash_key_quotes` | `preserve`: keep quoted and bare hash keys as written | `unquote` (unquote identifier keys), `quote` (quote bare identifier keys) |

### HTML formatting

| Setting | Default | Alternatives |
| --- | --- | --- |
| `html_formatting` | `format`: format both HTML and Twig in HTML templates; non-HTML templates (`.txt.twig`, `.xml.twig`, `.js.twig`, `.css.twig`, `.json.twig`, `.md.twig`, `.svg.twig`, `.yaml.twig`, `.yml.twig`) automatically format Twig only | `preserve`: format Twig tags and expressions only, leaving HTML markup verbatim |
| `html_attribute_wrap` | `one_per_line`: when an opening tag breaks, place one attribute per line | `fill` |
| `html_attribute_break_threshold` | `0`: break opening tag attributes only past `max_line_length` or when already multiline | any integer (e.g. `4` to break tags with 4+ attributes) |
| `html_bracket_same_line` | `false`: closing `>` of a multiline opening tag goes on its own line | `true`: closing `>` stays on the last attribute line |
| `html_whitespace_sensitivity` | `css`: block elements break and indent freely; inline elements preserve adjacent whitespace without ever splitting closing tags (`</a\n>.` never happens) | `strict`, `ignore` |
| `html_void_style` | `html`: `<br>`, `<hr>`, `<img ...>` (never strips `/>` on SVG/MathML/custom components or XML) | `xhtml` (`<br />`), `preserve` |
| `html_quote_style` | `double`: rewrite plain single-quoted HTML attributes to double quotes when safe, preserving single quotes when the value contains `"` or double-quoted Twig strings | `single`, `preserve` |

### Comments

| Setting | Default | Alternatives |
| --- | --- | --- |
| `comment_space` | `true`: `{#text#}` becomes `{# text #}` (`{# /** ... */ #}` docblocks left alone) | `false` |
| `comment_wrap` | `true`: rewrap long prose `{# ... #}` comments to `max_line_length`, sparing docblocks, code, URLs, lists, indented text, and `TODO:` blocks | `false` |

### Linting

| Setting | Default | Alternatives |
| --- | --- | --- |
| `lint_raw_html` | `off`: do not report raw HTML in templates | `warn` (report to stderr and `FormatResult.diagnostics`), `error` (report and exit 1) |
| `lint_raw_html_allow` | `[]`: when `lint_raw_html` is enabled, flag any raw HTML tag, comment, doctype, or CDATA | list of case-insensitive glob patterns for allowed HTML tags or kinds (e.g. `["twig:*", "br", "strong", "comment"]`) |

Per-template opt-in directives (active even when `lint_raw_html = "off"` in
config, across `format`, `check`, `diff`, `lint`, stdin, and the Python API):

- `{# prettytwig-no-raw-html #}` (or `{# prettytwig-no-raw-html-file #}`)
  enables raw HTML diagnostics across the whole template (defaults to
  `"error"`; accepts optional `: warn` or `: error`).
- `{# prettytwig-no-raw-html-start #}` ...
  `{# prettytwig-no-raw-html-end #}` enables raw HTML diagnostics across a
  region (defaults to `"error"`; accepts optional `: warn` or `: error`).

Selective suppression inside a template:

- `{# prettytwig-allow-raw-html #}` suppresses raw HTML diagnostics on the
  next element, tag, or block (and its subtree), or on the same line when
  placed at the end of that line; add a tag list such as
  `{# prettytwig-allow-raw-html: br, strong #}` to allow only those tags.
- `{# prettytwig-allow-raw-html-start #}` ...
  `{# prettytwig-allow-raw-html-end #}` suppresses raw HTML diagnostics
  across a region (also supports `: tag1, tag2`).
- `{# prettytwig-allow-raw-html-file #}` suppresses raw HTML diagnostics
  for the whole file (also supports `: tag1, tag2`).
- Per-glob `[[overrides]]` can turn `lint_raw_html = "off"` or customize
  `lint_raw_html_allow` for specific template paths.

### Custom tags, discovery, and safety

| Setting | Default | Alternatives |
| --- | --- | --- |
| `custom_block_tags` | `[]` | list of `open:end` or `open:mid1,mid2:end` specs for custom Twig block extensions (built-in support already covers core Twig plus Symfony, Drupal, Craft CMS, and Shopware tags) |
| `custom_inline_tags` | `[]` | list of custom standalone tag names |
| `include` | `["*.twig"]` | list of glob patterns |
| `exclude` | framework/generated defaults (`vendor`, `node_modules`, `var/cache`, `var/log`, `storage/runtime`, `storage/framework`, `bootstrap/cache`, `web/cpresources`, `cache`, `generated`, `pub/static`) | list of glob patterns |
| `extend_exclude` | `[]` | extra glob patterns appended to `exclude` |
| `respect_gitignore` | `true` | `false` |
| `syntax_errors` | `skip_file` | `format_around`: hide the fewest unparseable lines behind Twig placeholder comments, format the rest, and restore them in place |

## Skipping files and regions

- Default ignores skip `vendor/`, `node_modules/`, hidden folders, common
  framework caches/generated directories, and files marked `@generated` or
  `<auto-generated` in their opening comments.
- `.gitignore` (inside a git repo, when `respect_gitignore = true`) and
  `.prettytwigignore` files are honored in gitignore syntax.
- `{# prettytwig-ignore #}` leaves the next statement, tag, or HTML element
  untouched.
- `{# prettytwig-ignore-start #}` ... `{# prettytwig-ignore-end #}` leaves a
  range untouched.
