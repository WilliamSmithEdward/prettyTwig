"""Pure-Python zero-dependency Twig 1/2/3 and template-aware HTML parser.

Parsing runs in three stages:
1. Outer template scanner: splits raw source into text spans, Twig print
   ``{{ ... }}``, Twig tags ``{% ... %}``, Twig comments ``{# ... #}``, and
   ``{% verbatim %}`` / ``{% raw %}`` blocks while honoring string literals
   and ``"#{...}"`` interpolation inside Twig delimiters.
2. Twig tag and expression parser: parses expressions with Twig's official
   operator precedence (Pratt parser) and pairs Twig block tags into a nested
   syntax tree.
3. Template-aware HTML builder (when HTML formatting is active): parses HTML
   elements, attributes (including embedded Twig tags/prints inside attribute
   values and tag headers), void/foreign/raw elements, and gracefully keeps
   cross-branch HTML open/close tags as standalone tag nodes.
"""

from __future__ import annotations

import bisect
import re
from dataclasses import dataclass

from prettytwig.settings import BlockTagSpec, Settings
from prettytwig.syntax import (
    FLAG_BOOLEAN_ATTR,
    FLAG_FOREIGN,
    FLAG_HAD_BLANK_BEFORE,
    FLAG_MULTILINE,
    FLAG_PLAIN_DOUBLE,
    FLAG_PLAIN_SINGLE,
    FLAG_RAW_BODY,
    FLAG_SELF_CLOSING,
    FLAG_SHORT_BLOCK,
    FLAG_SPACE_BEFORE,
    FLAG_TRAILING_COMMA,
    FLAG_UNQUOTED,
    Node,
    SourceFile,
    detect_eol,
)


class TwigSyntaxError(ValueError):
    """The template does not parse cleanly as Twig, so it is not formatted.

    ``line`` and ``column`` are 1-based and point at the first syntax error.
    """

    def __init__(self, line: int, column: int, hint: str = "") -> None:
        super().__init__(f"syntax error at line {line}, column {column}{hint}")
        self.line = line
        self.column = column


# ---------------------------------------------------------------------------
# Block tag definitions (core Twig + Symfony, Drupal, Craft CMS, Shopware)
# ---------------------------------------------------------------------------

# Core Twig block tags: an unclosed core block is always a syntax error.
CORE_BLOCK_TAGS: dict[str, tuple[frozenset[str], str]] = {
    "if": (frozenset({"elseif", "else"}), "endif"),
    "for": (frozenset({"else"}), "endfor"),
    "block": (frozenset(), "endblock"),
    "macro": (frozenset(), "endmacro"),
    "embed": (frozenset(), "endembed"),
    "apply": (frozenset(), "endapply"),
    "filter": (frozenset(), "endfilter"),
    "autoescape": (frozenset(), "endautoescape"),
    "sandbox": (frozenset(), "endsandbox"),
    "with": (frozenset(), "endwith"),
    "spaceless": (frozenset(), "endspaceless"),
    "guard": (frozenset({"else"}), "endguard"),
}

# Well-known ecosystem block tags (Symfony, Drupal, Craft CMS, Shopware, Grav).
# Some (like Craft's css/js/html/script/style/tag/cache/component) can appear in
# either block form (with matching end...) or single-tag inline form.
EXTENSION_BLOCK_TAGS: dict[str, tuple[frozenset[str], str]] = {
    "trans": (frozenset({"plural"}), "endtrans"),
    "cache": (frozenset(), "endcache"),
    "switch": (frozenset({"case", "default"}), "endswitch"),
    "nav": (frozenset(), "endnav"),
    "ifchildren": (frozenset(), "endifchildren"),
    "stopwatch": (frozenset(), "endstopwatch"),
    "component": (frozenset(), "endcomponent"),
    "css": (frozenset(), "endcss"),
    "js": (frozenset(), "endjs"),
    "html": (frozenset(), "endhtml"),
    "script": (frozenset(), "endscript"),
    "style": (frozenset(), "endstyle"),
    "tag": (frozenset(), "endtag"),
    "namespace": (frozenset(), "endnamespace"),
    "minify": (frozenset(), "endminify"),
    "sw_silent_feature_call": (frozenset(), "endsw_silent_feature_call"),
    "capture": (frozenset(), "endcapture"),
    "markdown": (frozenset(), "endmarkdown"),
}

# Tags whose body is raw CSS/JS/text rather than HTML.
RAW_BODY_TWIG_TAGS: frozenset[str] = frozenset({"css", "js", "script", "style"})

# Extension tags that also have a valid single-tag (inline) form in Craft/Symfony.
DUAL_FORM_EXTENSION_TAGS: frozenset[str] = frozenset(
    {"css", "js", "html", "script", "style", "tag", "component", "trans", "cache", "namespace"}
)

# Standalone core tags that never open a block.
STANDALONE_TAGS: frozenset[str] = frozenset(
    {
        "extends",
        "sw_extends",
        "use",
        "include",
        "sw_include",
        "import",
        "from",
        "do",
        "flush",
        "deprecated",
        "trans_default_domain",
        "form_theme",
        "types",
        "props",
        "line",
        "paginate",
        "header",
        "redirect",
        "requirelogin",
        "requireguest",
        "requirepermission",
        "requireadmin",
        "exit",
        "hook",
        "dd",
        "sw_icon",
        "sw_thumbnails",
        "parent",
    }
)

# HTML tag sets.
HTML_VOID_ELEMENTS: frozenset[str] = frozenset(
    {
        "area",
        "base",
        "br",
        "col",
        "embed",
        "hr",
        "img",
        "input",
        "link",
        "meta",
        "param",
        "source",
        "track",
        "wbr",
    }
)

HTML_RAW_TEXT_ELEMENTS: frozenset[str] = frozenset({"script", "style"})
HTML_WHITESPACE_VERBATIM_ELEMENTS: frozenset[str] = frozenset({"pre", "textarea"})
HTML_FOREIGN_ROOTS: frozenset[str] = frozenset({"svg", "math"})
_HTML_RAW_SCAN_ELEMENTS: frozenset[str] = frozenset({"script", "style", "textarea"})
_RAW_CLOSE_RE: dict[str, re.Pattern[str]] = {
    "script": re.compile(r"</script[ \t\r\n]*>", re.IGNORECASE),
    "style": re.compile(r"</style[ \t\r\n]*>", re.IGNORECASE),
    "textarea": re.compile(r"</textarea[ \t\r\n]*>", re.IGNORECASE),
}


# ---------------------------------------------------------------------------
# Line/column index (computed lazily on errors)
# ---------------------------------------------------------------------------


class _LineIndex:
    __slots__ = ("_source", "_starts")

    def __init__(self, source: str) -> None:
        self._source = source
        self._starts: list[int] | None = None

    def pos(self, offset: int) -> tuple[int, int]:
        starts = self._starts
        if starts is None:
            starts = [0]
            src = self._source
            idx = 0
            n = len(src)
            while idx < n:
                ch = src[idx]
                if ch == "\n":
                    starts.append(idx + 1)
                elif ch == "\r":
                    if idx + 1 < n and src[idx + 1] == "\n":
                        idx += 1
                    starts.append(idx + 1)
                idx += 1
            self._starts = starts
        row = bisect.bisect_right(starts, offset) - 1
        col = offset - starts[row] + 1
        return row + 1, col


# ---------------------------------------------------------------------------
# Stage 1: Outer template scanner
# ---------------------------------------------------------------------------

_OPEN_DELIM_RE = re.compile(r"\{\{|\{%|\{#")
_VERBATIM_OPEN_RE = re.compile(r"^\s*(verbatim|raw)\s*$", re.IGNORECASE)


@dataclass(slots=True)
class _RawSeg:
    kind: str  # "text" | "print" | "tag" | "comment" | "verbatim"
    start: int
    end: int
    open_delim: str = ""
    close_delim: str = ""
    inner: str = ""
    inner_start: int = 0
    # For verbatim blocks: open tag metadata and close tag metadata
    end_open_delim: str = ""
    end_close_delim: str = ""
    verb_tag: str = ""
    verb_end_tag: str = ""


def _scan_template(source: str, lines: _LineIndex) -> list[_RawSeg]:
    segs: list[_RawSeg] = []
    n = len(source)
    pos = 0
    search = _OPEN_DELIM_RE.search

    while pos < n:
        match = search(source, pos)
        if match is None:
            if pos < n:
                segs.append(_RawSeg("text", pos, n, inner=source[pos:n]))
            break
        start = match.start()
        if start > pos:
            segs.append(_RawSeg("text", pos, start, inner=source[pos:start]))
        delim = match.group(0)
        after_open = start + 2
        trim_open = ""
        if after_open < n and source[after_open] in ("-", "~"):
            # Do not treat `{{-1}}` as a trim modifier only if followed immediately?
            # In Twig, `{{-` is ALWAYS whitespace control (negative numbers need `{{ -1 }}`).
            trim_open = source[after_open]
            after_open += 1
        open_delim = delim + trim_open

        if delim == "{#":
            close_idx = source.find("#}", after_open)
            if close_idx < 0:
                line, col = lines.pos(start)
                raise TwigSyntaxError(line, col, ": unclosed Twig comment '{#'")
            trim_close = ""
            inner_end = close_idx
            if inner_end > after_open and source[inner_end - 1] in ("-", "~"):
                trim_close = source[inner_end - 1]
                inner_end -= 1
            end = close_idx + 2
            segs.append(
                _RawSeg(
                    "comment",
                    start,
                    end,
                    open_delim=open_delim,
                    close_delim=trim_close + "#}",
                    inner=source[after_open:inner_end],
                    inner_start=after_open,
                )
            )
            pos = end
            continue

        close_pair = "}}" if delim == "{{" else "%}"
        close_idx = _find_twig_close(source, after_open, close_pair, lines, start)
        trim_close = ""
        inner_end = close_idx
        if inner_end > after_open and source[inner_end - 1] in ("-", "~"):
            # Avoid misreading `-%}` inside e.g. `{% set x = a -%}`? In Twig, `-%}` and `~%}`
            # and `-}}` and `~}}` at the end of a tag are ALWAYS whitespace control trimmers.
            trim_close = source[inner_end - 1]
            inner_end -= 1
        end = close_idx + 2
        inner = source[after_open:inner_end]
        close_delim = trim_close + close_pair

        if delim == "{%":
            s_inner = inner.strip()
            if s_inner and s_inner[0] in "vVrR" and s_inner.lower() in ("verbatim", "raw"):
                vtag = s_inner
                vend_lower = "end" + vtag.lower()
                end_re = re.compile(
                    r"\{%([-~]?)\s*(" + re.escape(vend_lower) + r")\s*([-~]?)%\}",
                    re.IGNORECASE,
                )
                end_match = end_re.search(source, end)
                if end_match is None:
                    line, col = lines.pos(start)
                    raise TwigSyntaxError(line, col, f": unclosed '{{% {vtag} %}}' block")
                body = source[end : end_match.start()]
                segs.append(
                    _RawSeg(
                        "verbatim",
                        start,
                        end_match.end(),
                        open_delim=open_delim,
                        close_delim=close_delim,
                        inner=body,
                        inner_start=end,
                        end_open_delim="{%" + end_match.group(1),
                        end_close_delim=end_match.group(3) + "%}",
                        verb_tag=vtag,
                        verb_end_tag=end_match.group(2),
                    )
                )
                pos = end_match.end()
                continue

        segs.append(
            _RawSeg(
                "print" if delim == "{{" else "tag",
                start,
                end,
                open_delim=open_delim,
                close_delim=close_delim,
                inner=inner,
                inner_start=after_open,
            )
        )
        pos = end

    return segs


_TAG_CLOSE_SCAN_RE = re.compile(r"'[^'\\]*'|\"[^\"\\#]*\"|%\}|['\"\\#]")
_PRINT_CLOSE_SCAN_RE = re.compile(r"'[^'\\]*'|\"[^\"\\#]*\"|\{|\}\}|['\"\\#]")


