"""Printing Twig print statements ``{{ ... }}``, tags ``{% ... %}``, and paired Twig blocks."""

from __future__ import annotations

from prettytwig.doc import (
    HARDLINE,
    LINE,
    SOFTLINE,
    Doc,
    group,
    indent,
    join,
)
from prettytwig.printer.expressions import Expressions
from prettytwig.syntax import FLAG_HAD_BLANK_BEFORE, FLAG_RAW_BODY, Node

_HUG_EXPR_TYPES = frozenset({"hash_expr", "array_expr", "call_expr"})


class Tags(Expressions):
    # Print statement: `{{ expr }}` ------------------------------------------

    def p_twig_print(self, node: Node) -> Doc:
        od = node.open_delim or "{{"
        cd = node.close_delim or "}}"
        pad = self.delim_pad()
        expr = node.children[0]
        expr_doc = self.print(expr)
        # Never turn `{{ -1 }}` into `{{-1}}`, which Twig parses as a trim delimiter `{{-`.
        open_pad = " " if (pad or (od == "{{" and _expr_starts_with_minus(expr))) else ""
        mode = self.settings.multiline_tag_closing

        if mode == "same_line":
            return [od, open_pad, expr_doc, pad, cd]

        open_lead: Doc = LINE if open_pad else SOFTLINE
        close_lead: Doc = LINE if pad else SOFTLINE
        if mode == "own_line":
            return group([od, indent([open_lead, expr_doc]), close_lead, cd])

        # Default: `hug` -> hug bracketed calls/hashes/arrays (`) }}`, `} }}`),
        # own line for open-ended filter chains, method chains, and binary/ternary expressions.
        if expr.type in _HUG_EXPR_TYPES and not _is_method_chain(expr):
            return [od, open_pad, expr_doc, pad, cd]
        return group([od, indent([open_lead, expr_doc]), close_lead, cd])

    # Standalone Twig tag: `{% ... %}` ---------------------------------------

    def p_twig_tag(self, node: Node) -> Doc:
        return self._print_twig_tag(node)

    def _print_twig_tag(self, node: Node, *, align_eq_pad: str = "") -> Doc:
        od = node.open_delim or "{%"
        cd = node.close_delim or "%}"
        pad = self.delim_pad()
        kw = node.text or node.tag
        tag = node.tag
        kids = node.children

        if not kids:
            return f"{od}{pad}{kw}{pad}{cd}"

        mode = self.settings.multiline_tag_closing

        # `if` / `elseif`: allow long conditions to wrap cleanly with `{% if\n    a\n    and b\n%}`
        if tag in ("if", "elseif"):
            expr_doc = self.print(kids[0])
            if mode == "same_line":
                return group([od, pad, kw, indent([LINE, expr_doc]), pad, cd])
            close_line: Doc = LINE if pad else SOFTLINE
            return group([od, pad, kw, indent([LINE, expr_doc]), close_line, cd])

        # `set a, b = expr1, expr2`
        if tag == "set" and len(kids) == 3:
            targets_doc = self._print_target_list(kids[0])
            vals = kids[2].children
            val_doc = self._print_expr_list(vals)
            hug_tail = len(vals) == 1 and vals[0].type in _HUG_EXPR_TYPES and not _is_method_chain(vals[0])
            body: list[Doc] = [kw, " ", targets_doc, align_eq_pad, " = ", val_doc]
            return self._wrap_tag(od, cd, pad, body, hug_tail=hug_tail)

        # `set foo` (capture block header)
        if tag == "set" and len(kids) == 1 and len(kids[0].children) == 1:
            return f"{od}{pad}{kw} {kids[0].children[0].text or ''}{pad}{cd}"
        if tag == "set" and len(kids) == 1:
            return [od, pad, kw, " ", self._print_target_list(kids[0]), pad, cd]

        # `for k, v in items [if cond]`
        if tag == "for":
            t_doc = self._print_target_list(kids[0])
            in_kw = self.print(kids[1])
            seq_doc = self.print(kids[2])
            body = [kw, " ", t_doc, " ", in_kw, " ", seq_doc]
            if len(kids) == 5:
                body.extend([" ", self.print(kids[3]), " ", self.print(kids[4])])
            hug_tail = kids[-1].type in _HUG_EXPR_TYPES and not _is_method_chain(kids[-1])
            return self._wrap_tag(od, cd, pad, body, hug_tail=hug_tail)

        # `block name` or shorthand `block name expr`
        if tag == "block":
            if len(kids) == 1:
                return f"{od}{pad}{kw} {kids[0].text or ''}{pad}{cd}"
            expr_doc = self.print(kids[1])
            hug_tail = kids[1].type in _HUG_EXPR_TYPES and not _is_method_chain(kids[1])
            return self._wrap_tag(od, cd, pad, [kw, " ", self.print(kids[0]), " ", expr_doc], hug_tail=hug_tail)

        # `endblock [name]` / `endmacro [name]`
        if tag in ("endblock", "endmacro") and len(kids) == 1 and kids[0].type == "name":
            return f"{od}{pad}{kw} {kids[0].text or ''}{pad}{cd}"

        # `macro name(a, b=1)`
        if tag == "macro" and len(kids) == 2:
            return self._wrap_tag(
                od,
                cd,
                pad,
                [kw, " ", self.print(kids[0]), self.p_param_list(kids[1])],
                hug_tail=True,
            )

        # `include` / `sw_include` / `embed`
        if tag in ("include", "sw_include", "embed"):
            parts: list[Doc] = [kw]
            for ch in kids:
                parts.extend([" ", self.print(ch)])
            hug_tail = kids[-1].type in _HUG_EXPR_TYPES and not _is_method_chain(kids[-1])
            return self._wrap_tag(od, cd, pad, parts, hug_tail=hug_tail)

        # `extends` / `sw_extends` / `do` / `trans_default_domain` / `switch` / `plural` / `autoescape`
        if tag in ("extends", "sw_extends", "do", "trans_default_domain", "switch", "plural", "autoescape"):
            hug_tail = kids[0].type in _HUG_EXPR_TYPES and not _is_method_chain(kids[0])
            return self._wrap_tag(od, cd, pad, [kw, " ", self.print(kids[0])], hug_tail=hug_tail)

        # `import 'macros.html.twig' as ui`
        if tag == "import" and len(kids) == 3:
            return self._wrap_tag(
                od,
                cd,
                pad,
                [kw, " ", self.print(kids[0]), " ", self.print(kids[1]), " ", self.print(kids[2])],
                hug_tail=False,
            )

        # `from 'macros.html.twig' import a as b, c`
        if tag == "from" and len(kids) == 3:
            imp_doc = self._print_import_list(kids[2])
            return self._wrap_tag(
                od,
                cd,
                pad,
                [kw, " ", self.print(kids[0]), " ", self.print(kids[1]), " ", imp_doc],
                hug_tail=False,
            )

        # `use 'blocks.html.twig' [with a as b]`
        if tag == "use":
            if len(kids) == 1:
                return self._wrap_tag(od, cd, pad, [kw, " ", self.print(kids[0])], hug_tail=False)
            return self._wrap_tag(
                od,
                cd,
                pad,
                [kw, " ", self.print(kids[0]), " ", self.print(kids[1]), " ", self._print_import_list(kids[2])],
                hug_tail=False,
            )

        # `apply upper | escape` / `filter ...`
        if tag in ("apply", "filter") and len(kids) == 1 and kids[0].type == "apply_chain":
            return self._wrap_tag(od, cd, pad, [kw, " ", self._print_apply_chain(kids[0])], hug_tail=False)

        # `with [{a: 1}] [only]`
        if tag == "with":
            parts = [kw]
            for ch in kids:
                parts.extend([" ", self.print(ch)])
            hug_tail = kids[-1].type in _HUG_EXPR_TYPES and not _is_method_chain(kids[-1])
            return self._wrap_tag(od, cd, pad, parts, hug_tail=hug_tail)

        # `deprecated expr [package [=] expr] [version [=] expr]`
        if tag == "deprecated":
            parts = [kw]
            for idx, ch in enumerate(kids):
                if ch.type == "punct" and ch.text == "=":
                    parts.append("=")
                elif idx > 0 and kids[idx - 1].type == "punct" and kids[idx - 1].text == "=":
                    parts.append(self.print(ch))
                else:
                    parts.extend([" ", self.print(ch)])
            return self._wrap_tag(od, cd, pad, parts, hug_tail=False)

        # `guard function foo`
        if tag == "guard" and len(kids) == 2:
            return [od, pad, kw, " ", self.print(kids[0]), " ", self.print(kids[1]), pad, cd]

        # `case 'a', 'b'`
        if tag == "case" and len(kids) == 1 and kids[0].type == "expr_list":
            return self._wrap_tag(od, cd, pad, [kw, " ", self._print_expr_list(kids[0].children)], hug_tail=False)

        # `types {a: 'string', b?: 'int'}`
        if tag == "types" and len(kids) == 1 and kids[0].type == "type_map":
            return self._wrap_tag(od, cd, pad, [kw, " ", self.p_type_map(kids[0])], hug_tail=True)

        # `props foo = 'bar', baz = 1`
        if tag == "props" and len(kids) == 1 and kids[0].type == "prop_list":
            prop_docs = [self.p_param(p) for p in kids[0].children]
            return self._wrap_tag(od, cd, pad, [kw, " ", join(", ", prop_docs)], hug_tail=False)

        # Generic extension tag with `clause_seq`
        if len(kids) == 1 and kids[0].type == "clause_seq":
            seq_items = kids[0].children
            parts = [kw]
            for idx, item in enumerate(seq_items):
                if item.type == "punct" and item.text in (",", ":", ";"):
                    parts.append(item.text)
                elif idx > 0 and seq_items[idx - 1].type == "punct" and seq_items[idx - 1].text == ":":
                    parts.extend([" ", self.print(item)])
                else:
                    parts.extend([" ", self.print(item)])
            hug_tail = bool(seq_items) and seq_items[-1].type in _HUG_EXPR_TYPES and not _is_method_chain(seq_items[-1])
            return self._wrap_tag(od, cd, pad, parts, hug_tail=hug_tail)

        parts = [kw]
        for ch in kids:
            parts.extend([" ", self.print(ch)])
        return self._wrap_tag(od, cd, pad, parts, hug_tail=False)

    def _wrap_tag(self, od: str, cd: str, pad: str, body: list[Doc], *, hug_tail: bool) -> Doc:
        mode = self.settings.multiline_tag_closing
        if mode == "same_line":
            return [od, pad, body, pad, cd]
        close_line: Doc = LINE if pad else SOFTLINE
        if mode == "own_line":
            return group([od, pad, body, close_line, cd])
        # `hug`
        if hug_tail:
            return [od, pad, body, pad, cd]
        return group([od, pad, body, close_line, cd])

    def _print_target_list(self, node: Node) -> Doc:
        return join(", ", [self.print(n) for n in node.children])

    def _print_expr_list(self, nodes: list[Node]) -> Doc:
        return join(", ", [self.print(n) for n in nodes])

    def _print_import_list(self, node: Node) -> Doc:
        parts: list[Doc] = []
        for item in node.children:
            if len(item.children) == 1:
                parts.append(self.print(item.children[0]))
            else:
                parts.append([self.print(item.children[0]), " ", self.print(item.children[1]), " ", self.print(item.children[2])])
        return join(", ", parts)

    def _print_apply_chain(self, node: Node) -> Doc:
        sep = " | " if self.settings.space_around_filter else "|"
        parts: list[Doc] = []
        for item in node.children:
            if len(item.children) == 2:
                parts.append([self.print(item.children[0]), self.p_arg_list(item.children[1])])
            else:
                parts.append(self.print(item.children[0]))
        return join(sep, parts)

    # Paired Twig blocks (`twig_block`) --------------------------------------

    def p_twig_block(self, node: Node) -> Doc:
        if not self.file.is_html or node.has_flag(FLAG_RAW_BODY):
            return self._print_raw_twig_block(node)
        return self._print_block_twig_block(node)

    def _print_raw_twig_block(self, node: Node) -> Doc:
        parts: list[Doc] = []
        sections = node.children[:-1]
        close_tag = node.children[-1]
        for sec in sections:
            parts.append(self.p_twig_tag(sec.children[0]))
            for ch in sec.children[1].children:
                parts.append(self.print(ch))
        parts.append(self.p_twig_tag(close_tag))
        return parts

    def _print_inline_twig_block(self, node: Node) -> Doc:
        """Print a Twig block inside an inline run or HTML attribute without introducing line breaks."""
        parts: list[Doc] = []
        sections = node.children[:-1]
        close_tag = node.children[-1]
        for sec in sections:
            parts.append(self.p_twig_tag(sec.children[0]))
            for ch in sec.children[1].children:
                if ch.type == "twig_block":
                    parts.append(self._print_inline_twig_block(ch))
                elif ch.type == "text":
                    parts.append(self.literal_multiline(ch.text or ""))
                else:
                    parts.append(self.print(ch))
        parts.append(self.p_twig_tag(close_tag))
        return parts

    def _print_block_twig_block(self, node: Node) -> Doc:
        sections = node.children[:-1]
        close_tag = node.children[-1]
        parts: list[Doc] = []
        prev_had_body = False

        for idx, sec in enumerate(sections):
            header = sec.children[0]
            body = sec.children[1]
            if idx > 0:
                if self._needs_continuation_blank(header, prev_had_body):
                    parts.append([HARDLINE, HARDLINE])
                else:
                    parts.append(HARDLINE)
            parts.append(self.p_twig_tag(header))
            body_doc = self.print_body(body.children)  # type: ignore[attr-defined]
            if body_doc != "":
                parts.append(indent([HARDLINE, body_doc]))
                prev_had_body = True
            else:
                prev_had_body = False

        parts.append(HARDLINE)
        parts.append(self.p_twig_tag(close_tag))
        return parts

    def _needs_continuation_blank(self, header: Node, prev_had_body: bool) -> bool:
        if not prev_had_body or self.settings.max_blank_lines == 0:
            return False
        mode = self.settings.continuation_tags
        if mode == "blank_line":
            return True
        if mode == "preserve":
            return header.has_flag(FLAG_HAD_BLANK_BEFORE)
        return False


def _expr_starts_with_minus(node: Node) -> bool:
    """True if printing ``node`` starts with ``-`` (which would merge with ``{{`` into ``{{-``)."""
    cur = node
    while True:
        if cur.type == "unary_expr" and cur.tag == "-":
            return True
        if (
            cur.type
            in (
                "binary_expr",
                "ternary_expr",
                "test_expr",
                "filter_expr",
                "attr_expr",
                "call_expr",
                "subscript_expr",
                "slice_expr",
            )
            and cur.children
        ):
            cur = cur.children[0]
            continue
        return False


def _is_method_chain(node: Node) -> bool:
    """True if ``node`` has 2+ chained ``.method(...)`` calls."""
    calls = 0
    cur = node
    while True:
        if cur.type == "call_expr" and cur.children[0].type == "attr_expr":
            calls += 1
            cur = cur.children[0].children[0]
        elif cur.type == "attr_expr":
            cur = cur.children[0]
        else:
            break
    return calls >= 2
