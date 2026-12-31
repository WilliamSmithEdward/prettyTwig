"""Printing Twig expressions: operators, filters, chains, arrays, hashes, and calls."""

from __future__ import annotations

from collections.abc import Sequence

from prettytwig.doc import (
    HARDLINE,
    LINE,
    SOFTLINE,
    Align,
    Doc,
    Fill,
    IfBreak,
    group,
    indent,
    join,
)
from prettytwig.printer.core import Core
from prettytwig.syntax import FLAG_TRAILING_COMMA, Node

_SIMPLE_LIST_ITEM_TYPES = frozenset(
    {
        "name",
        "number_literal",
        "bool_literal",
        "null_literal",
        "string_literal",
    }
)


class Expressions(Core):
    # Strings with interpolation ---------------------------------------------

    def p_interpolated_string(self, node: Node) -> Doc:
        parts: list[Doc] = ['"']
        for child in node.children:
            if child.type == "string_part":
                parts.append(self.literal_multiline(child.text or ""))
            elif child.type == "interpolation":
                parts.append(["#{", self.print(child.children[0]), "}"])
            else:
                parts.append(self.print(child))
        parts.append('"')
        return parts

    # Parentheses, unary, spread ---------------------------------------------

    def p_paren_expr(self, node: Node) -> Doc:
        inner = self.print(node.children[0])
        pad = self.paren_line()
        return group(["(", indent([pad, inner]), pad, ")"])

    def p_unary_expr(self, node: Node) -> Doc:
        op = node.text or node.tag
        operand = node.children[0]
        if node.tag == "not":
            return [op, " ", self.print(operand)]
        # Avoid merging `--x` or `++x` if nested unary `+`/`-`.
        if operand.type == "unary_expr" and operand.tag == node.tag:
            return [op, " ", self.print(operand)]
        return [op, self.print(operand)]

    def p_spread_expr(self, node: Node) -> Doc:
        return ["...", self.print(node.children[0])]

    # Binary, test, ternary, arrow -------------------------------------------

    def p_binary_expr(self, node: Node) -> Doc:
        # Flatten left-associative chains of the same binary operator for clean wrapping.
        op = node.tag
        if op not in ("**", "??", ".."):
            chain = self._flatten_binary(node, op)
            if len(chain) > 2:
                return self._print_binary_chain(chain, op, node.text or op)
        left, right = node.children
        op_text = node.text or op
        if op == "..":
            sp = " " if self.settings.space_around_range else ""
            return [self.print(left), sp, op_text, sp, self.print(right)]
        if op == "~" and not self.settings.space_around_concat:
            return [self.print(left), op_text, self.print(right)]
        if self.settings.binary_wrap == "after_operator":
            return group([self.print(left), " ", op_text, indent([LINE, self.print(right)])])
        return group([self.print(left), indent([LINE, op_text, " ", self.print(right)])])

    def _flatten_binary(self, node: Node, op: str) -> list[tuple[str, Node]]:
        items: list[tuple[str, Node]] = []
        stack: list[tuple[str, Node]] = [("", node)]
        while stack:
            cur_op, cur = stack.pop()
            if cur.type == "binary_expr" and cur.tag == op:
                stack.append((cur.text or op, cur.children[1]))
                stack.append((cur_op, cur.children[0]))
            else:
                items.append((cur_op, cur))
        return items

    def _print_binary_chain(self, chain: list[tuple[str, Node]], op: str, default_text: str) -> Doc:
        if op == "~" and not self.settings.space_around_concat:
            parts: list[Doc] = [self.print(chain[0][1])]
            for raw_op, operand in chain[1:]:
                parts.append(raw_op or default_text)
                parts.append(self.print(operand))
            return parts
        parts = [self.print(chain[0][1])]
        if self.settings.binary_wrap == "after_operator":
            tail: list[Doc] = []
            for raw_op, operand in chain[1:]:
                tail.extend([" ", raw_op or default_text, LINE, self.print(operand)])
            parts.append(indent(tail))
        else:
            tail = []
            for raw_op, operand in chain[1:]:
                tail.extend([LINE, raw_op or default_text, " ", self.print(operand)])
            parts.append(indent(tail))
        return group(parts)

    def p_test_expr(self, node: Node) -> Doc:
        left = self.print(node.children[0])
        op = node.text or node.tag
        test_name = self.print(node.children[1])
        if len(node.children) == 3:
            third = node.children[2]
            if third.type == "bare_test_arg":
                return [left, " ", op, " ", test_name, " ", self.print(third.children[0])]
            args = self.p_arg_list(third)
            return [left, " ", op, " ", test_name, args]
        return [left, " ", op, " ", test_name]

    def p_ternary_expr(self, node: Node) -> Doc:
        kind = node.tag
        if kind == "elvis":
            cond, alt = node.children
            if self.settings.ternary_wrap == "after":
                return group([self.print(cond), " ?:", indent([LINE, self.print(alt)])])
            return group([self.print(cond), indent([LINE, "?: ", self.print(alt)])])

        if kind == "short":
            cond, then_e = node.children
            if self.settings.ternary_wrap == "after":
                return group([self.print(cond), " ?", indent([LINE, self.print(then_e)])])
            return group([self.print(cond), indent([LINE, "? ", self.print(then_e)])])

        cond, then_e, else_e = node.children
        should_break = self.settings.ternary_wrap == "always"
        if self.settings.ternary_wrap == "after":
            return group(
                [
                    self.print(cond),
                    " ?",
                    indent([LINE, self.print(then_e)]),
                    LINE,
                    ":",
                    indent([LINE, self.print(else_e)]),
                ],
                should_break=should_break,
            )
        return group(
            [
                self.print(cond),
                indent([LINE, "? ", self.print(then_e), LINE, ": ", self.print(else_e)]),
            ],
            should_break=should_break,
        )

    def p_arrow_expr(self, node: Node) -> Doc:
        plist, body = node.children
        if node.tag == "bare" and len(plist.children) == 1:
            return [self.print(plist.children[0]), " => ", self.print(body)]
        params_doc = self.p_param_list(plist)
        return [params_doc, " => ", self.print(body)]

    # Postfix: filter chains, method/attribute chains, subscripts, calls -----

    def p_filter_expr(self, node: Node) -> Doc:
        # Collect the entire chain `base | f1 | f2(a) | f3`.
        filters: list[Node] = []
        cur = node
        while cur.type == "filter_expr":
            filters.append(cur)
            cur = cur.children[0]
        filters.reverse()
        base = cur

        threshold = self.settings.filter_chain_break_threshold
        should_break = threshold > 0 and len(filters) >= threshold

        parts: list[Doc] = [self.print(base)]
        chain_docs: list[Doc] = []
        for fnode in filters:
            fname = self.print(fnode.children[1])
            fcall: Doc = [fname, self.p_arg_list(fnode.children[2])] if len(fnode.children) == 3 else fname
            if self.settings.space_around_filter:
                chain_docs.extend([LINE, "| ", fcall])
            else:
                chain_docs.extend([SOFTLINE, "|", fcall])
        if self.settings.space_around_filter:
            # Flat: `base | f1 | f2`, Broken: `base\n| f1\n| f2`
            parts.extend(chain_docs)
            return group(parts, should_break=should_break)
        # Flat: `base|f1|f2`, Broken: `base\n|f1\n|f2`
        parts.extend(chain_docs)
        return group(parts, should_break=should_break)

    def p_attr_expr(self, node: Node) -> Doc:
        return self._print_member_chain(node)

    def p_call_expr(self, node: Node) -> Doc:
        callee = node.children[0]
        if callee.type == "attr_expr":
            return self._print_member_chain(node)
        return [self.print(callee), self.p_arg_list(node.children[1])]

    def _print_member_chain(self, node: Node) -> Doc:
        # Unwind postfix `.attr` and `.method(...)` steps.
        steps: list[tuple[str, Node, Node | None]] = []
        cur = node
        while True:
            if cur.type == "call_expr" and cur.children[0].type == "attr_expr":
                attr_node = cur.children[0]
                steps.append(("call", attr_node.children[1], cur.children[1]))
                cur = attr_node.children[0]
            elif cur.type == "attr_expr":
                steps.append(("attr", cur.children[1], None))
                cur = cur.children[0]
            else:
                break
        steps.reverse()

        call_count = sum(1 for kind, _, _ in steps if kind == "call")
        threshold = self.settings.chain_break_threshold

        # Include a base function/method call like `craft.entries()` as part of call count?
        # Look: in `craft.entries().section('news').limit(10).all()`:
        # steps = [('call', 'entries', ()), ('call', 'section', ...), ('call', 'limit', ...), ('call', 'all', ())]
        # Notice `craft.entries()` is the receiver on line 1, and `.section()`, `.limit()`, `.all()` break!
        if threshold > 0 and call_count >= threshold:
            # Keep initial base + leading property reads + first call (if it's `obj.fn()`) on line 1
            # only when base is a simple root name (like `craft.entries()`), OR break before every call step
            # after the receiver.
            head_parts: list[Doc] = [self.print(cur)]
            idx = 0
            # Keep plain property reads attached to the receiver (`order.lines` in `order.lines.where().sum()`).
            while idx < len(steps) and steps[idx][0] == "attr":
                head_parts.extend([".", self.print(steps[idx][1])])
                idx += 1
            # If the very first step is a root factory call like `craft.entries()` with 2+ chained calls after it,
            # keep `craft.entries()` on line 1 and indent `.section(...)`, `.limit(...)`, `.all()`.
            if idx == 0 and steps and steps[0][0] == "call" and call_count >= 3 and cur.type == "name":
                _, mname, margs = steps[0]
                assert margs is not None
                head_parts.extend([".", self.print(mname), self.p_arg_list(margs)])
                idx = 1

            tail_parts: list[Doc] = []
            for kind, mname, margs in steps[idx:]:
                if kind == "call":
                    assert margs is not None
                    tail_parts.extend([HARDLINE, ".", self.print(mname), self.p_arg_list(margs)])
                else:
                    tail_parts.extend([".", self.print(mname)])
            return [head_parts, indent(tail_parts)]

        # Flat / break-on-overflow chain.
        parts: list[Doc] = [self.print(cur)]
        for kind, mname, margs in steps:
            if kind == "call":
                assert margs is not None
                parts.append(indent([SOFTLINE, ".", self.print(mname), self.p_arg_list(margs)]))
            else:
                parts.extend([".", self.print(mname)])
        return group(parts)

    def p_subscript_expr(self, node: Node) -> Doc:
        target, index = node.children
        bline = self.bracket_line()
        return group([self.print(target), "[", indent([bline, self.print(index)]), bline, "]"])

    def p_slice_expr(self, node: Node) -> Doc:
        target, start_n, end_n = node.children
        bline = self.bracket_line()
        return group(
            [
                self.print(target),
                "[",
                indent([bline, self.print(start_n), ":", self.print(end_n)]),
                bline,
                "]",
            ]
        )

    # Argument & parameter lists ---------------------------------------------

    def p_arg_list(self, node: Node) -> Doc:
        return self._print_delimited_list(
            node.children,
            open_tok="(",
            close_tok=")",
            pad_line=self.paren_line(),
            had_trailing_comma=node.has_flag(FLAG_TRAILING_COMMA),
            force_break=False,
        )

    def p_param_list(self, node: Node) -> Doc:
        return self._print_delimited_list(
            node.children,
            open_tok="(",
            close_tok=")",
            pad_line=self.paren_line(),
            had_trailing_comma=node.has_flag(FLAG_TRAILING_COMMA),
            force_break=False,
        )

    def p_param(self, node: Node) -> Doc:
        if len(node.children) == 1:
            return self.print(node.children[0])
        sp = " " if self.settings.space_around_named_arg else ""
        return [self.print(node.children[0]), sp, "=", sp, self.print(node.children[1])]

    def p_named_arg(self, node: Node) -> Doc:
        if node.text == ":":
            before_c = " " if self.settings.space_before_colon else ""
            after_c = " " if self.settings.space_after_colon else ""
            return [self.print(node.children[0]), before_c, ":", after_c, self.print(node.children[1])]
        sp = " " if self.settings.space_around_named_arg else ""
        return [self.print(node.children[0]), sp, "=", sp, self.print(node.children[1])]

    # Arrays & hashes --------------------------------------------------------

    def p_array_expr(self, node: Node) -> Doc:
        items = node.children
        if not items:
            return "[]"
        threshold = self.settings.initializer_break_threshold
        is_simple = self.settings.simple_lists_inline and all(
            item.type in _SIMPLE_LIST_ITEM_TYPES
            or (item.type == "spread_expr" and item.children[0].type in _SIMPLE_LIST_ITEM_TYPES)
            for item in items
        )
        force_break = (
            threshold > 0
            and len(items) >= threshold
            and not is_simple
        )
        return self._print_delimited_list(
            items,
            open_tok="[",
            close_tok="]",
            pad_line=self.bracket_line(),
            had_trailing_comma=node.has_flag(FLAG_TRAILING_COMMA),
            force_break=force_break,
        )

    def p_hash_expr(self, node: Node) -> Doc:
        entries = node.children
        if not entries:
            return "{}"
        threshold = self.settings.initializer_break_threshold
        force_break = threshold > 0 and len(entries) >= threshold

        if self.settings.align_hash_values and len(entries) >= 2 and (force_break or self.settings.argument_wrap != "fill"):
            item_docs = self._aligned_hash_item_docs(entries, force_break=force_break)
            return self._print_delimited_docs(
                item_docs,
                open_tok="{",
                close_tok="}",
                pad_line=self.hash_line(),
                had_trailing_comma=node.has_flag(FLAG_TRAILING_COMMA),
                force_break=force_break,
            )

        return self._print_delimited_list(
            entries,
            open_tok="{",
            close_tok="}",
            pad_line=self.hash_line(),
            had_trailing_comma=node.has_flag(FLAG_TRAILING_COMMA),
            force_break=force_break,
        )

    def _aligned_hash_item_docs(self, entries: Sequence[Node], *, force_break: bool) -> list[Doc]:
        key_strs: list[str | None] = []
        for entry in entries:
            if entry.type == "hash_entry" and len(entry.children) == 2:
                key_strs.append(_flat_hash_key_text(entry.children[0]))
            else:
                key_strs.append(None)
        max_len = max((len(k) for k in key_strs if k is not None), default=0)
        before_c = " " if self.settings.space_before_colon else ""
        after_c = " " if self.settings.space_after_colon else ""
        item_docs: list[Doc] = []
        for entry, k_text in zip(entries, key_strs, strict=True):
            if k_text is not None:
                pad_spaces = " " * (max_len - len(k_text))
                align_pad: Doc = pad_spaces if force_break else (IfBreak(pad_spaces, "") if pad_spaces else "")
                item_docs.append([k_text, before_c, ":", align_pad, after_c, self.print(entry.children[1])])
            else:
                item_docs.append(self.print(entry))
        return item_docs

    def p_type_map(self, node: Node) -> Doc:
        entries = node.children
        if not entries:
            return "{}"
        return self._print_delimited_list(
            entries,
            open_tok="{",
            close_tok="}",
            pad_line=self.hash_line(),
            had_trailing_comma=node.has_flag(FLAG_TRAILING_COMMA),
            force_break=False,
        )

    def p_type_entry(self, node: Node) -> Doc:
        before_c = " " if self.settings.space_before_colon else ""
        after_c = " " if self.settings.space_after_colon else ""
        opt = "?" if node.tag == "optional" else ""
        return [self.print(node.children[0]), opt, before_c, ":", after_c, self.print(node.children[1])]

    def p_hash_entry(self, node: Node) -> Doc:
        if len(node.children) == 1:
            return self.print(node.children[0])
        before_c = " " if self.settings.space_before_colon else ""
        after_c = " " if self.settings.space_after_colon else ""
        return [self.print(node.children[0]), before_c, ":", after_c, self.print(node.children[1])]

    # Shared list printer (respects argument_wrap and trailing_commas) -------

    def _trailing_comma_doc(self, had_trailing: bool) -> Doc:
        mode = self.settings.trailing_commas
        if mode == "add":
            return IfBreak(",", "")
        if mode == "preserve" and had_trailing:
            return ","
        return ""

    def _print_delimited_list(
        self,
        items: Sequence[Node],
        *,
        open_tok: str,
        close_tok: str,
        pad_line: Doc,
        had_trailing_comma: bool,
        force_break: bool,
    ) -> Doc:
        if not items:
            return f"{open_tok}{close_tok}"
        return self._print_delimited_docs(
            [self.print(item) for item in items],
            open_tok=open_tok,
            close_tok=close_tok,
            pad_line=pad_line,
            had_trailing_comma=had_trailing_comma,
            force_break=force_break,
        )

    def _print_delimited_docs(
        self,
        item_docs: list[Doc],
        *,
        open_tok: str,
        close_tok: str,
        pad_line: Doc,
        had_trailing_comma: bool,
        force_break: bool,
    ) -> Doc:
        if not item_docs:
            return f"{open_tok}{close_tok}"

        trailing = self._trailing_comma_doc(had_trailing_comma)
        wrap = self.settings.argument_wrap

        if wrap == "fill" and not force_break:
            fill_parts: list[Doc] = []
            for idx, doc in enumerate(item_docs):
                if idx + 1 < len(item_docs):
                    fill_parts.append([doc, ","])
                    fill_parts.append(LINE)
                else:
                    fill_parts.append([doc, trailing])
            return group([open_tok, indent([pad_line, Fill(fill_parts)]), pad_line, close_tok])

        if wrap == "align":
            sep: Doc = [",", HARDLINE if force_break else LINE]
            return group(
                [open_tok, Align(-1, [join(sep, item_docs), trailing]), close_tok],
                should_break=force_break,
            )

        if wrap == "one_per_line_close_on_last":
            sep = [",", HARDLINE if force_break else LINE]
            lead = HARDLINE if force_break else pad_line
            return group(
                [open_tok, indent([lead, join(sep, item_docs), trailing]), close_tok],
                should_break=force_break,
            )

        # Default: `one_per_line` (each item on its own line, closing delimiter on its own line).
        sep = [",", HARDLINE if force_break else LINE]
        lead = HARDLINE if force_break else pad_line
        close_lead = HARDLINE if force_break else pad_line
        return group(
            [open_tok, indent([lead, join(sep, item_docs), trailing]), close_lead, close_tok],
            should_break=force_break,
        )


def _flat_hash_key_text(node: Node) -> str | None:
    if node.type in ("name", "string_literal", "number_literal", "bool_literal", "null_literal"):
        return node.text
    return None
