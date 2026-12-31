"""Converting a parsed Twig/HTML ``SourceFile`` into formatted text."""

from __future__ import annotations

from prettytwig.doc import print_doc
from prettytwig.printer.expressions import Expressions
from prettytwig.printer.html import Html
from prettytwig.printer.tags import Tags
from prettytwig.settings import Settings
from prettytwig.syntax import SourceFile


class TwigPrinter(Html, Tags, Expressions):
    """Full AST-to-Doc printer combining HTML, Twig tags, and Twig expressions."""


def _resolve_eol(setting: str, detected: str) -> str:
    if setting == "lf":
        return "\n"
    if setting == "crlf":
        return "\r\n"
    if setting == "cr":
        return "\r"
    return detected


def print_file(file: SourceFile, settings: Settings, twig_version: float) -> str:
    """Format ``file`` into a string according to ``settings``."""
    eol = _resolve_eol(settings.end_of_line, file.eol)
    printer = TwigPrinter(settings, file, twig_version)
    doc = printer.print_document(file.root)
    text = print_doc(
        doc,
        width=settings.width,
        indent_unit=settings.indent_unit,
        indent_width=settings.indent_size,
        eol=eol,
        trim_trailing=settings.trim_trailing_whitespace if file.is_html else False,
    )
    if file.is_html:
        if not text:
            return ""
        if settings.insert_final_newline:
            return text.rstrip("\r\n") + eol
        return text.rstrip("\r\n")
    # Non-HTML / html_formatting="preserve": preserve exact host text; only apply EOL & final newline.
    if not text:
        return ""
    if settings.end_of_line != "preserve":
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        if eol != "\n":
            text = text.replace("\n", eol)
    if settings.insert_final_newline and not text.endswith(("\n", "\r")):
        text += eol
    return text


__all__ = ["TwigPrinter", "print_file"]
