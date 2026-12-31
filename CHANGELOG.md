# Changelog

Each release's section becomes the body of its GitHub release.

## [1.1.0] - 2026-12-30

- Added per-template opt-in raw-HTML lint directives:
  `{# prettytwig-no-raw-html #}` (and alias `{# prettytwig-no-raw-html-file #}`)
  for whole-file enforcement and `{# prettytwig-no-raw-html-start #}` ...
  `{# prettytwig-no-raw-html-end #}` for region enforcement, each defaulting
  to `"error"` and accepting optional `: warn` or `: error`. Active across
  `format`, `check`, `diff`, `lint`, stdin, and the Python API even when
  `lint_raw_html = "off"` in config, while honoring `lint_raw_html_allow`
  and `{# prettytwig-allow-raw-html* #}` suppressions.
- Added `severity` (`"warn"` or `"error"`) to `LintDiagnostic`.
- Added `AgentImplementation.md`, a drop-in adoption guide for AI coding
  agents integrating `prettytwig` into downstream Twig repositories.

## [1.0.1] - 2026-12-30

- `prettytwig lint` now respects per-folder `[[overrides]]` and explicit
  `lint_raw_html` settings in `.prettytwig.toml` / `pyproject.toml` (and
  `-o lint_raw_html=...` on the CLI) when linting a parent directory or
  stdin, defaulting `"off"` to `"error"` only when `lint_raw_html` is not
  configured anywhere.

## [1.0.0] - 2026-12-30

The first release: an opinionated, fully configurable formatter for Twig
templates, written in pure Python with zero third-party runtime dependencies
and no PHP or Node.js runtime requirement.

- Prettier-style whole-file AST reprinter for Twig 1/2/3 and template-aware
  HTML: 4-space indentation, 120-column line width, tight vertical layout
  (`max_blank_lines = 0`, configurable), spaced filter pipes, method-chain
  breaking, multi-entry hash breaking, one-per-line HTML attribute wrapping
  with closing `>` on its own line, safe CSS inline whitespace sensitivity
  without split closing tags, HTML5 void tags, and double HTML attribute
  quotes.
- Optional raw-HTML lint (`lint_raw_html = "warn" | "error"` and
  `prettytwig lint`) with selective suppression via
  `{# prettytwig-allow-raw-html #}`,
  `{# prettytwig-allow-raw-html-start #}` ...
  `{# prettytwig-allow-raw-html-end #}`,
  `{# prettytwig-allow-raw-html-file #}`, `lint_raw_html_allow`, and
  per-glob `[[overrides]]`.
- Automatic Twig-only formatting for non-HTML templates (`.txt.twig`,
  `.xml.twig`, `.js.twig`, `.css.twig`, `.json.twig`, `.md.twig`,
  `.svg.twig`, `.yaml.twig`, `.yml.twig`) and optional
  `html_formatting = "preserve"` mode.
- Configurable on/off/preserve rules with built-in presets for `default`,
  `symfony`, `drupal`, `craft`, `timber`, and `shopware`, built-in framework
  tag support (`trans`, `cache`, `nav`, `switch`, `css`, `js`, `sw_extends`,
  UX `<twig:...>` components), configurable `custom_block_tags` and
  `custom_inline_tags`, per-glob `[[overrides]]`, `extend`, and
  `.editorconfig` support.
- Checked syntax rewrites with independent verification in `verify.py`:
  single/double Twig quotes, lowercase keywords/operators/literals, obvious
  or redundant parenthesis removal, `endblock` name normalization, hash key
  quoting/unquoting, trailing commas, HTML void tag style, and HTML attribute
  quotes.
- `syntax_errors = "format_around"` formats around isolated syntax-error
  lines without modifying unparseable lines.
- CLI (`prettytwig format`, `check`, `diff`, `lint`, `config`, `init`, stdin
  `-`, and `composer.json` template discovery), framework/generated ignore
  defaults, `.gitignore` and `.prettytwigignore` handling,
  `{# prettytwig-ignore #}` directives, atomic temporary-file writes, and
  full canonical AST + comment/HTML verification before every write.
