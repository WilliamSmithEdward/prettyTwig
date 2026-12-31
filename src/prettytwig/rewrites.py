"""Token-changing syntax rewrites controlled by ``Settings``.

Every rewrite here has a ``preserve`` mode that skips it and an independent
canonicalization in ``verify.py`` so bugs cannot hide between rewrite and
verification. Rewriting is copy-on-write so the original AST remains intact
for lazy verification only when formatting actually changes the source.
"""

from __future__ import annotations

import re

from prettytwig.parsing import HTML_VOID_ELEMENTS
from prettytwig.settings import Settings
from prettytwig.syntax import (
    FLAG_BOOLEAN_ATTR,
    FLAG_FOREIGN,
    FLAG_PLAIN_DOUBLE,
    FLAG_PLAIN_SINGLE,
    FLAG_SELF_CLOSING,
    FLAG_UNQUOTED,
    Node,
    SourceFile,
)

_PLACEHOLDER_PREFIX = "#prettytwig-hidden:"
_IDENT_KEY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

# Official Twig operator precedence for safe redundant-parenthesis removal.
_BINARY_PREC: dict[str, int] = {
    "or": 10,
    "xor": 12,
    "and": 15,
    "b-or": 16,
    "b-xor": 17,
    "b-and": 18,
    "==": 20,
    "!=": 20,
    "===": 20,
    "!==": 20,
    "<=>": 20,
    "<": 20,
    ">": 20,
    ">=": 20,
    "<=": 20,
    "in": 20,
    "not in": 20,
    "matches": 20,
    "starts with": 20,
    "ends with": 20,
    "has some": 20,
    "has every": 20,
    "..": 25,
    "+": 30,
    "-": 30,
    "~": 30,
    "*": 60,
    "/": 60,
    "//": 60,
    "%": 60,
    "**": 200,
    "??": 300,
}

_RIGHT_ASSOC = frozenset({"**", "??"})
_ATOM_TYPES = frozenset(
    {
        "name",
        "number_literal",
        "bool_literal",
        "null_literal",
        "string_literal",
        "interpolated_string",
        "array_expr",
        "hash_expr",
    }
)
_NO_REWRITE_LEAF_TYPES = frozenset(
    {
        "text",
        "name",
        "number_literal",
        "punct",
        "raw_token",
        "empty_expr",
        "twig_comment",
        "string_part",
        "html_doctype",
        "html_cdata",
    }
)


def is_placeholder_comment(text: str) -> bool:
    return text.strip().startswith(_PLACEHOLDER_PREFIX)


def rewrite_tree(root: Node, settings: Settings) -> Node:
    """Return a copy-on-write rewritten AST for ``root`` without mutating ``root``."""
    if (
        settings.quote_style == "preserve"
        and settings.keyword_case == "preserve"
        and settings.parentheses == "preserve"
        and settings.endblock_name == "preserve"
        and settings.hash_key_quotes == "preserve"
        and settings.html_void_style == "preserve"
        and settings.html_quote_style == "preserve"
    ):
        return root
    return _rewrite_node(root, settings, attr_quote=None)


def rewrite(file: SourceFile, settings: Settings) -> None:
    """Apply every enabled syntax rewrite to ``file.root``."""
    file.root = rewrite_tree(file.root, settings)


def _clone_node(
    node: Node,
    *,
    children: list[Node] | None = None,
    text: str | None = None,
    open_delim: str | None = None,
    flags: int | None = None,
) -> Node:
    return Node(
        node.type,
        node.children if children is None else children,
        text=node.text if text is None else text,
        start=node.start,
        end=node.end,
        line=node.line,
        column=node.column,
        open_delim=node.open_delim if open_delim is None else open_delim,
        close_delim=node.close_delim,
        tag=node.tag,
        flags=node.flags if flags is None else flags,
    )


