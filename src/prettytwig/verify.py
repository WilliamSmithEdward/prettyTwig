"""Checking that formatting changed layout, never meaning.

The input and output are parsed and reduced to canonical syntax trees, which
must be equal. Canonicalization removes only the token differences that the
configured rewrites are allowed to make, written independently from
``rewrites.py`` so a bug in one cannot hide in the other. Twig comment words,
HTML text words, HTML attribute values, and verbatim regions must stay
identical. In non-HTML or ``html_formatting = "preserve"`` mode, every host
text span outside Twig delimiters must stay byte-for-byte identical.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Protocol

from prettytwig.parsing import HTML_VOID_ELEMENTS
from prettytwig.syntax import (
    FLAG_BOOLEAN_ATTR,
    FLAG_FOREIGN,
    FLAG_PLAIN_DOUBLE,
    FLAG_PLAIN_SINGLE,
    FLAG_RAW_BODY,
    FLAG_SELF_CLOSING,
    FLAG_TRAILING_COMMA,
    FLAG_UNQUOTED,
    Node,
    SourceFile,
)

Canon = tuple[object, ...]

_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_WS_COLLAPSE_RE = re.compile(r"[ \t\r\n]+")


class VerifyOptions(Protocol):
    @property
    def quote_style(self) -> str: ...
    @property
    def keyword_case(self) -> str: ...
    @property
    def parentheses(self) -> str: ...
    @property
    def endblock_name(self) -> str: ...
    @property
    def hash_key_quotes(self) -> str: ...
    @property
    def trailing_commas(self) -> str: ...
    @property
    def html_formatting(self) -> str: ...
    @property
    def html_void_style(self) -> str: ...
    @property
    def html_quote_style(self) -> str: ...
    @property
    def html_whitespace_sensitivity(self) -> str: ...


class _AllAllowed:
    quote_style = "single"
    keyword_case = "lower"
    parentheses = "remove_redundant"
    endblock_name = "remove"
    hash_key_quotes = "unquote"
    trailing_commas = "remove"
    html_formatting = "format"
    html_void_style = "html"
    html_quote_style = "double"
    html_whitespace_sensitivity = "css"


_ALL = _AllAllowed()


class VerificationError(Exception):
    """The formatted template would not mean what the source meant."""


def snapshot(file: SourceFile, options: VerifyOptions | None = None) -> tuple[Canon, Counter[str]]:
    """Capture canonical AST and comment words in a single pass before mutating ``file``."""
    opts = options or _ALL
    words: Counter[str] = Counter()
    tree = _canonical_with_comments(file.root, opts, is_html=file.is_html, comments=words)
    return tree, words


def verify_snapshot(
    expected_tree: Canon,
    expected_comments: Counter[str],
    after: SourceFile,
    options: VerifyOptions | None = None,
) -> None:
    opts = options or _ALL
    after_comments: Counter[str] = Counter()
    right = _canonical_with_comments(after.root, opts, is_html=after.is_html, comments=after_comments)
    if not _equal(expected_tree, right):
        raise VerificationError(
            f"the formatted template differs from the source ({_first_difference(expected_tree, right)})"
        )
    if expected_comments != after_comments:
        missing = expected_comments - after_comments
        extra = after_comments - expected_comments
        detail = next(iter(missing or extra))
        raise VerificationError(f"the comments changed ({detail!r})")


def verify(before: SourceFile, after: SourceFile, options: VerifyOptions | None = None) -> None:
    expected_tree, expected_comments = snapshot(before, options)
    verify_snapshot(expected_tree, expected_comments, after, options)


def comment_words(root: Node) -> Counter[str]:
    """Collect canonical comment words across all Twig comments in ``root``."""
    words: Counter[str] = Counter()
    stack = [root]
    while stack:
        node = stack.pop()
        if node.type == "twig_comment":
            _record_comment(node, words)
            continue
        if node.children:
            stack.extend(reversed(node.children))
    return words


def _record_comment(node: Node, words: Counter[str]) -> None:
    body = node.text or ""
    stripped = body.strip()
    if stripped.startswith("/**"):
        lines = [ln.strip() for ln in stripped.splitlines()]
        words["/**doc:" + "\n".join(lines)] += 1
    else:
        words.update(body.split())


def canonical(root: Node, options: VerifyOptions | None = None, *, is_html: bool = True) -> Canon:
    """Reduce ``root`` to a canonical syntax tuple."""
    return _canonical_with_comments(root, options or _ALL, is_html=is_html, comments=None)


_PLAIN_LEAF_TYPES = frozenset({"name", "number_literal", "punct", "raw_token", "empty_expr"})
_KW_LEAF_TYPES = frozenset({"bool_literal", "null_literal", "keyword"})
_RAW_VERBATIM_HTML = frozenset({"html_comment", "html_cdata", "html_doctype"})
_OP_NODE_TYPES = frozenset({"binary_expr", "unary_expr", "test_expr"})


def _canonical_with_comments(
    root: Node,
    opts: VerifyOptions,
    *,
    is_html: bool,
    comments: Counter[str] | None,
) -> Canon:
    norm_quotes = opts.quote_style != "preserve"
    norm_kw = opts.keyword_case != "preserve"
    norm_parens = opts.parentheses != "preserve"
    norm_endblock = opts.endblock_name != "preserve"
    norm_hash_keys = opts.hash_key_quotes != "preserve"
    norm_html_void = opts.html_void_style != "preserve"
    norm_html_quote = opts.html_quote_style != "preserve"
    keep_trailing = opts.trailing_commas == "preserve"
    ident_match = _IDENT_RE.match

    def canon_node(node: Node, raw_text: bool, in_html_attr: bool) -> Canon | None:
        ntype = node.type

        # Fast-path leaf tokens (the majority of nodes in any AST).
        if ntype == "name":
            return ("name", node.text or "")

        if ntype == "text":
            txt = node.text or ""
            if raw_text or not is_html:
                if "\r" in txt:
                    txt = txt.replace("\r\n", "\n").replace("\r", "\n")
                return ("raw_text", txt)
            if in_html_attr:
                return ("attr_text", txt)
            words = tuple(txt.split())
            if not words:
                return None
            return ("html_words", words)

        if ntype in _PLAIN_LEAF_TYPES:
            return (ntype, node.text or "")

        if ntype == "string_literal":
            raw = node.text or ""
            if norm_quotes and (node.flags & (FLAG_PLAIN_DOUBLE | FLAG_PLAIN_SINGLE)):
                return ("plain_string", raw[1:-1])
            return ("string_literal", raw)

        if ntype in _KW_LEAF_TYPES:
            txt = node.text or ""
            return (ntype, txt.lower() if norm_kw else txt)

        if ntype == "twig_comment":
            if comments is not None:
                _record_comment(node, comments)
            return None

        if ntype == "string_part":
            return ("string_part", node.text or "")

        if ntype in _RAW_VERBATIM_HTML:
            if ntype == "html_comment" and node.children:
                parts = [
                    c
                    for ch in node.children
                    if (c := canon_node(ch, True, False)) is not None
                ]
                return ("html_comment", tuple(parts))
            return (ntype, node.text or "")

        # Parenthesized expression
        if norm_parens and ntype == "paren_expr" and len(node.children) == 1:
            return canon_node(node.children[0], raw_text, in_html_attr)

        if ntype == "twig_verbatim":
            open_n, body_n, close_n = node.children
            ot = (open_n.text or "").lower() if norm_kw else (open_n.text or "")
            ct = (close_n.text or "").lower() if norm_kw else (close_n.text or "")
            return (
                "twig_verbatim",
                open_n.open_delim,
                ot,
                open_n.close_delim,
                body_n.text or "",
                close_n.open_delim,
                ct,
                close_n.close_delim,
            )

        if ntype == "interpolated_string":
            parts = [
                c
                for ch in node.children
                if (c := canon_node(ch, True, False)) is not None
            ]
            return ("interpolated_string", tuple(parts))

        if ntype in _OP_NODE_TYPES:
            op = node.tag if norm_kw else (node.text or node.tag)
            kids = [
                c
                for ch in node.children
                if (c := canon_node(ch, raw_text, in_html_attr)) is not None
            ]
            return (ntype, op, tuple(kids))

        if ntype == "hash_entry":
            if len(node.children) == 1:
                return ("hash_shorthand", canon_node(node.children[0], raw_text, in_html_attr))
            key_n, val_n = node.children[0], node.children[1]
            if key_n.type == "paren_expr":
                ck: Canon | None = ("computed_key", canon_node(key_n.children[0], raw_text, in_html_attr))
            elif norm_hash_keys and key_n.type == "name":
                ck = ("hash_ident_key", key_n.text or "")
            elif (
                norm_hash_keys
                and key_n.type == "string_literal"
                and (key_n.flags & (FLAG_PLAIN_DOUBLE | FLAG_PLAIN_SINGLE))
                and ident_match((key_n.text or "")[1:-1])
            ):
                ck = ("hash_ident_key", (key_n.text or "")[1:-1])
            else:
                ck = canon_node(key_n, raw_text, in_html_attr)
            return ("hash_entry", ck, canon_node(val_n, raw_text, in_html_attr))

        if ntype == "twig_tag":
            kw = node.tag if norm_kw else (node.text or node.tag)
            if norm_endblock and node.tag == "endblock":
                return ("twig_tag", node.open_delim, kw, node.close_delim, ())
            kids = [
                c
                for ch in node.children
                if (c := canon_node(ch, raw_text, in_html_attr)) is not None
            ]
            return ("twig_tag", node.open_delim, kw, node.close_delim, tuple(kids))

        if ntype == "twig_print":
            kids = [
                c
                for ch in node.children
                if (c := canon_node(ch, raw_text, in_html_attr)) is not None
            ]
            return ("twig_print", node.open_delim, node.close_delim, tuple(kids))

        if ntype == "twig_block":
            raw_child = raw_text or bool(node.flags & FLAG_RAW_BODY)
            kids = [
                c
                for ch in node.children
                if (c := canon_node(ch, raw_child, in_html_attr)) is not None
            ]
            return ("twig_block", node.tag, tuple(kids))

        if ntype == "html_element":
            is_void = len(node.children) == 1
            sc = bool(node.flags & FLAG_SELF_CLOSING)
            if norm_html_void and is_void and not (node.flags & FLAG_FOREIGN) and node.tag in HTML_VOID_ELEMENTS:
                sc = False
            attr_c = canon_node(node.children[0], False, False)
            if is_void:
                return ("html_element", node.text or node.tag, sc, attr_c)
            body_raw = raw_text or bool(node.flags & FLAG_RAW_BODY)
            body_c = canon_node(node.children[1], body_raw, False)
            return ("html_element", node.text or node.tag, sc, attr_c, body_c)

        if ntype == "html_open_tag":
            attr_c = canon_node(node.children[0], False, False)
            return ("html_open_tag", node.text or node.tag, bool(node.flags & FLAG_SELF_CLOSING), attr_c)

        if ntype == "html_close_tag":
            return ("html_close_tag", node.text or node.tag)

        if ntype == "html_attr":
            if node.flags & FLAG_BOOLEAN_ATTR:
                return ("html_bool_attr", node.tag)
            unquoted = bool(node.flags & FLAG_UNQUOTED)
            quote = "" if (norm_html_quote and not unquoted) else node.open_delim
            parts = [
                c
                for ch in node.children
                if (c := canon_node(ch, False, True)) is not None
            ]
            return ("html_attr", node.tag, quote, unquoted, tuple(parts))

        out_items: list[Canon] = []
        for ch in node.children:
            item = canon_node(ch, raw_text, in_html_attr)
            if item is None:
                continue
            if item[0] == "html_words" and out_items and out_items[-1][0] == "html_words":
                prev_words = out_items[-1][1]
                cur_words = item[1]
                assert isinstance(prev_words, tuple) and isinstance(cur_words, tuple)
                out_items[-1] = ("html_words", prev_words + cur_words)
            else:
                out_items.append(item)

        if ntype == "document" and not is_html and out_items:
            last = out_items[-1]
            if last[0] == "raw_text":
                assert isinstance(last[1], str)
                trimmed = last[1].rstrip("\n")
                if trimmed:
                    out_items[-1] = ("raw_text", trimmed)
                else:
                    out_items.pop()

        if keep_trailing and ntype in ("array_expr", "hash_expr", "arg_list", "param_list"):
            return (ntype, bool(node.flags & FLAG_TRAILING_COMMA), tuple(out_items))

        return (ntype, tuple(out_items))

    res = canon_node(root, not is_html, False)
    assert res is not None
    return res


def _equal(left: object, right: object) -> bool:
    try:
        return bool(left == right)
    except RecursionError:
        return _equal_iterative(left, right)


def _equal_iterative(left: object, right: object) -> bool:
    stack: list[tuple[object, object]] = [(left, right)]
    pop = stack.pop
    push = stack.append
    while stack:
        a, b = pop()
        if a is b:
            continue
        if type(a) is tuple and type(b) is tuple:
            if len(a) != len(b):
                return False
            for x, y in zip(a, b, strict=True):
                if x is y:
                    continue
                if type(x) is tuple and type(y) is tuple:
                    push((x, y))
                elif x != y:
                    return False
            continue
        if a != b:
            return False
    return True


def _first_difference(left: object, right: object) -> str:
    stack: list[tuple[object, object, tuple[str, ...]]] = [(left, right, ())]
    while stack:
        a, b, path = stack.pop()
        if a is b:
            continue
        if isinstance(a, tuple) and isinstance(b, tuple):
            if len(a) != len(b):
                return f"{'/'.join(path)}: {len(a)} items became {len(b)} items"
            if a and isinstance(a[0], str) and a[0] == b[0]:
                child_path = (*path, a[0])
                for x, y in reversed(list(zip(a[1:], b[1:], strict=True))):
                    if x != y:
                        stack.append((x, y, child_path))
                continue
            for idx, (x, y) in reversed(list(enumerate(zip(a, b, strict=True)))):
                if x != y:
                    stack.append((x, y, (*path, f"[{idx}]")))
            continue
        if a == b:
            continue
        return f"{'/'.join(path)}: {a!r} became {b!r}"
    return ""