def _find_twig_close(source: str, pos: int, close_pair: str, lines: _LineIndex, open_offset: int) -> int:
    """Find matching ``}}`` or ``%}`` while skipping strings, ``#{...}``, and nested ``{...}``."""
    is_print = close_pair == "}}"
    # Fast C path 1: no quotes or nested `{` before closer.
    quick = source.find(close_pair, pos)
    if quick >= 0:
        span = source[pos:quick]
        if "'" not in span and '"' not in span and (not is_print or "{" not in span):
            return quick
    # Fast C path 2: jump over complete plain single/double quoted strings in C.
    scan = _PRINT_CLOSE_SCAN_RE.search if is_print else _TAG_CLOSE_SCAN_RE.search
    i = pos
    while True:
        m = scan(source, i)
        if m is None:
            line, col = lines.pos(open_offset)
            kind = "print '{{'" if is_print else "tag '{%'"
            raise TwigSyntaxError(line, col, f": unclosed Twig {kind}")
        tok = m.group(0)
        if tok == close_pair:
            return m.start()
        if len(tok) >= 2:
            i = m.end()
            continue
        # Hit escaped/interpolated string, unclosed quote, or `{` -> fall through to full scanner.
        i = m.start()
        break

    n = len(source)
    c0, c1 = close_pair[0], close_pair[1]
    interp_stack: list[int] = []
    brace_depth = 0
    quote = ""
    while i < n:
        ch = source[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if quote == '"' and ch == "#" and i + 1 < n and source[i + 1] == "{":
                interp_stack.append(1)
                quote = ""
                i += 2
                continue
            if ch == quote:
                quote = ""
            i += 1
            continue

        if ch == "'" or ch == '"':
            quote = ch
            i += 1
            continue

        if interp_stack:
            if ch == "{":
                interp_stack[-1] += 1
                i += 1
                continue
            if ch == "}":
                interp_stack[-1] -= 1
                if interp_stack[-1] == 0:
                    interp_stack.pop()
                    quote = '"'
                i += 1
                continue
            i += 1
            continue

        if is_print:
            if ch == "{":
                brace_depth += 1
                i += 1
                continue
            if ch == "}":
                if brace_depth > 0:
                    brace_depth -= 1
                    i += 1
                    continue
                if i + 1 < n and source[i + 1] == "}":
                    return i
                i += 1
                continue
            i += 1
            continue

        if ch == c0 and i + 1 < n and source[i + 1] == c1:
            return i
        i += 1

    line, col = lines.pos(open_offset)
    kind = "print '{{'" if is_print else "tag '{%'"
    raise TwigSyntaxError(line, col, f": unclosed Twig {kind}")


# ---------------------------------------------------------------------------
# Stage 2a: Twig expression lexer
# ---------------------------------------------------------------------------

_FAST_LEX_RE = re.compile(
    r"([A-Za-z_][A-Za-z0-9_]*)"
    r"|([()\[\]{},])"
    r"|'([^']*)'"
    r'|"([^"]*)"'
    r"|(===|!==|<=>|\.\.\.|\*\*|//|==|!=|<=|>=|\?\?|\?:|=>|\.\.)"
    r"|([.:=?])"
    r"|([|~+\-*/%<>])"
    r"|(\d(?:_?\d)*(?:\.(?!\.)\d(?:_?\d)*)?(?:[eE][+-]?\d(?:_?\d)*)?)"
    r"|([A-Za-z_\x7f-\U0010ffff][A-Za-z0-9_\x7f-\U0010ffff]*)"
)

_MASTER_LEX_RE = re.compile(
    r"[ \t\r\n]+"
    r"|([A-Za-z_][A-Za-z0-9_]*)"
    r"|([()\[\]{},])"
    r"|'([^'\\]*)'"
    r'|"([^"\\#]*)"'
    r"|(['\"])"
    r"|(===|!==|<=>|\.\.\.|\*\*|//|==|!=|<=|>=|\?\?|\?:|=>|\.\.)"
    r"|([.:=?])"
    r"|([|~+\-*/%<>])"
    r"|(\d(?:_?\d)*(?:\.(?!\.)\d(?:_?\d)*)?(?:[eE][+-]?\d(?:_?\d)*)?)"
    r"|([A-Za-z_\x7f-\U0010ffff][A-Za-z0-9_\x7f-\U0010ffff]*)"
)

_BITWISE_WORDS = frozenset({"b-and", "b-or", "b-xor"})


@dataclass(slots=True)
class _Tok:
    kind: str  # "ident", "number", "string", "interp_string", "op", "punct", "eof"
    text: str
    start: int
    end: int
    quote: str = ""
    plain: bool = False


def _lex_expr(text: str, base_offset: int, lines: _LineIndex) -> list[_Tok]:
    if "\\" not in text and "#{" not in text:
        tokens: list[_Tok] = []
        append = tokens.append
        tok_cls = _Tok
        prev_end = 0
        n = len(text)
        for m in _FAST_LEX_RE.finditer(text):
            start, end = m.span()
            if start != prev_end:
                if not (start == prev_end + 1 and text[prev_end] == " ") and not text[prev_end:start].isspace():
                    return _lex_expr_slow(text, base_offset, lines)
            prev_end = end
            g = m.lastindex
            raw = text[start:end]
            if g == 1:
                if (raw == "b" or raw == "B") and end < n and text[end] == "-":
                    return _lex_expr_slow(text, base_offset, lines)
                append(tok_cls("ident", raw, base_offset + start, base_offset + end))
            elif g == 2 or g == 6:
                append(tok_cls("punct", raw, base_offset + start, base_offset + end))
            elif g == 3:
                append(tok_cls("string", raw, base_offset + start, base_offset + end, "'", '"' not in raw))
            elif g == 4:
                append(tok_cls("string", raw, base_offset + start, base_offset + end, '"', "'" not in raw))
            elif g == 5 or g == 7:
                append(tok_cls("op", raw, base_offset + start, base_offset + end))
            elif g == 8:
                append(tok_cls("number", raw, base_offset + start, base_offset + end))
            else:
                append(tok_cls("ident", raw, base_offset + start, base_offset + end))
        if prev_end < n and not text[prev_end:].isspace():
            return _lex_expr_slow(text, base_offset, lines)
        append(tok_cls("eof", "", base_offset + n, base_offset + n))
        return tokens
    return _lex_expr_slow(text, base_offset, lines)


def _lex_expr_slow(text: str, base_offset: int, lines: _LineIndex) -> list[_Tok]:
    tokens: list[_Tok] = []
    n = len(text)
    i = 0
    match_fn = _MASTER_LEX_RE.match
    append = tokens.append
    tok_cls = _Tok

    while i < n:
        m = match_fn(text, i)
        if m is None:
            line, col = lines.pos(base_offset + i)
            raise TwigSyntaxError(line, col, f": unexpected character {text[i]!r} in Twig expression")
        g = m.lastindex
        end = m.end()
        if g is None:
            i = end
            continue
        if g == 1:
            word = text[i:end]
            # Handle bitwise operators `b-and`, `b-or`, `b-xor` (case-insensitive).
            if (
                (word == "b" or word == "B")
                and end < n
                and text[end] == "-"
            ):
                m2 = match_fn(text, end + 1)
                if m2 is not None and m2.lastindex == 1:
                    end2 = m2.end()
                    cand = text[i:end2]
                    if cand.lower() in _BITWISE_WORDS:
                        append(tok_cls("op", cand, base_offset + i, base_offset + end2))
                        i = end2
                        continue
            append(tok_cls("ident", word, base_offset + i, base_offset + end))
            i = end
        elif g == 2 or g == 7:
            append(tok_cls("punct", text[i:end], base_offset + i, base_offset + end))
            i = end
        elif g == 3:
            raw = text[i:end]
            append(tok_cls("string", raw, base_offset + i, base_offset + end, "'", '"' not in raw))
            i = end
        elif g == 4:
            raw = text[i:end]
            append(tok_cls("string", raw, base_offset + i, base_offset + end, '"', "'" not in raw))
            i = end
        elif g == 5:
            tok, i = _lex_string(text, i, base_offset, lines)
            append(tok)
        elif g == 6 or g == 8:
            append(tok_cls("op", text[i:end], base_offset + i, base_offset + end))
            i = end
        elif g == 9:
            append(tok_cls("number", text[i:end], base_offset + i, base_offset + end))
            i = end
        else:
            # g == 10: non-ASCII identifier
            append(tok_cls("ident", text[i:end], base_offset + i, base_offset + end))
            i = end

    append(tok_cls("eof", "", base_offset + n, base_offset + n))
    return tokens


def _lex_string(text: str, start: int, base_offset: int, lines: _LineIndex) -> tuple[_Tok, int]:
    quote = text[start]
    n = len(text)
    i = start + 1
    has_interp = False
    has_escape = False
    has_other_quote = False
    other_quote = "'" if quote == '"' else '"'
    # Stack of (brace_depth, saved_quote_to_restore_on_close) for nested `#{ ... }`.
    interp_stack: list[tuple[int, str]] = []
    sub_quote = ""

    while i < n:
        ch = text[i]
        if interp_stack:
            if sub_quote:
                if ch == "\\":
                    i += 2
                    continue
                if sub_quote == '"' and ch == "#" and i + 1 < n and text[i + 1] == "{":
                    interp_stack.append((1, sub_quote))
                    sub_quote = ""
                    i += 2
                    continue
                if ch == sub_quote:
                    sub_quote = ""
                i += 1
                continue
            if ch == "'" or ch == '"':
                sub_quote = ch
                i += 1
                continue
            if ch == "{":
                d, sq = interp_stack[-1]
                interp_stack[-1] = (d + 1, sq)
                i += 1
                continue
            if ch == "}":
                d, sq = interp_stack[-1]
                if d == 1:
                    interp_stack.pop()
                    sub_quote = sq
                else:
                    interp_stack[-1] = (d - 1, sq)
                i += 1
                continue
            i += 1
            continue

        if ch == "\\":
            has_escape = True
            i += 2
            continue
        if quote == '"' and ch == "#" and i + 1 < n and text[i + 1] == "{":
            has_interp = True
            interp_stack.append((1, ""))
            i += 2
            continue
        if ch == other_quote:
            has_other_quote = True
        if ch == quote:
            end = i + 1
            raw = text[start:end]
            if has_interp:
                return _Tok("interp_string", raw, base_offset + start, base_offset + end, quote='"'), end
            plain = not has_escape and not has_other_quote
            return _Tok("string", raw, base_offset + start, base_offset + end, quote=quote, plain=plain), end
        i += 1

    line, col = lines.pos(base_offset + start)
    raise TwigSyntaxError(line, col, ": unclosed string literal")


# ---------------------------------------------------------------------------
# Stage 2b: Twig expression parser (Pratt parser with exact Twig precedence)
# ---------------------------------------------------------------------------

# Official Twig CoreExtension operator precedence (higher binds tighter).
_INFIX_PREC: dict[str, tuple[int, bool]] = {
    "or": (10, False),
    "xor": (12, False),
    "and": (15, False),
    "b-or": (16, False),
    "b-xor": (17, False),
    "b-and": (18, False),
    "==": (20, False),
    "!=": (20, False),
    "===": (20, False),
    "!==": (20, False),
    "<=>": (20, False),
    "<": (20, False),
    ">": (20, False),
    ">=": (20, False),
    "<=": (20, False),
    "in": (20, False),
    "not in": (20, False),
    "matches": (20, False),
    "starts with": (20, False),
    "ends with": (20, False),
    "has some": (20, False),
    "has every": (20, False),
    "..": (25, False),
    "+": (30, False),
    "-": (30, False),
    "~": (30, False),
    "*": (60, False),
    "/": (60, False),
    "//": (60, False),
    "%": (60, False),
    "is": (100, False),
    "is not": (100, False),
    "**": (200, True),
    "??": (300, True),
}

_TWO_WORD_TESTS: frozenset[tuple[str, str]] = frozenset(
    {
        ("same", "as"),
        ("divisible", "by"),
        ("instance", "of"),
    }
)

_MAX_EXPR_DEPTH = 200


class _ExprParser:
    __slots__ = ("tokens", "pos", "tok", "lines", "source", "depth")

    def __init__(self, tokens: list[_Tok], source: str, lines: _LineIndex) -> None:
        self.tokens = tokens
        self.pos = 0
        self.tok = tokens[0]
        self.source = source
        self.lines = lines
        self.depth = 0

    def cur(self) -> _Tok:
        return self.tok

    def peek(self, offset: int = 1) -> _Tok:
        idx = self.pos + offset
        if idx < len(self.tokens):
            return self.tokens[idx]
        return self.tokens[-1]

    def at_eof(self) -> bool:
        return self.tok.kind == "eof"

    def advance(self) -> _Tok:
        tok = self.tok
        if tok.kind != "eof":
            nxt = self.pos + 1
            self.pos = nxt
            self.tok = self.tokens[nxt]
        return tok

    def reset_pos(self, pos: int) -> None:
        self.pos = pos
        self.tok = self.tokens[pos]

    def error(self, tok: _Tok, hint: str) -> TwigSyntaxError:
        line, col = self.lines.pos(tok.start)
        return TwigSyntaxError(line, col, f": {hint}")

    def expect_punct(self, text: str) -> _Tok:
        tok = self.tok
        if tok.text != text:
            raise self.error(tok, f"expected {text!r}, got {tok.text or 'end of tag'!r}")
        return self.advance()

    def parse_expr(self, min_prec: int = 0) -> Node:
        self.depth += 1
        if self.depth > _MAX_EXPR_DEPTH:
            raise self.error(self.tok, "expression nested too deeply")
        try:
            # Check arrow function at lowest precedence: `x => expr` or `(a, b) => expr` or `() => expr`.
            if min_prec == 0:
                arrow = self._try_arrow()
                if arrow is not None:
                    return arrow

            left = self._parse_prefix()
            while True:
                # Ternary has precedence 0 (lowest), right-associative.
                tok = self.tok
                if min_prec == 0 and tok.text in ("?", "?:"):
                    left = self._parse_ternary(left)
                    break

                op_info = self._peek_infix_op()
                if op_info is None:
                    break
                norm_op, raw_op, consume_count, prec, right_assoc = op_info
                if prec < min_prec:
                    break
                op_start = tok.start
                for _ in range(consume_count):
                    self.advance()

                if norm_op in ("is", "is not"):
                    left = self._parse_test(left, norm_op, raw_op)
                    continue

                if norm_op in ("has some", "has every"):
                    right = self.parse_expr(0)
                else:
                    next_min = prec if right_assoc else prec + 1
                    right = self.parse_expr(next_min)
                node = Node(
                    "binary_expr",
                    [left, right],
                    tag=norm_op,
                    text=raw_op,
                    start=left.start,
                    end=right.end,
                )
                if "\n" in self.source[op_start : right.end]:
                    node.set_flag(FLAG_MULTILINE)
                left = node
            # Assignment expression in Twig 3.15+ / 4 (`{% do b = 1 + 3 %}`, `{{ b = 1 + 3 }}`).
            if min_prec == 0 and self.tok.text == "=" and left.type == "name":
                self.advance()
                rhs = self.parse_expr(0)
                left = Node("binary_expr", [left, rhs], tag="=", text="=", start=left.start, end=rhs.end)
            return left
        finally:
            self.depth -= 1

    def _try_arrow(self) -> Node | None:
        tok = self.tok
        if tok.kind == "ident" and self.peek(1).text == "=>":
            param = self.advance()
            self.advance()  # =>
            body = self.parse_expr(0)
            pnode = Node("name", text=param.text, start=param.start, end=param.end)
            plist = Node("param_list", [pnode], start=param.start, end=param.end)
            return Node("arrow_expr", [plist, body], tag="bare", start=param.start, end=body.end)

        if tok.text == "(":
            # Look ahead to check if `(...)` is followed by `=>`.
            j = self.pos + 1
            n = len(self.tokens)
            valid = True
            while j < n and self.tokens[j].text != ")":
                t = self.tokens[j]
                if t.kind != "ident":
                    valid = False
                    break
                j += 1
                if j < n and self.tokens[j].text == ",":
                    j += 1
                    if j < n and self.tokens[j].text == ")":
                        break
                elif j < n and self.tokens[j].text != ")":
                    valid = False
                    break
            if valid and j + 1 < n and self.tokens[j].text == ")" and self.tokens[j + 1].text == "=>":
                start = tok.start
                self.advance()  # (
                params: list[Node] = []
                trailing = False
                while self.tok.text != ")":
                    p = self.advance()
                    params.append(Node("name", text=p.text, start=p.start, end=p.end))
                    if self.tok.text == ",":
                        self.advance()
                        if self.tok.text == ")":
                            trailing = True
                            break
                close = self.advance()  # )
                self.advance()  # =>
                body = self.parse_expr(0)
                plist = Node(
                    "param_list",
                    params,
                    start=start,
                    end=close.end,
                    flags=FLAG_TRAILING_COMMA if trailing else 0,
                )
                return Node("arrow_expr", [plist, body], tag="paren", start=start, end=body.end)
        return None

    def _parse_ternary(self, cond: Node) -> Node:
        tok = self.advance()
        if tok.text == "?:":
            else_expr = self.parse_expr(0)
            return Node(
                "ternary_expr",
                [cond, else_expr],
                tag="elvis",
                start=cond.start,
                end=else_expr.end,
            )
        # `cond ? then : else` or `cond ? then` (short ternary without `: else`)
        # Note: Twig also allows `cond ? : else` (with space between `?` and `:`).
        if self.tok.text == ":":
            self.advance()
            else_expr = self.parse_expr(0)
            return Node(
                "ternary_expr",
                [cond, else_expr],
                tag="elvis",
                start=cond.start,
                end=else_expr.end,
            )
        then_expr = self.parse_expr(0)
        if self.tok.text == ":":
            self.advance()
            else_expr = self.parse_expr(0)
            return Node(
                "ternary_expr",
                [cond, then_expr, else_expr],
                tag="full",
                start=cond.start,
                end=else_expr.end,
            )
        return Node(
            "ternary_expr",
            [cond, then_expr],
            tag="short",
            start=cond.start,
            end=then_expr.end,
        )

    def _peek_infix_op(self) -> tuple[str, str, int, int, bool] | None:
        tok = self.tok
        t0 = tok.text
        if tok.kind == "op":
            low = t0.lower()
            entry = _INFIX_PREC.get(low)
            if entry is not None:
                return low, t0, 1, entry[0], entry[1]
            return None
        if tok.kind == "ident":
            low0 = t0.lower()
            nxt = self.peek(1)
            if nxt.kind == "ident":
                low1 = nxt.text.lower()
                pair = f"{low0} {low1}"
                entry = _INFIX_PREC.get(pair)
                if entry is not None:
                    return pair, f"{t0} {nxt.text}", 2, entry[0], entry[1]
            entry = _INFIX_PREC.get(low0)
            if entry is not None:
                return low0, t0, 1, entry[0], entry[1]
        return None

    def _parse_test(self, left: Node, norm_op: str, raw_op: str) -> Node:
        t1 = self.tok
        if t1.kind != "ident":
            raise self.error(t1, "expected test name after 'is'")
        self.advance()
        t2 = self.tok
        is_two_word = False
        if t2.kind == "ident" and (t1.text.lower(), t2.text.lower()) in _TWO_WORD_TESTS:
            self.advance()
            name_node = Node("name", text=f"{t1.text} {t2.text}", start=t1.start, end=t2.end)
            is_two_word = True
        else:
            name_node = Node("name", text=t1.text, start=t1.start, end=t1.end)

        children = [left, name_node]
        end = name_node.end
        if self.tok.text == "(":
            args = self._parse_arg_list()
            children.append(args)
            end = args.end
        elif is_two_word and name_node.text and name_node.text.lower() in ("same as", "divisible by"):
            # Twig 3.15+ unparenthesized argument: `1 is same as 1`, `8 is divisible by 2`.
            arg = self._parse_prefix()
            children.append(Node("bare_test_arg", [arg], start=arg.start, end=arg.end))
            end = arg.end
        return Node("test_expr", children, tag=norm_op, text=raw_op, start=left.start, end=end)

    def _parse_prefix(self) -> Node:
        tok = self.tok
        if tok.kind == "ident" and tok.text.lower() == "not":
            self.advance()
            operand = self.parse_expr(50)
            return Node("unary_expr", [operand], tag="not", text=tok.text, start=tok.start, end=operand.end)
        if tok.kind == "op" and tok.text in ("+", "-"):
            self.advance()
            operand = self.parse_expr(150)
            return Node("unary_expr", [operand], tag=tok.text, text=tok.text, start=tok.start, end=operand.end)
        primary = self._parse_primary()
        return self._parse_postfix(primary)

    def _parse_primary(self) -> Node:
        tok = self.tok
        if tok.kind == "string":
            self.advance()
            flags = 0
            if tok.quote == '"' and tok.plain:
                flags |= FLAG_PLAIN_DOUBLE
            elif tok.quote == "'" and tok.plain:
                flags |= FLAG_PLAIN_SINGLE
            return Node(
                "string_literal",
                text=tok.text,
                open_delim=tok.quote,
                start=tok.start,
                end=tok.end,
                flags=flags,
            )

        if tok.kind == "interp_string":
            self.advance()
            return self._parse_interpolated_string(tok)

        if tok.kind == "number":
            self.advance()
            return Node("number_literal", text=tok.text, start=tok.start, end=tok.end)

        if tok.kind == "ident":
            self.advance()
            low = tok.text.lower()
            if low in ("true", "false"):
                return Node("bool_literal", text=tok.text, start=tok.start, end=tok.end)
            if low in ("null", "none"):
                return Node("null_literal", text=tok.text, start=tok.start, end=tok.end)
            return Node("name", text=tok.text, start=tok.start, end=tok.end)

        if tok.text == "(":
            start = tok.start
            self.advance()
            inner = self.parse_expr(0)
            close = self.expect_punct(")")
            return Node("paren_expr", [inner], start=start, end=close.end)

        if tok.text == "[":
            return self._parse_array()

        if tok.text == "{":
            return self._parse_hash()

        raise self.error(tok, f"unexpected token {tok.text or 'end of tag'!r}")

    def _parse_interpolated_string(self, tok: _Tok) -> Node:
        raw = tok.text
        inner = raw[1:-1]
        base = tok.start + 1
        parts: list[Node] = []
        n = len(inner)
        i = 0
        seg_start = 0

        while i < n:
            ch = inner[i]
            if ch == "\\":
                i += 2
                continue
            if ch == "#" and i + 1 < n and inner[i + 1] == "{":
                if i > seg_start:
                    parts.append(
                        Node("string_part", text=inner[seg_start:i], start=base + seg_start, end=base + i)
                    )
                expr_start = i + 2
                interp_stack: list[tuple[int, str]] = [(1, "")]
                j = expr_start
                sub_quote = ""
                while j < n and interp_stack:
                    c = inner[j]
                    if sub_quote:
                        if c == "\\":
                            j += 2
                            continue
                        if sub_quote == '"' and c == "#" and j + 1 < n and inner[j + 1] == "{":
                            interp_stack.append((1, sub_quote))
                            sub_quote = ""
                            j += 2
                            continue
                        if c == sub_quote:
                            sub_quote = ""
                        j += 1
                        continue
                    if c == "'" or c == '"':
                        sub_quote = c
                    elif c == "{":
                        d, sq = interp_stack[-1]
                        interp_stack[-1] = (d + 1, sq)
                    elif c == "}":
                        d, sq = interp_stack[-1]
                        if d == 1:
                            interp_stack.pop()
                            if not interp_stack:
                                break
                            sub_quote = sq
                        else:
                            interp_stack[-1] = (d - 1, sq)
                    j += 1
                expr_text = inner[expr_start:j]
                expr_toks = _lex_expr(expr_text, base + expr_start, self.lines)
                sub_parser = _ExprParser(expr_toks, self.source, self.lines)
                sub_parser.depth = self.depth
                expr_node = sub_parser.parse_expr(0)
                if not sub_parser.at_eof():
                    raise sub_parser.error(sub_parser.cur(), "unexpected token in string interpolation")
                parts.append(
                    Node("interpolation", [expr_node], start=base + i, end=base + j + 1)
                )
                i = j + 1
                seg_start = i
                continue
            i += 1

        if seg_start < n or not parts:
            parts.append(Node("string_part", text=inner[seg_start:n], start=base + seg_start, end=base + n))
        return Node("interpolated_string", parts, open_delim='"', start=tok.start, end=tok.end)

    def _parse_array(self) -> Node:
        open_tok = self.expect_punct("[")
        items: list[Node] = []
        trailing = False
        while self.tok.text != "]":
            if self.tok.kind == "eof":
                raise self.error(open_tok, "unclosed '['")
            if self.tok.text == "...":
                sp = self.advance()
                val = self.parse_expr(0)
                items.append(Node("spread_expr", [val], start=sp.start, end=val.end))
            else:
                items.append(self.parse_expr(0))
            if self.tok.text == ",":
                self.advance()
                if self.tok.text == "]":
                    trailing = True
                    break
            elif self.tok.text != "]":
                raise self.error(self.tok, "expected ',' or ']' in array literal")
        close = self.expect_punct("]")
        flags = FLAG_TRAILING_COMMA if trailing else 0
        if "\n" in self.source[open_tok.start : close.end]:
            flags |= FLAG_MULTILINE
        return Node("array_expr", items, start=open_tok.start, end=close.end, flags=flags)

    def _parse_hash(self) -> Node:
        open_tok = self.expect_punct("{")
        entries: list[Node] = []
        trailing = False
        while self.tok.text != "}":
            if self.tok.kind == "eof":
                raise self.error(open_tok, "unclosed '{'")
            if self.tok.text == "...":
                sp = self.advance()
                val = self.parse_expr(0)
                entries.append(Node("spread_expr", [val], start=sp.start, end=val.end))
            else:
                entry = self._parse_hash_entry()
                entries.append(entry)
            if self.tok.text == ",":
                self.advance()
                if self.tok.text == "}":
                    trailing = True
                    break
            elif self.tok.text != "}":
                raise self.error(self.tok, "expected ',' or '}' in hash literal")
        close = self.expect_punct("}")
        flags = FLAG_TRAILING_COMMA if trailing else 0
        if "\n" in self.source[open_tok.start : close.end]:
            flags |= FLAG_MULTILINE
        return Node("hash_expr", entries, start=open_tok.start, end=close.end, flags=flags)

    def _parse_hash_entry(self) -> Node:
        tok = self.tok
        # Computed expression key: `(expr): value`
        if tok.text == "(":
            key = self._parse_primary()
            self.expect_punct(":")
            val = self.parse_expr(0)
            return Node("hash_entry", [key, val], start=key.start, end=val.end)
        # Bare identifier (including keywords like `class`, `default`, `in`, `not`, `true`, `null`):
        # Either `key: value`, or Twig 3.15 shorthand `{key}` (followed by `,` or `}`).
        if tok.kind == "ident":
            nxt = self.peek(1)
            if nxt.text == ":":
                self.advance()
                self.advance()  # :
                key = Node("name", text=tok.text, start=tok.start, end=tok.end)
                val = self.parse_expr(0)
                return Node("hash_entry", [key, val], start=tok.start, end=val.end)
            if nxt.text in (",", "}"):
                self.advance()
                key = Node("name", text=tok.text, start=tok.start, end=tok.end)
                return Node("hash_entry", [key], tag="shorthand", start=tok.start, end=tok.end)
        # String, interpolated string, or number key (including negative numbers like `-1: 'a'`)
        if tok.kind in ("string", "interp_string", "number"):
            key = self._parse_primary()
            self.expect_punct(":")
            val = self.parse_expr(0)
            return Node("hash_entry", [key, val], start=key.start, end=val.end)
        if tok.kind == "op" and tok.text in ("+", "-") and self.peek(1).kind == "number":
            op = self.advance()
            num = self._parse_primary()
            key = Node("unary_expr", [num], tag=op.text, text=op.text, start=op.start, end=num.end)
            self.expect_punct(":")
            val = self.parse_expr(0)
            return Node("hash_entry", [key, val], start=key.start, end=val.end)
        raise self.error(tok, f"invalid hash key {tok.text!r}")

    def _parse_postfix(self, node: Node) -> Node:
        while True:
            tok = self.tok
            ttext = tok.text
            if ttext == ".":
                self.advance()
                attr = self.tok
                if attr.text == "(":
                    # Twig 3.15+ dynamic attribute access: `obj.(expr)`
                    attr_node = self._parse_primary()
                elif attr.kind in ("ident", "number"):
                    self.advance()
                    attr_node = Node(
                        "number_literal" if attr.kind == "number" else "name",
                        text=attr.text,
                        start=attr.start,
                        end=attr.end,
                    )
                else:
                    raise self.error(attr, "expected property name or index after '.'")
                node = Node("attr_expr", [node, attr_node], start=node.start, end=attr_node.end)
                if self.tok.text == "(":
                    args = self._parse_arg_list()
                    node = Node("call_expr", [node, args], start=node.start, end=args.end)
                continue

            if ttext == "(":
                args = self._parse_arg_list()
                node = Node("call_expr", [node, args], start=node.start, end=args.end)
                continue

            if ttext == "[":
                node = self._parse_subscript_or_slice(node)
                continue

            if ttext == "|":
                self.advance()
                fname = self._parse_dotted_name("expected filter name after '|'")
                children = [node, fname]
                end = fname.end
                if self.tok.text == "(":
                    args = self._parse_arg_list()
                    children.append(args)
                    end = args.end
                node = Node("filter_expr", children, start=node.start, end=end)
                continue

            break
        return node

    def _parse_dotted_name(self, err_msg: str) -> Node:
        tok = self.tok
        if tok.kind != "ident":
            raise self.error(tok, err_msg)
        self.advance()
        parts = [tok.text]
        end = tok.end
        while self.tok.text == "." and self.peek(1).kind == "ident":
            self.advance()
            nxt = self.advance()
            parts.append(nxt.text)
            end = nxt.end
        return Node("name", text=".".join(parts), start=tok.start, end=end)

    def _parse_subscript_or_slice(self, target: Node) -> Node:
        open_tok = self.expect_punct("[")
        if self.tok.text == ":":
            self.advance()
            start_node = Node("empty_expr", start=open_tok.end, end=open_tok.end)
            if self.tok.text == "]":
                end_node = Node("empty_expr", start=self.tok.start, end=self.tok.start)
            else:
                end_node = self.parse_expr(0)
            close = self.expect_punct("]")
            return Node("slice_expr", [target, start_node, end_node], start=target.start, end=close.end)

        first = self.parse_expr(0)
        if self.tok.text == ":":
            self.advance()
            if self.tok.text == "]":
                end_node = Node("empty_expr", start=self.tok.start, end=self.tok.start)
            else:
                end_node = self.parse_expr(0)
            close = self.expect_punct("]")
            return Node("slice_expr", [target, first, end_node], start=target.start, end=close.end)
        close = self.expect_punct("]")
        return Node("subscript_expr", [target, first], start=target.start, end=close.end)

    def _parse_arg_list(self) -> Node:
        open_tok = self.expect_punct("(")
        args: list[Node] = []
        trailing = False
        while self.tok.text != ")":
            if self.tok.kind == "eof":
                raise self.error(open_tok, "unclosed '('")
            if self.tok.text == "...":
                sp = self.advance()
                val = self.parse_expr(0)
                args.append(Node("spread_expr", [val], start=sp.start, end=val.end))
            elif self.tok.kind == "ident" and self.peek(1).text in ("=", ":"):
                name_tok = self.advance()
                sep_tok = self.advance()  # = or :
                val = self.parse_expr(0)
                key_node = Node("name", text=name_tok.text, start=name_tok.start, end=name_tok.end)
                args.append(
                    Node("named_arg", [key_node, val], text=sep_tok.text, start=name_tok.start, end=val.end)
                )
            else:
                args.append(self.parse_expr(0))
            if self.tok.text == ",":
                self.advance()
                if self.tok.text == ")":
                    trailing = True
                    break
            elif self.tok.text != ")":
                raise self.error(self.tok, "expected ',' or ')' in argument list")
        close = self.expect_punct(")")
        flags = FLAG_TRAILING_COMMA if trailing else 0
        if "\n" in self.source[open_tok.start : close.end]:
            flags |= FLAG_MULTILINE
        return Node("arg_list", args, start=open_tok.start, end=close.end, flags=flags)


# ---------------------------------------------------------------------------
# Stage 2c: Twig tag parser & block tree builder
# ---------------------------------------------------------------------------


_ASCII_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_SIMPLE_ATTR_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\.([A-Za-z_][A-Za-z0-9_]*)$")
_PRINT_KEYWORD_EXCLUSIONS = frozenset({"true", "false", "null", "none", "not"})
_SIMPLE_NOARG_TAGS: frozenset[str] = frozenset(
    {
        "else",
        "endif",
        "endfor",
        "endset",
        "endblock",
        "endmacro",
        "endembed",
        "endapply",
        "endfilter",
        "endautoescape",
        "endsandbox",
        "endwith",
        "endspaceless",
        "endcache",
        "endguard",
        "endtrans",
        "endswitch",
        "endnav",
        "endifchildren",
        "endstopwatch",
        "endcomponent",
        "endcss",
        "endjs",
        "endhtml",
        "endscript",
        "endstyle",
        "endtag",
        "endnamespace",
        "endminify",
        "endsw_silent_feature_call",
        "endcapture",
        "endmarkdown",
        "flush",
        "sandbox",
        "spaceless",
        "default",
    }
)


def _parse_print_seg(seg: _RawSeg, source: str, lines: _LineIndex) -> Node:
    inner = seg.inner
    stripped = inner.strip()
    if stripped:
        if _ASCII_IDENT_RE.match(stripped) is not None and stripped.lower() not in _PRINT_KEYWORD_EXCLUSIONS:
            off = seg.inner_start + inner.find(stripped)
            expr = Node("name", text=stripped, start=off, end=off + len(stripped))
            flags = FLAG_MULTILINE if "\n" in inner else 0
            return Node(
                "twig_print",
                [expr],
                open_delim=seg.open_delim,
                close_delim=seg.close_delim,
                start=seg.start,
                end=seg.end,
                flags=flags,
            )
        am = _SIMPLE_ATTR_RE.match(stripped)
        if am is not None:
            p1, p2 = am.group(1), am.group(2)
            if p1.lower() not in _PRINT_KEYWORD_EXCLUSIONS:
                off = seg.inner_start + inner.find(stripped)
                n1 = Node("name", text=p1, start=off, end=off + len(p1))
                p2_start = off + len(p1) + 1
                n2 = Node("name", text=p2, start=p2_start, end=p2_start + len(p2))
                expr = Node("attr_expr", [n1, n2], start=off, end=p2_start + len(p2))
                flags = FLAG_MULTILINE if "\n" in inner else 0
                return Node(
                    "twig_print",
                    [expr],
                    open_delim=seg.open_delim,
                    close_delim=seg.close_delim,
                    start=seg.start,
                    end=seg.end,
                    flags=flags,
                )

    toks = _lex_expr(inner, seg.inner_start, lines)
    if toks[0].kind == "eof":
        line, col = lines.pos(seg.start)
        raise TwigSyntaxError(line, col, ": empty '{{ }}' expression")
    ep = _ExprParser(toks, source, lines)
    expr = ep.parse_expr(0)
    if ep.tok.kind != "eof":
        raise ep.error(ep.tok, f"unexpected token {ep.tok.text!r} in '{{{{ ... }}}}'")
    flags = FLAG_MULTILINE if "\n" in inner else 0
    return Node(
        "twig_print",
        [expr],
        open_delim=seg.open_delim,
        close_delim=seg.close_delim,
        start=seg.start,
        end=seg.end,
        flags=flags,
    )


def _parse_tag_seg(seg: _RawSeg, source: str, lines: _LineIndex) -> Node:
    inner = seg.inner
    stripped = inner.strip()
    flags = FLAG_MULTILINE if "\n" in inner else 0
    if stripped:
        low = stripped.lower()
        if low in _SIMPLE_NOARG_TAGS:
            return Node(
                "twig_tag",
                tag=low,
                text=stripped,
                open_delim=seg.open_delim,
                close_delim=seg.close_delim,
                start=seg.start,
                end=seg.end,
                flags=flags,
            )
        if " " in stripped or "\t" in stripped:
            parts = stripped.split()
            if len(parts) == 2:
                kw_low = parts[0].lower()
                arg = parts[1]
                if kw_low in ("block", "endblock", "endmacro") and _ASCII_IDENT_RE.match(arg) is not None:
                    kw_pos = inner.find(parts[0])
                    nm_pos = inner.find(arg, kw_pos + len(parts[0]))
                    nm_start = seg.inner_start + nm_pos
                    nm_node = Node("name", text=arg, start=nm_start, end=nm_start + len(arg))
                    return Node(
                        "twig_tag",
                        [nm_node],
                        tag=kw_low,
                        text=parts[0],
                        open_delim=seg.open_delim,
                        close_delim=seg.close_delim,
                        start=seg.start,
                        end=seg.end,
                        flags=flags,
                    )
                if kw_low in ("if", "elseif"):
                    if _ASCII_IDENT_RE.match(arg) is not None and arg.lower() not in _PRINT_KEYWORD_EXCLUSIONS:
                        kw_pos = inner.find(parts[0])
                        nm_pos = inner.find(arg, kw_pos + len(parts[0]))
                        nm_start = seg.inner_start + nm_pos
                        expr_n = Node("name", text=arg, start=nm_start, end=nm_start + len(arg))
                        return Node(
                            "twig_tag",
                            [expr_n],
                            tag=kw_low,
                            text=parts[0],
                            open_delim=seg.open_delim,
                            close_delim=seg.close_delim,
                            start=seg.start,
                            end=seg.end,
                            flags=flags,
                        )
                    am = _SIMPLE_ATTR_RE.match(arg)
                    if am is not None:
                        p1, p2 = am.group(1), am.group(2)
                        if p1.lower() not in _PRINT_KEYWORD_EXCLUSIONS:
                            kw_pos = inner.find(parts[0])
                            nm_pos = inner.find(arg, kw_pos + len(parts[0]))
                            off = seg.inner_start + nm_pos
                            n1 = Node("name", text=p1, start=off, end=off + len(p1))
                            p2_start = off + len(p1) + 1
                            n2 = Node("name", text=p2, start=p2_start, end=p2_start + len(p2))
                            expr_n = Node("attr_expr", [n1, n2], start=off, end=p2_start + len(p2))
                            return Node(
                                "twig_tag",
                                [expr_n],
                                tag=kw_low,
                                text=parts[0],
                                open_delim=seg.open_delim,
                                close_delim=seg.close_delim,
                                start=seg.start,
                                end=seg.end,
                                flags=flags,
                            )
                if kw_low in ("extends", "sw_extends", "include", "sw_include") and len(arg) >= 2:
                    q = arg[0]
                    if q in ("'", '"') and arg[-1] == q and q not in arg[1:-1] and "\\" not in arg and "#{" not in arg:
                        kw_pos = inner.find(parts[0])
                        s_pos = inner.find(arg, kw_pos + len(parts[0]))
                        s_start = seg.inner_start + s_pos
                        s_flags = 0
                        if q == "'" and '"' not in arg:
                            s_flags = FLAG_PLAIN_SINGLE
                        elif q == '"' and "'" not in arg:
                            s_flags = FLAG_PLAIN_DOUBLE
                        s_node = Node(
                            "string_literal",
                            text=arg,
                            open_delim=q,
                            start=s_start,
                            end=s_start + len(arg),
                            flags=s_flags,
                        )
                        return Node(
                            "twig_tag",
                            [s_node],
                            tag=kw_low,
                            text=parts[0],
                            open_delim=seg.open_delim,
                            close_delim=seg.close_delim,
                            start=seg.start,
                            end=seg.end,
                            flags=flags,
                        )

    toks = _lex_expr(inner, seg.inner_start, lines)
    if toks[0].kind != "ident":
        line, col = lines.pos(seg.start)
        raise TwigSyntaxError(line, col, ": expected Twig tag name after '{%'")
    ep = _ExprParser(toks, source, lines)
    kw = ep.advance()
    tag = kw.text.lower()

    children = _parse_tag_body(tag, ep, seg, flags)
    node = Node(
        "twig_tag",
        children,
        tag=tag,
        text=kw.text,
        open_delim=seg.open_delim,
        close_delim=seg.close_delim,
        start=seg.start,
        end=seg.end,
        flags=flags,
    )
    if tag == "block" and len(children) >= 2:
        node.set_flag(FLAG_SHORT_BLOCK)
    return node


def _kw_node(tok: _Tok) -> Node:
    return Node("keyword", text=tok.text, tag=tok.text.lower(), start=tok.start, end=tok.end)


def _parse_tag_body(tag: str, ep: _ExprParser, seg: _RawSeg, flags: int) -> list[Node]:
    if tag in ("if", "elseif"):
        expr = ep.parse_expr(0)
        _ensure_tag_eof(ep, tag)
        return [expr]

    if tag in ("extends", "sw_extends", "do", "trans_default_domain", "switch", "plural"):
        expr = ep.parse_expr(0)
        _ensure_tag_eof(ep, tag)
        return [expr]

    if tag in (
        "else",
        "endif",
        "endfor",
        "endset",
        "endembed",
        "endapply",
        "endfilter",
        "endautoescape",
        "endsandbox",
        "endwith",
        "endspaceless",
        "endcache",
        "endguard",
        "endtrans",
        "endswitch",
        "endnav",
        "endifchildren",
        "endstopwatch",
        "endcomponent",
        "endcss",
        "endjs",
        "endhtml",
        "endscript",
        "endstyle",
        "endtag",
        "endnamespace",
        "endminify",
        "endsw_silent_feature_call",
        "endcapture",
        "endmarkdown",
        "flush",
        "sandbox",
        "spaceless",
        "default",
    ):
        if ep.at_eof():
            return []
        # Some tags allow an optional trailing name or clause (e.g. endmacro foo).
        return _parse_clause_seq(ep)

    if tag in ("endblock", "endmacro"):
        if ep.at_eof():
            return []
        name = ep.advance()
        if name.kind != "ident":
            raise ep.error(name, f"expected name after '{tag}'")
        _ensure_tag_eof(ep, tag)
        return [Node("name", text=name.text, start=name.start, end=name.end)]

    if tag == "block":
        name = ep.cur()
        if name.kind != "ident":
            raise ep.error(name, "expected block name")
        ep.advance()
        name_node = Node("name", text=name.text, start=name.start, end=name.end)
        if ep.at_eof():
            return [name_node]
        expr = ep.parse_expr(0)
        _ensure_tag_eof(ep, tag)
        return [name_node, expr]

    if tag == "for":
        targets: list[Node] = []
        t1 = ep.cur()
        if t1.kind != "ident":
            raise ep.error(t1, "expected loop variable name")
        ep.advance()
        targets.append(Node("name", text=t1.text, start=t1.start, end=t1.end))
        if ep.cur().text == ",":
            ep.advance()
            t2 = ep.cur()
            if t2.kind != "ident":
                raise ep.error(t2, "expected second loop variable name")
            ep.advance()
            targets.append(Node("name", text=t2.text, start=t2.start, end=t2.end))
        tlist = Node("target_list", targets, start=targets[0].start, end=targets[-1].end)
        in_tok = ep.cur()
        if in_tok.kind != "ident" or in_tok.text.lower() != "in":
            raise ep.error(in_tok, "expected 'in' in 'for' tag")
        ep.advance()
        seq_expr = ep.parse_expr(0)
        out: list[Node] = [tlist, _kw_node(in_tok), seq_expr]
        # Twig 1/2 allowed `{% for item in items if item.active %}`
        if ep.cur().kind == "ident" and ep.cur().text.lower() == "if":
            if_kw = ep.advance()
            cond = ep.parse_expr(0)
            out.extend([_kw_node(if_kw), cond])
        _ensure_tag_eof(ep, tag)
        return out

    if tag == "set":
        targets = []
        t1 = ep.cur()
        if t1.kind != "ident":
            raise ep.error(t1, "expected variable name after 'set'")
        ep.advance()
        targets.append(Node("name", text=t1.text, start=t1.start, end=t1.end))
        while ep.cur().text == ",":
            ep.advance()
            tn = ep.cur()
            if tn.kind != "ident":
                raise ep.error(tn, "expected variable name after ',' in 'set'")
            ep.advance()
            targets.append(Node("name", text=tn.text, start=tn.start, end=tn.end))
        tlist = Node("target_list", targets, start=targets[0].start, end=targets[-1].end)
        if ep.at_eof():
            # Capture block: `{% set foo %}...{% endset %}`
            if len(targets) != 1:
                raise ep.error(ep.cur(), "block 'set' takes a single variable name")
            return [tlist]
        eq = ep.expect_punct("=")
        vals: list[Node] = [ep.parse_expr(0)]
        while ep.cur().text == ",":
            ep.advance()
            vals.append(ep.parse_expr(0))
        _ensure_tag_eof(ep, tag)
        vlist = Node("expr_list", vals, start=vals[0].start, end=vals[-1].end)
        return [tlist, Node("punct", text="=", start=eq.start, end=eq.end), vlist]

    if tag == "macro":
        name = ep.cur()
        if name.kind != "ident":
            raise ep.error(name, "expected macro name")
        ep.advance()
        name_node = Node("name", text=name.text, start=name.start, end=name.end)
        open_p = ep.expect_punct("(")
        params: list[Node] = []
        trailing = False
        while ep.cur().text != ")":
            if ep.at_eof():
                raise ep.error(open_p, "unclosed '(' in macro")
            if ep.cur().text == "...":
                sp = ep.advance()
                ptok = ep.cur()
                if ptok.kind != "ident":
                    raise ep.error(ptok, "expected parameter name after '...' in macro")
                ep.advance()
                pnode = Node("name", text=ptok.text, start=ptok.start, end=ptok.end)
                params.append(Node("spread_expr", [pnode], start=sp.start, end=ptok.end))
            else:
                ptok = ep.cur()
                if ptok.kind != "ident":
                    raise ep.error(ptok, "expected parameter name in macro")
                ep.advance()
                pnode = Node("name", text=ptok.text, start=ptok.start, end=ptok.end)
                if ep.cur().text == "=":
                    ep.advance()
                    default_val = ep.parse_expr(0)
                    params.append(Node("param", [pnode, default_val], start=ptok.start, end=default_val.end))
                else:
                    params.append(Node("param", [pnode], start=ptok.start, end=ptok.end))
            if ep.cur().text == ",":
                ep.advance()
                if ep.cur().text == ")":
                    trailing = True
                    break
            elif ep.cur().text != ")":
                raise ep.error(ep.cur(), "expected ',' or ')' in macro parameters")
        close_p = ep.expect_punct(")")
        _ensure_tag_eof(ep, tag)
        pflags = FLAG_TRAILING_COMMA if trailing else 0
        if "\n" in ep.source[open_p.start : close_p.end]:
            pflags |= FLAG_MULTILINE
        plist = Node("param_list", params, start=open_p.start, end=close_p.end, flags=pflags)
        return [name_node, plist]

    if tag in ("include", "sw_include", "embed"):
        out = [ep.parse_expr(0)]
        if ep.cur().kind == "ident" and ep.cur().text.lower() == "ignore":
            ig = ep.advance()
            if ep.cur().kind != "ident" or ep.cur().text.lower() != "missing":
                raise ep.error(ep.cur(), f"expected 'missing' after 'ignore' in '{tag}'")
            ms = ep.advance()
            out.extend([_kw_node(ig), _kw_node(ms)])
        if ep.cur().kind == "ident" and ep.cur().text.lower() == "with":
            wt = ep.advance()
            out.append(_kw_node(wt))
            out.append(ep.parse_expr(0))
        if ep.cur().kind == "ident" and ep.cur().text.lower() == "only":
            on = ep.advance()
            out.append(_kw_node(on))
        _ensure_tag_eof(ep, tag)
        return out

    if tag == "import":
        tpl = ep.parse_expr(0)
        as_tok = ep.cur()
        if as_tok.kind != "ident" or as_tok.text.lower() != "as":
            raise ep.error(as_tok, "expected 'as' in 'import' tag")
        ep.advance()
        alias = ep.cur()
        if alias.kind != "ident":
            raise ep.error(alias, "expected alias name in 'import' tag")
        ep.advance()
        _ensure_tag_eof(ep, tag)
        return [tpl, _kw_node(as_tok), Node("name", text=alias.text, start=alias.start, end=alias.end)]

    if tag == "from":
        tpl = ep.parse_expr(0)
        imp_tok = ep.cur()
        if imp_tok.kind != "ident" or imp_tok.text.lower() != "import":
            raise ep.error(imp_tok, "expected 'import' in 'from' tag")
        ep.advance()
        items = _parse_import_items(ep)
        _ensure_tag_eof(ep, tag)
        return [tpl, _kw_node(imp_tok), items]

    if tag == "use":
        tpl = ep.parse_expr(0)
        if ep.at_eof():
            return [tpl]
        wt = ep.cur()
        if wt.kind != "ident" or wt.text.lower() != "with":
            raise ep.error(wt, "expected 'with' in 'use' tag")
        ep.advance()
        items = _parse_import_items(ep)
        _ensure_tag_eof(ep, tag)
        return [tpl, _kw_node(wt), items]

    if tag in ("apply", "filter"):
        chain = _parse_apply_chain(ep)
        _ensure_tag_eof(ep, tag)
        return [chain]

    if tag == "autoescape":
        if ep.at_eof():
            return []
        expr = ep.parse_expr(0)
        _ensure_tag_eof(ep, tag)
        return [expr]

    if tag == "with":
        if ep.at_eof():
            return []
        if ep.cur().kind == "ident" and ep.cur().text.lower() == "only" and ep.peek(1).kind == "eof":
            return [_kw_node(ep.advance())]
        out = [ep.parse_expr(0)]
        if ep.cur().kind == "ident" and ep.cur().text.lower() == "only":
            out.append(_kw_node(ep.advance()))
        _ensure_tag_eof(ep, tag)
        return out

    if tag == "deprecated":
        out = [ep.parse_expr(0)]
        while not ep.at_eof():
            tok = ep.cur()
            if tok.kind == "ident" and tok.text.lower() in ("package", "version"):
                out.append(_kw_node(ep.advance()))
                if ep.cur().text == "=":
                    eq = ep.advance()
                    out.append(Node("punct", text="=", start=eq.start, end=eq.end))
                out.append(ep.parse_expr(0))
            else:
                raise ep.error(tok, "unexpected token in 'deprecated' tag")
        return out

    if tag == "guard":
        kind_tok = ep.cur()
        if kind_tok.kind != "ident":
            raise ep.error(kind_tok, "expected 'function', 'filter', or 'test' in 'guard' tag")
        ep.advance()
        name_node = ep._parse_dotted_name("expected name in 'guard' tag")
        if not ep.at_eof():
            words = [name_node.text or ""]
            end_pos = name_node.end
            while not ep.at_eof() and ep.cur().kind == "ident":
                wt = ep.advance()
                words.append(wt.text)
                end_pos = wt.end
            name_node = Node("name", text=" ".join(words), start=name_node.start, end=end_pos)
        _ensure_tag_eof(ep, tag)
        return [_kw_node(kind_tok), name_node]

    if tag == "case":
        vals = [ep.parse_expr(0)]
        while ep.cur().text == ",":
            ep.advance()
            vals.append(ep.parse_expr(0))
        _ensure_tag_eof(ep, tag)
        return [Node("expr_list", vals, start=vals[0].start, end=vals[-1].end)]

    if tag == "types":
        return _parse_types_tag(ep)

    if tag == "props":
        items_list: list[Node] = []
        while not ep.at_eof():
            ptok = ep.cur()
            if ptok.kind != "ident":
                return _parse_clause_seq_from_start(seg, ep.source, ep.lines)
            ep.advance()
            pnode = Node("name", text=ptok.text, start=ptok.start, end=ptok.end)
            if ep.cur().text == "=":
                ep.advance()
                dval = ep.parse_expr(0)
                items_list.append(Node("param", [pnode, dval], start=ptok.start, end=dval.end))
            else:
                items_list.append(Node("param", [pnode], start=ptok.start, end=ptok.end))
            if ep.cur().text == ",":
                ep.advance()
                if ep.at_eof():
                    break
            elif not ep.at_eof():
                return _parse_clause_seq_from_start(seg, ep.source, ep.lines)
        return [Node("prop_list", items_list, start=seg.inner_start, end=seg.end)]

    # Generic / framework extension tags (`trans`, `cache`, `form_theme`, `nav`,
    # `paginate`, `types`, `css`, `js`, `html`, `tag`, `component`, `sw_icon`,
    # custom tags, etc.): parse into a clean structured clause sequence.
    return _parse_clause_seq(ep)


def _parse_types_tag(ep: _ExprParser) -> list[Node]:
    """Parse Twig 3.13+ ``{% types {name: 'type', opt?: 'int'} %}``."""
    if ep.cur().text != "{":
        return _parse_clause_seq(ep)
    open_tok = ep.expect_punct("{")
    entries: list[Node] = []
    trailing = False
    while ep.cur().text != "}":
        if ep.at_eof():
            raise ep.error(open_tok, "unclosed '{' in 'types' tag")
        ktok = ep.cur()
        if ktok.kind != "ident":
            raise ep.error(ktok, "expected variable name in 'types' tag")
        ep.advance()
        optional = False
        if ep.cur().text == "?:":
            ep.advance()
            optional = True
        elif ep.cur().text == "?" and ep.peek(1).text == ":":
            ep.advance()
            ep.advance()
            optional = True
        else:
            ep.expect_punct(":")
        val = ep.parse_expr(0)
        knode = Node("name", text=ktok.text, start=ktok.start, end=ktok.end)
        entries.append(
            Node(
                "type_entry",
                [knode, val],
                tag="optional" if optional else "required",
                start=ktok.start,
                end=val.end,
            )
        )
        if ep.cur().text == ",":
            ep.advance()
            if ep.cur().text == "}":
                trailing = True
                break
        elif ep.cur().text != "}":
            raise ep.error(ep.cur(), "expected ',' or '}' in 'types' tag")
    close_tok = ep.expect_punct("}")
    _ensure_tag_eof(ep, "types")
    flags = FLAG_TRAILING_COMMA if trailing else 0
    return [Node("type_map", entries, start=open_tok.start, end=close_tok.end, flags=flags)]


def _parse_clause_seq_from_start(seg: _RawSeg, source: str, lines: _LineIndex) -> list[Node]:
    toks = _lex_expr(seg.inner, seg.inner_start, lines)
    ep = _ExprParser(toks, source, lines)
    ep.advance()  # skip tag name
    return _parse_clause_seq(ep)


_CLAUSE_KEYWORDS: frozenset[str] = frozenset(
    {
        "with",
        "from",
        "into",
        "only",
        "ignore",
        "missing",
        "as",
        "using",
        "key",
        "globally",
        "for",
        "if",
        "unless",
        "until",
        "at",
        "in",
        "by",
        "to",
        "order",
        "limit",
        "offset",
        "tags",
        "ttl",
        "package",
        "version",
    }
)


def _parse_clause_seq(ep: _ExprParser) -> list[Node]:
    """Parse flexible extension tag clauses into keywords, punctuation, and expressions."""
    items: list[Node] = []
    while not ep.at_eof():
        tok = ep.cur()
        if tok.text in (",", "=", ":", ";"):
            ep.advance()
            items.append(Node("punct", text=tok.text, start=tok.start, end=tok.end))
            continue
        if (
            tok.kind == "ident"
            and tok.text.lower() in _CLAUSE_KEYWORDS
            and ep.peek(1).text not in ("(", ".", "[", "|", "==", "!=", "=", ":", ",")
        ):
            ep.advance()
            items.append(_kw_node(tok))
            continue
        saved_pos = ep.pos
        try:
            expr = ep.parse_expr(0)
            items.append(expr)
        except TwigSyntaxError:
            ep.reset_pos(saved_pos)
            raw = ep.advance()
            items.append(Node("raw_token", text=raw.text, start=raw.start, end=raw.end))
    return [Node("clause_seq", items)] if items else []


def _parse_import_items(ep: _ExprParser) -> Node:
    items: list[Node] = []
    start = ep.cur().start
    while True:
        ntok = ep.cur()
        if ntok.kind != "ident":
            raise ep.error(ntok, "expected identifier in import list")
        ep.advance()
        nnode = Node("name", text=ntok.text, start=ntok.start, end=ntok.end)
        if ep.cur().kind == "ident" and ep.cur().text.lower() == "as":
            as_tok = ep.advance()
            atok = ep.cur()
            if atok.kind != "ident":
                raise ep.error(atok, "expected alias after 'as'")
            ep.advance()
            anode = Node("name", text=atok.text, start=atok.start, end=atok.end)
            items.append(Node("import_item", [nnode, _kw_node(as_tok), anode], start=ntok.start, end=atok.end))
        else:
            items.append(Node("import_item", [nnode], start=ntok.start, end=ntok.end))
        if ep.cur().text == ",":
            ep.advance()
            if ep.at_eof():
                break
        else:
            break
    return Node("import_list", items, start=start, end=items[-1].end)


def _parse_apply_chain(ep: _ExprParser) -> Node:
    items: list[Node] = []
    start = ep.cur().start
    while True:
        fname = ep._parse_dotted_name("expected filter name in 'apply' tag")
        children = [fname]
        end = fname.end
        if ep.cur().text == "(":
            args = ep._parse_arg_list()
            children.append(args)
            end = args.end
        items.append(Node("apply_filter", children, start=fname.start, end=end))
        if ep.cur().text == "|":
            ep.advance()
        else:
            break
    return Node("apply_chain", items, start=start, end=items[-1].end)


def _ensure_tag_eof(ep: _ExprParser, tag: str) -> None:
    if not ep.at_eof():
        raise ep.error(ep.cur(), f"unexpected token {ep.cur().text!r} in '{tag}' tag")


# ---------------------------------------------------------------------------
# Stage 2d: Pairing Twig blocks
# ---------------------------------------------------------------------------


def _build_block_maps(
    custom_blocks: tuple[BlockTagSpec, ...],
    custom_inline: tuple[str, ...],
) -> tuple[
    dict[str, tuple[frozenset[str], str]],
    dict[str, tuple[frozenset[str], str]],
    frozenset[str],
    frozenset[str],
]:
    core = dict(CORE_BLOCK_TAGS)
    ext = dict(EXTENSION_BLOCK_TAGS)
    inline = set(STANDALONE_TAGS) | set(custom_inline)
    for spec in custom_blocks:
        core[spec.open_tag] = (frozenset(spec.mid_tags), spec.end_tag)
        inline.discard(spec.open_tag)
    all_ends = frozenset(end for _, end in (*core.values(), *ext.values()))
    return core, ext, frozenset(inline), all_ends


def _has_matching_end(
    items: list[Node],
    start_idx: int,
    open_tag: str,
    end_tag: str,
) -> bool:
    """Look ahead to see if a dual-form or unknown tag has a matching ``end...``."""
    depth = 1
    for idx in range(start_idx + 1, len(items)):
        node = items[idx]
        if node.type != "twig_tag":
            continue
        if node.tag == open_tag:
            depth += 1
        elif node.tag == end_tag:
            depth -= 1
            if depth == 0:
                return True
    return False


def _pair_twig_blocks(
    flat_nodes: list[Node],
    lines: _LineIndex,
    custom_blocks: tuple[BlockTagSpec, ...],
    custom_inline: tuple[str, ...],
) -> list[Node]:
    core_map, ext_map, inline_set, known_ends = _build_block_maps(custom_blocks, custom_inline)

    # Frame: (open_tag_name, mid_tags, end_tag, sections_list, current_header, current_body, open_offset)
    stack: list[tuple[str, frozenset[str], str, list[Node], Node, list[Node], int]] = []
    root_body: list[Node] = []

    def current_target() -> list[Node]:
        return stack[-1][5] if stack else root_body

    for idx, node in enumerate(flat_nodes):
        if node.type != "twig_tag":
            current_target().append(node)
            continue

        tag = node.tag

        # Check if this tag is a mid-tag of the innermost open block.
        if stack and tag in stack[-1][1]:
            open_tag, mids, end_tag, sections, cur_header, cur_body, open_off = stack[-1]
            sections.append(Node("twig_section", [cur_header, Node("body", cur_body)], start=cur_header.start))
            stack[-1] = (open_tag, mids, end_tag, sections, node, [], open_off)
            continue

        # Check if this tag closes the innermost open block.
        if stack and tag == stack[-1][2]:
            open_tag, _mids, _end_tag, sections, cur_header, cur_body, _open_off = stack.pop()
            sections.append(Node("twig_section", [cur_header, Node("body", cur_body)], start=cur_header.start))
            block_flags = FLAG_RAW_BODY if open_tag in RAW_BODY_TWIG_TAGS else 0
            block_node = Node(
                "twig_block",
                [*sections, node],
                tag=open_tag,
                start=sections[0].start,
                end=node.end,
                flags=block_flags,
            )
            current_target().append(block_node)
            continue

        # Stray closing tag?
        if tag in known_ends or (tag.startswith("end") and len(tag) > 3 and tag not in inline_set):
            if stack:
                line, col = lines.pos(node.start)
                raise TwigSyntaxError(
                    line,
                    col,
                    f": unexpected '{{% {node.text} %}}', expected '{{% {stack[-1][2]} %}}'",
                )
            line, col = lines.pos(node.start)
            raise TwigSyntaxError(line, col, f": unexpected '{{% {node.text} %}}' without matching opener")

        # `set` capture block vs assignment
        if tag == "set":
            if len(node.children) == 1:
                stack.append(("set", frozenset(), "endset", [], node, [], node.start))
            else:
                current_target().append(node)
            continue

        # `block` shorthand vs block form
        if tag == "block":
            if node.has_flag(FLAG_SHORT_BLOCK):
                current_target().append(node)
            else:
                stack.append(("block", frozenset(), "endblock", [], node, [], node.start))
            continue

        # Other core block tags
        if tag in core_map:
            mids, end_tag = core_map[tag]
            stack.append((tag, mids, end_tag, [], node, [], node.start))
            continue

        # Built-in extension block tags
        if tag in ext_map:
            mids, end_tag = ext_map[tag]
            if tag in DUAL_FORM_EXTENSION_TAGS:
                if _has_matching_end(flat_nodes, idx, tag, end_tag):
                    stack.append((tag, mids, end_tag, [], node, [], node.start))
                else:
                    current_target().append(node)
            else:
                stack.append((tag, mids, end_tag, [], node, [], node.start))
            continue

        # Unknown tag: pair if matching `end<tag>` exists ahead and not declared inline.
        if tag not in inline_set and _has_matching_end(flat_nodes, idx, tag, f"end{tag}"):
            stack.append((tag, frozenset(), f"end{tag}", [], node, [], node.start))
            continue

        current_target().append(node)

    if stack:
        open_tag, _mids, end_tag, _sections, _hdr, _body, open_off = stack[-1]
        line, col = lines.pos(open_off)
        raise TwigSyntaxError(line, col, f": unclosed '{{% {open_tag} %}}', expected '{{% {end_tag} %}}'")

    return root_body


# ---------------------------------------------------------------------------
# Stage 3: Template-aware HTML tree builder
# ---------------------------------------------------------------------------

_HTML_TAG_NAME_RE = re.compile(r"[A-Za-z][A-Za-z0-9:._-]*")
_HTML_ATTR_NAME_RE = re.compile(r"[^\s\"'>/=<]+")
_HTML_WS_RE = re.compile(r"[ \t\r\n]+")
_HTML_UNQUOTED_RE = re.compile(r"(?:[^\s>\"'=`</]|/(?!>))+")


def _build_html_nodes(nodes: list[Node], *, in_foreign: bool = False, in_raw: bool = False) -> list[Node]:
    """Parse HTML tags and attributes across a sibling sequence of Twig/text nodes."""
    if in_raw:
        return nodes

    tokens = _tokenize_html_stream(nodes)
    paired = _pair_html_tokens(tokens, in_foreign=in_foreign)
    _recurse_html_into_blocks(paired, in_foreign=in_foreign, in_raw=False)
    return paired


def _recurse_html_into_blocks(nodes: list[Node], *, in_foreign: bool, in_raw: bool) -> None:
    """Recursively build HTML inside nested Twig blocks while inheriting foreign/raw context."""
    for node in nodes:
        if node.type == "twig_block":
            raw_here = in_raw or node.has_flag(FLAG_RAW_BODY)
            if raw_here:
                node.set_flag(FLAG_RAW_BODY)
                for sec in node.children[:-1]:
                    _recurse_html_into_blocks(sec.children[1].children, in_foreign=in_foreign, in_raw=True)
            else:
                for sec in node.children[:-1]:
                    body = sec.children[1]
                    body.children = _build_html_nodes(body.children, in_foreign=in_foreign, in_raw=False)
        elif node.type == "html_element" and len(node.children) >= 2:
            elem_foreign = in_foreign or node.has_flag(FLAG_FOREIGN)
            elem_raw = in_raw or node.has_flag(FLAG_RAW_BODY)
            if elem_raw:
                node.set_flag(FLAG_RAW_BODY)
            body = node.children[1]
            _recurse_html_into_blocks(body.children, in_foreign=elem_foreign, in_raw=elem_raw)
        elif node.type == "html_comment" and node.children:
            _recurse_html_into_blocks(node.children, in_foreign=in_foreign, in_raw=True)


def _tokenize_html_stream(nodes: list[Node]) -> list[Node]:
    """Turn a sibling sequence of ``text`` and Twig nodes into HTML + Twig tokens."""
    out: list[Node] = []
    n_nodes = len(nodes)
    ni = 0
    pos = 0  # offset inside nodes[ni].text when nodes[ni].type == "text"

    while ni < n_nodes:
        cur = nodes[ni]
        if cur.type != "text":
            out.append(cur)
            ni += 1
            pos = 0
            continue

        txt = cur.text or ""
        tlen = len(txt)
        if pos >= tlen:
            ni += 1
            pos = 0
            continue

        lt = txt.find("<", pos)
        if lt < 0:
            out.append(Node("text", text=txt[pos:], start=cur.start + pos, end=cur.end))
            ni += 1
            pos = 0
            continue

        if lt > pos:
            out.append(Node("text", text=txt[pos:lt], start=cur.start + pos, end=cur.start + lt))
            pos = lt

        # Now txt[pos] == '<'
        # 1. HTML comment `<!-- ... -->` (may span across Twig nodes).
        if txt.startswith("<!--", pos):
            end_c = txt.find("-->", pos + 4)
            if end_c >= 0:
                end_pos = end_c + 3
                out.append(
                    Node("html_comment", text=txt[pos:end_pos], start=cur.start + pos, end=cur.start + end_pos)
                )
                pos = end_pos
                continue
            span_res = _consume_html_comment(nodes, ni, pos)
            if span_res is not None:
                comment_parts, new_ni, new_pos, end_off = span_res
                out.append(Node("html_comment", comment_parts, start=cur.start + pos, end=end_off))
                ni, pos = new_ni, new_pos
                continue

        # 2. CDATA `<![CDATA[ ... ]]>`
        if txt.startswith("<![CDATA[", pos):
            end_cd = txt.find("]]>", pos + 9)
            if end_cd >= 0:
                end_pos = end_cd + 3
                out.append(
                    Node("html_cdata", text=txt[pos:end_pos], start=cur.start + pos, end=cur.start + end_pos)
                )
                pos = end_pos
                continue

        # 3. DOCTYPE `<!DOCTYPE ...>`
        if txt[pos : pos + 9].lower() == "<!doctype":
            end_dt = txt.find(">", pos + 9)
            if end_dt >= 0:
                end_pos = end_dt + 1
                out.append(
                    Node("html_doctype", text=txt[pos:end_pos], start=cur.start + pos, end=cur.start + end_pos)
                )
                pos = end_pos
                continue

        # 4. Closing tag `</tagName>`
        if pos + 2 < tlen and txt[pos + 1] == "/":
            m = _HTML_TAG_NAME_RE.match(txt, pos + 2)
            if m is not None:
                j = m.end()
                while j < tlen and txt[j] in " \t\r\n":
                    j += 1
                if j < tlen and txt[j] == ">":
                    raw_name = m.group(0)
                    out.append(
                        Node(
                            "html_close_tag",
                            tag=raw_name.lower(),
                            text=raw_name,
                            start=cur.start + pos,
                            end=cur.start + j + 1,
                        )
                    )
                    pos = j + 1
                    continue

        # 5. Opening tag `<tagName ...>` (may contain Twig nodes in attributes or tag header!)
        if pos + 1 < tlen and txt[pos + 1].isalpha():
            parsed = _try_parse_html_open_tag(nodes, ni, pos)
            if parsed is not None:
                tag_node, new_ni, new_pos = parsed
                out.append(tag_node)
                ni, pos = new_ni, new_pos
                # Raw-text / RCDATA HTML elements (`<script>`, `<style>`, `<textarea>`):
                # keep inner text verbatim (preserving Twig nodes) until the matching closing tag.
                if not tag_node.has_flag(FLAG_SELF_CLOSING) and tag_node.tag in _HTML_RAW_SCAN_ELEMENTS:
                    ni, pos = _consume_raw_element_body(nodes, ni, pos, tag_node.tag, out)
                continue

        # Not a valid HTML construct: emit `<` as plain text and advance by 1.
        if out and out[-1].type == "text":
            out[-1].text = (out[-1].text or "") + "<"
            out[-1].end = cur.start + pos + 1
        else:
            out.append(Node("text", text="<", start=cur.start + pos, end=cur.start + pos + 1))
        pos += 1

    # Merge adjacent text nodes.
    merged: list[Node] = []
    for item in out:
        if item.type == "text" and merged and merged[-1].type == "text":
            merged[-1].text = (merged[-1].text or "") + (item.text or "")
            merged[-1].end = item.end
        else:
            merged.append(item)
    return merged


def _consume_raw_element_body(
    nodes: list[Node], start_ni: int, start_pos: int, tag_lower: str, out: list[Node]
) -> tuple[int, int]:
    """Scan raw text + Twig nodes inside ``<script>``/``<style>``/``<textarea>`` until ``</tag>``."""
    close_re = _RAW_CLOSE_RE[tag_lower]
    tag_len = len(tag_lower)
    n_nodes = len(nodes)
    ni = start_ni
    pos = start_pos
    while ni < n_nodes:
        cur = nodes[ni]
        if cur.type != "text":
            out.append(cur)
            ni += 1
            pos = 0
            continue
        ct = cur.text or ""
        m = close_re.search(ct, pos)
        if m is not None:
            if m.start() > pos:
                out.append(Node("text", text=ct[pos : m.start()], start=cur.start + pos, end=cur.start + m.start()))
            raw_close_name = ct[m.start() + 2 : m.start() + 2 + tag_len]
            out.append(
                Node(
                    "html_close_tag",
                    tag=tag_lower,
                    text=raw_close_name,
                    start=cur.start + m.start(),
                    end=cur.start + m.end(),
                )
            )
            return ni, m.end()
        if pos < len(ct):
            out.append(Node("text", text=ct[pos:], start=cur.start + pos, end=cur.end))
        ni += 1
        pos = 0
    return ni, 0


def _consume_html_comment(
    nodes: list[Node], start_ni: int, start_pos: int
) -> tuple[list[Node], int, int, int] | None:
    """Collect an HTML comment ``<!-- ... -->`` that spans across one or more Twig nodes."""
    parts: list[Node] = []
    ni = start_ni
    n_nodes = len(nodes)
    while ni < n_nodes:
        cur = nodes[ni]
        if cur.type == "text":
            txt = cur.text or ""
            seg_start = start_pos if ni == start_ni else 0
            search_from = start_pos + 4 if ni == start_ni else 0
            idx = txt.find("-->", search_from)
            if idx >= 0:
                end_pos = idx + 3
                parts.append(
                    Node("text", text=txt[seg_start:end_pos], start=cur.start + seg_start, end=cur.start + end_pos)
                )
                return parts, ni, end_pos, cur.start + end_pos
            if seg_start < len(txt):
                parts.append(Node("text", text=txt[seg_start:], start=cur.start + seg_start, end=cur.end))
        else:
            parts.append(cur)
        ni += 1
    return None


def _try_parse_html_open_tag(
    nodes: list[Node], start_ni: int, start_pos: int
) -> tuple[Node, int, int] | None:
    """Attempt to parse ``<tagName ...>`` or ``<tagName ... />`` spanning Twig nodes.

    Returns ``None`` (clean backtrack) if the tag is malformed or its closing
    ``>`` lives inside a conditional Twig branch.
    """
    first_node = nodes[start_ni]
    txt0 = first_node.text or ""
    m = _HTML_TAG_NAME_RE.match(txt0, start_pos + 1)
    if m is None:
        return None
    raw_name = m.group(0)
    tag_lower = raw_name.lower()
    tag_start = first_node.start + start_pos

    n_nodes = len(nodes)
    ni = start_ni
    pos = m.end()
    attrs: list[Node] = []
    had_ws = False
    tag_multiline = False

    ws_match = _HTML_WS_RE.match

    def skip_ws() -> bool:
        nonlocal ni, pos, tag_multiline
        saw = False
        while ni < n_nodes and nodes[ni].type == "text":
            t = nodes[ni].text or ""
            m_ws = ws_match(t, pos)
            if m_ws is not None:
                ws_end = m_ws.end()
                if not tag_multiline and ("\n" in t[pos:ws_end] or "\r" in t[pos:ws_end]):
                    tag_multiline = True
                pos = ws_end
                saw = True
            if pos >= len(t):
                ni += 1
                pos = 0
            else:
                break
        return saw

    while ni < n_nodes:
        if skip_ws():
            had_ws = True
        if ni >= n_nodes:
            return None

        cur = nodes[ni]
        if cur.type != "text":
            # A Twig print, tag, block, or comment directly in the attribute list
            # (e.g. `<article{{ attributes }}>` or `<div {% if x %}disabled{% endif %}>`).
            if had_ws:
                cur.set_flag(FLAG_SPACE_BEFORE)
            else:
                cur.clear_flag(FLAG_SPACE_BEFORE)
            attrs.append(cur)
            ni += 1
            pos = 0
            had_ws = False
            continue

        txt = cur.text or ""
        tlen = len(txt)
        if pos >= tlen:
            ni += 1
            pos = 0
            continue

        ch = txt[pos]
        if ch == ">":
            end_off = cur.start + pos + 1
            flags = FLAG_MULTILINE if tag_multiline else 0
            attr_list = Node("html_attr_list", attrs, start=tag_start, end=end_off)
            node = Node(
                "html_open_tag",
                [attr_list],
                tag=tag_lower,
                text=raw_name,
                start=tag_start,
                end=end_off,
                flags=flags,
            )
            return node, ni, pos + 1

        if ch == "/" and pos + 1 < tlen and txt[pos + 1] == ">":
            end_off = cur.start + pos + 2
            flags = FLAG_SELF_CLOSING | (FLAG_MULTILINE if tag_multiline else 0)
            attr_list = Node("html_attr_list", attrs, start=tag_start, end=end_off)
            node = Node(
                "html_open_tag",
                [attr_list],
                tag=tag_lower,
                text=raw_name,
                start=tag_start,
                end=end_off,
                flags=flags,
            )
            return node, ni, pos + 2

        if ch == "<":
            # Unexpected `<` inside tag header -> abort and backtrack cleanly.
            return None

        # Parse an HTML attribute name.
        am = _HTML_ATTR_NAME_RE.match(txt, pos)
        if am is None:
            return None
        attr_name = am.group(0)
        attr_start = cur.start + pos
        attr_space = had_ws
        pos = am.end()
        had_ws = False

        # Dynamic attribute name with embedded Twig? E.g. `data-{{ key }}="val"` -> bail cleanly to preserve exact tokens.
        # Allow a boolean attribute immediately followed by a Twig block (e.g. `readonly{% if x %} disabled{% endif %}`).
        if pos >= tlen and ni + 1 < n_nodes and nodes[ni + 1].type != "text":
            nxt_node = nodes[ni + 1]
            if attr_name.endswith(("-", ":")) or nxt_node.type != "twig_block":
                return None

        ws_after_name = skip_ws()
        # Check for `=`.
        if ni < n_nodes and nodes[ni].type == "text":
            t2 = nodes[ni].text or ""
            if pos < len(t2) and t2[pos] == "=":
                pos += 1
                skip_ws()
                if ni >= n_nodes:
                    return None
                val_res = _parse_html_attr_value(nodes, ni, pos)
                if val_res is None:
                    return None
                quote, val_parts, unquoted, ni, pos, val_end = val_res
                aflags = FLAG_SPACE_BEFORE if attr_space else 0
                if unquoted:
                    aflags |= FLAG_UNQUOTED
                attrs.append(
                    Node(
                        "html_attr",
                        val_parts,
                        tag=attr_name,
                        open_delim=quote,
                        start=attr_start,
                        end=val_end,
                        flags=aflags,
                    )
                )
                continue

        # Boolean attribute (no `=`).
        aflags = FLAG_BOOLEAN_ATTR | (FLAG_SPACE_BEFORE if attr_space else 0)
        attrs.append(Node("html_attr", tag=attr_name, start=attr_start, end=attr_start + len(attr_name), flags=aflags))
        had_ws = ws_after_name

    return None


def _parse_html_attr_value(
    nodes: list[Node], start_ni: int, start_pos: int
) -> tuple[str, list[Node], bool, int, int, int] | None:
    """Parse a quoted or unquoted HTML attribute value (which may include Twig nodes)."""
    n_nodes = len(nodes)
    ni = start_ni
    pos = start_pos
    cur = nodes[ni]

    # Quoted value `"..."` or `'...'`
    if cur.type == "text":
        txt = cur.text or ""
        if pos < len(txt) and txt[pos] in ('"', "'"):
            quote = txt[pos]
            pos += 1
            parts: list[Node] = []
            while ni < n_nodes:
                cnode = nodes[ni]
                if cnode.type != "text":
                    parts.append(cnode)
                    ni += 1
                    pos = 0
                    continue
                ct = cnode.text or ""
                qidx = ct.find(quote, pos)
                if qidx >= 0:
                    if qidx > pos:
                        parts.append(Node("text", text=ct[pos:qidx], start=cnode.start + pos, end=cnode.start + qidx))
                    return quote, parts, False, ni, qidx + 1, cnode.start + qidx + 1
                if pos < len(ct):
                    parts.append(Node("text", text=ct[pos:], start=cnode.start + pos, end=cnode.end))
                ni += 1
                pos = 0
            return None

    # Unquoted value (e.g. `tabindex=0` or `data-id={{ id }}`)
    parts = []
    val_end = cur.start + pos if cur.type == "text" else cur.end
    unq_match = _HTML_UNQUOTED_RE.match
    while ni < n_nodes:
        cnode = nodes[ni]
        if cnode.type != "text":
            parts.append(cnode)
            val_end = cnode.end
            ni += 1
            pos = 0
            continue
        ct = cnode.text or ""
        tlen = len(ct)
        m_u = unq_match(ct, pos)
        if m_u is not None:
            seg_end = m_u.end()
            parts.append(Node("text", text=ct[pos:seg_end], start=cnode.start + pos, end=cnode.start + seg_end))
            val_end = cnode.start + seg_end
            pos = seg_end
        if pos < tlen:
            break
        ni += 1
        pos = 0

    if not parts:
        return None
    return "", parts, True, ni, pos, val_end


def _pair_html_tokens(tokens: list[Node], *, in_foreign: bool = False) -> list[Node]:
    """Pair HTML open/close tags within a single Twig block scope."""
    # Stack frame: (open_tag_node, children_list, is_foreign_scope, is_raw_scope)
    stack: list[tuple[Node, list[Node], bool, bool]] = []
    root: list[Node] = []

    def target() -> list[Node]:
        return stack[-1][1] if stack else root

    i = 0
    n = len(tokens)
    while i < n:
        tok = tokens[i]

        # If currently inside a raw-text HTML element (`<script>` or `<style>`),
        # only a matching closing tag ends it; everything else is kept verbatim.
        if stack and stack[-1][3]:
            open_node, body, foreign_scope, _raw = stack[-1]
            if tok.type == "html_close_tag" and tok.tag == open_node.tag:
                stack.pop()
                elem = _make_html_element(open_node, body, tok.end, foreign_scope, raw_body=True)
                target().append(elem)
            else:
                body.append(tok)
            i += 1
            continue

        if tok.type == "html_open_tag":
            tag_lower = tok.tag
            foreign_here = in_foreign or (stack[-1][2] if stack else False) or tag_lower in HTML_FOREIGN_ROOTS
            is_twig_comp = ":" in tok.text if tok.text else False
            if is_twig_comp:
                foreign_here = True

            # Void HTML element (never pushes onto stack unless foreign XML/SVG)
            if not foreign_here and tag_lower in HTML_VOID_ELEMENTS:
                elem = Node(
                    "html_element",
                    tok.children,
                    tag=tag_lower,
                    text=tok.text,
                    start=tok.start,
                    end=tok.end,
                    flags=tok.flags,
                )
                target().append(elem)
                i += 1
                continue

            # Explicit self-closing element (`<path />`, `<twig:Alert />`, `<div />`)
            if tok.has_flag(FLAG_SELF_CLOSING):
                flags = tok.flags | (FLAG_FOREIGN if foreign_here else 0)
                elem = Node(
                    "html_element",
                    tok.children,
                    tag=tag_lower,
                    text=tok.text,
                    start=tok.start,
                    end=tok.end,
                    flags=flags,
                )
                target().append(elem)
                i += 1
                continue

            is_raw_elem = not foreign_here and tag_lower in HTML_RAW_TEXT_ELEMENTS
            stack.append((tok, [], foreign_here, is_raw_elem))
            i += 1
            continue

        if tok.type == "html_close_tag":
            # Look for matching open tag on the stack.
            match_idx = -1
            for sidx in range(len(stack) - 1, -1, -1):
                open_tag_node = stack[sidx][0]
                if stack[sidx][2]:
                    # Foreign / Twig component: match exact case first, else lowercase fallback.
                    if open_tag_node.text == tok.text or open_tag_node.tag == tok.tag:
                        match_idx = sidx
                        break
                elif open_tag_node.tag == tok.tag:
                    match_idx = sidx
                    break

            if match_idx < 0:
                # Unmatched closing tag (e.g. opened in an outer Twig branch): preserve safely.
                target().append(tok)
                i += 1
                continue

            # Unwind any unclosed intermediate tags as standalone `html_open_tag` + their children.
            unmatched_tail: list[Node] = []
            while len(stack) - 1 > match_idx:
                un_open, un_body, _uf, _ur = stack.pop()
                unmatched_tail = [un_open, *un_body, *unmatched_tail]

            open_node, body, foreign_scope, _raw = stack.pop()
            if unmatched_tail:
                body.extend(unmatched_tail)
            ws_verbatim = not foreign_scope and open_node.tag in HTML_WHITESPACE_VERBATIM_ELEMENTS
            elem = _make_html_element(open_node, body, tok.end, foreign_scope, raw_body=ws_verbatim)
            target().append(elem)
            i += 1
            continue

        target().append(tok)
        i += 1

    # Unwind any unclosed open tags left on stack as standalone `html_open_tag` + their children.
    while stack:
        un_open, un_body, _uf, _ur = stack.pop()
        target().append(un_open)
        target().extend(un_body)

    return root


def _make_html_element(
    open_node: Node,
    body: list[Node],
    end_off: int,
    foreign: bool,
    *,
    raw_body: bool,
) -> Node:
    flags = open_node.flags
    if foreign:
        flags |= FLAG_FOREIGN
    if raw_body:
        flags |= FLAG_RAW_BODY
    body_node = Node("body", body)
    return Node(
        "html_element",
        [open_node.children[0], body_node],
        tag=open_node.tag,
        text=open_node.text,
        start=open_node.start,
        end=end_off,
        flags=flags,
    )


# ---------------------------------------------------------------------------
# Public parse entry point
# ---------------------------------------------------------------------------


def _mark_blank_lines(root: Node, source: str) -> None:
    """Record ``FLAG_HAD_BLANK_BEFORE`` on nodes preceded by a blank line in ``source``."""
    stack = [root]
    while stack:
        parent = stack.pop()
        children = parent.children
        for idx, child in enumerate(children):
            if child.type == "text":
                continue
            if idx > 0:
                prev = children[idx - 1]
                if prev.type == "text":
                    txt = prev.text or ""
                    # Count trailing newlines after the last non-whitespace char (or whole whitespace text).
                    stripped = txt.rstrip(" \t\r\n")
                    tail = txt[len(stripped) :]
                    nl = tail.count("\n") + tail.count("\r") - tail.count("\r\n")
                    if nl >= 2:
                        child.set_flag(FLAG_HAD_BLANK_BEFORE)
            if child.children:
                stack.append(child)


def parse(
    source: str,
    *,
    settings: Settings | None = None,
    is_html: bool = True,
    for_verify: bool = False,
) -> SourceFile:
    """Parse Twig template ``source`` into a ``SourceFile``, or raise ``TwigSyntaxError``."""
    cfg = settings or Settings()
    lines = _LineIndex(source)
    segs = _scan_template(source, lines)

    flat: list[Node] = []
    for seg in segs:
        if seg.kind == "text":
            flat.append(Node("text", text=seg.inner, start=seg.start, end=seg.end))
        elif seg.kind == "comment":
            flat.append(
                Node(
                    "twig_comment",
                    text=seg.inner,
                    open_delim=seg.open_delim,
                    close_delim=seg.close_delim,
                    start=seg.start,
                    end=seg.end,
                    flags=FLAG_MULTILINE if "\n" in seg.inner else 0,
                )
            )
        elif seg.kind == "verbatim":
            open_n = Node(
                "twig_tag",
                tag=seg.verb_tag.lower(),
                text=seg.verb_tag,
                open_delim=seg.open_delim,
                close_delim=seg.close_delim,
                start=seg.start,
                end=seg.inner_start,
            )
            body_n = Node(
                "text",
                text=seg.inner,
                start=seg.inner_start,
                end=seg.inner_start + len(seg.inner),
            )
            close_n = Node(
                "twig_tag",
                tag=seg.verb_end_tag.lower(),
                text=seg.verb_end_tag,
                open_delim=seg.end_open_delim,
                close_delim=seg.end_close_delim,
                start=seg.inner_start + len(seg.inner),
                end=seg.end,
            )
            flat.append(
                Node(
                    "twig_verbatim",
                    [open_n, body_n, close_n],
                    tag=seg.verb_tag.lower(),
                    start=seg.start,
                    end=seg.end,
                )
            )
        elif seg.kind == "print":
            flat.append(_parse_print_seg(seg, source, lines))
        elif seg.kind == "tag":
            flat.append(_parse_tag_seg(seg, source, lines))

    paired = _pair_twig_blocks(flat, lines, cfg.parsed_custom_block_tags, cfg.custom_inline_tags)

    parse_html = is_html and cfg.html_formatting == "format"
    if parse_html:
        paired = _build_html_nodes(paired)

    root = Node("document", paired, start=0, end=len(source))
    if not for_verify and (cfg.max_blank_lines > 0 or cfg.continuation_tags == "preserve"):
        _mark_blank_lines(root, source)
    return SourceFile(source=source, root=root, eol=detect_eol(source), is_html=parse_html)
