from __future__ import annotations

from pathlib import Path

import pytest

from prettytwig import SettingsError, config, settings_for


def test_config_precedence_overrides_extend_and_editorconfig(tmp_path: Path) -> None:
    config.clear_caches()
    (tmp_path / ".editorconfig").write_text(
        "root = true\n[*.twig]\nindent_size = 2\nmax_line_length = 90\n",
        encoding="utf-8",
    )
    (tmp_path / "base.toml").write_text(
        'preset = "symfony"\nmax_line_length = 100\n',
        encoding="utf-8",
    )
    (tmp_path / ".prettytwig.toml").write_text(
        'extend = "base.toml"\n'
        "space_around_filter = true\n"
        "\n"
        "[[overrides]]\n"
        'files = ["emails/**/*.twig"]\n'
        'html_formatting = "preserve"\n',
        encoding="utf-8",
    )
    normal = tmp_path / "templates" / "page.html.twig"
    normal.parent.mkdir(parents=True)
    normal.write_text("", encoding="utf-8")

    email = tmp_path / "emails" / "welcome.html.twig"
    email.parent.mkdir(parents=True)
    email.write_text("", encoding="utf-8")

    s_normal = settings_for(normal)
    assert s_normal.preset == "symfony"
    assert s_normal.indent_size == 2  # from .editorconfig (not managed by symfony preset)
    assert s_normal.max_line_length == 100  # base.toml beats .editorconfig
    assert s_normal.space_around_filter is True  # .prettytwig.toml beats base.toml
    assert s_normal.html_formatting == "format"

    s_email = settings_for(email)
    assert s_email.html_formatting == "preserve"

    s_cli = settings_for(email, {"html_formatting": "format"}, preset="drupal")
    assert s_cli.preset == "drupal"
    assert s_cli.indent_size == 2
    assert s_cli.html_formatting == "format"


def test_pyproject_toml_and_extend_cycle(tmp_path: Path) -> None:
    config.clear_caches()
    (tmp_path / "pyproject.toml").write_text(
        "[tool.prettytwig]\nindent_size = 2\n",
        encoding="utf-8",
    )
    f = tmp_path / "a.twig"
    f.write_text("", encoding="utf-8")
    assert settings_for(f).indent_size == 2

    sub = tmp_path / "cyc"
    sub.mkdir()
    (sub / "a.toml").write_text('extend = "b.toml"\n', encoding="utf-8")
    (sub / "b.toml").write_text('extend = "a.toml"\n', encoding="utf-8")
    with pytest.raises(SettingsError, match="cycle"):
        settings_for(sub / "x.twig", config_file=sub / "a.toml")


def test_glob_match_character_class_exclamation() -> None:
    assert config.glob_match("[a!b]", "a") is True
    assert config.glob_match("[a!b]", "!") is True
    assert config.glob_match("[a!b]", "z") is False
    assert config.glob_match("[!a]", "b") is True
    assert config.glob_match("[!a]", "a") is False
