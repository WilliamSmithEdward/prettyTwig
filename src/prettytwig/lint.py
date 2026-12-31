"""Optional lint rules for Twig templates with per-file opt-in and selective suppression.

Currently provides the ``raw-html`` rule, enabled either via config
(``lint_raw_html = "warn"`` or ``"error"``) or inside a template via:

- ``{# prettytwig-no-raw-html #}`` (or ``{# prettytwig-no-raw-html-file #}``)
  to opt the whole template in (defaults to ``"error"``; accepts optional
  ``: warn`` or ``: error``)
- ``{# prettytwig-no-raw-html-start #}`` ... ``{# prettytwig-no-raw-html-end #}``
  to opt a region in (defaults to ``"error"``; accepts optional ``: warn`` or
  ``: error``)

Flags any raw HTML construct (elements, open/close tags, DOCTYPE, HTML
comments, and CDATA) in a Twig template unless suppressed by:

- ``{# prettytwig-allow-raw-html #}`` (next node/element and its subtree, or
  trailing end-of-line comment on the same line) or
  ``{# prettytwig-allow-raw-html: br, strong #}`` (selective tags)
- ``{# prettytwig-allow-raw-html-start #}`` ... ``{# prettytwig-allow-raw-html-end #}``
  (region suppression, also accepting an optional ``: tag1, tag2`` filter)
- ``{# prettytwig-allow-raw-html-file #}`` (whole-file suppression anywhere in
  the template, also accepting an optional ``: tag1, tag2`` filter)
- ``lint_raw_html_allow`` patterns in config (such as ``["twig:*", "br"]``)
- Per-glob ``[[overrides]]`` setting ``lint_raw_html = "off"``
"""

from __future__ import annotations

import fnmatch
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from prettytwig.parsing import _build_html_nodes, _LineIndex, parse
from prettytwig.settings import Settings
from prettytwig.syntax import Node, SourceFile, walk

Severity = Literal["warn", "error"]

_ALLOW_NEXT = "prettytwig-allow-raw-html"
_ALLOW_START = "prettytwig-allow-raw-html-start"
_ALLOW_END = "prettytwig-allow-raw-html-end"
_ALLOW_FILE = "prettytwig-allow-raw-html-file"

_DISALLOW_FILE = "prettytwig-no-raw-html"
_DISALLOW_FILE_ALIAS = "prettytwig-no-raw-html-file"
_DISALLOW_START = "prettytwig-no-raw-html-start"
_DISALLOW_END = "prettytwig-no-raw-html-end"

_DIRECTIVE_RE = re.compile(
    r"^(prettytwig-allow-raw-html(?:-(?:start|end|file))?)(?:\s*:\s*(.*))?$",
    re.IGNORECASE,
)
_DISALLOW_DIRECTIVE_RE = re.compile(
    r"^(?:(prettytwig-no-raw-html(?:-file|-start)?)(?:\s*:\s*(warn|error))?|(prettytwig-no-raw-html-end))$",
    re.IGNORECASE,
)
_DISALLOW_HINT_RE = re.compile(r"prettytwig-no-raw-html", re.IGNORECASE)

_HTML_NODE_TYPES = frozenset(
    {
        "html_element",
        "html_open_tag",
        "html_close_tag",
        "html_doctype",
        "html_comment",
        "html_cdata",
    }
)


@dataclass(frozen=True, slots=True)
class LintDiagnostic:
    rule: str
    line: int
    column: int
    tag: str
    message: str
    severity: Severity = "error"

    def format(self, path: str = "") -> str:
        prefix = f"{path}:" if path else ""
        return f"{prefix}{self.line}:{self.column}: [{self.rule}] {self.message}"


@dataclass(slots=True)
class _LintState:
    region: tuple[str, ...] | None = None
    disallow_region: Severity | None = None


def has_raw_html_directive(source: str) -> bool:
    """Return whether ``source`` may contain an opt-in ``prettytwig-no-raw-html`` directive."""
    return _DISALLOW_HINT_RE.search(source) is not None


def lint_source(source: str, settings: Settings | None = None) -> tuple[LintDiagnostic, ...]:
    """Parse and lint ``source`` according to ``settings``."""
    cfg = settings or Settings()
    if cfg.lint_raw_html == "off" and not has_raw_html_directive(source):
        return ()
    file = parse(source, settings=cfg, is_html=True)
    return lint_file(file, cfg)


