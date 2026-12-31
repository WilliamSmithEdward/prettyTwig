from __future__ import annotations

import io
from pathlib import Path

import pytest

from prettytwig.cli import main


def test_cli_format_check_diff_stdout_config_init(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    f = tmp_path / "card.html.twig"
    f.write_text("<div><h1>{{title|upper}}</h1></div>\n", encoding="utf-8", newline="\n")

    # check -> exit 1
    assert main(["check", str(f)]) == 1
    assert "would format" in capsys.readouterr().out

    # diff -> exit 1 with unified diff
    assert main(["diff", str(f)]) == 1
    diff_out = capsys.readouterr().out
    assert "-<div><h1>{{title|upper}}</h1></div>" in diff_out
    assert "+    <h1>{{ title | upper }}</h1>" in diff_out

    # stdout single file -> exit 0
    assert main([str(f)]) == 0
    assert "    <h1>{{ title | upper }}</h1>\n" in capsys.readouterr().out

    # format -> exit 0, rewrites in place
    assert main(["format", str(f)]) == 0
    assert "formatted" in capsys.readouterr().out
    assert main(["check", str(f)]) == 0

    # init -> writes .prettytwig.toml
    assert main(["init", str(tmp_path), "--preset", "symfony"]) == 0
    cfg = tmp_path / ".prettytwig.toml"
    assert cfg.is_file()
    assert 'preset = "symfony"' in cfg.read_text(encoding="utf-8")
    assert main(["init", str(tmp_path)]) == 2  # already exists without --force

    # config -> prints effective settings
    assert main(["config", str(f)]) == 0
    cfg_out = capsys.readouterr().out
    assert 'preset = "symfony"' in cfg_out


def test_cli_stdin_and_error_exit_codes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("Hello {{name|trim}}\n"))
    assert main(["--stdin-filepath", str(tmp_path / "mail.txt.twig"), "-"]) == 0
    assert capsys.readouterr().out == "Hello {{ name | trim }}\n"

    bad = tmp_path / "broken.html.twig"
    bad.write_text("{% if unclosed %}<p>hi</p>\n", encoding="utf-8")
    assert main(["format", str(bad)]) == 2
    assert "syntax error" in capsys.readouterr().err

    assert main(["format", str(tmp_path / "missing.twig")]) == 2
    assert main(["-o", "bogus_opt=1", str(bad)]) == 2

    # Stdin respects lint, check, and diff modes.
    monkeypatch.setattr("sys.stdin", io.StringIO("<div>hi</div>\n"))
    assert main(["lint", "-"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "[raw-html]" in captured.err

    monkeypatch.setattr("sys.stdin", io.StringIO("{{a|b}}\n"))
    assert main(["check", "-"]) == 1
    assert "would format" in capsys.readouterr().out

    monkeypatch.setattr("sys.stdin", io.StringIO("{{ a | b }}\n"))
    assert main(["check", "-"]) == 0
    assert capsys.readouterr().out == ""

    monkeypatch.setattr("sys.stdin", io.StringIO("{{a|b}}\n"))
    assert main(["diff", "-"]) == 1
    diff_out = capsys.readouterr().out
    assert "-{{a|b}}" in diff_out
    assert "+{{ a | b }}" in diff_out
