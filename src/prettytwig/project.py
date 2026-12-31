"""Reading Twig version and template targets from composer.json."""

from __future__ import annotations

import json
import re
from functools import cache
from pathlib import Path

_VERSION_RE = re.compile(r"(?<![\d.])(\d+)(?:\.(\d+)(?:\.\d+)?|\.\*)?(?!\.\d)")

_CONVENTIONAL_TEMPLATE_DIRS: tuple[str, ...] = (
    "templates",
    "views",
    "Resources/views",
    "src/Resources/views",
    "themes",
)


@cache
def find_composer_json(directory: Path) -> Path | None:
    """Nearest ``composer.json`` at or above ``directory``."""
    for folder in (directory, *directory.parents):
        candidate = folder / "composer.json"
        if candidate.is_file():
            return candidate
    return None


@cache
def _read_json(path: Path) -> dict[str, object] | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


@cache
def _resolve_dir(directory: Path) -> Path:
    return directory.resolve()


def twig_version_for(path: Path) -> float | None:
    """Minimum ``twig/twig`` version declared in the nearest ``composer.json``, or None."""
    directory = _resolve_dir(path) if path.is_dir() else _resolve_dir(path.parent)
    composer = find_composer_json(directory)
    if composer is None:
        return None
    data = _read_json(composer)
    if data is None:
        return None
    for section_name in ("require", "require-dev"):
        section = data.get(section_name)
        if isinstance(section, dict) and isinstance(section.get("twig/twig"), str):
            parsed = parse_twig_constraint(section["twig/twig"])
            if parsed is not None:
                return parsed
    return None


def parse_twig_constraint(constraint: str) -> float | None:
    """Extract the lowest major.minor Twig version mentioned in a Composer constraint.

    Examples: ``^3.15`` -> 3.15, ``^2.15 || ^3.0`` -> 2.15, ``~3.8.0`` -> 3.8.
    """
    branches = re.split(r"\|\|", constraint)
    minimums: list[tuple[int, int]] = []
    for branch in branches:
        branch = branch.strip()
        if not branch:
            continue
        found: list[tuple[int, int]] = []
        for match in _VERSION_RE.finditer(branch):
            prefix = branch[: match.start()].rstrip()
            if prefix.endswith("<") or prefix.endswith("<=") or prefix.endswith("!="):
                continue
            major = int(match.group(1))
            minor = int(match.group(2)) if match.group(2) is not None else 0
            if 1 <= major <= 10:
                found.append((major, minor))
        if found:
            minimums.append(min(found))
    if not minimums:
        return None
    best_major, best_minor = min(minimums)
    return float(f"{best_major}.{best_minor}")


def composer_targets(composer_path: Path) -> list[Path]:
    """Return existing template directories associated with ``composer.json``."""
    resolved = composer_path.resolve()
    data = _read_json(resolved)
    if data is None:
        return []
    root = resolved.parent
    paths: list[Path] = []
    seen: set[Path] = set()

    def add(candidate: Path) -> None:
        resolved_c = candidate.resolve()
        if resolved_c.exists() and resolved_c not in seen:
            seen.add(resolved_c)
            paths.append(resolved_c)

    extra = data.get("extra")
    if isinstance(extra, dict):
        twig_extra = extra.get("prettytwig")
        if isinstance(twig_extra, dict):
            raw_paths = twig_extra.get("paths")
            if isinstance(raw_paths, list):
                for item in raw_paths:
                    if isinstance(item, str):
                        add(root / item)

    for rel in _CONVENTIONAL_TEMPLATE_DIRS:
        candidate = root / rel
        if candidate.is_dir():
            add(candidate)

    if not paths:
        add(root)
    return paths


def clear_caches() -> None:
    _resolve_dir.cache_clear()
    find_composer_json.cache_clear()
    _read_json.cache_clear()
