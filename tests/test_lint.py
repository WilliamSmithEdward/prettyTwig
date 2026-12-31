from __future__ import annotations

import io
from pathlib import Path

import pytest

from prettytwig import Settings, format_details, lint_source
from prettytwig.cli import main


def test_raw_html_lint_off_by_default() -> None:
    src = "<div><p>{{ title }}</p></div>\n"
    assert lint_source(src) == ()
    assert format_details(src).diagnostics == ()


def test_raw_html_lint_flags_all_html_constructs() -> None:
    src = (
        "<!DOCTYPE html>\n"
        "<!-- note -->\n"
        "<div>\n"
        "    <p>{{ title }}</p>\n"
        "    <br>\n"
        "</div>\n"
    )
    cfg = Settings().with_values({"lint_raw_html": "error"})
    diags = lint_source(src, cfg)
    tags = [d.tag for d in diags]
    assert tags == ["doctype", "comment", "div", "p", "br"]
    assert all(d.rule == "raw-html" for d in diags)
    assert diags[0].line == 1
    assert diags[2].line == 3


def test_raw_html_lint_selective_suppressions() -> None:
    src = (
        "{# prettytwig-allow-raw-html #}\n"
        "<div class=\"ok\"><span>allowed subtree</span></div>\n"
        "{# prettytwig-allow-raw-html: div, br #}\n"
        "<div><br><em>flagged</em></div>\n"
        "{# prettytwig-allow-raw-html-start #}\n"
        "<section><p>region ok</p></section>\n"
        "{# prettytwig-allow-raw-html-end #}\n"
        "{# prettytwig-allow-raw-html-start: span #}\n"
        "<span>ok</span><b>flagged2</b>\n"
        "{# prettytwig-allow-raw-html-end #}\n"
        "<hr>\n"
    )
    cfg = Settings().with_values({"lint_raw_html": "error"})
    diags = lint_source(src, cfg)
    assert [d.tag for d in diags] == ["em", "b", "hr"]


def test_raw_html_lint_file_suppression_and_allowlist() -> None:
    src = (
        "{# prettytwig-allow-raw-html-file #}\n"
        "<div><p>all allowed</p></div>\n"
    )
    cfg = Settings().with_values({"lint_raw_html": "error"})
    assert lint_source(src, cfg) == ()

    filtered_file = (
        "{# prettytwig-allow-raw-html-file: twig:*, br #}\n"
        "<twig:Alert>Hi<br><span>nope</span></twig:Alert>\n"
    )
    assert [d.tag for d in lint_source(filtered_file, cfg)] == ["span"]

    allow_cfg = Settings().with_values({"lint_raw_html": "error", "lint_raw_html_allow": ["twig:*", "br"]})
    plain = "<twig:Alert>Hi<br><span>nope</span></twig:Alert>\n"
    assert [d.tag for d in lint_source(plain, allow_cfg)] == ["span"]


def test_raw_html_lint_works_in_non_html_and_preserve_mode() -> None:
    src = "Hello {{ name }}\n<br>\n"
    cfg = Settings().with_values({"lint_raw_html": "warn", "html_formatting": "preserve"})
    res = format_details(src, cfg, is_html=False)
    assert res.text == src
    assert [d.tag for d in res.diagnostics] == ["br"]


