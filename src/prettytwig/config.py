"""Finding and resolving settings for a Twig template file.

Precedence, highest first:
1. Command-line options (``--preset`` and ``-o KEY=VALUE``)
2. Matching ``[[overrides]]`` in the active config file (in order)
3. The nearest ``.prettytwig.toml``, ``prettytwig.toml``, or
   ``[tool.prettytwig]`` in ``pyproject.toml`` (following ``extend`` if set)
4. ``.editorconfig`` (standard keys)
5. Built-in defaults
"""

from __future__ import annotations

import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cache
from pathlib import Path, PurePosixPath

from prettytwig.settings import PRESET_OVERRIDES, Settings, SettingsError

CONFIG_NAMES: tuple[str, ...] = (".prettytwig.toml", "prettytwig.toml")


@dataclass(frozen=True)
class OverrideEntry:
    files: tuple[str, ...]
    exclude_files: tuple[str, ...]
    values: Mapping[str, object]


@dataclass(frozen=True)
class ConfigDocument:
    root: Path
    source: str
    values: Mapping[str, object]
    overrides: tuple[OverrideEntry, ...]


@cache
def _resolve_dir(directory: Path) -> Path:
    return directory.resolve()


def settings_for(
    path: Path,
    overrides: Mapping[str, object] | None = None,
    config_file: Path | None = None,
    *,
    preset: str | None = None,
) -> Settings:
    """Resolve the effective ``Settings`` for the template file at ``path``."""
    is_dir = path.is_dir()
    resolved = _resolve_dir(path) if is_dir else (_resolve_dir(path.parent) / path.name)
    directory = resolved if is_dir else resolved.parent
    ec_values = editorconfig_values(resolved)

    doc: ConfigDocument | None = None
    if config_file is not None:
        doc = read_config(config_file.resolve())
    else:
        found = find_config(directory)
        if found is not None:
            doc = read_config(found)

    settings = Settings()
    if doc is not None and doc.values:
        doc_values = dict(doc.values)
        doc_preset_raw = doc_values.pop("preset", None)
        preset_keys: frozenset[str] = frozenset()
        if doc_preset_raw is not None:
            if not isinstance(doc_preset_raw, str):
                raise SettingsError(f"{doc.source}: preset must be a string")
            settings = settings.apply_preset(doc_preset_raw, doc.source)
            preset_keys = frozenset(PRESET_OVERRIDES[settings.preset])
        if ec_values:
            filtered_ec = {k: v for k, v in ec_values.items() if k not in preset_keys}
            if filtered_ec:
                settings = settings.with_values(filtered_ec, ".editorconfig")
        if doc_values:
            settings = settings.with_values(doc_values, doc.source)
    elif ec_values:
        settings = settings.with_values(ec_values, ".editorconfig")

    if doc is not None and not is_dir and doc.overrides:
        rel = _relative_posix(resolved, doc.root)
        for idx, entry in enumerate(doc.overrides, start=1):
            if _matches_override(entry, rel):
                settings = settings.with_values(entry.values, f"{doc.source}: overrides[{idx}]")

    if preset is not None:
        settings = settings.apply_preset(preset, "command line")
    if overrides:
        settings = settings.with_values(overrides, "command line")
    return settings


def lint_raw_html_configured(
    path: Path,
    overrides: Mapping[str, object] | None = None,
    config_file: Path | None = None,
) -> bool:
    """Whether ``lint_raw_html`` is explicitly configured for ``path`` via CLI or active config."""
    if overrides and any(k.replace("-", "_") == "lint_raw_html" for k in overrides):
        return True
    is_dir = path.is_dir()
    resolved = _resolve_dir(path) if is_dir else (_resolve_dir(path.parent) / path.name)
    directory = resolved if is_dir else resolved.parent

    doc: ConfigDocument | None = None
    if config_file is not None:
        doc = read_config(config_file.resolve())
    else:
        found = find_config(directory)
        if found is not None:
            doc = read_config(found)
    if doc is None:
        return False
    if any(k.replace("-", "_") == "lint_raw_html" for k in doc.values):
        return True
    return any("lint_raw_html" in entry.values for entry in doc.overrides)


@cache
def find_config(directory: Path) -> Path | None:
    """Nearest config file at or above ``directory``."""
    for folder in (directory, *directory.parents):
        for name in CONFIG_NAMES:
            candidate = folder / name
            if candidate.is_file():
                return candidate
        pyproject = folder / "pyproject.toml"
        if pyproject.is_file() and "prettytwig" in _tool_tables(_load_toml(pyproject)):
            return pyproject
    return None


def _tool_tables(data: Mapping[str, object]) -> Mapping[str, object]:
    tool = data.get("tool", {})
    return tool if isinstance(tool, Mapping) else {}


@cache
def read_config(path: Path) -> ConfigDocument:
    merged_values, merged_overrides = _load_config_chain(path, ())
    return ConfigDocument(
        root=path.parent,
        source=str(path),
        values=merged_values,
        overrides=tuple(merged_overrides),
    )