def lint_file(file: SourceFile, settings: Settings) -> tuple[LintDiagnostic, ...]:
    """Run enabled lint checks on parsed ``file``."""
    base_level: Severity | None = (
        "error"
        if settings.lint_raw_html == "error"
        else ("warn" if settings.lint_raw_html == "warn" else None)
    )
    file_level: Severity | None = base_level
    has_disallow_region = False
    base_allow: list[str] = [p.lower() for p in settings.lint_raw_html_allow]
    whole_file_allow = False

    # Pre-scan Twig comments for file-level allow/disallow directives and disallow regions.
    for node in walk(file.root):
        if node.type != "twig_comment":
            continue
        comment_text = node.text or ""
        parsed_allow = _parse_allow_directive(comment_text)
        if parsed_allow is not None and parsed_allow[0] == _ALLOW_FILE:
            if parsed_allow[1] is None:
                whole_file_allow = True
            else:
                base_allow.extend(parsed_allow[1])
            continue
        parsed_disallow = _parse_disallow_directive(comment_text)
        if parsed_disallow is not None:
            kind, sev = parsed_disallow
            if kind in (_DISALLOW_FILE, _DISALLOW_FILE_ALIAS):
                file_level = _max_severity(file_level, sev)
            elif kind == _DISALLOW_START:
                has_disallow_region = True

    if whole_file_allow or (file_level is None and not has_disallow_region):
        return ()

    # If the file was parsed without HTML nodes (e.g. non-HTML suffix or html_formatting="preserve"),
    # run the template-aware HTML pass on a shallow structural copy so raw HTML is still caught.
    root = file.root
    if not file.is_html:
        root = Node("document", _build_html_nodes(_clone_for_html_scan(root.children)), start=root.start, end=root.end)

    lines = _LineIndex(file.source)
    diagnostics: list[LintDiagnostic] = []

    _lint_children(
        root.children,
        lines=lines,
        file_level=file_level,
        base_allow=tuple(base_allow),
        state=_LintState(),
        subtree_allow=None,
        diagnostics=diagnostics,
    )
    return tuple(diagnostics)


def _trailing_same_line_allow(children: Sequence[Node], idx: int) -> tuple[int, tuple[str, ...]] | None:
    """Return ``(comment_idx, allow_tags)`` if ``children[idx]`` has an end-of-line suppression comment."""
    j = idx + 1
    n = len(children)
    while j < n and children[j].type == "text":
        txt = children[j].text or ""
        if "\n" in txt or "\r" in txt or txt.strip():
            return None
        j += 1
    if j >= n or children[j].type != "twig_comment":
        return None
    parsed = _parse_allow_directive(children[j].text or "")
    if parsed is None or parsed[0] != _ALLOW_NEXT:
        return None
    # Confirm this comment sits at the end of its line (not directly before another same-line node).
    k = j + 1
    while k < n:
        nxt = children[k]
        if nxt.type == "text":
            txt = nxt.text or ""
            nl_idx = min((p for p in (txt.find("\n"), txt.find("\r")) if p >= 0), default=-1)
            before_nl = txt if nl_idx < 0 else txt[:nl_idx]
            if before_nl.strip():
                return None
            if nl_idx >= 0:
                break
            k += 1
            continue
        return None
    tags = ("*",) if parsed[1] is None else tuple(parsed[1])
    return j, tags


def _lint_children(
    children: Sequence[Node],
    *,
    lines: _LineIndex,
    file_level: Severity | None,
    base_allow: tuple[str, ...],
    state: _LintState,
    subtree_allow: tuple[str, ...] | None,
    diagnostics: list[LintDiagnostic],
) -> None:
    pending_next: tuple[str, ...] | None = None
    consumed_comments: set[int] = set()

    for idx, node in enumerate(children):
        if idx in consumed_comments:
            continue

        if node.type == "text":
            if (node.text or "").strip():
                pending_next = None
            continue

        if node.type == "twig_comment":
            comment_text = node.text or ""
            parsed = _parse_allow_directive(comment_text)
            if parsed is not None:
                kind, tags = parsed
                if kind == _ALLOW_NEXT:
                    pending_next = ("*",) if tags is None else tuple(tags)
                    continue
                if kind == _ALLOW_START:
                    state.region = ("*",) if tags is None else tuple(tags)
                    pending_next = None
                    continue
                if kind == _ALLOW_END:
                    state.region = None
                    pending_next = None
                    continue
                if kind == _ALLOW_FILE:
                    continue
            parsed_disallow = _parse_disallow_directive(comment_text)
            if parsed_disallow is not None:
                dkind, dsev = parsed_disallow
                if dkind == _DISALLOW_START:
                    state.disallow_region = dsev
                    pending_next = None
                    continue
                if dkind == _DISALLOW_END:
                    state.disallow_region = None
                    pending_next = None
                    continue
                continue
            continue

        trailing = _trailing_same_line_allow(children, idx) if node.type in _HTML_NODE_TYPES else None
        trailing_tags: tuple[str, ...] | None = None
        if trailing is not None:
            consumed_comments.add(trailing[0])
            trailing_tags = trailing[1]

        node_next_allow = _merge_optional(pending_next, trailing_tags)
        effective_allow = _merge_allows(base_allow, state.region, subtree_allow, node_next_allow)
        suppress_here = "*" in effective_allow
        suppress_whole_subtree = (
            (subtree_allow is not None and "*" in subtree_allow)
            or (node_next_allow is not None and "*" in node_next_allow)
        )
        next_subtree_allow = _merge_optional(subtree_allow, node_next_allow)
        pending_next = None

        if node.type in _HTML_NODE_TYPES:
            active_severity = _max_severity(file_level, state.disallow_region)
            kind_name, display = _describe_html_node(node)
            if (
                active_severity is not None
                and not suppress_here
                and not _is_allowed(kind_name, node.text or node.tag, effective_allow)
            ):
                line, col = lines.pos(max(node.start, 0))
                diagnostics.append(
                    LintDiagnostic(
                        rule="raw-html",
                        line=line,
                        column=col,
                        tag=kind_name,
                        message=(
                            f"raw HTML {display} is disallowed "
                            f"(suppress with {{# {_ALLOW_NEXT} #}} or lint_raw_html_allow)"
                        ),
                        severity=active_severity,
                    )
                )
            # Always descend into element children unless an explicit `allow-raw-html` next-node directive
            # suppressed the whole subtree (region start/end stays document-order mutable across children).
            if node.type == "html_element" and len(node.children) >= 2 and not suppress_whole_subtree:
                _lint_children(
                    node.children[1].children,
                    lines=lines,
                    file_level=file_level,
                    base_allow=base_allow,
                    state=state,
                    subtree_allow=next_subtree_allow,
                    diagnostics=diagnostics,
                )
            continue

        if node.type == "twig_block":
            if suppress_whole_subtree:
                continue
            for sec in node.children[:-1]:
                _lint_children(
                    sec.children[1].children,
                    lines=lines,
                    file_level=file_level,
                    base_allow=base_allow,
                    state=state,
                    subtree_allow=next_subtree_allow,
                    diagnostics=diagnostics,
                )


