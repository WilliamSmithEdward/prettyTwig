# Adopting prettytwig: Agent Implementation Guide

This guide is a drop-in reference for AI coding agents and developers
integrating `prettytwig` into a downstream Twig repository. It covers
installation, configuration, presets, per-folder and per-template raw-HTML
linting, ignore directives, CLI usage, CI/pre-commit setup, and
troubleshooting.

## 1. Overview and Requirements

- **Runtime:** Python 3.11 or later. Zero third-party runtime dependencies
  (no PHP or Node.js runtime needed).
- **What it does:** Parses Twig 1/2/3 and template-aware HTML into a
  concrete syntax tree and reprints templates in one consistent layout.
- **Safety guarantee:** Every formatted output is reparsed and verified
  against the input's canonical AST, Twig comment words, HTML text words,
  HTML attribute values, and verbatim blocks (`{% verbatim %}`, `{% raw %}`,
  `<pre>`, `<textarea>`, `<script>`, `<style>`, CDATA, HTML comments). If a
  file does not parse or fails verification, `prettytwig` leaves the file
  untouched and exits with status `2`.
- **Non-HTML templates:** Files ending in `.txt.twig`, `.xml.twig`,
  `.js.twig`, `.css.twig`, `.json.twig`, `.md.twig`, `.svg.twig`,
  `.yaml.twig`, or `.yml.twig` automatically format Twig tags and
  expressions while leaving host text verbatim.

### Install

```bash
pip install prettytwig
```

Or run/install isolated from project Python dependencies:

```bash
pipx install prettytwig
# or with uv:
uv tool install prettytwig
```

Verify installation:

```bash
prettytwig --version
```

## 2. Step-by-Step Adoption Workflow

Follow this sequence when adding `prettytwig` to an existing repository:

1. **Identify the project ecosystem and template directories.**
   - Inspect `composer.json` (if present) and locate template roots (such as
     `templates/`, `views/`, `src/**/Resources/views/`, `themes/`).
   - Pick the preset that matches the codebase (see Section 3).
2. **Create `.prettytwig.toml` at the repository root** (or add a
   `[tool.prettytwig]` table in `pyproject.toml`):
   ```bash
   prettytwig init --preset symfony
   ```
   Existing `.editorconfig` settings (`indent_style`, `indent_size`,
   `max_line_length`, `end_of_line`, `charset`, `insert_final_newline`,
   `trim_trailing_whitespace`) are respected automatically below explicit
   config and preset keys.
3. **Inspect resolved settings on a real template:**
   ```bash
   prettytwig config templates/base.html.twig
   ```
4. **Dry-run before rewriting:**
   ```bash
   prettytwig diff templates/
   ```
   If any custom framework or app-specific Twig block tags fail to parse,
   register them via `custom_block_tags` or `custom_inline_tags` (Section 4)
   before re-running.
5. **Configure raw-HTML linting (optional):**
   Decide whether raw HTML should be disallowed globally, only in specific
   folders via `[[overrides]]`, or per template via
   `{# prettytwig-no-raw-html #}` (Section 5).
6. **Format and verify:**
   ```bash
   prettytwig format templates/
   prettytwig check templates/
   prettytwig lint templates/   # if raw-HTML linting is enabled
   ```
7. **Wire into CI and pre-commit** (Section 8) so formatting and lint rules
   stay enforced on every pull request.

## 3. Configuration Precedence and Presets

Settings resolve per file from highest precedence to lowest:

1. Command-line flags (`--preset`, `-o KEY=VALUE`)
2. Matching `[[overrides]]` entries in the active config file (in order)
3. Nearest `.prettytwig.toml`, `prettytwig.toml`, or `[tool.prettytwig]` in
   `pyproject.toml` (following `extend = "path/to/base.toml"` if set)
4. `.editorconfig`
5. Selected `preset`
6. Built-in defaults

### Built-in Presets

| Preset | Key conventions |
| --- | --- |
| `default` | 4 spaces, 120 cols, `max_blank_lines = 0`, `space_around_filter = true`, `trailing_commas = "remove"`, single Twig quotes, double HTML quotes, HTML5 void tags |
| `symfony` | 4 spaces, 120 cols, `max_blank_lines = 1`, `blank_lines_around_blocks = true`, `space_around_filter = false`, `trailing_commas = "add"` |
| `drupal` | 2 spaces, 80 cols, `max_blank_lines = 1`, `blank_lines_around_blocks = false`, `space_around_filter = false`, preserves `{# /** @file ... */ #}` docblocks |
| `craft` | 4 spaces, 120 cols, `max_blank_lines = 1`, `blank_lines_around_blocks = true`, `space_around_filter = false`, `trailing_commas = "add"` |
| `timber` | Tabs, 120 cols, `max_blank_lines = 1`, `space_around_filter = false`, spaces inside parens, brackets, and hashes |
| `shopware` | 4 spaces, 120 cols, `max_blank_lines = 1`, `blank_lines_around_blocks = true`, `space_around_filter = false` |

For the complete table of every setting and option, see
[DESIGN.md](DESIGN.md).

## 4. Common `.prettytwig.toml` Recipes

