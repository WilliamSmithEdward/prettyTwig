# Security policy

## Reporting a vulnerability

Report a vulnerability privately, not in a public issue or pull request:
[open a private report](https://github.com/WilliamSmithEdward/prettyTwig/security/advisories/new).
Only the maintainer sees it. Include the prettytwig version, the Python
version and the operating system, and the smallest Twig template or steps
that show it, with credentials and private data removed.

A confirmed vulnerability is fixed in a release on PyPI, and the advisory is
published with it, crediting you unless you ask otherwise.

## Supported versions

Only the latest release on PyPI receives security fixes. Older releases are
not maintained separately; update when a fix ships.

## Scope

prettytwig reads Twig templates that may come from anyone and, with `format`,
writes them back in place. It also reads the files around them: settings
files (`.prettytwig.toml`, `prettytwig.toml`, `pyproject.toml`,
`.editorconfig`), ignore files (`.gitignore`, `.prettytwigignore`), and
`composer.json` for Twig version and project discovery. The things to worry
about are an input file and a write. These count as vulnerabilities:

- a template, settings, ignore, or `composer.json` file that makes the
  formatter hang, run out of memory, or crash the interpreter;
- a write that touches any file other than the one being formatted, or
  leaves that file damaged when the write fails;
- output that changes what the template means and gets past the verifier.

prettytwig never renders or executes the templates it formats. It does not
invoke PHP, Twig, Composer, or Node.js, open a network connection, or run a
command. It has zero third-party runtime dependencies: parsing, formatting,
and verification run entirely in pure Python using the standard library.
Settings files are read with Python's `tomllib` and `composer.json` with
Python's `json`.

Before any file is written, the formatted text is parsed again and compared
with the input as canonical syntax trees, allowing only the rewrites the
settings ask for, while verifying that Twig comment words, HTML text words,
HTML attribute values, and verbatim regions are unchanged. A file that fails
the comparison, or that has a syntax error (under the default `skip_file`
mode), is reported and never rewritten. `format` writes each file to a
temporary file beside it and swaps it in, so a failed write leaves the
original as it was. A file nested too deeply to format fails cleanly rather
than exhausting the stack.

## How the code is checked

Three workflows check every pull request and every push to `main`, and
their gates decide whether a change can merge: **CI passed**,
**Security passed** and **Malware scan passed**. A gate passes only when
every job before it did, and any unexpected finding fails it, whatever its
severity. Security also runs weekly, so new queries and rules reach code
that has not changed, and Malware scan runs daily, so new signatures and
rules reach files that have not changed.

- **Code:** CodeQL with GitHub's security-extended queries, for Python and
  GitHub Actions, and Semgrep with the default, Python, security-audit,
  secrets and GitHub Actions rule sets. Both scan the package, the
  workflows that build and publish it, and the scripts in
  `scripts/security` that judge the scans. A `nosemgrep` comment cannot
  hide a finding. Results go to the repository's code scanning.
- **Workflows:** zizmor audits the GitHub Actions workflows; a finding fails
  Security.
- **Dependencies:** prettytwig has no third-party runtime dependencies; the
  tools the workflows install come from hash-locked files in
  `.github/requirements` (see Pinning and updates).
- **Malware:** ClamAV, with signatures freshclam fetches and verifies on
  every run, and YARA-X, with the YARA Forge rules pinned to a release and
  its SHA-256, scan every file the commit holds, the fuzz corpus included,
  and the wheel and sdist built from it with the hash-locked build tools,
  as a release builds them. YARA-X runs the full
  [YARA Forge](https://github.com/YARAHQ/yara-forge) rule collection. A
  scan error fails the report as a match does.
- **Fuzzing:** Atheris drives two targets in `fuzz/fuzz_formatter.py` with
  generated text, one with the default settings and one across presets and
  other settings combinations: the formatter must either return or refuse
  the input with `TwigSyntaxError` or `FormattingError`, never fail any
  other way, and must format its own output to itself. Both start from the
  seeds in `tests/fuzz_corpus/twig`.
  The Fuzz workflow runs on every change to main that touches the package,
  the fuzz target or the corpus, and daily. It does not run on pull
  requests, where its random search would fail for code the pull request
  did not touch; a finding becomes a regression test with its fix, a seed
  that `tests/test_fuzz_corpus.py` replays on every CI run, pull requests
  included.
- **OpenSSF Scorecard** rates the repository's security practices on every
  change to `main` and weekly, and the README badge shows the result.
  Its Code-Review and Contributors checks assume more than one
  maintainer, such as a second person approving every change, so a
  single-maintainer project cannot score full marks on them.

## Accepted findings

A finding is fixed, or accepted with a written reason in
[.github/security/accepted.toml](.github/security/accepted.toml) for
CodeQL and Semgrep, or
[.github/security/malware-accepted.toml](.github/security/malware-accepted.toml)
for ClamAV and YARA-X. An entry matches on the tool, the rule and the
file, and in accepted.toml also the text of the flagged line, so an edited
line needs another review, and an entry that no longer matches fails the
report. zizmor keeps its exceptions in `.github/zizmor.yml` or inline
beside the line they excuse, each with its reason.

The current entries:

- accepted.toml and malware-accepted.toml have none.
- zizmor's `self-repository` and `superfluous-actions` rules are turned
  off in `.github/zizmor.yml`, each with its reason and when it comes back.

## Pinning and updates

Everything the workflows run is pinned: actions to full commit SHAs,
runners to named OS releases, scanner images to digests, Python tools to
hash-locked lock files, the development tools to exact versions in
`pyproject.toml`, and the YARA-X engine and YARA Forge rules to a release
and its SHA-256. ClamAV's signatures change too often to pin, so freshclam
fetches and verifies them on every run.

Dependabot proposes security updates for GitHub Actions, the development
tools in `pyproject.toml`, and the hash-locked tools in
`.github/requirements` as soon as an advisory arrives, with a seven-day
cooldown configured for routine updates. The Update YARA rules workflow
proposes new YARA pins in `.github/security/yara.json` on the first
Tuesday of each month, and the Update images workflow proposes new ClamAV
and Semgrep images once they are a week old, a version rebuilt in place
included (GitHub refuses Dependabot's image updates). A minor or patch
update, and the YARA and image pull requests, merge themselves once CI,
Security and Malware scan pass; a third-party major version waits for
review.

## Releases

A pushed `v*.*.*` tag checks that the tag matches `__version__` in
`src/prettytwig/__init__.py`, runs the test suite, builds the sdist and
wheel, and runs Security and Malware scan on the tagged commit. Nothing is
published unless all of them pass. The distributions go to PyPI through
Trusted Publishing, so no upload token exists to leak. The GitHub release
carries the distributions, `prettytwig-<version>-security-report.md` and
`prettytwig-<version>-malware-report.md` beside the scan results they were
made from, and the provenance bundle. Started by hand, the Publish
workflow is always a dry run and publishes nothing.

### Verifying a download

Every file on PyPI carries PyPI's own provenance, which names this
repository's `publish.yml` as the publisher; the file's page on PyPI shows
it. Every release also carries a GitHub build provenance attestation,
which you can check against any copy of the file, from PyPI or from the
GitHub release:

```
pip download prettytwig --no-deps -d check
gh attestation verify check/<file> --owner WilliamSmithEdward
```

The output names the commit and workflow run that built the file. The
signed bundle is also attached to the GitHub release as
`prettytwig-<version>.sigstore.json`, so the check works without asking
GitHub for it: add `--bundle prettytwig-<version>.sigstore.json`.

## Repository settings

<!-- repo-standards:begin security-settings. Copied from WilliamSmithEdward/repo-standards, templates/security/settings-block.md. Change it there; the weekly rescan fails a copy that differs. -->
- `main` accepts changes only through a pull request that passes
  **CI passed**, **Security passed** and **Malware scan passed**. The
  ruleset has no bypass, for the owner either, and refuses force-pushes and
  deleting the branch.
- A `v*` release tag cannot be moved or deleted once pushed, except by a
  repository admin.
- A workflow that uses an action not pinned to a full commit SHA fails to
  run. Workflow tokens are read-only unless a job is granted more for
  itself.
- Secret scanning with push protection, Dependabot alerts and security
  updates, and private vulnerability reporting are on.
<!-- repo-standards:end -->
