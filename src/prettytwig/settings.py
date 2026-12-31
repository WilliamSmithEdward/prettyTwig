"""Every formatting setting, built-in presets, defaults, and validation.

DESIGN.md describes every setting and preset. ``Settings.with_values``
validates a mapping of setting names to values and raises ``SettingsError``
naming the first problem, with close-match suggestions for unknown names.
"""

from __future__ import annotations

import dataclasses
import difflib
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

DEFAULT_INCLUDE: tuple[str, ...] = ("*.twig",)
DEFAULT_EXCLUDE: tuple[str, ...] = (
    "vendor",
    "node_modules",
    "var/cache",
    "var/log",
    "storage/runtime",
    "storage/framework",
    "bootstrap/cache",
    "web/cpresources",
    "cache",
    "generated",
    "pub/static",
)

PRESETS: tuple[str, ...] = ("default", "symfony", "drupal", "craft", "timber", "shopware")

PRESET_OVERRIDES: dict[str, dict[str, object]] = {
    "default": {},
    "symfony": {
        "max_blank_lines": 1,
        "blank_lines_around_blocks": True,
        "continuation_tags": "new_line",
        "space_around_filter": False,
        "trailing_commas": "add",
    },
    "drupal": {
        "indent_size": 2,
        "max_line_length": 80,
        "max_blank_lines": 1,
        "continuation_tags": "new_line",
        "space_around_filter": False,
        "blank_lines_around_blocks": False,
    },
    "craft": {
        "max_blank_lines": 1,
        "blank_lines_around_blocks": True,
        "continuation_tags": "new_line",
        "space_around_filter": False,
        "trailing_commas": "add",
    },
    "timber": {
        "indent_style": "tab",
        "max_blank_lines": 1,
        "continuation_tags": "new_line",
        "space_around_filter": False,
        "space_inside_parens": True,
        "space_inside_brackets": True,
        "space_inside_hashes": True,
    },
    "shopware": {
        "max_blank_lines": 1,
        "blank_lines_around_blocks": True,
        "continuation_tags": "new_line",
        "space_around_filter": False,
    },
}

_PRESET_MANAGED_KEYS: frozenset[str] = frozenset(
    key for overrides in PRESET_OVERRIDES.values() for key in overrides
)

_TAG_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class SettingsError(ValueError):
    """Raised when a setting name, preset, or value is invalid."""


@dataclass(frozen=True)
class BlockTagSpec:
    """Custom Twig block tag specification: open tag, optional mid tags, end tag."""

    open_tag: str
    mid_tags: tuple[str, ...]
    end_tag: str