def test_raw_html_lint_cli_and_overrides(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    (tmp_path / ".prettytwig.toml").write_text(
        'lint_raw_html = "error"\n'
        'lint_raw_html_allow = ["twig:*"]\n'
        "\n"
        "[[overrides]]\n"
        'files = ["allowed/**/*.twig"]\n'
        'lint_raw_html = "off"\n',
        encoding="utf-8",
    )
    bad = tmp_path / "card.html.twig"
    bad.write_text("<twig:Card><div>{{ title }}</div></twig:Card>\n", encoding="utf-8", newline="\n")

    ok_dir = tmp_path / "allowed"
    ok_dir.mkdir()
    ok = ok_dir / "legacy.html.twig"
    ok.write_text("<div>{{ title }}</div>\n", encoding="utf-8", newline="\n")

    # `lint` flags only <div> in card.html.twig, and respects `lint_raw_html = "off"` override on allowed/
    assert main(["lint", str(bad)]) == 1
    err = capsys.readouterr().err
    assert "[raw-html]" in err
    assert "'<div>'" in err
    assert "twig:Card" not in err

    assert main(["lint", str(ok)]) == 0
    assert capsys.readouterr().err == ""

    assert main(["lint", str(tmp_path)]) == 1
    tree_err = capsys.readouterr().err
    assert "card.html.twig" in tree_err
    assert "legacy.html.twig" not in tree_err

    # Explicit CLI override still forces lint on an excluded folder.
    assert main(["lint", "-o", "lint_raw_html=error", str(ok)]) == 1
    assert "legacy.html.twig" in capsys.readouterr().err

    # `check` also exits 1 under lint_raw_html = "error" even when formatting is clean
    assert main(["format", str(bad)]) == 1
    capsys.readouterr()
    assert main(["check", str(bad)]) == 1
    capsys.readouterr()

    # Overridden file passes cleanly with warn/off
    assert main(["check", str(ok)]) == 0

    # `warn` mode reports diagnostics but returns 0 when formatting is clean
    assert main(["check", "-o", "lint_raw_html=warn", str(bad)]) == 0
    assert "[raw-html]" in capsys.readouterr().err


def test_raw_html_lint_opt_in_specific_folders(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / ".prettytwig.toml").write_text(
        'preset = "default"\n'
        "\n"
        "[[overrides]]\n"
        'files = ["emails/**", "components/**"]\n'
        'exclude_files = ["components/legacy/**"]\n'
        'lint_raw_html = "error"\n',
        encoding="utf-8",
    )
    emails = tmp_path / "emails"
    components = tmp_path / "components"
    legacy = components / "legacy"
    pages = tmp_path / "pages"
    for d in (emails, components, legacy, pages):
        d.mkdir(parents=True)

    (emails / "welcome.html.twig").write_text("<div>email</div>\n", encoding="utf-8", newline="\n")
    (components / "btn.html.twig").write_text("<button>ok</button>\n", encoding="utf-8", newline="\n")
    (legacy / "old.html.twig").write_text("<div>legacy</div>\n", encoding="utf-8", newline="\n")
    (pages / "home.html.twig").write_text("<div>page</div>\n", encoding="utf-8", newline="\n")

    # Linting the whole tree flags ONLY emails/ and non-legacy components/.
    assert main(["lint", str(tmp_path)]) == 1
    err = capsys.readouterr().err
    assert "welcome.html.twig" in err
    assert "btn.html.twig" in err
    assert "old.html.twig" not in err
    assert "home.html.twig" not in err

    # Linting only pages/ or components/legacy/ passes cleanly.
    assert main(["lint", str(pages)]) == 0
    assert main(["lint", str(legacy)]) == 0
    assert capsys.readouterr().err == ""

    # Stdin with --stdin-filepath honors the same folder overrides.
    monkeypatch.setattr("sys.stdin", io.StringIO("<div>hi</div>\n"))
    assert main(["lint", "--stdin-filepath", str(pages / "about.html.twig"), "-"]) == 0
    assert capsys.readouterr().err == ""

    monkeypatch.setattr("sys.stdin", io.StringIO("<div>hi</div>\n"))
    assert main(["lint", "--stdin-filepath", str(emails / "reset.html.twig"), "-"]) == 1
    assert "[raw-html]" in capsys.readouterr().err

    # A config that never mentions lint_raw_html still defaults `prettytwig lint` to "error".
    no_lint_cfg = tmp_path / "other_project"
    no_lint_cfg.mkdir()
    (no_lint_cfg / ".prettytwig.toml").write_text('preset = "symfony"\n', encoding="utf-8")
    f = no_lint_cfg / "page.html.twig"
    f.write_text("<div>hi</div>\n", encoding="utf-8", newline="\n")
    assert main(["lint", str(no_lint_cfg)]) == 1
    assert "[raw-html]" in capsys.readouterr().err
    assert main(["lint", "-o", "lint_raw_html=off", str(no_lint_cfg)]) == 0
    assert capsys.readouterr().err == ""


def test_raw_html_lint_edge_cases() -> None:
    cfg = Settings().with_values({"lint_raw_html": "error"})

    # Trailing end-of-line suppression suppresses that line only.
    same_line = "<br> {# prettytwig-allow-raw-html #}\n<hr>\n"
    assert [d.tag for d in lint_source(same_line, cfg)] == ["hr"]

    # Region end inside a nested element takes effect immediately.
    nested_end = (
        "{# prettytwig-allow-raw-html-start #}\n"
        "<div>\n"
        "{# prettytwig-allow-raw-html-end #}\n"
        "<span>bad</span>\n"
        "</div>\n"
    )
    assert [d.tag for d in lint_source(nested_end, cfg)] == ["span"]

    # File-wide suppression works inside a Twig block.
    in_block = "{% block content %}\n{# prettytwig-allow-raw-html-file #}\n<div>ok</div>\n{% endblock %}\n"
    assert lint_source(in_block, cfg) == ()

    # HTML-like strings inside <script> are NOT flagged when script is allowed.
    script_cfg = Settings().with_values({"lint_raw_html": "error", "lint_raw_html_allow": ["script"]})
    script_src = "<script>\nconst s = '<div class=\"x\"><br/></div>';\nconst v = {{ x }};\n</script>\n"
    assert lint_source(script_src, script_cfg) == ()

    # HTML comments containing Twig expressions report only `comment`, not inner tags.
    hc_src = "<!-- Rendered for {{ user.name }} with <b>bold</b> -->\n<div>hi</div>\n"
    assert [d.tag for d in lint_source(hc_src, cfg)] == ["comment", "div"]


def test_raw_html_lint_template_opt_in_whole_file_and_regions() -> None:
    # Whole-file opt-in works even with default Settings() (lint_raw_html="off").
    whole_err = "{# prettytwig-no-raw-html #}\n<div>{{ title }}</div>\n"
    diags = lint_source(whole_err)
    assert [(d.tag, d.severity) for d in diags] == [("div", "error")]
    assert [(d.tag, d.severity) for d in format_details(whole_err).diagnostics] == [("div", "error")]

    # Alias -file and case-insensitive : warn work cleanly.
    whole_warn = "{% block body %}\n{# PRETTYTWIG-NO-RAW-HTML-FILE: WARN #}\n<p>hi</p>\n{% endblock %}\n"
    assert [(d.tag, d.severity) for d in lint_source(whole_warn)] == [("p", "warn")]

    # Composes with lint_raw_html_allow and inline/file selective suppressions.
    composed = (
        "{# prettytwig-no-raw-html #}\n"
        "{# prettytwig-allow-raw-html-file: br #}\n"
        "<twig:Card><br>{# prettytwig-allow-raw-html #}<span>ok</span><em>bad</em></twig:Card>\n"
    )
    allow_cfg = Settings().with_values({"lint_raw_html_allow": ["twig:*"]})
    assert [(d.tag, d.severity) for d in lint_source(composed, allow_cfg)] == [("em", "error")]

    # Blanket allow-raw-html-file still suppresses everything.
    both_file = "{# prettytwig-no-raw-html #}\n{# prettytwig-allow-raw-html-file #}\n<div>ok</div>\n"
    assert lint_source(both_file) == ()

    # Works in non-HTML / preserve mode.
    non_html = "{# prettytwig-no-raw-html #}\nHello {{ name }}\n<br>\n"
    res = format_details(non_html, Settings().with_values({"html_formatting": "preserve"}), is_html=False)
    assert res.text == non_html
    assert [(d.tag, d.severity) for d in res.diagnostics] == [("br", "error")]

    # Does not weaken repo-level error config, and escalates warn -> error.
    warn_directive = "{# prettytwig-no-raw-html: warn #}\n<div>hi</div>\n"
    assert lint_source(warn_directive, Settings().with_values({"lint_raw_html": "error"}))[0].severity == "error"
    assert lint_source(whole_err, Settings().with_values({"lint_raw_html": "warn"}))[0].severity == "error"

    # Region opt-in nested inside an allowed outer HTML element, with inner allow-region & mixed severities.
    region_src = (
        "<div class=\"legacy-shell\">\n"
        "    {# prettytwig-no-raw-html-start #}\n"
        "    <section>\n"
        "        <p>bad1</p>\n"
        "        {# prettytwig-allow-raw-html-start #}\n"
        "        <b>allowed</b>\n"
        "        {# prettytwig-allow-raw-html-end #}\n"
        "        {# prettytwig-no-raw-html-end #}\n"
        "        <i>outside again</i>\n"
        "    </section>\n"
        "    {# prettytwig-no-raw-html-start: warn #}\n"
        "    <span>warn1</span>\n"
        "    {# prettytwig-no-raw-html-end #}\n"
        "</div>\n"
    )
    assert [(d.tag, d.severity) for d in lint_source(region_src)] == [
        ("section", "error"),
        ("p", "error"),
        ("span", "warn"),
    ]

    # Non-comment mentions or invalid directive syntax do not trigger false positives.
    literal_mention = (
        "<script>const k = 'prettytwig-no-raw-html';</script>\n"
        "<p>Mention prettytwig-no-raw-html in prose</p>\n"
        "{# prettytwig-no-raw-html: invalid #}\n"
        "{# prettytwig-no-raw-html-end: warn #}\n"
        "<div>ok</div>\n"
    )
    assert lint_source(literal_mention) == ()
    assert format_details(literal_mention).diagnostics == ()

    # Directives are never wrapped across lines by comment_wrap even at narrow widths.
    narrow_src = (
        "{# prettytwig-no-raw-html-start: warn #}\n"
        "{# prettytwig-allow-raw-html: div, span, strong #}\n"
        "<div><span>ok</span><em>warn</em></div>\n"
        "{# prettytwig-no-raw-html-end #}\n"
    )
    narrow_res = format_details(narrow_src, Settings().with_values({"max_line_length": 25}))
    assert "{# prettytwig-no-raw-html-start: warn #}" in narrow_res.text
    assert "{# prettytwig-allow-raw-html: div, span, strong #}" in narrow_res.text
    assert [(d.tag, d.severity) for d in narrow_res.diagnostics] == [("em", "warn")]


def test_raw_html_lint_template_opt_in_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / ".prettytwig.toml").write_text(
        'preset = "default"\n'
        'lint_raw_html_allow = ["twig:*"]\n'
        "\n"
        "[[overrides]]\n"
        'files = ["emails/**"]\n'
        'lint_raw_html = "error"\n',
        encoding="utf-8",
    )
    emails = tmp_path / "emails"
    pages = tmp_path / "pages"
    emails.mkdir()
    pages.mkdir()

    (emails / "mail.html.twig").write_text("<twig:Mail>ok</twig:Mail>\n", encoding="utf-8", newline="\n")
    legacy = pages / "legacy.html.twig"
    legacy.write_text("<div>legacy ok</div>\n", encoding="utf-8", newline="\n")

    strict = pages / "strict.html.twig"
    strict.write_text("{# prettytwig-no-raw-html #}\n<div>{{  title  }}</div>\n", encoding="utf-8", newline="\n")

    warn_only = pages / "warn_only.html.twig"
    warn_only.write_text("{# prettytwig-no-raw-html: warn #}\n<p>{{ title }}</p>\n", encoding="utf-8", newline="\n")

    # Tree-level `lint` flags strict.html.twig (error) and warn_only.html.twig (warn), ignores legacy.html.twig.
    assert main(["lint", str(tmp_path)]) == 1
    lint_err = capsys.readouterr().err
    assert "strict.html.twig" in lint_err
    assert "warn_only.html.twig" in lint_err
    assert "legacy.html.twig" not in lint_err

    # warn_only passes with exit 0 across lint, check, diff, and format while printing diagnostics.
    assert main(["lint", str(warn_only)]) == 0
    assert "[raw-html]" in capsys.readouterr().err
    assert main(["check", str(warn_only)]) == 0
    assert "[raw-html]" in capsys.readouterr().err
    assert main(["diff", str(warn_only)]) == 0
    assert "[raw-html]" in capsys.readouterr().err
    assert main(["format", str(warn_only)]) == 0
    assert "[raw-html]" in capsys.readouterr().err

    # `check` and `diff` fail on strict.html.twig; `format` rewrites it and still exits 1 for the raw-html error.
    assert main(["diff", str(strict)]) == 1
    capsys.readouterr()
    assert main(["format", str(strict)]) == 1
    assert "[raw-html]" in capsys.readouterr().err
    assert strict.read_text(encoding="utf-8") == "{# prettytwig-no-raw-html #}\n<div>{{ title }}</div>\n"
    assert main(["check", str(strict)]) == 1
    assert "[raw-html]" in capsys.readouterr().err

    # `legacy.html.twig` remains clean under `check` and `lint`.
    assert main(["check", str(legacy)]) == 0
    assert main(["lint", str(legacy)]) == 0
    assert capsys.readouterr().err == ""

    # Stdin with --stdin-filepath honors {# prettytwig-no-raw-html #} even in an excluded folder.
    monkeypatch.setattr("sys.stdin", io.StringIO("{# prettytwig-no-raw-html #}\n<div>hi</div>\n"))
    assert main(["lint", "--stdin-filepath", str(pages / "new.html.twig"), "-"]) == 1
    assert "[raw-html]" in capsys.readouterr().err

    monkeypatch.setattr("sys.stdin", io.StringIO("{# prettytwig-no-raw-html: warn #}\n<div>hi</div>\n"))
    assert main(["check", "--stdin-filepath", str(pages / "new.html.twig"), "-"]) == 0
    assert "[raw-html]" in capsys.readouterr().err

