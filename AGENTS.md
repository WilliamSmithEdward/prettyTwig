# Notes for coding agents

prettytwig is a Prettier-style Twig formatter in Python: a pure-Python
zero-dependency unified Twig 1/2/3 and template-aware HTML parser parses each
template and the formatter reprints it in one layout, with every rule
configurable on/off/preserve, presets for major Twig ecosystems, and
automatic Twig-only fallback for non-HTML templates. Read `DESIGN.md` first;
it holds every agreed default and the setting behind it.

The pipeline, in `formatter.py`: `parsing.py` lexes and parses Twig and
template-aware HTML into a concrete syntax tree; `syntax.py` provides the
mutable `Node` model, comment trivia, and verbatim markers; `rewrites.py`
makes the configured token-changing rewrites; `printer/` turns nodes into a
layout document (`core.py` dispatch, comments, spacing, and lists;
`expressions.py`, `tags.py`, and `html.py` the handlers); `doc.py` fits the
document to the width; `verify.py` reparses the output and compares canonical
trees, comment words, HTML text words, and attribute values. Non-HTML Twig
templates (`.txt.twig`, `.xml.twig`, `.js.twig`, `.css.twig`, `.json.twig`,
`.md.twig`, etc.) or `html_formatting = "preserve"` format Twig tags and
expressions while leaving host text verbatim. With
`syntax_errors = "format_around"`, `isolate.py` finds the fewest lines whose
removal lets the file parse and hides them behind Twig placeholder comments.
`settings.py`, `config.py`, `project.py`, `ignore.py`, and `cli.py` are the
settings, presets, overrides, discovery, and CLI.

## Commands

```bash
pip install -e .[dev]
ruff check src tests fuzz
mypy
python -m pytest
```

## Rules of the road

- A file that does not parse is never rewritten. Do not weaken
  `parsing.parse` to make a test pass.
- The verifier is the safety net: never loosen `verify.canonical` to make
  output pass. A new rewrite gets its own canonical form there, written
  separately from the rewrite, so a bug in one cannot hide in the other.
- Every token and comment goes through the printer so nothing can be dropped
  silently; dropping a token or comment fails verification.
- The defaults in `DESIGN.md` are the owner's choices. Change one only when
  asked, and update `DESIGN.md` in the same change.
- The package imports the Python standard library only, nothing else. Other
  packages are for development.
- Keep text in files plain ASCII, apart from test data that is about
  non-ASCII text.

<!-- repo-standards:begin. Copied from WilliamSmithEdward/repo-standards, templates/agents/AGENTS-block.md. Change it there; the weekly rescan fails a copy that differs. -->
## Releases, CI and security

These rules are the same in every WilliamSmithEdward repository.

- **How a release happens here:** pushing a `vX.Y.Z` tag runs Publish, which uploads to PyPI and creates the GitHub release with its security and malware reports.
- **Starting a workflow by hand never releases anything.** Publish and every
  release report are dry runs when started with `gh workflow run` or the Run
  workflow button. They build, scan and assemble the release files exactly
  as a release would, and upload them as the `release-preview` artifact
  instead. Run one after changing anything on the release path:
  `gh workflow run <file> --ref main`, then
  `gh run download <run-id> -n release-preview`.
- **Do not create, publish, edit or delete a release or a `v*` tag** unless
  the owner asks for it. A `v*` tag cannot be moved or deleted once pushed.
- **Every change to `main` goes through a pull request** that passes CI
  passed, Security passed and Malware scan passed. No one can push to `main`
  directly or skip the checks, admins included. Push a branch, open a pull
  request, and let it merge itself: `gh pr merge --auto --squash <number>`.
- **Pins.** Actions by full commit SHA with the version as a comment. Images
  by digest, in `.github/security/<tool>/Dockerfile`. Python tools from the
  hash-locked `.github/requirements/<purpose>.txt`, compiled from the `.in`
  beside it with
  `uv pip compile <purpose>.in --universal --generate-hashes --python-version 3.12 -o <purpose>.txt`.
  Runners are named releases, never `-latest`.
- **Updates merge themselves.** Dependabot and the Update YARA rules workflow
  open pull requests that merge once the three checks pass, except a
  third-party major version, which waits for the owner. Leave them alone
  unless asked.
- **A scanner finding is fixed or accepted with a written reason** in the
  repository's accepted list. Never silence a scanner without one.
<!-- repo-standards:end -->
