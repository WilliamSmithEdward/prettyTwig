"""The formatting pipeline: parse, rewrite, print, and verify.

``format_source`` refuses input that does not parse (``TwigSyntaxError``) and
raises ``FormattingError`` rather than return output that the verifier finds
different in meaning from the input. Formatting runs in a worker thread with
a large stack when deeply nested files trigger ``RecursionError``.
"""

from __future__ import annotations

import dataclasses
import sys
import threading
from collections.abc import Callable
from typing import TypeVar

from prettytwig.isolate import isolate, restore
from prettytwig.lint import LintDiagnostic, has_raw_html_directive, lint_file
from prettytwig.parsing import TwigSyntaxError, parse
from prettytwig.printer import print_file
from prettytwig.rewrites import is_placeholder_comment, rewrite_tree
from prettytwig.settings import Settings
from prettytwig.syntax import SourceFile, walk
from prettytwig.verify import VerificationError, verify

LATEST = 99.0
_STACK_SIZE = 255 * 1024 * 1024
_RECURSION_LIMIT = 50_000
_lock = threading.Lock()

T = TypeVar("T")


class FormattingError(Exception):
    """The formatter could not produce verified output."""


def twig_version_of(settings: Settings, detected: float | None = None) -> float:
    if settings.twig_version == "auto":
        return detected if detected is not None else LATEST
    if settings.twig_version == "latest":
        return LATEST
    return float(settings.twig_version)


@dataclasses.dataclass(frozen=True)
class FormatResult:
    text: str
    kept_lines: tuple[int, ...] = ()
    diagnostics: tuple[LintDiagnostic, ...] = ()


def format_source(
    source: str,
    settings: Settings | None = None,
    *,
    twig_version: float | None = None,
    is_html: bool = True,
) -> str:
    """Return ``source`` formatted according to ``settings``."""
    return format_details(source, settings, twig_version=twig_version, is_html=is_html).text


def format_details(
    source: str,
    settings: Settings | None = None,
    *,
    twig_version: float | None = None,
    is_html: bool = True,
) -> FormatResult:
    """Like ``format_source``, also reporting any lines kept verbatim under ``format_around``."""
    chosen = settings or Settings()
    version = twig_version_of(chosen, twig_version)
    return _run_with_big_stack(lambda: _format(source, chosen, version, is_html=is_html))


def _format(source: str, settings: Settings, twig_version: float, *, is_html: bool) -> FormatResult:
    try:
        file = parse(source, settings=settings, is_html=is_html)
    except TwigSyntaxError as error:
        if settings.syntax_errors == "format_around":
            around = _format_around(source, settings, twig_version, is_html=is_html)
            if around is not None:
                return around
        raise error from None

    text = _format_parsed(source, settings, twig_version, file=file)
    diagnostics: tuple[LintDiagnostic, ...] = ()
    if settings.lint_raw_html != "off" or has_raw_html_directive(text):
        lint_target = parse(text, settings=settings, is_html=is_html) if text != source else file
        diagnostics = lint_file(lint_target, settings)
    return FormatResult(text, (), diagnostics)


def _format_parsed(
    source: str,
    settings: Settings,
    twig_version: float,
    *,
    file: SourceFile,
) -> str:
    rewritten_root = rewrite_tree(file.root, settings)
    rewritten_file = (
        file
        if rewritten_root is file.root
        else SourceFile(file.source, rewritten_root, file.eol, file.is_html)
    )
    text = print_file(rewritten_file, settings, twig_version)
    if text == source:
        return text
    try:
        after = parse(text, settings=settings, is_html=file.is_html, for_verify=True)
    except TwigSyntaxError as error:
        raise FormattingError(f"the formatted template does not parse ({error})") from None
    try:
        verify(file, after, settings)
    except VerificationError as error:
        raise FormattingError(str(error)) from None
    return text


def _format_around(
    source: str,
    settings: Settings,
    twig_version: float,
    *,
    is_html: bool,
) -> FormatResult | None:
    masked = isolate(source, settings, is_html=is_html)
    if masked is None:
        return None
    masked_file = parse(masked.text, settings=settings, is_html=is_html)
    formatted = _format_parsed(masked.text, settings, twig_version, file=masked_file)
    if _placements(masked.text, settings, is_html=is_html) != _placements(formatted, settings, is_html=is_html):
        raise FormattingError("a line the parser cannot read would move")
    return FormatResult(restore(formatted, masked.hidden), masked.hidden_rows)


def _placements(text: str, settings: Settings, *, is_html: bool) -> list[tuple[str, str, str]]:
    file = parse(text, settings=settings, is_html=is_html)
    out: list[tuple[str, str, str]] = []
    previous = ""
    pending: list[str] = []
    for node in walk(file.root):
        if node.type == "twig_comment":
            body = (node.text or "").strip()
            if is_placeholder_comment(body):
                pending.append(body)
            continue
        if node.type in ("twig_tag", "twig_print", "html_element", "html_open_tag", "html_close_tag"):
            sig = f"{node.type}:{node.tag}"
            for placeholder in pending:
                out.append((placeholder, previous, sig))
            pending = []
            previous = sig
    out.extend((placeholder, previous, "") for placeholder in pending)
    return out


def _run_with_big_stack(work: Callable[[], T]) -> T:
    try:
        return work()
    except RecursionError:
        pass
    result: list[T] = []
    failure: list[BaseException] = []

    def target() -> None:
        try:
            result.append(work())
        except RecursionError:
            failure.append(FormattingError("the template is nested too deeply to format"))
        except BaseException as error:  # noqa: BLE001
            failure.append(error)

    with _lock:
        old_limit = sys.getrecursionlimit()
        old_size = threading.stack_size()
        try:
            threading.stack_size(_STACK_SIZE)
            sys.setrecursionlimit(max(old_limit, _RECURSION_LIMIT))
            worker = threading.Thread(target=target, name="prettytwig-format")
            worker.start()
            worker.join()
        finally:
            threading.stack_size(old_size)
            sys.setrecursionlimit(old_limit)
    if failure:
        raise failure[0]
    return result[0]