@dataclass(frozen=True)
class Settings:
    preset: str = "default"

    # Whitespace and files
    indent_style: str = "space"
    indent_size: int = 4
    max_line_length: int = 120
    end_of_line: str = "preserve"
    charset: str = "preserve"
    insert_final_newline: bool = True
    trim_trailing_whitespace: bool = True
    twig_version: str = "auto"

    # Delimiters, tags, and vertical rhythm
    space_inside_delimiters: bool = True
    continuation_tags: str = "new_line"
    blank_lines_around_blocks: bool = False
    max_blank_lines: int = 0
    multiline_tag_closing: str = "hug"
    endblock_name: str = "preserve"

    # Expressions, filters, and wrapping
    argument_wrap: str = "one_per_line"
    chain_break_threshold: int = 2
    filter_chain_break_threshold: int = 0
    binary_wrap: str = "before_operator"
    ternary_wrap: str = "before"
    initializer_break_threshold: int = 2
    simple_lists_inline: bool = True
    trailing_commas: str = "remove"

    # Twig spacing
    space_around_filter: bool = True
    space_around_concat: bool = True
    space_around_named_arg: bool = False
    space_around_range: bool = False
    space_inside_hashes: bool = False
    space_inside_parens: bool = False
    space_inside_brackets: bool = False
    space_after_colon: bool = True
    space_before_colon: bool = False

    # Alignment
    align_hash_values: bool = False
    align_assignments: bool = False

    # Syntax rewrites
    quote_style: str = "single"
    keyword_case: str = "lower"
    parentheses: str = "remove_obvious"
    hash_key_quotes: str = "preserve"

    # HTML formatting
    html_formatting: str = "format"
    html_attribute_wrap: str = "one_per_line"
    html_attribute_break_threshold: int = 0
    html_bracket_same_line: bool = False
    html_whitespace_sensitivity: str = "css"
    html_void_style: str = "html"
    html_quote_style: str = "double"

    # Comments
    comment_space: bool = True
    comment_wrap: bool = True

    # Linting
    lint_raw_html: str = "off"
    lint_raw_html_allow: tuple[str, ...] = ()

    # Custom tags, discovery, and safety
    custom_block_tags: tuple[str, ...] = ()
    custom_inline_tags: tuple[str, ...] = ()
    include: tuple[str, ...] = DEFAULT_INCLUDE
    exclude: tuple[str, ...] = DEFAULT_EXCLUDE
    extend_exclude: tuple[str, ...] = ()
    respect_gitignore: bool = True
    syntax_errors: str = "skip_file"

    @classmethod
    def from_preset(cls, name: str, source: str = "settings") -> Settings:
        preset_name = _validate_preset(name, source)
        return cls().apply_preset(preset_name, source)

    def apply_preset(self, name: str, source: str = "settings") -> Settings:
        preset_name = _validate_preset(name, source)
        defaults = Settings()
        changes: dict[str, object] = {key: getattr(defaults, key) for key in _PRESET_MANAGED_KEYS}
        changes["preset"] = preset_name
        changes.update(PRESET_OVERRIDES[preset_name])
        return dataclasses.replace(self, **changes)  # type: ignore[arg-type]

    def with_values(self, values: Mapping[str, object], source: str = "settings") -> Settings:
        current = self
        normalized = {name.replace("-", "_"): value for name, value in values.items()}
        if "preset" in normalized:
            current = current.apply_preset(str(normalized["preset"]), source)
        changes: dict[str, object] = {}
        for key, value in normalized.items():
            if key == "preset":
                continue
            if key not in _FIELDS:
                raise SettingsError(f"{source}: unknown setting {key!r}{_suggest(key, _FIELDS)}")
            changes[key] = _validate(key, value, source)
        return dataclasses.replace(current, **changes)  # type: ignore[arg-type]

    @property
    def width(self) -> int:
        return self.max_line_length if self.max_line_length > 0 else 1_000_000

    @property
    def indent_unit(self) -> str:
        return "\t" if self.indent_style == "tab" else " " * self.indent_size

    @property
    def all_excludes(self) -> tuple[str, ...]:
        return (*self.exclude, *self.extend_exclude)

    @property
    def parsed_custom_block_tags(self) -> tuple[BlockTagSpec, ...]:
        return tuple(parse_block_tag_spec(spec, "settings") for spec in self.custom_block_tags)


def parse_block_tag_spec(spec: str, source: str = "settings") -> BlockTagSpec:
    """Parse ``open:end`` or ``open:mid1,mid2:end`` into a ``BlockTagSpec``."""
    parts = [p.strip() for p in spec.split(":")]
    if len(parts) == 2:
        open_tag, end_tag = parts
        mid_tags: tuple[str, ...] = ()
    elif len(parts) == 3:
        open_tag, mid_raw, end_tag = parts
        mid_tags = tuple(m.strip() for m in mid_raw.split(",") if m.strip())
    else:
        raise SettingsError(
            f"{source}: custom_block_tags entry {spec!r} must use 'open:end' or 'open:mid1,mid2:end'"
        )
    all_names = (open_tag, *mid_tags, end_tag)
    for name in all_names:
        if not _TAG_NAME_RE.match(name):
            raise SettingsError(f"{source}: custom_block_tags has invalid tag name {name!r}")
    return BlockTagSpec(open_tag.lower(), tuple(m.lower() for m in mid_tags), end_tag.lower())


