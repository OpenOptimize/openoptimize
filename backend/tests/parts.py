"""`--part=2/4` runs the second of four parts of the suite, so CI can run them side by side
(decision 0076). Every test is in exactly one part."""

import argparse

import pytest


def _part(value: str) -> tuple[int, int]:
    part, _, parts = value.partition("/")
    if not (part.isdecimal() and parts.isdecimal() and 1 <= int(part) <= int(parts)):
        raise argparse.ArgumentTypeError(f"{value!r} is not a part, such as 2/4")
    return int(part), int(parts)


def pytest_addoption(parser) -> None:
    parser.addoption("--part", type=_part, metavar="N/OF", help="run one part of the suite, such as 2/4")


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config, items: list[pytest.Item]) -> None:
    """Deal the tests out by name, one each in turn. Neighbours take about as long as each
    other, so the parts come out even with no record of timings to keep up to date. By name
    and not by place, so every part deals the same way whatever order it collected them in."""
    chosen = config.getoption("part")
    if not chosen:
        return
    part, parts = chosen
    mine = {id(item) for item in sorted(items, key=lambda item: item.nodeid)[part - 1 :: parts]}
    config.hook.pytest_deselected(items=[item for item in items if id(item) not in mine])
    items[:] = [item for item in items if id(item) in mine]
