"""Formatting around lines the Twig parser cannot read (``syntax_errors = format_around``).

Looks for the fewest whole lines whose removal lets the template parse cleanly,
hides them behind unique Twig placeholder comments, formats and verifies the
rest, and restores the hidden lines at their placeholder's indentation.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from prettytwig.parsing import TwigSyntaxError, parse
from prettytwig.rewrites import is_placeholder_comment
from prettytwig.settings import Settings

MAX_REGIONS = 8
MAX_PARSES = 200
WINDOW = 2
MAX_WIDTH = 3

_PLACEHOLDER_PREFIX = "{# #prettytwig-hidden:"
_PLACEHOLDER_RE = re.compile(r"^([ \t]*)(\{# #prettytwig-hidden:[0-9a-f]{16} #\})([ \t]*)$")


@dataclass
class Masked:
    text: str
    hidden: dict[str, str]
    hidden_rows: tuple[int, ...] = ()


def isolate(source: str, settings: Settings, *, is_html: bool = True) -> Masked | None:
    """Return ``source`` with the fewest unreadable lines hidden, or None."""
    lines = _split_lines(source)
    if not lines:
        return None
    keep = [True] * len(lines)
    protected = [_protected(line) for line in lines]
    parses = 0

    for _ in range(MAX_REGIONS + 1):
        err_line = _first_error_line(_blanked(lines, keep), settings, is_html=is_html)
        parses += 1
        if err_line is None:
            if all(keep) or not _worth_it(lines, keep):
                return None
            masked = hide(lines, keep)
            masked.hidden_rows = tuple(number + 1 for number, kept in enumerate(keep) if not kept)
            return masked
        err_row = max(0, min(err_line - 1, len(lines) - 1))
        start_row = max(err_row - WINDOW, 0)
        end_row = min(err_row + WINDOW, len(lines) - 1)
        candidates = list(range(end_row, start_row - 1, -1))
        best_rows: list[int] | None = None
        best_line = err_line

        for width in range(1, MAX_WIDTH + 1):
            for first in candidates:
                rows = list(range(first, min(first + width, len(lines))))
                if any(not keep[r] or protected[r] or not _content(lines[r]).strip() for r in rows):
                    continue
                trial = list(keep)
                for r in rows:
                    trial[r] = False
                trial_err = _first_error_line(_blanked(lines, trial), settings, is_html=is_html)
                parses += 1
                if parses > MAX_PARSES:
                    return None
                if trial_err is None:
                    best_rows = rows
                    best_line = len(lines) + 1
                    break
                if trial_err > best_line:
                    best_line = trial_err
                    best_rows = rows
            if best_rows is not None:
                break

        if best_rows is None:
            return None
        for r in best_rows:
            keep[r] = False

    return None


def hide(lines: list[str], keep: list[bool]) -> Masked:
    out: list[str] = []
    hidden: dict[str, str] = {}
    i = 0
    while i < len(lines):
        if keep[i]:
            out.append(lines[i])
            i += 1
            continue
        start = i
        while i < len(lines) and not keep[i]:
            i += 1
        chunk = "".join(lines[start:i])
        digest = hashlib.sha256(f"isolate:{start}:{chunk}".encode()).hexdigest()[:16]
        marker = f"{_PLACEHOLDER_PREFIX}{digest} #}}"
        hidden[marker] = chunk
        ending = lines[i - 1][len(_content(lines[i - 1])) :]
        out.append(marker + (ending or "\n"))
    return Masked("".join(out), hidden)


def restore(formatted: str, hidden: dict[str, str]) -> str:
    out: list[str] = []
    for line in _split_lines(formatted):
        content = _content(line)
        ending = line[len(content) :]
        match = _PLACEHOLDER_RE.match(content)
        if match and match.group(2) in hidden:
            indent_prefix = match.group(1)
            original = hidden[match.group(2)]
            restored = _reindent(original, indent_prefix)
            if ending and not restored.endswith(("\n", "\r")):
                restored += ending
            out.append(restored)
        else:
            out.append(line)
    return "".join(out)


def _reindent(chunk: str, target_indent: str) -> str:
    lines = _split_lines(chunk)
    non_empty = [line for line in lines if _content(line).strip()]
    if not non_empty:
        return chunk
    margin = min(len(_content(line)) - len(_content(line).lstrip(" \t")) for line in non_empty)
    out: list[str] = []
    for line in lines:
        content = _content(line)
        ending = line[len(content) :]
        if not content.strip():
            out.append(ending)
        else:
            out.append(target_indent + content[margin:] + ending)
    return "".join(out)


def _worth_it(lines: list[str], keep: list[bool]) -> bool:
    written = [kept for line, kept in zip(lines, keep, strict=True) if _content(line).strip()]
    return sum(1 for kept in written if not kept) * 2 <= len(written)


def _protected(line: str) -> bool:
    stripped = _content(line).strip()
    if stripped.startswith("{#") and is_placeholder_comment(stripped[2:].rstrip("#}").strip()):
        return True
    return False


def _blanked(lines: list[str], keep: list[bool]) -> str:
    return "".join(line if kept else line[len(_content(line)) :] for line, kept in zip(lines, keep, strict=True))


def _first_error_line(text: str, settings: Settings, *, is_html: bool) -> int | None:
    try:
        parse(text, settings=settings, is_html=is_html)
    except TwigSyntaxError as error:
        return error.line
    return None


def _split_lines(text: str) -> list[str]:
    return text.splitlines(keepends=True)


def _content(line: str) -> str:
    return line.rstrip("\r\n")
