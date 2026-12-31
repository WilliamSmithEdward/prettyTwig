from __future__ import annotations

from prettytwig.doc import HARDLINE, LINE, Fill, group, indent, print_doc


def test_doc_groups_fill_and_deep_nesting() -> None:
    d = group(["[", indent([LINE, "a,", LINE, "b"]), LINE, "]"])
    assert print_doc(d, width=40) == "[ a, b ]"
    assert print_doc(d, width=5) == "[\n    a,\n    b\n]"

    f = Fill(["alpha", LINE, "beta", LINE, "gamma"])
    assert print_doc(f, width=12) == "alpha beta\ngamma"

    # Iterative printer handles deeply nested documents without RecursionError.
    deep: object = "leaf"
    for _ in range(1500):
        deep = group(["(", deep, ")"])
    out = print_doc(deep, width=80)
    assert out.startswith("(" * 10) and out.endswith(")" * 10)
    assert print_doc(["a", HARDLINE, "b"], width=80) == "a\nb"