def _load_config_chain(
    path: Path, seen: tuple[Path, ...]
) -> tuple[dict[str, object], list[OverrideEntry]]:
    if path in seen:
        raise SettingsError(f"{path}: extend forms a cycle")
    raw = _load_toml(path)
    table_obj: object = _tool_tables(raw).get("prettytwig", {}) if path.name == "pyproject.toml" else raw
    if not isinstance(table_obj, dict):
        raise SettingsError(f"{path}: [tool.prettytwig] must be a table")
    table = dict(table_obj)
    extend_val = table.pop("extend", None)
    raw_overrides = table.pop("overrides", [])
    parsed_overrides = _parse_overrides(raw_overrides, str(path))

    base_values: dict[str, object] = {}
    base_overrides: list[OverrideEntry] = []
    if extend_val is not None:
        if not isinstance(extend_val, str) or not extend_val.strip():
            raise SettingsError(f"{path}: extend must be a path string")
        base_path = (path.parent / extend_val).resolve()
        base_values, base_overrides = _load_config_chain(base_path, seen + (path,))

    merged = dict(base_values)
    merged.update(table)
    return merged, [*base_overrides, *parsed_overrides]


def _parse_overrides(raw: object, where: str) -> list[OverrideEntry]:
    if not isinstance(raw, list):
        raise SettingsError(f"{where}: overrides must be an array of tables")
    entries: list[OverrideEntry] = []
    for idx, item in enumerate(raw, start=1):
        label = f"{where}: overrides[{idx}]"
        if not isinstance(item, dict):
            raise SettingsError(f"{label} must be a table")
        normalized = {k.replace("-", "_"): v for k, v in item.items()}
        files_obj = normalized.pop("files", None)
        if not isinstance(files_obj, list) or not files_obj or not all(isinstance(f, str) for f in files_obj):
            raise SettingsError(f"{label}: files must be a non-empty list of glob strings")
        excl_obj = normalized.pop("exclude_files", [])
        if not isinstance(excl_obj, list) or not all(isinstance(f, str) for f in excl_obj):
            raise SettingsError(f"{label}: exclude_files must be a list of glob strings")
        Settings().with_values(normalized, label)
        entries.append(OverrideEntry(tuple(files_obj), tuple(excl_obj), normalized))
    return entries


def _load_toml(path: Path) -> dict[str, object]:
    try:
        with path.open("rb") as handle:
            loaded: dict[str, object] = tomllib.load(handle)
            return loaded
    except tomllib.TOMLDecodeError as error:
        raise SettingsError(f"{path}: {error}") from None
    except OSError as error:
        raise SettingsError(f"{path}: cannot read: {error}") from None


def _relative_posix(path: Path, root: Path) -> str:
    try:
        return path.relative_to(root).as_posix()
    except ValueError:
        return path.as_posix()


def _matches_override(entry: OverrideEntry, relative: str) -> bool:
    if not any(glob_match(pattern, relative) for pattern in entry.files):
        return False
    return not any(glob_match(pattern, relative) for pattern in entry.exclude_files)


@cache
def _glob_regex(pattern: str) -> re.Pattern[str]:
    anchored = "/" in pattern.rstrip("/")
    body = pattern.strip("/")
    out: list[str] = []
    i = 0
    while i < len(body):
        c = body[i]
        if body.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
            continue
        if body.startswith("**", i):
            out.append(".*")
            i += 2
            continue
        if c == "*":
            out.append("[^/]*")
        elif c == "?":
            out.append("[^/]")
        elif c == "[":
            end = body.find("]", i + 1)
            if end < 0:
                out.append(re.escape(c))
            else:
                cls_body = body[i + 1 : end]
                if cls_body.startswith("!"):
                    cls_body = "^" + cls_body[1:]
                out.append("[" + cls_body + "]")
                i = end
        else:
            out.append(re.escape(c))
        i += 1
    prefix = "" if anchored else "(?:.*/)?"
    return re.compile("^" + prefix + "".join(out) + "(?:/.*)?$")


def glob_match(pattern: str, relative: str) -> bool:
    """Match a gitignore-style glob against a POSIX relative path."""
    return _glob_regex(pattern).match(PurePosixPath(relative).as_posix()) is not None


# .editorconfig ------------------------------------------------------------


@cache
def _find_editorconfigs(directory: Path) -> tuple[Path, ...]:
    files: list[Path] = []
    for folder in (directory, *directory.parents):
        candidate = folder / ".editorconfig"
        if candidate.is_file():
            files.append(candidate)
            if _parse_editorconfig(candidate)[0]:
                break
    return tuple(files)


