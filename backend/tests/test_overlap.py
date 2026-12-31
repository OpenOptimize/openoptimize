"""Which sites of a group are counted: docs/decisions/0221."""

import pytest

from portfolio.overlap import LeftOut, Scope, left_out

WWW, SHOP = "www.example.com", "shop.example.com"


def site(*said: str) -> list[Scope]:
    """`-` in front takes a part back out."""
    found = []
    for each in said:
        host, _, path = each.removeprefix("-").partition("/")
        found.append(Scope(not each.startswith("-"), host, "/" + path))
    return found


@pytest.mark.parametrize(
    ("sites", "expected"),
    [
        # Apart: other hosts, other folders, and a name that only starts the same.
        ({"a": site(f"{WWW}/"), "b": site(f"{SHOP}/")}, {}),
        ({"a": site(f"{WWW}/au/"), "b": site(f"{WWW}/uk/")}, {}),
        ({"a": site(f"{WWW}/au"), "b": site(f"{WWW}/austria/")}, {}),
        # A folder of a site in the group, whichever comes first.
        ({"a": site(f"{WWW}/au/"), "b": site(f"{WWW}/")}, {"a": LeftOut(("b",), True)}),
        ({"a": site(f"{WWW}/"), "b": site(f"{WWW}/au")}, {"b": LeftOut(("a",), True)}),
        # Unless that site has taken it out, even when a deeper part is named again.
        ({"a": site(f"{WWW}/", f"-{WWW}/au/"), "b": site(f"{WWW}/au/")}, {}),
        ({"a": site(f"{WWW}/", f"-{WWW}/au/", f"{WWW}/au/x/"), "b": site(f"{WWW}/au/")}, {}),
        # The same twice: once.
        ({"a": site(f"{WWW}/"), "b": site(f"{WWW}/")}, {"b": LeftOut(("a",), True)}),
        # Only part of it is in the other, so the rest is said to be missing.
        (
            {"a": site(f"{WWW}/", f"{SHOP}/"), "b": site(f"{WWW}/au/", "blog.example.com/")},
            {"b": LeftOut(("a",), False)},
        ),
        # Between them two others hold all of it.
        (
            {
                "a": site(f"{WWW}/", "x.example/"),
                "b": site(f"{SHOP}/", "y.example/"),
                "c": site(f"{WWW}/", f"{SHOP}/"),
            },
            {"c": LeftOut(("a", "b"), True)},
        ),
        # A site inside one that is itself left out is still counted there only once.
        (
            {"a": site(f"{WWW}/"), "b": site(f"{WWW}/au/"), "c": site(f"{WWW}/au/blog/")},
            {"b": LeftOut(("a",), True), "c": LeftOut(("a",), True)},
        ),
        # Nothing is said to cover nothing.
        ({"a": [], "b": site(f"{WWW}/")}, {}),
    ],
)
def test_no_page_is_counted_twice(sites, expected):
    assert left_out(sites) == expected
