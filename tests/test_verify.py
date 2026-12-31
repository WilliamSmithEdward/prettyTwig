from __future__ import annotations

import pytest

from prettytwig import Settings
from prettytwig.parsing import parse
from prettytwig.verify import VerificationError, verify


def test_verify_catches_expression_html_and_comment_changes() -> None:
    s = Settings()

    # Different expression meaning
    with pytest.raises(VerificationError):
        verify(parse("{{ a + b }}"), parse("{{ a - b }}"), s)

    # Dropped comment word
    with pytest.raises(VerificationError):
        verify(parse("{# important note #}\n<p>x</p>"), parse("{# note #}\n<p>x</p>"), s)

    # Altered HTML text
    with pytest.raises(VerificationError):
        verify(parse("<p>Hello world</p>"), parse("<p>Hello there</p>"), s)

    # Altered HTML attribute value
    with pytest.raises(VerificationError):
        verify(parse('<a href="/a">x</a>'), parse('<a href="/b">x</a>'), s)

    # Precedence change (`not (a == b)` vs `not a == b`)
    with pytest.raises(VerificationError):
        verify(parse("{{ not (a == b) }}"), parse("{{ not a == b }}"), s)

    # Equivalent layout passes
    verify(parse("<div><p>{{a|b}}</p></div>"), parse("<div>\n    <p>{{ a | b }}</p>\n</div>\n"), s)