def _max_severity(a: Severity | None, b: Severity | None) -> Severity | None:
    if a == "error" or b == "error":
        return "error"
    if a == "warn" or b == "warn":
        return "warn"
    return None


def _parse_disallow_directive(comment_text: str) -> tuple[str, Severity] | None:
    m = _DISALLOW_DIRECTIVE_RE.match(comment_text.strip())
    if m is None:
        return None
    if m.group(3) is not None:
        return m.group(3).lower(), "error"
    kind = m.group(1).lower()
    sev_raw = m.group(2)
    sev: Severity = "warn" if (sev_raw is not None and sev_raw.lower() == "warn") else "error"
    return kind, sev


def _parse_allow_directive(comment_text: str) -> tuple[str, list[str] | None] | None:
    stripped = comment_text.strip()
    m = _DIRECTIVE_RE.match(stripped)
    if m is None:
        return None
    kind = m.group(1).lower()
    raw_tags = m.group(2)
    if raw_tags is None or not raw_tags.strip():
        return kind, None
    tags = [part.strip().lower() for part in raw_tags.split(",") if part.strip()]
    return kind, tags or None


def _merge_allows(*groups: tuple[str, ...] | None) -> tuple[str, ...]:
    out: list[str] = []
    for grp in groups:
        if grp:
            out.extend(grp)
    return tuple(out)


def _merge_optional(a: tuple[str, ...] | None, b: tuple[str, ...] | None) -> tuple[str, ...] | None:
    if a and b:
        return (*a, *b)
    return a or b


def _describe_html_node(node: Node) -> tuple[str, str]:
    t = node.type
    if t == "html_doctype":
        return "doctype", "<!DOCTYPE>"
    if t == "html_comment":
        return "comment", "comment '<!-- ... -->'"
    if t == "html_cdata":
        return "cdata", "'<![CDATA[ ... ]]>'"
    if t == "html_close_tag":
        name = node.text or node.tag
        return node.tag, f"closing tag '</{name}>'"
    name = node.text or node.tag
    return node.tag, f"tag '<{name}>'"


def _is_allowed(tag_lower: str, raw_name: str, patterns: Sequence[str]) -> bool:
    raw_lower = raw_name.lower()
    for pat in patterns:
        if pat == "*":
            return True
        if fnmatch.fnmatchcase(tag_lower, pat) or fnmatch.fnmatchcase(raw_lower, pat):
            return True
    return False


def _clone_for_html_scan(nodes: Sequence[Node]) -> list[Node]:
    """Shallow-clone structural Twig/text nodes so HTML linting never mutates ``file.root``."""
    out: list[Node] = []
    for n in nodes:
        if n.type == "twig_block":
            cloned_secs = []
            for sec in n.children[:-1]:
                hdr = sec.children[0]
                body = Node("body", _clone_for_html_scan(sec.children[1].children))
                cloned_secs.append(Node("twig_section", [hdr, body], start=sec.start, end=sec.end))
            out.append(
                Node(
                    "twig_block",
                    [*cloned_secs, n.children[-1]],
                    tag=n.tag,
                    start=n.start,
                    end=n.end,
                    flags=n.flags,
                )
            )
        else:
            out.append(
                Node(
                    n.type,
                    list(n.children) if n.children else None,
                    text=n.text,
                    start=n.start,
                    end=n.end,
                    line=n.line,
                    column=n.column,
                    open_delim=n.open_delim,
                    close_delim=n.close_delim,
                    tag=n.tag,
                    flags=n.flags,
                )
            )
    return out


__all__ = ["LintDiagnostic", "has_raw_html_directive", "lint_file", "lint_source"]
