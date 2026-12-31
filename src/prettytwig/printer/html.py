"""Printing HTML elements, attributes, inline runs, and top-level documents."""

from __future__ import annotations

import re
from collections.abc import Sequence

from prettytwig.doc import (
    HARDLINE,
    LINE,
    SOFTLINE,
    Doc,
    Fill,
    IfBreak,
    group,
    indent,
)
from prettytwig.printer.core import IGNORE, IGNORE_END, IGNORE_START
from prettytwig.printer.tags import Tags
from prettytwig.syntax import (
    FLAG_BOOLEAN_ATTR,
    FLAG_FOREIGN,
    FLAG_HAD_BLANK_BEFORE,
    FLAG_RAW_BODY,
    FLAG_SELF_CLOSING,
    FLAG_SPACE_BEFORE,
    FLAG_UNQUOTED,
    Node,
)

# Inline HTML elements (CSS default `display: inline` or `inline-block`).
INLINE_HTML_ELEMENTS: frozenset[str] = frozenset(
    {
        "a",
        "abbr",
        "acronym",
        "b",
        "bdi",
        "bdo",
        "big",
        "br",
        "cite",
        "code",
        "data",
        "del",
        "dfn",
        "em",
        "font",
        "i",
        "img",
        "input",
        "ins",
        "kbd",
        "label",
        "mark",
        "meter",
        "output",
        "q",
        "ruby",
        "rb",
        "rp",
        "rt",
        "rtc",
        "s",
        "samp",
        "small",
        "span",
        "strike",
        "strong",
        "sub",
        "sup",
        "time",
        "tt",
        "u",
        "var",
        "wbr",
    }
)

# Standalone Twig directives that stay tightly grouped with each other and
# separate from following HTML elements under `blank_lines_around_blocks = true`.
_DIRECTIVE_TAGS: frozenset[str] = frozenset(
    {
        "extends",
        "sw_extends",
        "use",
        "import",
        "from",
        "set",
        "props",
        "types",
        "trans_default_domain",
        "form_theme",
        "do",
    }
)

_WS_COLLAPSE_RE = re.compile(r"[ \t\r\n]+")


