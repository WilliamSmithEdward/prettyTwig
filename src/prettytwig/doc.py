"""The layout document model and iterative printer that fits it to a line width.

A document describes text with optional line breaks, in the style of
Wadler's prettier printer as Prettier implements it. A ``Group`` prints on
one line when it fits and breaks every ``Line`` directly inside it when it
does not. ``HARDLINE`` always breaks and forces every enclosing group to
break. The printer is iterative, so deeply nested documents do not exhaust
the Python stack.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

# A document is a str, a list of documents, or one of the node classes below.
Doc = object

_MODE_BREAK = 0
_MODE_FLAT = 1


@dataclass(eq=False, slots=True)
class Group:
    contents: Doc
    should_break: bool = False
    id: object | None = None
    expanded_states: Sequence[Doc] | None = None


@dataclass(eq=False, slots=True)
class Indent:
    contents: Doc


@dataclass(eq=False, slots=True)
class Align:
    """Indent the contents by ``spaces`` extra columns."""

    spaces: int
    contents: Doc


@dataclass(eq=False, slots=True)
class Line:
    hard: bool = False
    soft: bool = False
    literal: bool = False
    break_parent: bool = False


@dataclass(eq=False, slots=True)
class IfBreak:
    break_contents: Doc
    flat_contents: Doc = ""
    group_id: object | None = None


@dataclass(eq=False, slots=True)
class IndentIfBreak:
    contents: Doc
    group_id: object


@dataclass(eq=False, slots=True)
class LineSuffix:
    """Text deferred to the end of the line."""

    contents: Doc


@dataclass(eq=False, slots=True)
class BreakParent:
    pass


@dataclass(eq=False, slots=True)
class EnsureLine:
    """A line break, unless nothing but indentation is on the line yet."""


@dataclass(eq=False, slots=True)
class Fill:
    """Content, separator, content, ...: separators break only where needed."""

    parts: list[Doc] = field(default_factory=list)
    offset: int = 0


@dataclass(eq=False, slots=True)
class Wrapped:
    """Words that wrap to the line width at print time, each line prefixed."""

    prefix: str
    words: list[str]
    lines: list[str] | None = None


@dataclass(eq=False, slots=True)
class TrimIndent:
    """Remove the indentation printed since the last line break: go to column 0."""


@dataclass(eq=False, slots=True)
class _Tail:
    seq: list[Doc]
    idx: int


LINE = Line()
SOFTLINE = Line(soft=True)
ENSURE_LINE = EnsureLine()
TRIM_INDENT = TrimIndent()
_HARD = Line(hard=True)
_BREAK_PARENT = BreakParent()
HARDLINE: Doc = Line(hard=True, break_parent=True)
LITERALLINE: Doc = Line(hard=True, literal=True, break_parent=True)
BREAK_PARENT = _BREAK_PARENT
_EXIT_GROUP = object()


def group(contents: Doc, should_break: bool = False, id: object | None = None) -> Group:
    return Group(contents, should_break, id)


def conditional_group(states: Sequence[Doc]) -> Group:
    return Group(states[0], False, None, list(states))


def indent(contents: Doc) -> Indent:
    return Indent(contents)


def join(separator: Doc, docs: Sequence[Doc]) -> list[Doc]:
    n = len(docs)
    if n <= 1:
        return list(docs)
    out: list[Doc] = [separator] * (2 * n - 1)
    out[0::2] = docs
    return out


def propagate_breaks(doc: Doc) -> None:
    """Mark every group that contains a hard break as broken."""
    group_stack: list[Group] = []
    stack: list[Any] = [doc]
    seen: set[int] = set()
    pop = stack.pop
    push = stack.append
    while stack:
        node = pop()
        if node is _EXIT_GROUP:
            grp = group_stack.pop()
            if grp.should_break and group_stack:
                parent = group_stack[-1]
                if parent.expanded_states is None and not parent.should_break:
                    parent.should_break = True
            continue
        t = type(node)
        if t is list:
            for child in node:
                ct = type(child)
                if ct is str:
                    continue
                if ct is Line:
                    if child.break_parent and group_stack:
                        parent = group_stack[-1]
                        if parent.expanded_states is None and not parent.should_break:
                            parent.should_break = True
                    continue
                if ct is EnsureLine or ct is TrimIndent or ct is Wrapped:
                    continue
                push(child)
        elif t is str:
            continue
        elif t is Line:
            if node.break_parent and group_stack:
                parent = group_stack[-1]
                if parent.expanded_states is None and not parent.should_break:
                    parent.should_break = True
        elif t is BreakParent:
            if group_stack:
                parent = group_stack[-1]
                if parent.expanded_states is None and not parent.should_break:
                    parent.should_break = True
        elif t is Group:
            nid = id(node)
            if nid in seen:
                if node.should_break and group_stack:
                    parent = group_stack[-1]
                    if parent.expanded_states is None and not parent.should_break:
                        parent.should_break = True
                continue
            seen.add(nid)
            group_stack.append(node)
            push(_EXIT_GROUP)
            if node.expanded_states is not None:
                for state in reversed(node.expanded_states):
                    st = type(state)
                    if st is not str:
                        push(state)
            else:
                ct = type(node.contents)
                if ct is not str:
                    push(node.contents)
        elif t is Indent or t is Align or t is LineSuffix or t is IndentIfBreak:
            ct = type(node.contents)
            if ct is not str:
                push(node.contents)
        elif t is IfBreak:
            ft = type(node.flat_contents)
            if ft is not str:
                push(node.flat_contents)
            bt = type(node.break_contents)
            if bt is not str:
                push(node.break_contents)
        elif t is Fill:
            parts = node.parts
            for idx in range(len(parts) - 1, node.offset - 1, -1):
                child = parts[idx]
                ct = type(child)
                if ct is not str:
                    push(child)


@dataclass(slots=True)
class _Indentation:
    text: str
    width: int
    eol_text: str
    next_level: _Indentation | None = None


class Printer:
    def __init__(
        self,
        width: int,
        indent_unit: str,
        indent_width: int,
        eol: str,
        base_indent: str = "",
        trim_trailing: bool = True,
    ) -> None:
        self.width = width
        self.indent_unit = indent_unit
        self.indent_width = indent_width
        self.eol = eol
        self.base_indent = base_indent
        self.trim_trailing = trim_trailing

    def _indent_one(self, base: _Indentation) -> _Indentation:
        nxt = base.next_level
        if nxt is None:
            text = base.text + self.indent_unit
            nxt = _Indentation(text, base.width + self.indent_width, self.eol + text)
            base.next_level = nxt
        return nxt

    def _align_spaces(self, base: _Indentation, spaces: int) -> _Indentation:
        if spaces == 0:
            return base
        text = base.text + " " * spaces
        return _Indentation(text, base.width + spaces, self.eol + text)

    def print(self, doc: Doc) -> str:
        propagate_breaks(doc)
        base_width = sum(self.indent_width if ch == "\t" else 1 for ch in self.base_indent)
        root = _Indentation(self.base_indent, base_width, self.eol + self.base_indent)
        out: list[str] = []
        pos = base_width
        line_suffix: list[tuple[_Indentation, int, Doc]] = []
        group_modes: dict[object, int] = {}
        cmds: list[tuple[_Indentation, int, Any]] = [(root, _MODE_BREAK, doc)]
        content = False
        pop_cmd = cmds.pop
        push_cmd = cmds.append
        push_out = out.append
        width_limit = self.width
        eol = self.eol
        trim_trailing = self.trim_trailing

        while cmds:
            ind, mode, node = pop_cmd()
            t = type(node)
            if t is str:
                if node:
                    if line_suffix and not node.isspace():
                        push_cmd((ind, mode, node))
                        push_cmd((ind, mode, _HARD))
                        continue
                    push_out(node)
                    if "\n" in node:
                        newline = node.rfind("\n")
                        pos = len(node) - newline - 1
                        tail = node[newline + 1 :]
                        content = bool(tail) and not tail.isspace()
                    else:
                        pos += len(node)
                        if not content and not node.isspace():
                            content = True
            elif t is list:
                n_list = len(node)
                idx = 0
                if not line_suffix:
                    while idx < n_list:
                        child = node[idx]
                        ct = type(child)
                        if ct is str:
                            if child:
                                push_out(child)
                                if "\n" in child:
                                    newline = child.rfind("\n")
                                    pos = len(child) - newline - 1
                                    tail = child[newline + 1 :]
                                    content = bool(tail) and not tail.isspace()
                                else:
                                    pos += len(child)
                                    if not content and not child.isspace():
                                        content = True
                            idx += 1
                        elif ct is Line:
                            if mode == _MODE_FLAT and not child.hard:
                                if not child.soft:
                                    push_out(" ")
                                    pos += 1
                            else:
                                if trim_trailing and not child.literal:
                                    _trim(out)
                                content = False
                                if child.literal:
                                    push_out(eol)
                                    pos = 0
                                else:
                                    push_out(ind.eol_text)
                                    pos = ind.width
                            idx += 1
                        else:
                            break
                if idx < n_list:
                    for j in range(n_list - 1, idx - 1, -1):
                        child = node[j]
                        if child != "":
                            push_cmd((ind, mode, child))
            elif t is Line:
                if mode == _MODE_FLAT and not node.hard:
                    if not node.soft:
                        push_out(" ")
                        pos += 1
                    continue
                if line_suffix:
                    push_cmd((ind, mode, node))
                    for entry in reversed(line_suffix):
                        push_cmd(entry)
                    line_suffix = []
                    if trim_trailing:
                        _trim(out)
                    continue
                if trim_trailing and not node.literal:
                    _trim(out)
                content = False
                if node.literal:
                    push_out(eol)
                    pos = 0
                else:
                    push_out(ind.eol_text)
                    pos = ind.width
            elif t is Group:
                if mode == _MODE_FLAT and not node.should_break:
                    push_cmd((ind, _MODE_FLAT, node.contents))
                    if node.id is not None:
                        group_modes[node.id] = _MODE_FLAT
                    continue
                flat = (ind, _MODE_FLAT, node.contents)
                rem = width_limit - pos
                if not node.should_break and self._fits(flat, cmds, rem, group_modes):
                    push_cmd(flat)
                    chosen = _MODE_FLAT
                elif node.expanded_states is not None:
                    most_expanded = node.expanded_states[-1]
                    if node.should_break:
                        push_cmd((ind, _MODE_BREAK, most_expanded))
                        chosen = _MODE_BREAK
                    else:
                        chosen = _MODE_BREAK
                        for state in node.expanded_states[1:]:
                            attempt = (ind, _MODE_FLAT, state)
                            if self._fits(attempt, cmds, rem, group_modes):
                                push_cmd(attempt)
                                chosen = _MODE_FLAT
                                break
                        else:
                            push_cmd((ind, _MODE_BREAK, most_expanded))
                else:
                    push_cmd((ind, _MODE_BREAK, node.contents))
                    chosen = _MODE_BREAK
                if node.id is not None:
                    group_modes[node.id] = chosen
            elif t is Indent:
                push_cmd((self._indent_one(ind), mode, node.contents))
            elif t is IfBreak:
                group_mode = group_modes.get(node.group_id, _MODE_FLAT) if node.group_id is not None else mode
                contents = node.break_contents if group_mode == _MODE_BREAK else node.flat_contents
                if contents != "":
                    push_cmd((ind, mode, contents))
            elif t is BreakParent:
                pass
            elif t is LineSuffix:
                if line_suffix:
                    push_cmd((ind, mode, node))
                    push_cmd((ind, mode, _HARD))
                    continue
                line_suffix.append((ind, mode, node.contents))
            elif t is EnsureLine:
                if content:
                    push_cmd((ind, mode, _HARD))
                elif line_suffix:
                    if trim_trailing:
                        _trim(out)
                    if out and out[-1].endswith(("\n", "\r")):
                        push_out(ind.text)
                        pos = ind.width
                    for _, suffix_mode, suffix in reversed(line_suffix):
                        push_cmd((ind, suffix_mode, _HARD))
                        push_cmd((ind, suffix_mode, _without_leading_space(suffix)))
                    line_suffix = []
                elif out:
                    if trim_trailing:
                        _trim(out)
                    if out and out[-1].endswith(("\n", "\r")):
                        push_out(ind.text)
                        pos = ind.width
            elif t is Fill:
                self._print_fill(ind, mode, node, cmds, pos, line_suffix, group_modes)
            elif t is Align:
                spaces = node.spaces if node.spaces >= 0 else max(pos - ind.width, 0)
                push_cmd((self._align_spaces(ind, spaces), mode, node.contents))
            elif t is IndentIfBreak:
                group_mode = group_modes.get(node.group_id, _MODE_FLAT)
                if group_mode == _MODE_BREAK:
                    push_cmd((self._indent_one(ind), mode, node.contents))
                else:
                    push_cmd((ind, mode, node.contents))
            elif t is Wrapped:
                pos = self._print_wrapped(ind, node, out, pos)
                content = True
            elif t is TrimIndent:
                if not content:
                    _trim(out)
                    pos = 0
            else:  # pragma: no cover
                raise TypeError(f"not a document: {node!r}")

            if not cmds and line_suffix:
                for entry in reversed(line_suffix):
                    push_cmd(entry)
                line_suffix = []
        if trim_trailing:
            _trim(out)
        return "".join(out)

    def _fits(
        self,
        next_cmd: tuple[_Indentation, int, Any],
        rest: list[tuple[_Indentation, int, Any]],
        width: int,
        group_modes: dict[object, int],
        must_be_flat: bool = False,
    ) -> bool:
        rest_index = len(rest)
        cmds: list[tuple[int, Any]] = [(next_cmd[1], next_cmd[2])]
        pop_cmd = cmds.pop
        push_cmd = cmds.append
        while width >= 0:
            if not cmds:
                if rest_index == 0:
                    return True
                rest_index -= 1
                entry = rest[rest_index]
                push_cmd((entry[1], entry[2]))
                continue
            mode, node = pop_cmd()
            t = type(node)
            if t is str:
                if "\n" in node:
                    idx_nl: int = node.find("\n")
                    return width - idx_nl >= 0
                width -= len(node)
            elif t is list:
                n = len(node)
                idx = 0
                while idx < n:
                    child = node[idx]
                    ct = type(child)
                    if ct is str:
                        if "\n" in child:
                            idx_nl_c: int = child.find("\n")
                            return width - idx_nl_c >= 0
                        width -= len(child)
                        if width < 0:
                            return False
                        idx += 1
                    elif ct is Line:
                        if mode == _MODE_BREAK or child.hard:
                            return True
                        if not child.soft:
                            width -= 1
                            if width < 0:
                                return False
                        idx += 1
                    else:
                        break
                if idx < n:
                    rem_n = n - idx
                    if rem_n > 32:
                        if idx + 1 < n:
                            push_cmd((mode, _Tail(node, idx + 1)))
                        if node[idx] != "":
                            push_cmd((mode, node[idx]))
                    else:
                        for j in range(n - 1, idx - 1, -1):
                            child = node[j]
                            if child != "":
                                push_cmd((mode, child))
            elif t is _Tail:
                seq = node.seq
                idx = node.idx
                if idx + 1 < len(seq):
                    push_cmd((mode, _Tail(seq, idx + 1)))
                child = seq[idx]
                if child != "":
                    push_cmd((mode, child))
            elif t is Line:
                if mode == _MODE_BREAK or node.hard:
                    return True
                if not node.soft:
                    width -= 1
            elif t is Group:
                if must_be_flat and node.should_break:
                    return False
                group_mode = _MODE_BREAK if node.should_break else mode
                contents = node.contents
                if node.expanded_states is not None and group_mode == _MODE_BREAK:
                    contents = node.expanded_states[-1]
                push_cmd((group_mode, contents))
            elif t is Indent or t is Align or t is IndentIfBreak:
                push_cmd((mode, node.contents))
            elif t is IfBreak:
                group_mode = group_modes.get(node.group_id, _MODE_FLAT) if node.group_id is not None else mode
                contents = node.break_contents if group_mode == _MODE_BREAK else node.flat_contents
                if contents != "":
                    push_cmd((mode, contents))
            elif t is BreakParent or t is LineSuffix or t is TrimIndent:
                continue
            elif t is Fill:
                parts = node.parts
                off = node.offset
                if off < len(parts):
                    if off + 1 < len(parts):
                        push_cmd((mode, Fill(parts, off + 1)))
                    push_cmd((mode, parts[off]))
            elif t is Wrapped or t is EnsureLine:
                return True
        return False

    def _print_fill(
        self,
        ind: _Indentation,
        mode: int,
        node: Fill,
        cmds: list[tuple[_Indentation, int, Doc]],
        pos: int,
        line_suffix: list[tuple[_Indentation, int, Doc]],
        group_modes: dict[object, int],
    ) -> None:
        parts = node.parts
        offset = node.offset
        remaining_len = len(parts) - offset
        if remaining_len <= 0:
            return
        rem = self.width - pos
        content = parts[offset]
        content_flat = (ind, _MODE_FLAT, content)
        content_fits = self._fits(content_flat, [], rem, group_modes, True)
        if remaining_len == 1:
            cmds.append(content_flat if content_fits else (ind, _MODE_BREAK, content))
            return
        whitespace = parts[offset + 1]
        if remaining_len == 2:
            if content_fits:
                cmds.append((ind, _MODE_FLAT, whitespace))
                cmds.append(content_flat)
            else:
                cmds.append((ind, _MODE_BREAK, whitespace))
                cmds.append((ind, _MODE_BREAK, content))
            return
        remaining = Fill(parts, offset + 2)
        second = parts[offset + 2]
        pair_flat = (ind, _MODE_FLAT, [content, whitespace, second])
        pair_fits = self._fits(pair_flat, [], rem, group_modes, True)
        cmds.append((ind, mode, remaining))
        if pair_fits:
            cmds.append((ind, _MODE_FLAT, whitespace))
            cmds.append(content_flat)
        elif content_fits:
            cmds.append((ind, _MODE_BREAK, whitespace))
            cmds.append(content_flat)
        else:
            cmds.append((ind, _MODE_BREAK, whitespace))
            cmds.append((ind, _MODE_BREAK, content))

    def _print_wrapped(self, ind: _Indentation, node: Wrapped, out: list[str], pos: int) -> int:
        texts: list[str]
        if node.lines is not None and all(
            (pos if i == 0 else ind.width) + len(line) <= self.width for i, line in enumerate(node.lines)
        ):
            texts = node.lines
        else:
            texts = [
                (node.prefix + " ".join(words)).rstrip()
                for words in wrap_words(
                    node.words,
                    first=self.width - pos - len(node.prefix),
                    rest=self.width - ind.width - len(node.prefix),
                )
            ]
        for i, text in enumerate(texts):
            if i:
                out.append(self.eol + ind.text)
                pos = ind.width
            out.append(text)
            pos += len(text)
        return pos


def wrap_words(words: Sequence[str], first: int, rest: int) -> list[list[str]]:
    """Split words into lines no longer than the widths given, where possible."""
    lines: list[list[str]] = [[]]
    available = first
    length = 0
    for word in words:
        current = lines[-1]
        extra = len(word) + (1 if current else 0)
        if current and length + extra > available:
            lines.append([word])
            length = len(word)
            available = rest
        else:
            current.append(word)
            length += extra
    return lines


def _without_leading_space(doc: Doc) -> Doc:
    if isinstance(doc, list) and doc and doc[0] == " ":
        return doc[1:]
    return doc


def _trim(out: list[str]) -> None:
    while out:
        trimmed = out[-1].rstrip(" \t")
        if trimmed:
            out[-1] = trimmed
            return
        out.pop()


def print_doc(
    doc: Doc,
    width: int,
    indent_unit: str = "    ",
    indent_width: int = 4,
    eol: str = "\n",
    base_indent: str = "",
    trim_trailing: bool = True,
) -> str:
    return Printer(width, indent_unit, indent_width, eol, base_indent, trim_trailing).print(doc)
