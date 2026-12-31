"""Replays every fuzz seed through the properties fuzz/fuzz_formatter.py checks."""

from pathlib import Path

import pytest

from prettytwig import FormattingError, Settings, TwigSyntaxError, format_source

CORPUS = Path(__file__).parent / "fuzz_corpus" / "twig"
SEEDS = sorted(CORPUS.iterdir())
VARIANTS = [
    Settings(),
    Settings.from_preset("symfony"),
    Settings.from_preset("drupal"),
    Settings.from_preset("craft"),
    Settings.from_preset("timber"),
    Settings().with_values(
        {
            "max_line_length": 40,
            "argument_wrap": "fill",
            "parentheses": "remove_redundant",
            "quote_style": "double",
            "hash_key_quotes": "unquote",
            "endblock_name": "remove",
            "trailing_commas": "add",
            "align_hash_values": True,
            "align_assignments": True,
            "html_attribute_wrap": "fill",
            "html_bracket_same_line": True,
            "html_void_style": "xhtml",
        }
    ),
    Settings().with_values(
        {
            "html_formatting": "preserve",
            "multiline_tag_closing": "own_line",
            "filter_chain_break_threshold": 2,
            "chain_break_threshold": 0,
        }
    ),
]


def test_corpus_is_not_empty() -> None:
    assert SEEDS


@pytest.mark.parametrize("variant", range(len(VARIANTS)))
@pytest.mark.parametrize("seed", SEEDS, ids=lambda path: path.name)
def test_seed_formats_stably(seed: Path, variant: int) -> None:
    text = seed.read_bytes().decode("utf-8", errors="replace")
    settings = VARIANTS[variant]
    try:
        output = format_source(text, settings)
    except (TwigSyntaxError, FormattingError):
        return
    assert format_source(output, settings) == output