class Html(Tags):
    # Document entry point ---------------------------------------------------

    def print_document(self, root: Node) -> Doc:
        if not self.file.is_html:
            return self._print_raw_sequence(root.children)
        return self.print_body(root.children)

    def _print_raw_sequence(self, nodes: Sequence[Node]) -> Doc:
        """Print non-HTML / ``html_formatting = preserve`` templates with verbatim host text."""
        parts: list[Doc] = []
        i = 0
        n = len(nodes)
        while i < n:
            node = nodes[i]
            marker = self.ignore_marker(node)
            if marker == IGNORE_START:
                end = i
                while end + 1 < n and self.ignore_marker(nodes[end + 1]) != IGNORE_END:
                    end += 1
                if end + 1 < n:
                    end += 1
                parts.append(self.literal_multiline(self.file.source[nodes[i].start : nodes[end].end]))
                i = end + 1
                continue
            if marker == IGNORE:
                parts.append(self.p_twig_comment(node))
                # Keep intervening whitespace text + next non-whitespace node verbatim.
                j = i + 1
                while j < n and nodes[j].type == "text" and not (nodes[j].text or "").strip():
                    parts.append(self.literal_multiline(nodes[j].text or ""))
                    j += 1
                if j < n:
                    parts.append(self.verbatim_node(nodes[j]))
                    i = j + 1
                else:
                    i = j
                continue
            parts.append(self.print(node))
            i += 1
        return parts

    # Block + inline-run layout engine for HTML bodies -----------------------

    def print_body(self, nodes: Sequence[Node]) -> Doc:
        """Format a sequence of sibling nodes inside an HTML or Twig block container."""
        # Convert raw sibling list into logical entries:
        # either ("block", node, had_blank) or ("inline_run", [(node, space_before), ...], had_blank)
        entries = self._group_block_and_inline(nodes)
        if not entries:
            return ""

        # Optional alignment across consecutive single-line `{% set %}` statements.
        aligned_sets = self._compute_aligned_sets(entries) if self.settings.align_assignments else {}

        parts: list[Doc] = []
        i = 0
        n = len(entries)
        prev_kind = ""
        prev_node: Node | None = None

        while i < n:
            kind, payload, had_blank = entries[i]

            if kind == "block":
                assert isinstance(payload, Node)
                marker = self.ignore_marker(payload)

                if prev_kind:
                    if self._blank_between(prev_kind, prev_node, "block", payload, had_blank):
                        parts.append([HARDLINE, HARDLINE])
                    else:
                        parts.append(HARDLINE)

                if marker == IGNORE_START:
                    end = i
                    while end + 1 < n:
                        ek, ep, _ = entries[end + 1]
                        if ek == "block" and isinstance(ep, Node) and self.ignore_marker(ep) == IGNORE_END:
                            end += 1
                            break
                        end += 1
                    s_off = payload.start
                    e_payload = entries[end][1]
                    e_off = _entry_end_offset(e_payload)
                    parts.append(self.literal_multiline(self.file.source[s_off:e_off]))
                    prev_kind = "block"
                    prev_node = e_payload if isinstance(e_payload, Node) else None
                    i = end + 1
                    continue

                if marker == IGNORE:
                    parts.append(self.p_twig_comment(payload))
                    if i + 1 < n:
                        parts.append(HARDLINE)
                        nk, npay, _ = entries[i + 1]
                        if nk == "block" and isinstance(npay, Node):
                            parts.append(self.verbatim_node(npay))
                            prev_kind = "block"
                            prev_node = npay
                        else:
                            assert isinstance(npay, list)
                            s_off = npay[0][0].start
                            e_off = npay[-1][0].end
                            raw = self.file.source[s_off:e_off].strip("\r\n")
                            nl_pos = raw.find("\n")
                            cr_pos = raw.find("\r")
                            if nl_pos < 0 and cr_pos < 0:
                                raw = raw.lstrip(" \t")
                            else:
                                cut = min(x for x in (nl_pos, cr_pos) if x >= 0)
                                raw = raw[:cut].lstrip(" \t") + raw[cut:]
                            parts.append(self.literal_multiline(raw))
                            prev_kind = "inline_run"
                            prev_node = None
                        i += 2
                        continue
                    prev_kind = "block"
                    prev_node = payload
                    i += 1
                    continue

                if id(payload) in aligned_sets:
                    parts.append(aligned_sets[id(payload)])
                else:
                    parts.append(self.print(payload))
                prev_kind = "block"
                prev_node = payload
                i += 1
                continue

            # Inline run
            assert isinstance(payload, list)
            if prev_kind:
                if self._blank_between(prev_kind, prev_node, "inline_run", None, had_blank):
                    parts.append([HARDLINE, HARDLINE])
                else:
                    parts.append(HARDLINE)
            parts.append(self._print_inline_run(payload))
            prev_kind = "inline_run"
            prev_node = None
            i += 1

        return parts

    def _group_block_and_inline(
        self, nodes: Sequence[Node]
    ) -> list[tuple[str, Node | list[tuple[Node, bool]], bool]]:
        """Partition sibling nodes into block entries and contiguous inline runs."""
        entries: list[tuple[str, Node | list[tuple[Node, bool]], bool]] = []
        run: list[tuple[Node, bool]] = []
        run_had_blank = False
        pending_space = False
        pending_newline = False
        pending_blank = False

        def flush_run() -> None:
            nonlocal run, run_had_blank
            if run:
                # If a single standalone `twig_print` or inline `html_element` was the whole run, keep it as inline_run.
                entries.append(("inline_run", run, run_had_blank))
                run = []
                run_had_blank = False

        for idx, node in enumerate(nodes):
            if node.type == "text":
                txt = node.text or ""
                if not txt.strip():
                    if txt:
                        pending_space = True
                        nl = txt.count("\n") + txt.count("\r") - txt.count("\r\n")
                        if nl >= 1:
                            pending_newline = True
                        if nl >= 2:
                            pending_blank = True
                    continue
                # Non-whitespace text node.
                lead_ws = txt[: len(txt) - len(txt.lstrip(" \t\r\n"))]
                trail_ws = txt[len(txt.rstrip(" \t\r\n")) :]
                lead_nl = lead_ws.count("\n") + lead_ws.count("\r") - lead_ws.count("\r\n")
                if not run:
                    run_had_blank = pending_blank or lead_nl >= 2
                space_before = bool(run) and (pending_space or bool(lead_ws))
                run.append((node, space_before))
                pending_space = bool(trail_ws)
                trail_nl = trail_ws.count("\n") + trail_ws.count("\r") - trail_ws.count("\r\n")
                pending_newline = trail_nl >= 1
                pending_blank = trail_nl >= 2
                continue

            is_blk = self._is_block_in_context(
                node,
                nodes,
                idx,
                has_open_run=bool(run),
                had_newline=pending_newline,
                had_blank=pending_blank,
            )

            if is_blk:
                flush_run()
                had_blank = pending_blank or node.has_flag(FLAG_HAD_BLANK_BEFORE)
                entries.append(("block", node, had_blank))
                pending_space = False
                pending_newline = False
                pending_blank = False
            else:
                if not run:
                    run_had_blank = pending_blank or node.has_flag(FLAG_HAD_BLANK_BEFORE)
                run.append((node, bool(run) and pending_space))
                pending_space = False
                pending_newline = False
                pending_blank = False

        flush_run()
        return entries

    def _is_block_in_context(
        self,
        node: Node,
        siblings: Sequence[Node],
        idx: int,
        *,
        has_open_run: bool,
        had_newline: bool,
        had_blank: bool = False,
    ) -> bool:
        ntype = node.type
        if ntype in ("html_doctype", "html_comment", "html_cdata", "twig_verbatim"):
            return True
        if ntype == "html_element":
            if node.tag in INLINE_HTML_ELEMENTS and not node.has_flag(FLAG_FOREIGN):
                if self.settings.html_whitespace_sensitivity == "ignore":
                    return True
                return False
            return True
        if ntype in ("html_open_tag", "html_close_tag"):
            return node.tag not in INLINE_HTML_ELEMENTS
        if ntype == "twig_comment":
            if self.ignore_marker(node) is not None:
                return True
            if has_open_run and not had_newline:
                return False
            return True
        if ntype in ("twig_block", "twig_tag"):
            # Only treat a Twig block/tag as inline when structurally sitting inside a prose/inline
            # run (with non-whitespace text or inline HTML tag adjacent, not a standalone {{ ... }}),
            # and for twig_block only when its body is short simple inline content that will not wrap.
            if ntype == "twig_block":
                if not _is_compact_inline_twig_block(node):
                    return True
                if has_open_run and not had_blank and _prev_sibling_is_prose_or_inline_tag(siblings, idx):
                    return False
                if not has_open_run and _next_is_same_line_prose_or_inline_tag(siblings, idx):
                    return False
                return True
            if has_open_run and not had_newline and _prev_sibling_is_prose_or_inline_tag(siblings, idx):
                return False
            if not has_open_run and _next_is_same_line_prose_or_inline_tag(siblings, idx):
                return False
            return True
        # A standalone `twig_print` separated by newlines from siblings acts as a block line
        # (prevents `{{ redirectInput(...) }}\n{% if ... %}` from merging into an inline run),
        # without ever splitting an already-open inline run.
        if ntype == "twig_print":
            if not has_open_run and not _next_is_same_line_inline(siblings, idx):
                return True
        return False

    def _blank_between(
        self,
        prev_kind: str,
        prev_node: Node | None,
        curr_kind: str,
        curr_node: Node | None,
        had_blank: bool,
    ) -> bool:
        if self.settings.max_blank_lines == 0:
            return False

        # Never separate a leading comment from the item it documents unless source had a blank line.
        if prev_kind == "block" and prev_node is not None and prev_node.type in ("twig_comment", "html_comment"):
            return had_blank

        if self.settings.blank_lines_around_blocks:
            # Blank line before or after a Twig block (`{% block %}`, `{% if %}`, `{% for %}`, `{% macro %}`, etc.).
            if prev_kind == "block" and prev_node is not None and prev_node.type == "twig_block":
                return True
            if curr_kind == "block" and curr_node is not None and curr_node.type == "twig_block":
                return True

            # Directive group (`extends`, `import`, `set`, ...) followed by HTML element or inline run.
            prev_is_dir = prev_kind == "block" and prev_node is not None and _is_directive(prev_node)
            curr_is_dir = curr_kind == "block" and curr_node is not None and _is_directive(curr_node)
            if prev_is_dir and not curr_is_dir and curr_kind in ("block", "inline_run"):
                if curr_node is None or curr_node.type not in ("twig_comment",):
                    return True

        return had_blank

    def _compute_aligned_sets(
        self, entries: Sequence[tuple[str, Node | list[tuple[Node, bool]], bool]]
    ) -> dict[int, Doc]:
        aligned: dict[int, Doc] = {}
        i = 0
        n = len(entries)
        while i < n:
            run: list[Node] = []
            while i < n:
                kind, payload, had_blank = entries[i]
                if (
                    kind == "block"
                    and isinstance(payload, Node)
                    and payload.type == "twig_tag"
                    and payload.tag == "set"
                    and len(payload.children) == 3
                    and (not run or not had_blank or self.settings.max_blank_lines == 0)
                ):
                    run.append(payload)
                    i += 1
                else:
                    if not run:
                        i += 1
                    break
            if len(run) >= 2:
                names = [", ".join(t.text or "" for t in node.children[0].children) for node in run]
                max_len = max(len(name) for name in names)
                for node, name in zip(run, names, strict=True):
                    pad = " " * (max_len - len(name))
                    aligned[id(node)] = self._print_twig_tag(node, align_eq_pad=pad)
        return aligned

    def _print_inline_run(self, items: Sequence[tuple[Node, bool]]) -> Doc:
        """Print a contiguous inline run while respecting HTML whitespace sensitivity."""
        parts: list[Doc] = []
        n = len(items)
        for idx, (node, space_before) in enumerate(items):
            if idx > 0 and space_before:
                parts.append(LINE)

            if node.type == "text":
                txt = node.text or ""
                # Strip leading whitespace on first item and trailing whitespace on last item.
                if idx == 0:
                    txt = txt.lstrip(" \t\r\n")
                if idx == n - 1:
                    txt = txt.rstrip(" \t\r\n")
                # Collapse internal whitespace runs to single spaces; breakable at spaces.
                collapsed = (
                    _WS_COLLAPSE_RE.sub(" ", txt)
                    if ("\n" in txt or "\r" in txt or "\t" in txt or "  " in txt)
                    else txt
                )
                if idx > 0 and collapsed.startswith(" ") and space_before:
                    collapsed = collapsed[1:]
                if idx + 1 < n and collapsed.endswith(" "):
                    collapsed = collapsed[:-1]
                if collapsed:
                    # Emit words separated by `LINE`? Keep inline text words together with breakable spaces
                    # via Fill only when long, or plain `LINE` inside a Fill so lines wrap naturally!
                    tokens = collapsed.split(" ")
                    for ti, word in enumerate(tokens):
                        if ti > 0:
                            parts.append(LINE)
                        if word:
                            parts.append(word)
            elif node.type == "twig_block":
                parts.append(self._print_inline_twig_block(node))
            elif node.type == "html_element":
                parts.append(self._print_html_element(node, inline_context=True))
            else:
                parts.append(self.print(node))

        # Build a Fill of atomic chunks (items touching with NO space stay glued so `</a>.` never breaks!).
        if not parts:
            return ""
        chunks: list[Doc] = []
        cur_chunk: list[Doc] = []
        for p in parts:
            if p is LINE:
                if cur_chunk:
                    chunks.append(cur_chunk[0] if len(cur_chunk) == 1 else cur_chunk)
                    cur_chunk = []
                chunks.append(LINE)
            else:
                cur_chunk.append(p)
        if cur_chunk:
            chunks.append(cur_chunk[0] if len(cur_chunk) == 1 else cur_chunk)
        if len(chunks) == 1:
            return chunks[0]
        return Fill(chunks)

    # HTML elements & attributes ---------------------------------------------

    def p_html_doctype(self, node: Node) -> Doc:
        return node.text or ""

    def p_html_comment(self, node: Node) -> Doc:
        if node.children:
            parts: list[Doc] = []
            for ch in node.children:
                if ch.type == "text":
                    parts.append(self.literal_multiline(ch.text or ""))
                elif ch.type == "twig_block":
                    parts.append(self._print_inline_twig_block(ch))
                else:
                    parts.append(self.print(ch))
            return parts
        return self.literal_multiline(node.text or "")

    def p_html_cdata(self, node: Node) -> Doc:
        return self.literal_multiline(node.text or "")

    def p_html_open_tag(self, node: Node) -> Doc:
        return self._print_open_tag(
            node.text or node.tag,
            node.children[0],
            self_closing=node.has_flag(FLAG_SELF_CLOSING),
        )

    def p_html_close_tag(self, node: Node) -> Doc:
        return f"</{node.text or node.tag}>"

    def p_html_element(self, node: Node) -> Doc:
        return self._print_html_element(node, inline_context=False)

    def _print_html_element(self, node: Node, *, inline_context: bool) -> Doc:
        tag_name = node.text or node.tag
        attr_list = node.children[0]
        is_void_or_self = len(node.children) == 1

        if is_void_or_self:
            return self._print_open_tag(tag_name, attr_list, self_closing=node.has_flag(FLAG_SELF_CLOSING))

        body = node.children[1]
        close_tag = f"</{tag_name}>"

        # Raw / whitespace-verbatim elements (`<script>`, `<style>`, `<pre>`, `<textarea>`):
        # Format opening tag, preserve raw body contents verbatim!
        if node.has_flag(FLAG_RAW_BODY):
            open_doc = self._print_open_tag(tag_name, attr_list, self_closing=False)
            raw_parts: list[Doc] = []
            for ch in body.children:
                raw_parts.append(self.print(ch))
            return [open_doc, raw_parts, close_tag]

        # Empty element: `<div></div>`
        if not body.children or all(c.type == "text" and not (c.text or "").strip() for c in body.children):
            open_doc = self._print_open_tag(tag_name, attr_list, self_closing=False)
            return [open_doc, close_tag]

        # Inline element inside an inline run (e.g. `<a href="...">order #{{ order.number }}</a>.`):
        # NEVER split the closing tag (`</a\n>.`), and keep body attached if CSS sensitivity requires it!
        is_inline_tag = node.tag in INLINE_HTML_ELEMENTS and not node.has_flag(FLAG_FOREIGN)
        ws_mode = self.settings.html_whitespace_sensitivity

        if inline_context and is_inline_tag and ws_mode != "ignore":
            open_doc = self._print_open_tag(tag_name, attr_list, self_closing=False)
            inner_doc = self._print_inline_element_body(body.children)
            return [open_doc, inner_doc, close_tag]

        # Check whether body is purely simple inline content (no block children, no comments).
        is_pure_inline_body = _body_is_pure_inline(body.children)
        open_doc = self._print_open_tag(tag_name, attr_list, self_closing=False)

        if ws_mode == "strict" and is_pure_inline_body:
            # In strict mode, only break inside the element if leading/trailing whitespace already existed.
            has_lead_ws = _body_has_edge_ws(body.children, leading=True)
            has_trail_ws = _body_has_edge_ws(body.children, leading=False)
            if not (has_lead_ws and has_trail_ws):
                inner_doc = self._print_inline_element_body(body.children)
                return [open_doc, inner_doc, close_tag]

        if is_pure_inline_body and ws_mode != "ignore":
            # Try printing `<tag ...>inline</tag>` on one line; if opening tag or content breaks,
            # indent cleanly onto its own lines (without ever splitting `</tag>`!).
            body_doc = self.print_body(body.children)
            return group(
                [
                    open_doc,
                    indent([SOFTLINE, body_doc]),
                    SOFTLINE,
                    close_tag,
                ]
            )

        # Block body (contains nested HTML elements, Twig blocks, comments, or `ws_mode == "ignore"`).
        body_doc = self.print_body(body.children)
        return [
            open_doc,
            indent([HARDLINE, body_doc]),
            HARDLINE,
            close_tag,
        ]

    def _print_inline_element_body(self, nodes: Sequence[Node]) -> Doc:
        """Print children inside an inline HTML tag preserving interior spaces."""
        parts: list[Doc] = []
        for ch in nodes:
            if ch.type == "text":
                raw_t = ch.text or ""
                txt = (
                    _WS_COLLAPSE_RE.sub(" ", raw_t)
                    if ("\n" in raw_t or "\r" in raw_t or "\t" in raw_t or "  " in raw_t)
                    else raw_t
                )
                parts.append(txt)
            elif ch.type == "twig_block":
                parts.append(self._print_inline_twig_block(ch))
            elif ch.type == "html_element":
                parts.append(self._print_html_element(ch, inline_context=True))
            else:
                parts.append(self.print(ch))
        return parts

    def _print_open_tag(
        self,
        tag_name: str,
        attr_list: Node,
        *,
        self_closing: bool,
        group_id: object | None = None,
    ) -> Doc:
        attrs = attr_list.children
        close_flat = " />" if self_closing else ">"
        close_break = "/>" if self_closing else ">"

        if not attrs:
            return f"<{tag_name}{close_flat}"

        threshold = self.settings.html_attribute_break_threshold
        force_break = threshold > 0 and len(attrs) >= threshold

        # Special case: `<article{{ attributes.addClass('order') }}>` (no space before first Twig attr!).
        first_has_space = attrs[0].has_flag(FLAG_SPACE_BEFORE) or attrs[0].type == "html_attr"

        attr_docs = [self._print_attr_item(a) for a in attrs]

        if len(attrs) == 1 and not first_has_space:
            # Keep `<article{{ attributes }}>` tight without adding a stray space!
            if group_id is None:
                return ["<", tag_name, attr_docs[0], close_flat]
            return group(["<", tag_name, attr_docs[0], close_flat], id=group_id)

        if self.settings.html_attribute_wrap == "fill" and not force_break:
            close_part: Doc = (
                close_flat
                if self.settings.html_bracket_same_line
                else IfBreak([SOFTLINE, close_break], close_flat)
            )
            if not first_has_space:
                fill_parts: list[Doc] = []
                for idx, adoc in enumerate(attr_docs[1:]):
                    if idx > 0:
                        fill_parts.append(LINE)
                    fill_parts.append(adoc)
                return group(
                    ["<", tag_name, attr_docs[0], indent([LINE, Fill(fill_parts)]), close_part],
                    id=group_id,
                )
            fill_parts = []
            for idx, adoc in enumerate(attr_docs):
                if idx > 0:
                    fill_parts.append(LINE)
                fill_parts.append(adoc)
            return group(
                ["<", tag_name, indent([LINE, Fill(fill_parts)]), close_part],
                id=group_id,
            )

        # Default: `one_per_line`
        sep = HARDLINE if force_break else LINE
        first_sep: Doc = (HARDLINE if force_break else LINE) if first_has_space else ""
        attr_chain: list[Doc] = []
        for idx, adoc in enumerate(attr_docs):
            if idx == 0:
                if first_sep != "":
                    attr_chain.append(first_sep)
                attr_chain.append(adoc)
            else:
                item_sep = sep if (attrs[idx].has_flag(FLAG_SPACE_BEFORE) or attrs[idx].type == "html_attr") else ""
                if item_sep != "":
                    attr_chain.append(item_sep)
                attr_chain.append(adoc)

        if self.settings.html_bracket_same_line:
            close_doc: Doc = close_flat
        else:
            close_doc = [HARDLINE, close_break] if force_break else IfBreak([SOFTLINE, close_break], close_flat)

        return group(
            ["<", tag_name, indent(attr_chain), close_doc],
            should_break=force_break,
            id=group_id,
        )

    def _print_attr_item(self, node: Node) -> Doc:
        if node.type == "html_attr":
            if node.has_flag(FLAG_BOOLEAN_ATTR):
                return node.tag
            quote = "" if node.has_flag(FLAG_UNQUOTED) else (node.open_delim or '"')
            val_parts: list[Doc] = []
            for ch in node.children:
                if ch.type == "text":
                    val_parts.append(self.literal_multiline(ch.text or ""))
                elif ch.type == "twig_block":
                    val_parts.append(self._print_inline_twig_block(ch))
                else:
                    val_parts.append(self.print(ch))
            return [node.tag, "=", quote, val_parts, quote]
        if node.type == "twig_block":
            return self._print_inline_twig_block(node)
        return self.print(node)


