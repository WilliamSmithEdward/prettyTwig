"""Shared printer machinery: dispatch, delimiter spacing, comments, and ignore markers."""

from __future__ import annotations

import re
from collections.abc import Callable

from prettytwig.doc import (
    BREAK_PARENT,
    HARDLINE,
    LINE,
    LITERALLINE,
    SOFTLINE,
    Doc,
    Wrapped,
    indent,
    join,
)
from prettytwig.rewrites import is_placeholder_comment
from prettytwig.settings import Settings
from prettytwig.syntax import FLAG_MULTILINE, Node, SourceFile

_URL = re.compile(r"\w+://")
_LIST_ITEM = re.compile(r"^(?:[-*+]\s|\d+[.)]\s)")

IGNORE = "prettytwig-ignore"
IGNORE_START = "prettytwig-ignore-start"
IGNORE_END = "prettytwig-ignore-end"


class Core:
    _CLASS_HANDLERS: dict[str, Callable[..., Doc]] = {}

    def __init_subclass__(cls, **kwargs: object) -> None:
        super().__init_subclass__(**kwargs)
        handlers: dict[str, Callable[..., Doc]] = {}
        for base in reversed(cls.__mro__):
            for name, value in base.__dict__.items():
                if name.startswith("p_") and callable(value):
                    handlers[name[2:]] = value
        cls._CLASS_HANDLERS = handlers

    def __init__(self, settings: Settings, file: SourceFile, twig_version: float) -> None:
        self.settings = settings
        self.file = file
        self.twig_version = twig_version

    # Dispatch ---------------------------------------------------------------

    def print(self, node: Node) -> Doc:
        if node.is_verbatim:
            return self.verbatim_node(node)
        handler = self._CLASS_HANDLERS.get(node.type)
        if handler is None:
            return self.verbatim_node(node)
        return handler(self, node)

    def verbatim_node(self, node: Node) -> Doc:
        raw = self.file.slice(node)
        if not raw and node.text is not None:
            raw = node.text
        return self.literal_multiline(raw)

    def literal_multiline(self, text: str) -> Doc:
        """Emit ``text`` without re-indenting internal lines."""
        if "\n" not in text and "\r" not in text:
            return text
        lines = re.split(r"\r\n|\r|\n", text)
        parts: list[Doc] = [lines[0]]
        for ln in lines[1:]:
            parts.append(LITERALLINE)
            parts.append(ln)
        return parts

    # Delimiter & interior spacing knobs -------------------------------------

    def delim_pad(self) -> str:
        return " " if self.settings.space_inside_delimiters else ""

    def paren_pad(self) -> str:
        return " " if self.settings.space_inside_parens else ""

    def paren_line(self) -> Doc:
        return LINE if self.settings.space_inside_parens else SOFTLINE

    def bracket_pad(self) -> str:
        return " " if self.settings.space_inside_brackets else ""

    def bracket_line(self) -> Doc:
        return LINE if self.settings.space_inside_brackets else SOFTLINE

    def hash_pad(self) -> str:
        return " " if self.settings.space_inside_hashes else ""

    def hash_line(self) -> Doc:
        return LINE if self.settings.space_inside_hashes else SOFTLINE

    # Ignore directive helpers -----------------------------------------------

    def ignore_marker(self, node: Node) -> str | None:
        if node.type != "twig_comment":
            return None
        body = (node.text or "").strip()
        if body in (IGNORE, IGNORE_START, IGNORE_END):
            return body
        return None

    # Twig comments (`{# ... #}`) --------------------------------------------

    def p_twig_comment(self, node: Node) -> Doc:
        raw = node.text or ""
        od = node.open_delim or "{#"
        cd = node.close_delim or "#}"

        if not raw.strip():
            pad = self.delim_pad()
            return f"{od}{pad}{cd}"

        stripped = raw.strip()
        if is_placeholder_comment(stripped):
            return f"{{# {stripped} #}}"
        # Preserve Drupal / PHP-style docblocks (`{# /** ... */ #}`) verbatim (only align outer indent).
        if stripped.startswith("/**"):
            return self._format_docblock_comment(od, cd, raw)

        # Single-line comment
        if "\n" not in raw and "\r" not in raw:
            if not self.settings.comment_space:
                return f"{od}{raw}{cd}"
            pad = self.delim_pad()
            open_pad = " " if (pad or (od == "{#" and stripped[0] in ("-", "~"))) else ""
            close_pad = " " if (pad or (cd == "#}" and stripped[-1] in ("-", "~"))) else ""
            if self.settings.comment_wrap and _reflowable_comment_line(stripped):
                # Check if single-line comment fits within width; if too long, wrap as multiline block!
                one_line = f"{od}{open_pad}{stripped}{close_pad}{cd}"
                if len(one_line) <= self.settings.width:
                    return one_line
                words = stripped.split()
                if len(words) > 1:
                    return [od, indent([HARDLINE, Wrapped("", words, None)]), HARDLINE, cd]
            return f"{od}{open_pad}{stripped}{close_pad}{cd}"

        # Multiline comment
        return self._format_multiline_comment(od, cd, raw)

    def _format_docblock_comment(self, od: str, cd: str, raw: str) -> Doc:
        lines = re.split(r"\r\n|\r|\n", raw)
        # Keep lines relative to the `/**` line's margin (preserving the standard Drupal 1-space indent).
        non_empty = [ln for ln in lines if ln.strip()]
        if not non_empty:
            return f"{od}{raw}{cd}"
        first_star = next((ln for ln in non_empty if ln.strip().startswith("/**")), non_empty[0])
        base_margin = len(first_star) - len(first_star.lstrip(" \t"))
        out: list[Doc] = [od]
        # Strip leading/trailing empty lines around the docblock if present.
        start_idx = 0
        end_idx = len(lines)
        while start_idx < end_idx and not lines[start_idx].strip():
            start_idx += 1
        while end_idx > start_idx and not lines[end_idx - 1].strip():
            end_idx -= 1
        for ln in lines[start_idx:end_idx]:
            out.append(HARDLINE)
            if not ln.strip():
                continue
            dedented = ln[base_margin:] if len(ln) >= base_margin and not ln[:base_margin].strip() else ln.lstrip()
            # Keep single leading space before `/**` and `*` like Drupal docblocks (` /**`, `  *`).
            if dedented.startswith("/**"):
                out.append(" " + dedented.rstrip())
            elif dedented.startswith("*"):
                out.append("  " + dedented.rstrip())
            else:
                out.append(" " + dedented.rstrip())
        out.append(HARDLINE)
        out.append(cd)
        return out

    def _format_multiline_comment(self, od: str, cd: str, raw: str) -> Doc:
        lines = re.split(r"\r\n|\r|\n", raw)
        # Trim empty leading/trailing lines inside `{# ... #}`
        while lines and not lines[0].strip():
            lines.pop(0)
        while lines and not lines[-1].strip():
            lines.pop()
        if not lines:
            return f"{od}{self.delim_pad()}{cd}"

        if not self.settings.comment_space and not self.settings.comment_wrap:
            return self.literal_multiline(f"{od}{raw}{cd}")

        # Dedent content lines by their shared minimum indent.
        non_empty = [ln for ln in lines if ln.strip()]
        margin = min((len(ln) - len(ln.lstrip(" \t")) for ln in non_empty), default=0)
        dedented = [ln[margin:].rstrip() if ln.strip() else "" for ln in lines]

        if not self.settings.comment_wrap:
            body_doc = join(HARDLINE, dedented)
            return [od, indent([HARDLINE, body_doc]), HARDLINE, cd]

        # Group consecutive reflowable prose lines into paragraphs; keep code/lists/URLs/indented/TODOs intact.
        segments: list[Doc] = []
        paragraph: list[str] = []

        def flush() -> None:
            if paragraph:
                words = [w for line in paragraph for w in line.split()]
                segments.append(Wrapped("", words, None))
                paragraph.clear()

        for ln in dedented:
            if not ln:
                flush()
                segments.append("")
            elif _reflowable_comment_line(ln):
                paragraph.append(ln)
            else:
                flush()
                segments.append(ln)
        flush()

        body_doc = join(HARDLINE, segments)
        return [od, indent([HARDLINE, body_doc]), HARDLINE, cd]

    # Simple token handlers --------------------------------------------------

    def p_text(self, node: Node) -> Doc:
        return self.literal_multiline(node.text or "")

    def p_name(self, node: Node) -> Doc:
        return node.text or ""

    def p_keyword(self, node: Node) -> Doc:
        return node.text or node.tag

    def p_number_literal(self, node: Node) -> Doc:
        return node.text or ""

    def p_bool_literal(self, node: Node) -> Doc:
        return node.text or ""

    def p_null_literal(self, node: Node) -> Doc:
        return node.text or ""

    def p_string_literal(self, node: Node) -> Doc:
        txt = node.text or ""
        if "\n" in txt or "\r" in txt:
            return [self.literal_multiline(txt), BREAK_PARENT]
        return txt

    def p_punct(self, node: Node) -> Doc:
        return node.text or ""

    def p_raw_token(self, node: Node) -> Doc:
        return node.text or ""

    def p_empty_expr(self, node: Node) -> Doc:
        return ""

    def p_twig_verbatim(self, node: Node) -> Doc:
        open_n, body_n, close_n = node.children
        pad = self.delim_pad()
        open_kw = open_n.text or open_n.tag
        close_kw = close_n.text or close_n.tag
        open_str = f"{open_n.open_delim}{pad}{open_kw}{pad}{open_n.close_delim}"
        close_str = f"{close_n.open_delim}{pad}{close_kw}{pad}{close_n.close_delim}"
        body = body_n.text or ""
        return self.literal_multiline(open_str + body + close_str)

    @staticmethod
    def is_multiline_source(node: Node) -> bool:
        return node.has_flag(FLAG_MULTILINE)


def _reflowable_comment_line(line: str) -> bool:
    if not line or line[0] in (" ", "\t"):
        return False
    stripped = line.strip()
    if not stripped:
        return False
    if stripped.startswith(("*", "#", "//", "<!--", "<", "{%", "{{")):
        return False
    if stripped.endswith((";", "{", "}", "%}", "}}")) or "=>" in stripped:
        return False
    if _URL.search(stripped) or _LIST_ITEM.match(stripped):
        return False
    if stripped.upper().startswith(("TODO", "FIXME", "NOTE:", "XXX", "@")):
        return False
    if stripped.lower().startswith("prettytwig-"):
        return False
    return True