### Baseline project config

```toml
preset = "symfony"
max_line_length = 120
# Extend defaults without replacing them:
extend_exclude = ["templates/legacy/**"]
```

### Preserving HTML layout on specific paths

```toml
preset = "default"

[[overrides]]
files = ["templates/emails/**"]
html_formatting = "preserve"
```

### Registering custom Twig tags

Core Twig 1/2/3 plus Symfony, Drupal, Craft CMS, and Shopware tags are
supported out of the box (`trans`, `cache`, `nav`, `switch`, `css`, `js`,
`sw_extends`, `sw_include`, `<twig:...>` components, etc.). For
project-specific Twig extensions:

```toml
# Block tags: "open:end" or "open:mid1,mid2:end"
custom_block_tags = [
    "feature:endfeature",
    "abtest:variant,fallback:endabtest",
]
# Standalone inline tags:
custom_inline_tags = ["track_event", "preload_asset"]
```

## 5. Raw-HTML Linting (Folders and Per-Template Directives)

`prettytwig` includes an optional `raw-html` lint rule that flags any raw
HTML construct (elements, open/close tags, `<!DOCTYPE>`, HTML comments, and
CDATA) in a Twig template. It can be enabled at three granularities, and
they compose cleanly.

### Option A: Enforce on specific folders only

Leave `lint_raw_html` off at the root and enable it on selected folders
with `[[overrides]]`:

```toml
preset = "default"
# Optional: allow Symfony UX / custom component tags everywhere
lint_raw_html_allow = ["twig:*"]

[[overrides]]
files = ["templates/components/**", "templates/emails/**"]
exclude_files = ["templates/components/legacy/**"]
lint_raw_html = "error"   # or "warn"
```

Running `prettytwig lint templates/` or `prettytwig check templates/`
enforces raw-HTML checks only on matching files (plus any individual file
that opts in via `{# prettytwig-no-raw-html #}` below).

### Option B: Enforce project-wide with folder opt-outs

```toml
preset = "default"
lint_raw_html = "error"
lint_raw_html_allow = ["twig:*", "br", "strong"]

[[overrides]]
files = ["templates/legacy/**"]
lint_raw_html = "off"
```

### Option C: Opt in per template or per region (in-template directives)

Even when `lint_raw_html` is `"off"` in config (or a file sits outside an
enforced folder), a template can opt itself or a section into `raw-html`
checking using Twig comment directives:

- `{# prettytwig-no-raw-html #}` (or alias `{# prettytwig-no-raw-html-file #}`):
  enforce no raw HTML across the entire template as an error (exits `1`).
  Can be placed anywhere in the file, conventionally on line 1.
- `{# prettytwig-no-raw-html: warn #}`:
  same whole-file opt-in, reporting diagnostics to stderr without failing
  with exit code `1`. (`: error` is also accepted explicitly.)
- `{# prettytwig-no-raw-html-start #}` ... `{# prettytwig-no-raw-html-end #}`:
  enforce no raw HTML only inside the delimited region (also accepts
  `{# prettytwig-no-raw-html-start: warn #}` or `: error`).

Example:

```twig
{# prettytwig-no-raw-html #}
{% extends 'base.html.twig' %}

{% block content %}
    <twig:Card title="{{ title }}">
        {# prettytwig-allow-raw-html: br #}
        <br>
        {{ body }}
    </twig:Card>
{% endblock %}
```

Region-only example:

```twig
<section class="legacy-shell">
    {# prettytwig-no-raw-html-start #}
    <twig:Alert message="{{ notice }}" />
    {# prettytwig-no-raw-html-end #}
</section>
```

These directives are active across `prettytwig lint`, `prettytwig check`,
`prettytwig diff`, `prettytwig format`, stdin (`-`), and the Python API
(`lint_source`, `lint_file`, `format_details`). When config already sets
`lint_raw_html = "error"`, a `: warn` directive does not weaken it.

### Selective suppression directives

Inside any enforced folder or `{# prettytwig-no-raw-html #}` template,
suppress specific raw HTML constructs with:

- **Next element/block (and subtree), or trailing end-of-line:**
  - `{# prettytwig-allow-raw-html #}`
  - `{# prettytwig-allow-raw-html: br, strong #}`
  - `<br> {# prettytwig-allow-raw-html #}`
- **Region:**
  - `{# prettytwig-allow-raw-html-start #}` ... `{# prettytwig-allow-raw-html-end #}`
  - `{# prettytwig-allow-raw-html-start: span, svg #}` ... `{# prettytwig-allow-raw-html-end #}`
- **Whole file:**
  - `{# prettytwig-allow-raw-html-file #}`
  - `{# prettytwig-allow-raw-html-file: twig:*, br #}`
- **Config allowlist:**
  - `lint_raw_html_allow = ["twig:*", "br", "comment", "doctype"]`
    (case-insensitive glob patterns matching tag names or construct kinds
    `doctype`, `comment`, `cdata`).

## 6. Formatting Ignore Directives and Ignored Paths

### Skip formatting specific code

- `{# prettytwig-ignore #}` leaves the next Twig statement, tag, or HTML
  element untouched.