_COMPLEX_INLINE_EXPR_TYPES = frozenset({"hash_expr", "array_expr", "ternary_expr", "arrow_expr"})


def _expr_complexity(node: Node, *, limit: int) -> int:
    """Count AST nodes in ``node`` up to ``limit + 1``, rejecting complex literals/ternaries."""
    count = 0
    stack = [node]
    while stack:
        cur = stack.pop()
        if cur.type in _COMPLEX_INLINE_EXPR_TYPES:
            return limit + 1
        count += 1
        if count > limit:
            return count
        if cur.children:
            stack.extend(cur.children)
    return count


def _is_compact_inline_twig_block(node: Node) -> bool:
    """True when ``node`` is a structurally compact inline Twig block safe to stay inline."""
    if node.tag not in ("if", "for", "with") or len(node.children) > 3:
        return False
    for sec in node.children[:-1]:
        hdr = sec.children[0]
        if hdr.children:
            total = 0
            for ch in hdr.children:
                total += _expr_complexity(ch, limit=7)
                if total > 7:
                    return False
        for ch in sec.children[1].children:
            if ch.type == "text":
                txt = ch.text or ""
                if "\n" in txt or "\r" in txt or len(txt) > 40:
                    return False
                continue
            if ch.type == "twig_print":
                if ch.children and _expr_complexity(ch.children[0], limit=5) > 5:
                    return False
                continue
            return False
    return True