def _rewrite_node(node: Node, settings: Settings, *, attr_quote: str | None) -> Node:
    ntype = node.type

    # Fast skip for pure leaf nodes that no rewrite ever modifies.
    if ntype in _NO_REWRITE_LEAF_TYPES:
        return node

    if ntype == "html_comment" and not node.children:
        return node

    # 6. Twig string quote normalization (leaf fast path)
    if ntype == "string_literal":
        if node.text is not None and settings.quote_style != "preserve":
            target_q = _choose_twig_quote(settings, attr_quote)
            if target_q == "'" and node.open_delim == '"' and (node.flags & FLAG_PLAIN_DOUBLE):
                inner = node.text[1:-1]
                new_flags = (node.flags & ~FLAG_PLAIN_DOUBLE) | FLAG_PLAIN_SINGLE
                return _clone_node(node, text=f"'{inner}'", open_delim="'", flags=new_flags)
            if target_q == '"' and node.open_delim == "'" and (node.flags & FLAG_PLAIN_SINGLE):
                inner = node.text[1:-1]
                new_flags = (node.flags & ~FLAG_PLAIN_SINGLE) | FLAG_PLAIN_DOUBLE
                return _clone_node(node, text=f'"{inner}"', open_delim='"', flags=new_flags)
        return node

    # 2. HTML attribute: first rewrite inner Twig nodes (knowing target quote), then maybe rewrite attr quote.
    if ntype == "html_attr":
        if node.flags & (FLAG_BOOLEAN_ATTR | FLAG_UNQUOTED):
            if not node.children:
                return node
            new_kids = _rewrite_children(node, node.children, settings, attr_quote=None)
            return _clone_node(node, children=new_kids) if new_kids is not None else node

        cur_quote = node.open_delim
        desired_quote = cur_quote
        if settings.html_quote_style == "double":
            desired_quote = '"'
        elif settings.html_quote_style == "single":
            desired_quote = "'"

        effective_attr_quote = (
            desired_quote if _can_use_html_quote_after_twig(node, desired_quote, settings) else cur_quote
        )
        new_kids = _rewrite_children(node, node.children, settings, attr_quote=effective_attr_quote)
        effective_kids = node.children if new_kids is None else new_kids
        new_quote = cur_quote
        if desired_quote != cur_quote and _can_use_html_quote_now(effective_kids, desired_quote):
            new_quote = desired_quote
        if new_kids is None and new_quote == cur_quote:
            return node
        return _clone_node(node, children=effective_kids, open_delim=new_quote)

    new_flags = node.flags
    new_text = node.text
    base_children = node.children
    children_copied = False

    # 1. HTML element void tag style
    if ntype == "html_element" and len(base_children) == 1:
        if not (new_flags & FLAG_FOREIGN) and node.tag in HTML_VOID_ELEMENTS:
            if settings.html_void_style == "html":
                new_flags &= ~FLAG_SELF_CLOSING
            elif settings.html_void_style == "xhtml":
                new_flags |= FLAG_SELF_CLOSING

    # 3. Twig block: endblock_name rewrite
    if ntype == "twig_block" and node.tag == "block" and settings.endblock_name != "preserve":
        open_hdr = base_children[0].children[0]
        close_tag = base_children[-1]
        if open_hdr.children and close_tag.type == "twig_tag" and close_tag.tag == "endblock":
            block_name = open_hdr.children[0]
            if settings.endblock_name == "remove" and close_tag.children:
                base_children = list(base_children)
                base_children[-1] = _clone_node(close_tag, children=[])
                children_copied = True
            elif settings.endblock_name == "add" and not close_tag.children and block_name.text:
                base_children = list(base_children)
                base_children[-1] = _clone_node(close_tag, children=[Node("name", text=block_name.text)])
                children_copied = True

    # 4. Keyword case normalization
    if settings.keyword_case == "lower" and new_text is not None:
        if ntype in ("twig_tag", "keyword", "bool_literal", "null_literal", "binary_expr", "unary_expr", "test_expr"):
            lowered = new_text.lower()
            if lowered != new_text:
                new_text = lowered

    # 5. Hash key quotes rewrite (before recursing into key string_literal)
    skip_child_0 = False
    if ntype == "hash_entry" and len(base_children) == 2 and settings.hash_key_quotes != "preserve":
        key = base_children[0]
        if settings.hash_key_quotes == "unquote":
            if key.type == "string_literal" and key.text is not None:
                inner = key.text[1:-1]
                if (key.flags & (FLAG_PLAIN_DOUBLE | FLAG_PLAIN_SINGLE)) and _IDENT_KEY_RE.match(inner):
                    base_children = [Node("name", text=inner, start=key.start, end=key.end), base_children[1]]
                    children_copied = True
                    skip_child_0 = True
        elif settings.hash_key_quotes == "quote":
            if key.type == "name" and key.text is not None:
                q = _choose_twig_quote(settings, attr_quote)
                flags = FLAG_PLAIN_SINGLE if q == "'" else FLAG_PLAIN_DOUBLE
                quoted = Node(
                    "string_literal",
                    text=f"{q}{key.text}{q}",
                    open_delim=q,
                    start=key.start,
                    end=key.end,
                    flags=flags,
                )
                base_children = [quoted, base_children[1]]
                children_copied = True
                skip_child_0 = True

    # Recurse into children bottom-up (applying paren unwrap on child positions).
    rewritten_kids = _rewrite_children(
        node,
        base_children,
        settings,
        attr_quote=attr_quote,
        skip_first=skip_child_0,
    )
    final_children = rewritten_kids if rewritten_kids is not None else (base_children if children_copied else None)
    if final_children is None and new_flags == node.flags and new_text == node.text:
        return node
    return _clone_node(node, children=final_children, text=new_text, flags=new_flags)


