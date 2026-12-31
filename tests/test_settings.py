from __future__ import annotations

import pytest

from prettytwig import Settings, SettingsError


def test_unknown_setting_suggests_close_match() -> None:
    with pytest.raises(SettingsError, match="did you mean 'max_line_length'"):
        Settings().with_values({"max_line_len": 100})


def test_unknown_preset_suggests_close_match() -> None:
    with pytest.raises(SettingsError, match="did you mean 'symfony'"):
        Settings.from_preset("symfny")


def test_invalid_values_rejected() -> None:
    with pytest.raises(SettingsError):
        Settings().with_values({"indent_size": 0})
    with pytest.raises(SettingsError):
        Settings().with_values({"indent_size": -2})
    with pytest.raises(SettingsError):
        Settings().with_values({"indent_size": True})
    with pytest.raises(SettingsError):
        Settings().with_values({"space_around_filter": "maybe"})
    with pytest.raises(SettingsError):
        Settings().with_values({"html_void_style": "bogus"})
    with pytest.raises(SettingsError):
        Settings().with_values({"twig_version": "not-a-ver"})
    with pytest.raises(SettingsError):
        Settings().with_values({"custom_block_tags": ["bad_format"]})
    with pytest.raises(SettingsError):
        Settings().with_values({"custom_block_tags": ["123bad:end123"]})
    with pytest.raises(SettingsError):
        Settings().with_values({"custom_inline_tags": ["not valid"]})


def test_custom_block_tags_and_hyphenated_names() -> None:
    s = Settings().with_values(
        {
            "max-line-length": 100,
            "custom_block_tags": "box:endbox; choice:alt1,alt2:endchoice",
            "custom_inline_tags": "mytag, othertag",
        }
    )
    assert s.max_line_length == 100
    specs = s.parsed_custom_block_tags
    assert len(specs) == 2
    assert specs[0].open_tag == "box" and specs[0].end_tag == "endbox"
    assert specs[1].mid_tags == ("alt1", "alt2")
    assert s.custom_inline_tags == ("mytag", "othertag")