def _prev_sibling_is_prose_or_inline_tag(siblings: Sequence[Node], idx: int) -> bool:
    j = idx - 1
    while j >= 0:
        prev = siblings[j]
        if prev.type == "text":
            if (prev.text or "").strip():
                return True
            if "\n" in (prev.text or "") or "\r" in (prev.text or ""):
                return False
            j -= 1
            continue
        return prev.type == "html_element" and prev.tag in INLINE_HTML_ELEMENTS and not prev.has_flag(FLAG_FOREIGN)
    return False


def _next_is_same_line_prose_or_inline_tag(siblings: Sequence[Node], idx: int) -> bool:
    if idx + 1 >= len(siblings):
        return False
    nxt = siblings[idx + 1]
    if nxt.type == "text":
        txt = nxt.text or ""
        if not txt:
            return False
        first_nl = txt.find("\n")
        first_cr = txt.find("\r")
        cut = min(x for x in (first_nl, first_cr, len(txt)) if x >= 0)
        return bool(txt[:cut].strip())
    return nxt.type == "html_element" and nxt.tag in INLINE_HTML_ELEMENTS and not nxt.has_flag(FLAG_FOREIGN)


def _is_directive(node: Node) -> bool:
    return node.type == "twig_tag" and node.tag in _DIRECTIVE_TAGS


