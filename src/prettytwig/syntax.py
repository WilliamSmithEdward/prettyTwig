"""The syntax model the formatter works on.

Both Twig constructs and template-aware HTML constructs share one lightweight
``Node`` representation using fixed ``__slots__`` so parsing, rewriting,
printing, and verification stay fast and memory-efficient.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

# Bitmask flags stored on Node.flags.
FLAG_VERBATIM = 1 << 0
FLAG_SELF_CLOSING = 1 << 1
FLAG_FOREIGN = 1 << 2
FLAG_SPACE_BEFORE = 1 << 3
FLAG_SPACE_AFTER = 1 << 4
FLAG_PLAIN_DOUBLE = 1 << 5
FLAG_PLAIN_SINGLE = 1 << 6
FLAG_TRAILING_COMMA = 1 << 7
FLAG_MULTILINE = 1 << 8
FLAG_HAD_BLANK_BEFORE = 1 << 9
FLAG_UNQUOTED = 1 << 10
FLAG_BOOLEAN_ATTR = 1 << 11
FLAG_SHORT_BLOCK = 1 << 12
FLAG_RAW_BODY = 1 << 13
FLAG_IMPLICIT_SPACE = 1 << 14


_EMPTY_CHILDREN: list[Node] = []


class Node:
    __slots__ = (
        "type",
        "children",
        "text",
        "start",
        "end",
        "line",
        "column",
        "open_delim",
        "close_delim",
        "tag",
        "flags",
    )

    def __init__(
        self,
        type: str,
        children: list[Node] | None = None,
        *,
        text: str | None = None,
        start: int = -1,
        end: int = -1,
        line: int = -1,
        column: int = -1,
        open_delim: str = "",
        close_delim: str = "",
        tag: str = "",
        flags: int = 0,
    ) -> None:
        self.type = type
        self.children: list[Node] = _EMPTY_CHILDREN if children is None else children
        self.text = text
        self.start = start
        self.end = end
        self.line = line
        self.column = column
        self.open_delim = open_delim
        self.close_delim = close_delim
        self.tag = tag
        self.flags = flags

    def has_flag(self, flag: int) -> bool:
        return bool(self.flags & flag)

    def set_flag(self, flag: int) -> None:
        self.flags |= flag

    def clear_flag(self, flag: int) -> None:
        self.flags &= ~flag

    @property
    def is_verbatim(self) -> bool:
        return bool(self.flags & FLAG_VERBATIM)

    def __repr__(self) -> str:  # pragma: no cover
        extra = f", tag={self.tag!r}" if self.tag else ""
        if self.text is not None:
            return f"Node({self.type!r}, text={self.text!r}{extra})"
        return f"Node({self.type!r}, {len(self.children)} children{extra})"


@dataclass(slots=True)
class SourceFile:
    source: str
    root: Node
    eol: str
    is_html: bool = True

    def slice(self, node: Node) -> str:
        if node.start < 0 or node.end < 0:
            return ""
        return self.source[node.start : node.end]


def detect_eol(text: str) -> str:
    index = text.find("\n")
    if index > 0 and text[index - 1] == "\r":
        return "\r\n"
    if index >= 0:
        return "\n"
    if "\r" in text:
        return "\r"
    return "\n"


def walk(root: Node) -> Iterator[Node]:
    """Iterative pre-order traversal of ``root``."""
    stack = [root]
    while stack:
        node = stack.pop()
        yield node
        if node.children:
            stack.extend(reversed(node.children))