def _rewrite_children(
    parent: Node,
    children: list[Node],
    settings: Settings,
    *,
    attr_quote: str | None,
    skip_first: bool = False,
) -> list[Node] | None:
    if not children:
        return None
    out: list[Node] | None = None
    unwrap_mode = settings.parentheses
    do_unwrap = unwrap_mode != "preserve"
    for idx, child in enumerate(children):
        if skip_first and idx == 0:
            continue
        new_child = _rewrite_node(child, settings, attr_quote=attr_quote)
        if do_unwrap and new_child.type == "paren_expr":
            new_child = _unwrap_parens(parent, idx, new_child, unwrap_mode)
        if new_child is not child:
            if out is None:
                out = list(children)
            out[idx] = new_child
    return out


def _choose_twig_quote(settings: Settings, attr_quote: str | None) -> str:
    if settings.quote_style == "single":
        return '"' if attr_quote == "'" else "'"
    if settings.quote_style == "double":
        return "'" if attr_quote == '"' else '"'
    # `quote_style == "preserve"` (used by `hash_key_quotes = "quote"`): still avoid HTML attr collision!
    if attr_quote == "'":
        return '"'
    return "'"


def _can_use_html_quote_after_twig(attr_node: Node, desired_quote: str, settings: Settings) -> bool:
    """True if ``desired_quote`` will not appear in raw text (or unrewritable Twig strings) of ``attr_node``."""
    for child in attr_node.children:
        if child.type == "text":
            if desired_quote in (child.text or ""):
                return False
        elif _subtree_keeps_quote(child, desired_quote, settings):
            return False
    return True


def _subtree_keeps_quote(node: Node, forbidden_quote: str, settings: Settings) -> bool:
    stack = [node]
    while stack:
        cur = stack.pop()
        ct = cur.type
        if ct == "hash_entry" and len(cur.children) == 2:
            key, val = cur.children[0], cur.children[1]
            stack.append(val)
            if (
                settings.hash_key_quotes == "unquote"
                and key.type == "string_literal"
                and (key.flags & (FLAG_PLAIN_DOUBLE | FLAG_PLAIN_SINGLE))
                and _IDENT_KEY_RE.match((key.text or "")[1:-1])
            ):
                continue
            stack.append(key)
            continue
        if ct == "string_literal":
            raw = cur.text or ""
            if forbidden_quote in raw:
                # Can quote_style rewrite it away?
                if (
                    forbidden_quote == '"'
                    and settings.quote_style == "single"
                    and cur.open_delim == '"'
                    and (cur.flags & FLAG_PLAIN_DOUBLE)
                ):
                    continue
                if (
                    forbidden_quote == "'"
                    and settings.quote_style == "double"
                    and cur.open_delim == "'"
                    and (cur.flags & FLAG_PLAIN_SINGLE)
                ):
                    continue
                return True
        elif ct == "interpolated_string":
            # Interpolated strings always use double quotes `"..."`.
            if forbidden_quote == '"':
                return True
            stack.extend(cur.children)
        elif ct in ("text", "string_part", "raw_token", "twig_comment"):
            if forbidden_quote in (cur.text or ""):
                return True
        elif cur.children:
            stack.extend(cur.children)
    return False


def _can_use_html_quote_now(children: list[Node], desired_quote: str) -> bool:
    """Check after Twig rewrites that no descendant contains ``desired_quote``."""
    stack = list(children)
    while stack:
        cur = stack.pop()
        ct = cur.type
        if ct == "interpolated_string":
            if desired_quote == '"':
                return False
            stack.extend(cur.children)
        elif ct in ("text", "string_literal", "string_part", "raw_token", "twig_comment"):
            if desired_quote in (cur.text or ""):
                return False
        elif cur.children:
            stack.extend(cur.children)
    return True