_CHOICES: dict[str, tuple[str, ...]] = {
    "preset": PRESETS,
    "indent_style": ("space", "tab"),
    "end_of_line": ("preserve", "lf", "crlf", "cr"),
    "charset": ("preserve", "utf-8", "utf-8-bom"),
    "continuation_tags": ("blank_line", "new_line", "preserve"),
    "multiline_tag_closing": ("hug", "own_line", "same_line"),
    "endblock_name": ("preserve", "remove", "add"),
    "argument_wrap": ("one_per_line", "one_per_line_close_on_last", "fill", "align"),
    "binary_wrap": ("before_operator", "after_operator"),
    "ternary_wrap": ("before", "after", "always"),
    "trailing_commas": ("remove", "add", "preserve"),
    "quote_style": ("single", "double", "preserve"),
    "keyword_case": ("lower", "preserve"),
    "parentheses": ("remove_obvious", "remove_redundant", "preserve"),
    "hash_key_quotes": ("preserve", "unquote", "quote"),
    "html_formatting": ("format", "preserve"),
    "html_attribute_wrap": ("one_per_line", "fill"),
    "html_whitespace_sensitivity": ("css", "strict", "ignore"),
    "html_void_style": ("html", "xhtml", "preserve"),
    "html_quote_style": ("double", "single", "preserve"),
    "lint_raw_html": ("off", "warn", "error"),
    "syntax_errors": ("skip_file", "format_around"),
}

_LIST_FIELDS = frozenset(
    {
        "include",
        "exclude",
        "extend_exclude",
        "custom_block_tags",
        "custom_inline_tags",
        "lint_raw_html_allow",
    }
)
_FIELDS = {f.name: f for f in dataclasses.fields(Settings)}


def _suggest(name: str, choices: Sequence[str] | Mapping[str, object]) -> str:
    match = difflib.get_close_matches(name, list(choices), n=1)
    return f" (did you mean {match[0]!r}?)" if match else ""


def _validate_preset(name: object, source: str) -> str:
    text = str(name).strip().lower().replace("-", "_")
    if text not in PRESETS:
        raise SettingsError(f"{source}: unknown preset {name!r}{_suggest(text, PRESETS)}")
    return text


def _validate(key: str, value: object, source: str) -> object:
    default = getattr(Settings(), key)
    where = f"{source}: {key}"
    if key == "twig_version":
        text = str(value).strip().lower()
        if text in ("auto", "latest"):
            return text
        try:
            float(text)
        except ValueError:
            raise SettingsError(f"{where} must be 'auto', 'latest', or a version such as '3.15'") from None
        return text
    if key in _LIST_FIELDS:
        items: tuple[str, ...]
        if isinstance(value, str):
            if key == "custom_block_tags":
                if ";" in value:
                    items = tuple(part.strip() for part in value.split(";") if part.strip())
                else:
                    parts = [part.strip() for part in value.split(",") if part.strip()]
                    if len(parts) > 1 and all(":" in part for part in parts):
                        items = tuple(parts)
                    else:
                        items = (value.strip(),) if value.strip() else ()
            else:
                items = tuple(part.strip() for part in value.split(",") if part.strip())
        elif isinstance(value, (list, tuple)) and all(isinstance(v, str) for v in value):
            items = tuple(value)
        else:
            raise SettingsError(f"{where} must be a list of strings")
        if key == "custom_block_tags":
            for spec in items:
                parse_block_tag_spec(spec, source)
        elif key == "custom_inline_tags":
            for name in items:
                if not _TAG_NAME_RE.match(name.strip()):
                    raise SettingsError(f"{where}: invalid tag name {name!r}")
            items = tuple(name.strip().lower() for name in items)
        return items
    if isinstance(default, bool):
        if isinstance(value, bool):
            return value
        if isinstance(value, str) and value.strip().lower() in ("true", "false"):
            return value.strip().lower() == "true"
        raise SettingsError(f"{where} must be true or false")
    if isinstance(default, int):
        if isinstance(value, bool):
            raise SettingsError(f"{where} must be a whole number")
        try:
            number = int(str(value))
        except ValueError:
            raise SettingsError(f"{where} must be a whole number") from None
        if number < 0 or (key == "indent_size" and number == 0):
            raise SettingsError(f"{where} must be a positive number")
        return number
    text = str(value).strip().lower() if key == "charset" else str(value).strip().lower().replace("-", "_")
    choices = _CHOICES.get(key)
    if choices is not None and text not in choices:
        raise SettingsError(f"{where} must be one of {', '.join(choices)}{_suggest(text, choices)}")
    return text
