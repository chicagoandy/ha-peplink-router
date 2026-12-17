"""Static checks on the integration's classes (no Home Assistant needed).

v1.7.0b1 failed at startup: an attribute meant for the coordinator's
__init__ had ended up inside another method, so it was read before
anything set it. This finds attributes that are read but only assigned
outside __init__ (and are not class attributes, methods or properties).
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SOURCES = sorted((Path(__file__).parent.parent / "custom_components" / "peplink_router").glob("*.py"))


def _late_attributes(source: str) -> list[str]:
    problems = []
    for cls in (n for n in ast.parse(source).body if isinstance(n, ast.ClassDef)):
        defined = set()
        for node in cls.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                defined.add(node.name)
            elif isinstance(node, ast.Assign):
                defined |= {t.id for t in node.targets if isinstance(t, ast.Name)}
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                defined.add(node.target.id)
        in_init, elsewhere, reads = set(), {}, {}
        for fn in (n for n in cls.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))):
            for node in ast.walk(fn):
                if (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
                        and node.value.id == "self"):
                    if isinstance(node.ctx, ast.Store):
                        if fn.name == "__init__":
                            in_init.add(node.attr)
                        else:
                            elsewhere.setdefault(node.attr, fn.name)
                    else:
                        reads.setdefault(node.attr, fn.name)
        for attr, where in sorted(reads.items()):
            if attr not in defined and attr not in in_init and attr in elsewhere:
                problems.append(f"{cls.name}.{attr}: read in {where}(), set only in {elsewhere[attr]}()")
    return problems


@pytest.mark.parametrize("path", SOURCES, ids=lambda p: p.name)
def test_attributes_are_set_in_init(path: Path) -> None:
    assert _late_attributes(path.read_text()) == []


def test_the_check_catches_the_v1_7_0b1_bug() -> None:
    broken = '''
class Coordinator:
    def __init__(self):
        self.ready = True

    async def route(self):
        await self.change()
        self._wifi_saved_at = None

    async def update(self):
        if self._wifi_saved_at is None:
            pass
'''
    assert _late_attributes(broken) == [
        "Coordinator._wifi_saved_at: read in update(), set only in route()"]