def editorconfig_values(path: Path) -> dict[str, object]:
    """Settings from the .editorconfig files that apply to ``path``."""
    directory = path if path.is_dir() else path.parent
    files = _find_editorconfigs(directory)
    if not files:
        return {}
    raw: dict[str, str] = {}
    for config in reversed(files):
        _, sections = _parse_editorconfig(config)
        try:
            relative = path.relative_to(config.parent).as_posix()
        except ValueError:
            continue
        for pattern, values in sections:
            if _section_matches(pattern, relative):
                raw.update(values)
    return _map_editorconfig(raw)


@cache
def _parse_editorconfig(path: Path) -> tuple[bool, tuple[tuple[str, dict[str, str]], ...]]:
    root = False
    sections: list[tuple[str, dict[str, str]]] = []
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeDecodeError):
        return False, ()
    for line in lines:
        text = line.strip()
        if not text or text[0] in "#;":
            continue
        if text.startswith("[") and text.endswith("]"):
            sections.append((text[1:-1], {}))
            continue
        if "=" not in text:
            continue
        key, value = (part.strip() for part in text.split("=", 1))
        key = key.lower()
        if not sections:
            if key == "root":
                root = value.lower() == "true"
            continue
        sections[-1][1][key] = value
    return root, tuple(sections)


def _section_matches(pattern: str, relative: str) -> bool:
    if "/" not in pattern:
        pattern = "**/" + pattern
    elif pattern.startswith("/"):
        pattern = pattern[1:]
    return re.fullmatch(_editorconfig_regex(pattern), relative) is not None


@cache
def _editorconfig_regex(pattern: str) -> str:
    out: list[str] = []
    i = 0
    depth = 0
    while i < len(pattern):
        c = pattern[i]
        if c == "\\" and i + 1 < len(pattern):
            out.append(re.escape(pattern[i + 1]))
            i += 2
            continue
        if c == "*":
            if pattern[i : i + 3] == "**/":
                out.append("(?:.*/)?")
                i += 3
                continue
            if pattern[i : i + 2] == "**":
                out.append(".*")
                i += 2
                continue
            out.append("[^/]*")
        elif c == "?":
            out.append("[^/]")
        elif c == "[":
            end = pattern.find("]", i + 1)
            if end < 0:
                out.append(re.escape(c))
            else:
                body = pattern[i + 1 : end]
                negate = body.startswith("!")
                body = body[1:] if negate else body
                out.append("[" + ("^" if negate else "") + body.replace("\\", "\\\\") + "]")
                i = end + 1
                continue
        elif c == "{":
            end = pattern.find("}", i)
            body = pattern[i + 1 : end] if end > 0 else ""
            numbers = re.fullmatch(r"(-?\d+)\.\.(-?\d+)", body)
            if end > 0 and numbers:
                low, high = sorted(int(n) for n in numbers.groups())
                out.append("(?:" + "|".join(str(n) for n in range(low, high + 1)) + ")")
                i = end + 1
                continue
            if end > 0 and "," in body:
                out.append("(?:")
                depth += 1
            else:
                out.append(re.escape(c))
        elif c == "," and depth:
            out.append("|")
        elif c == "}" and depth:
            out.append(")")
            depth -= 1
        else:
            out.append(re.escape(c))
        i += 1
    return "".join(out)


def _map_editorconfig(raw: Mapping[str, str]) -> dict[str, object]:
    values: dict[str, object] = {}

    def text(key: str) -> str | None:
        value = raw.get(key)
        return value.strip().lower() if value is not None else None

    style = text("indent_style")
    if style in ("space", "tab"):
        values["indent_style"] = style
    size = text("indent_size")
    if size is not None and size.isdigit() and int(size) > 0:
        values["indent_size"] = int(size)
    elif size == "tab":
        width = text("tab_width")
        if width is not None and width.isdigit() and int(width) > 0:
            values["indent_size"] = int(width)
    length = text("max_line_length")
    if length is not None and length.isdigit():
        values["max_line_length"] = int(length)
    elif length == "off":
        values["max_line_length"] = 0
    eol = text("end_of_line")
    if eol in ("lf", "crlf", "cr"):
        values["end_of_line"] = eol
    charset = text("charset")
    if charset in ("utf-8", "utf-8-bom"):
        values["charset"] = charset
    for key in ("insert_final_newline", "trim_trailing_whitespace"):
        flag = text(key)
        if flag in ("true", "false"):
            values[key] = flag == "true"
    return values


def clear_caches() -> None:
    _resolve_dir.cache_clear()
    find_config.cache_clear()
    read_config.cache_clear()
    _find_editorconfigs.cache_clear()
    _parse_editorconfig.cache_clear()
    _glob_regex.cache_clear()
    _editorconfig_regex.cache_clear()


__all__ = [
    "CONFIG_NAMES",
    "ConfigDocument",
    "OverrideEntry",
    "clear_caches",
    "editorconfig_values",
    "find_config",
    "glob_match",
    "lint_raw_html_configured",
    "read_config",
    "settings_for",
]
