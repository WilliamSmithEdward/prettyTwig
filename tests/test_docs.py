from __future__ import annotations

import dataclasses
import re
from pathlib import Path

from prettytwig import format_source
from prettytwig.settings import PRESETS, Settings

ROOT = Path(__file__).resolve().parent.parent


def test_every_setting_documented_in_design() -> None:
    design = (ROOT / "DESIGN.md").read_text(encoding="utf-8")
    for field in dataclasses.fields(Settings):
        assert f"`{field.name}`" in design, f"setting {field.name!r} missing from DESIGN.md"


def test_every_preset_documented_in_design() -> None:
    design = (ROOT / "DESIGN.md").read_text(encoding="utf-8")
    for name in PRESETS:
        assert f"`{name}`" in design, f"preset {name!r} missing from DESIGN.md"


def test_readme_before_after_example_matches_actual_output() -> None:
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    blocks = re.findall(r"```twig\n(.*?)```", readme, re.DOTALL)
    assert len(blocks) >= 2
    before, after = blocks[0], blocks[1]
    assert format_source(before) == after
    assert format_source(after) == after
