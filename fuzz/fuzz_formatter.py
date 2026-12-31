"""Coverage-guided fuzzing of the parser and the formatter on arbitrary text.

  format    format_source() with the default settings returns, or refuses
            the input with TwigSyntaxError or FormattingError, never fails
            any other way, and its output formats to itself again. The input
            bytes are the source, as UTF-8.
  settings  The same, under the settings variant the first input byte picks;
            the rest is the source.

    python fuzz/fuzz_formatter.py <target> [libFuzzer options] [corpus dirs]
    python fuzz/fuzz_formatter.py format -max_total_time=60 tests/fuzz_corpus/twig

The .github/workflows/fuzz.yml workflow runs each target from
tests/fuzz_corpus/twig. A finding becomes a seed there, which
tests/test_fuzz_corpus.py replays on every CI run.
"""

import sys

import atheris

with atheris.instrument_imports():
    from prettytwig import FormattingError, Settings, TwigSyntaxError, format_details

VARIANTS = [
    Settings(),
    Settings.from_preset("symfony"),
    Settings.from_preset("drupal"),
    Settings.from_preset("craft"),
    Settings.from_preset("timber"),
    Settings.from_preset("shopware"),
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
            "space_inside_delimiters": False,
            "trailing_commas": "preserve",
            "align_hash_values": True,
            "initializer_break_threshold": 0,
            "max_line_length": 50,
            "lint_raw_html": "warn",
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


def check(text, settings):
    try:
        output = format_details(text, settings).text
    except (TwigSyntaxError, FormattingError):
        return
    if format_details(output, settings).text != output:
        raise AssertionError("formatting the output changes it again")


def fuzz_format(data):
    check(data.decode("utf-8", errors="replace"), VARIANTS[0])


def fuzz_settings(data):
    if not data:
        return
    check(data[1:].decode("utf-8", errors="replace"), VARIANTS[data[0] % len(VARIANTS)])


TARGETS = {"format": fuzz_format, "settings": fuzz_settings}


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in TARGETS:
        sys.exit(f"usage: fuzz_formatter.py <{'|'.join(TARGETS)}> [libFuzzer options]")
    atheris.Setup([sys.argv[0], *sys.argv[2:]], TARGETS[sys.argv[1]])
    atheris.Fuzz()


if __name__ == "__main__":
    main()
