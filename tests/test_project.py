from __future__ import annotations

from pathlib import Path

from prettytwig.project import clear_caches, composer_targets, parse_twig_constraint, twig_version_for


def test_parse_twig_constraint() -> None:
    assert parse_twig_constraint("^3.15") == 3.15
    assert parse_twig_constraint("^2.15 || ^3.0") == 2.15
    assert parse_twig_constraint("^3.2 || ^3.15") == 3.2
    assert parse_twig_constraint(">=3.8 <4.0") == 3.8
    assert parse_twig_constraint("*") is None


def test_composer_version_and_targets(tmp_path: Path) -> None:
    clear_caches()
    tpl = tmp_path / "templates"
    tpl.mkdir()
    comp = tmp_path / "composer.json"
    comp.write_text('{"require": {"twig/twig": "^3.12"}}', encoding="utf-8")
    f = tpl / "home.html.twig"
    f.write_text("<p>Hi</p>\n", encoding="utf-8")

    assert twig_version_for(f) == 3.12
    assert composer_targets(comp) == [tpl.resolve()]