def _next_is_same_line_inline(siblings: Sequence[Node], idx: int) -> bool:
    if idx + 1 >= len(siblings):
        return False
    nxt = siblings[idx + 1]
    if nxt.type == "text":
        txt = nxt.text or ""
        if not txt:
            return False
        first_nl = txt.find("\n")
        first_cr = txt.find("\r")
        cut = min(x for x in (first_nl, first_cr, len(txt)) if x >= 0)
        return bool(txt[:cut].strip())
    if nxt.type == "twig_print":
        return True
    if nxt.type == "html_element" and nxt.tag in INLINE_HTML_ELEMENTS and not nxt.has_flag(FLAG_FOREIGN):
        return True
    return False


def _body_is_pure_inline(children: Sequence[Node]) -> bool:
    for ch in children:
        t = ch.type
        if t == "text":
            continue
        if t == "twig_print":
            continue
        if t == "html_element":
            if ch.tag in INLINE_HTML_ELEMENTS and not ch.has_flag(FLAG_FOREIGN) and not ch.has_flag(FLAG_RAW_BODY):
                if len(ch.children) == 1 or _body_is_pure_inline(ch.children[1].children):
                    continue
            return False
        return False
    return True


def _body_has_edge_ws(children: Sequence[Node], *, leading: bool) -> bool:
    if not children:
        return False
    node = children[0] if leading else children[-1]
    if node.type != "text":
        return False
    txt = node.text or ""
    if not txt:
        return False
    return txt[0] in " \t\r\n" if leading else txt[-1] in " \t\r\n"


def _entry_end_offset(payload: Node | list[tuple[Node, bool]]) -> int:
    if isinstance(payload, Node):
        return payload.end
    return payload[-1][0].end