- `{# prettytwig-ignore-start #}` ... `{# prettytwig-ignore-end #}` leaves
  everything between them untouched.

### Ignored files and folders

Skipped by default (unless `--no-ignore` is passed):
- `vendor/`, `node_modules/`, hidden directories, `var/cache/`, `var/log/`,
  `storage/runtime/`, `storage/framework/`, `bootstrap/cache/`,
  `web/cpresources/`, `cache/`, `generated/`, `pub/static/`
- Files whose opening comment contains `@generated` or `<auto-generated`
- Patterns in `.gitignore` (when `respect_gitignore = true`) and
  `.prettytwigignore` (gitignore syntax)

## 7. CLI Reference and Exit Codes

```bash
prettytwig format PATH...       # Rewrite files in place (alias: --write)
prettytwig check PATH...        # Check formatting and enabled lints (alias: --check)
prettytwig diff PATH...         # Print unified diff without writing (alias: --diff)
prettytwig lint PATH...         # Run lint checks only (honors config/overrides/directives;
                                # defaults to "error" when lint_raw_html is unconfigured)
prettytwig config [PATH]        # Print effective resolved settings for a path
prettytwig init [DIR]           # Create a starter .prettytwig.toml
prettytwig FILE                 # Format one file to stdout
prettytwig - --stdin-filepath P # Format/check/diff/lint stdin as path P
```

`PATH` may be a file, a directory, or `composer.json` (which discovers
conventional project template directories).

Useful flags:
- `--preset NAME`: override preset (`default`, `symfony`, `drupal`,
  `craft`, `timber`, `shopware`)
- `--config FILE`: use an explicit config file instead of searching upward
- `-o KEY=VALUE` / `--option KEY=VALUE`: override a setting (repeatable)
- `--no-ignore`: ignore `.gitignore`, `.prettytwigignore`, and default
  excludes
- `--stdin-filepath PATH`: virtual path for stdin (`-`) so config overrides
  and HTML vs non-HTML template detection apply accurately

Exit codes:
- `0`: clean (no formatting changes needed and no `error`-severity lint
  diagnostics)
- `1`: `check` or `diff` found formatting changes, or `error`-severity
  lint diagnostics were reported
- `2`: I/O error, Twig syntax error, verification error, or invalid config

## 8. CI, Pre-Commit, Editor, and Python Integration

### GitHub Actions

```yaml
jobs:
  twig-format:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install "prettytwig>=1.1.0,<2"
      - run: prettytwig check templates/
      # Optional separate lint step if lint_raw_html is not enabled in check:
      # - run: prettytwig lint templates/
```

### pre-commit (`.pre-commit-config.yaml`)

```yaml
repos:
  - repo: local
    hooks:
      - id: prettytwig
        name: prettytwig
        entry: prettytwig format
        language: system
        files: \.twig$
```

Use `entry: prettytwig check` for a read-only CI/hook check.

### Editor format-on-save (stdin)

Configure your editor's external formatter command to pipe buffer contents
through stdin with the buffer path:

```bash
prettytwig --stdin-filepath "$FILE_PATH" -
```

### Python API

```python
from prettytwig import Settings, format_details, format_source, lint_source

formatted = format_source(source, Settings.from_preset("symfony"))
result = format_details(source, Settings().with_values({"lint_raw_html": "error"}))
diagnostics = lint_source(source)  # also honors {# prettytwig-no-raw-html #}
for diag in diagnostics:
    print(diag.severity, diag.format("template.html.twig"))
```

## 9. Troubleshooting

- **Syntax error (exit 2) on a custom framework tag:** Check the tag name
  in stderr and add it to `custom_block_tags` or `custom_inline_tags` in
  `.prettytwig.toml`.
- **Legacy file with deliberately broken Twig syntax:** Prefer fixing the
  template or excluding it in `.prettytwigignore`. If partial formatting is
  needed, set `syntax_errors = "format_around"` (scoped to that file via
  `[[overrides]]`) so unparseable lines stay verbatim while the rest of the
  file formats safely.
- **Unexpected formatting or lint behavior on one file:** Run
  `prettytwig config path/to/file.html.twig` to see which config file and
  effective settings resolved for that exact path.
- **`prettytwig lint` flags every file when you only want one folder:** Add
  an `[[overrides]]` block (or `lint_raw_html = "off"` at top level). When
  `lint_raw_html` is absent from config entirely, `prettytwig lint`
  defaults to `"error"` across all targeted files.

## 10. Agent Verification Checklist

Before concluding an integration task in a downstream repository:

- [ ] `.prettytwig.toml` (or `pyproject.toml`) is committed and validated
      with `prettytwig config <sample-template>`.
- [ ] All custom Twig tags (if any) are declared and no valid templates
      exit with status `2`.
- [ ] `prettytwig check <templates>` exits `0` cleanly.
- [ ] If raw-HTML linting is used, `prettytwig lint <templates>` flags
      intended folders and `{# prettytwig-no-raw-html #}` templates while
      leaving excluded/allowed paths clean.
- [ ] CI and/or pre-commit runs `prettytwig check` (and `lint` if
      applicable) so regressions are caught automatically.