def _unwrap_parens(parent: Node, child_idx: int, node: Node, mode: str) -> Node:
    """Remove redundant ``paren_expr`` wrappers around ``node`` when semantically safe."""
    # Never unwrap computed hash keys `{(key): val}` or dynamic attr access `obj.(prop)`!
    if parent.type == "hash_entry" and child_idx == 0:
        return node
    if parent.type == "attr_expr" and child_idx == 1:
        return node

    # Always unwrap double parentheses `((expr))` -> `(expr)`.
    while node.type == "paren_expr" and len(node.children) == 1 and node.children[0].type == "paren_expr":
        node = node.children[0]

    if node.type != "paren_expr" or len(node.children) != 1:
        return node

    inner = node.children[0]

    # Never turn `(1).foo` into `1.foo` (invalid Twig float/property ambiguity).
    if parent.type == "attr_expr" and child_idx == 0 and inner.type == "number_literal":
        return node

    # Never unwrap an arrow function if parent expects something else (keep safe).
    if inner.type == "arrow_expr" and parent.type not in ("arg_list", "array_expr", "hash_entry", "expr_list"):
        return node

    # Whole condition/expression slots where outer parens are completely redundant:
    # `{% if (cond) %}`, `{% elseif (cond) %}`, `{% set x = (expr) %}`, `{{ (expr) }}`,
    # array/hash/call items, subscript/slice bounds, interpolation `#{ (x) }`.
    if parent.type in (
        "twig_print",
        "expr_list",
        "array_expr",
        "arg_list",
        "named_arg",
        "param",
        "subscript_expr",
        "slice_expr",
        "interpolation",
    ):
        if parent.type in ("subscript_expr", "slice_expr") and child_idx == 0:
            pass
        else:
            return inner

    if parent.type == "hash_entry" and child_idx == 1:
        return inner

    if parent.type == "twig_tag" and parent.tag in (
        "if",
        "elseif",
        "extends",
        "sw_extends",
        "do",
        "switch",
        "plural",
        "autoescape",
        "trans_default_domain",
    ):
        return inner

    # Obvious mode: lone atoms inside parens `(foo)`, `(42)`, `('ok')` (number_literal before `.` already guarded above).
    if inner.type in _ATOM_TYPES:
        return inner

    if mode != "remove_redundant":
        return node

    # Redundant mode: drop parens when operator precedence guarantees identical parse tree.
    if _parens_redundant_by_precedence(parent, child_idx, inner):
        return inner
    return node


def _expr_prec(node: Node) -> int:
    t = node.type
    if t in _ATOM_TYPES or t in ("attr_expr", "call_expr", "subscript_expr", "slice_expr", "paren_expr"):
        return 600
    if t == "filter_expr":
        return 550
    if t == "unary_expr":
        # Unary `+`/`-` binds looser than `**` (200) and `|` (550) in Twig (`-1**0 == -1`, `(-1)**0 == 1`).
        return 50 if node.tag == "not" else 150
    if t == "test_expr":
        return 100
    if t == "binary_expr":
        return _BINARY_PREC.get(node.tag, 0)
    if t == "ternary_expr":
        return 0
    return -1


def _parens_redundant_by_precedence(parent: Node, child_idx: int, inner: Node) -> bool:
    pt = parent.type
    inner_p = _expr_prec(inner)
    if inner_p < 0:
        return False

    if pt in ("attr_expr", "call_expr", "subscript_expr", "slice_expr") and child_idx == 0:
        return inner_p >= 600

    if pt == "filter_expr" and child_idx == 0:
        return inner_p >= 550

    if pt == "unary_expr":
        outer_p = 50 if parent.tag == "not" else 150
        return inner_p > outer_p

    if pt == "test_expr" and child_idx == 0:
        return inner_p > 100

    if pt == "binary_expr":
        outer_op = parent.tag
        outer_p = _BINARY_PREC.get(outer_op, 0)
        if inner_p > outer_p:
            return True
        if inner_p == outer_p and inner.type == "binary_expr" and inner.tag == outer_op:
            if outer_op in _RIGHT_ASSOC:
                return child_idx == 1
            return child_idx == 0
        return False

    if pt == "ternary_expr":
        # Keep parens around nested ternaries for safety and clarity.
        if inner.type == "ternary_expr":
            return False
        return inner_p > 0

    return False
