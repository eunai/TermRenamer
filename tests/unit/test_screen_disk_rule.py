"""Every disk call in the screen code goes through the one guarded helper.

The rule bans the bindings a disk call needs, not each call, so no alias can get
round it. It reads the syntax tree of each file under ``src/termrenamer/tui/`` except
the helper (``tui/disk.py``) and names each of these:

- an import of ``os``, ``shutil``, ``builtins``, ``glob``, ``io``, ``tempfile``,
  ``fnmatch`` or ``sys``, in any form: ``import x``, ``import x as y``,
  ``from x import ...``, or a call of ``__import__`` or ``import_module`` (a name worked
  out at run time counts, as the rule cannot read it);
- ``__import__`` or ``import_module`` anywhere but as the function of a call with a
  fixed, allowed name: bound to another name, passed on, or imported by name;
- an attribute named as one of those modules, as ``pathlib.os``, or such a name
  imported from another module, as ``from platform import os``;
- any use of the name ``open``;
- an attribute named as one of the ticket's disk methods (``.resolve``, ``.exists``
  and the rest), on any receiver, called or not: ``r = p.resolve`` counts too.

``pathlib.Path`` and ``PurePath`` stay importable for values and types. Calls into
``termrenamer.core`` and ``termrenamer.persistence`` are not counted: they run in
guarded workers and have their own tests.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

TUI = Path(__file__).resolve().parents[2] / "src" / "termrenamer" / "tui"
HELPER = TUI / "disk.py"

MODULES = frozenset({"os", "shutil", "builtins", "glob", "io", "tempfile", "fnmatch", "sys"})
"""The modules the screen code may not bind: each holds a way to the disk (``sys``
holds every loaded module). An attribute of one of these names counts too: a module
can hold another, as ``pathlib.os`` does."""

DISK_METHODS = frozenset(
    {
        "resolve",
        "exists",
        "is_dir",
        "is_file",
        "is_symlink",
        "expanduser",
        "iterdir",
        "glob",
        "rglob",
        "stat",
        "lstat",
        "mkdir",
        "unlink",
        "rename",
        "read_text",
        "read_bytes",
        "write_text",
        "write_bytes",
        "home",
        "cwd",
    }
)
"""An attribute of one of these names, on any receiver, is a disk call."""

IMPORTERS = frozenset({"__import__", "import_module"})


def _imports_banned(name: str) -> bool:
    return name.split(".")[0] in MODULES


def disk_uses(source: str) -> list[str]:
    """Each banned binding or use in ``source``, as ``<line>: <what>``."""
    tree = ast.parse(source)
    found: set[tuple[int, str]] = set()
    # An importer is allowed only as the function of a call with a fixed, allowed name.
    allowed: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _called(node) in IMPORTERS:
            first = node.args[0] if node.args else None
            if (
                isinstance(first, ast.Constant)
                and isinstance(first.value, str)
                and not _imports_banned(first.value)
            ):
                allowed.add(id(node.func))
            else:
                found.add((node.lineno, f"{_called(node)}()"))
                allowed.add(id(node.func))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(
                (node.lineno, f"import {alias.name}")
                for alias in node.names
                if _imports_banned(alias.name)
            )
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            if _imports_banned(node.module):
                found.add((node.lineno, f"from {node.module} import"))
            else:
                found.update(
                    (node.lineno, f"from {node.module} import {alias.name}")
                    for alias in node.names
                    if alias.name in IMPORTERS or alias.name in MODULES
                )
        elif isinstance(node, ast.Name):
            if node.id == "open":
                found.add((node.lineno, "open"))
            elif node.id in IMPORTERS and id(node) not in allowed:
                found.add((node.lineno, node.id))
        elif isinstance(node, ast.Attribute):
            if node.attr in DISK_METHODS or node.attr in MODULES:
                found.add((node.lineno, f".{node.attr}"))
            elif node.attr in IMPORTERS and id(node) not in allowed:
                found.add((node.lineno, node.attr))
    return [f"{line}: {what}" for line, what in sorted(found)]


def _called(call: ast.Call) -> str | None:
    func = call.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def screen_files() -> list[Path]:
    return sorted(path for path in TUI.rglob("*.py") if path != HELPER)


def test_the_screen_code_asks_the_disk_only_through_the_helper() -> None:
    assert HELPER.is_file()
    found = {
        str(path.relative_to(TUI)): uses
        for path in screen_files()
        if (uses := disk_uses(path.read_text(encoding="utf-8")))
    }
    assert found == {}


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        # Each module, in each form of import.
        *[(f"import {name}", [f"1: import {name}"]) for name in sorted(MODULES)],
        ("import os.path", ["1: import os.path"]),
        ("import os as system", ["1: import os"]),
        ("import builtins as b", ["1: import builtins"]),
        ("from os import sep", ["1: from os import"]),
        ("from os.path import join", ["1: from os.path import"]),
        ("from shutil import move as m", ["1: from shutil import"]),
        ("from io import StringIO", ["1: from io import"]),
        ("from glob import glob", ["1: from glob import"]),
        ("__import__('os')", ["1: __import__()"]),
        ("__import__('shutil.copy')", ["1: __import__()"]),
        ("importlib.import_module('tempfile')", ["1: import_module()"]),
        ("import_module('fnmatch')", ["1: import_module()"]),
        ("import_module(name)", ["1: import_module()"]),
        # An importer anywhere but called with a fixed, allowed name: bound to another
        # name, passed on, or imported by name.
        ("from importlib import import_module as load", ["1: from importlib import import_module"]),
        ("from importlib import __import__", ["1: from importlib import __import__"]),
        ("load = importlib.import_module", ["1: import_module"]),
        ("call(__import__)", ["1: __import__"]),
        # sys holds every loaded module, and a module attribute can hold another.
        ("import sys", ["1: import sys"]),
        ("from sys import modules", ["1: from sys import"]),
        ("pathlib.os.listdir('.')", ["1: .os"]),
        # A module another module holds, imported by name from it.
        ("from platform import os as fs", ["1: from platform import os"]),
        ("from pathlib import sys", ["1: from pathlib import sys"]),
        ("textual.app.sys", ["1: .sys"]),
        # ``open`` in any use.
        ("open('x')", ["1: open"]),
        ("reader = open", ["1: open"]),
        ("call(open)", ["1: open"]),
        # A disk method on any receiver, called or not.
        ("Path('x').resolve()", ["1: .resolve"]),
        ("r = p.resolve", ["1: .resolve"]),
        ("Path.cwd()", ["1: .cwd"]),
        ("Path.home", ["1: .home"]),
        ("folder.iterdir()", ["1: .iterdir"]),
        ("folder.rglob('*')", ["1: .rglob"]),
        ("path.read_text()", ["1: .read_text"]),
        ("source.rename(target)", ["1: .rename"]),
        ("fs.listdir", []),
        # What the screen may still do.
        ("from pathlib import Path, PurePath", []),
        ("import importlib", []),
        ("importlib.import_module('textual.widgets')", []),
        ("Path('a') / 'b'", []),
        ("path.name, path.parent, path.suffix", []),
        ("from termrenamer.tui import disk\ndisk.is_folder(p)", []),
        ("from .disk import sep", []),
    ],
)
def test_the_rule_names_each_banned_binding_and_use(source: str, expected: list[str]) -> None:
    assert disk_uses(source) == expected


@pytest.mark.parametrize(
    "source",
    [
        "import os\nfs: object = os\nfs.listdir('.')",
        "import builtins\nreader = builtins.open\nreader('x')",
        "import os as o\nf = o.scandir",
        "from importlib import import_module as load\nload('os').listdir('.')",
        "from platform import os as fs\nfs.listdir('.')",
    ],
)
def test_no_alias_reaches_the_disk_past_the_rule(source: str) -> None:
    """An alias needs its module bound first, and that binding is what fails."""
    first = source.split("\n")[0].split(" as ")[0]
    assert disk_uses(source)[0] == f"1: {first}"
