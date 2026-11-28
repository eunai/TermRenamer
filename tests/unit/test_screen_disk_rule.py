"""Every disk call in the screen code goes through the one guarded helper.

The rule reads the syntax tree of each file under ``src/termrenamer/tui/`` except the
helper (``tui/disk.py``) and names each disk call it finds. Calls into
``termrenamer.core`` and ``termrenamer.persistence`` are not counted: they run in
guarded workers and have their own tests.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

TUI = Path(__file__).resolve().parents[2] / "src" / "termrenamer" / "tui"
HELPER = TUI / "disk.py"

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
"""A call of one of these, as an attribute (``path.stat()``, ``Path.cwd()``), is a disk
call."""

OS_NAMES = frozenset({"scandir", "listdir", "stat", "lstat", "getcwd"})
"""The ``os`` functions that ask the disk; ``os.path`` and ``shutil`` count whole."""


def disk_calls(source: str) -> list[str]:
    """Each disk call in ``source``, as ``<line>: <what>``.

    A name bound to ``os``, ``os.path``, ``shutil``, ``builtins`` or ``io`` by an import
    or by a plain assignment (``fs = os``) counts as that module."""
    tree = ast.parse(source)
    os_names: set[str] = set()  # names bound to ``os``
    modules: set[str] = set()  # names bound to ``os.path`` or ``shutil``
    opens: set[str] = set()  # names bound to ``builtins`` or ``io``
    functions: set[str] = set()  # names bound to one of their functions, or to ``open``
    found: list[tuple[int, str]] = []

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                bound = alias.asname or alias.name.split(".")[0]
                if alias.name == "os":
                    os_names.add(bound)
                elif alias.name in {"builtins", "io"}:
                    opens.add(bound)
                elif alias.name in {"os.path", "shutil"} or alias.name.startswith("shutil."):
                    if alias.asname:
                        modules.add(alias.asname)
                    elif alias.name == "os.path":
                        os_names.add("os")
                    else:
                        modules.add("shutil")
                    found.append((node.lineno, f"import {alias.name}"))
        elif isinstance(node, ast.ImportFrom) and node.module is not None:
            module = node.module
            for alias in node.names:
                if (
                    module in {"os.path", "shutil", "posixpath", "ntpath"}
                    or (module == "os" and alias.name in OS_NAMES | {"path"})
                    or (module in {"builtins", "io"} and alias.name == "open")
                ):
                    bound = alias.asname or alias.name
                    (modules if alias.name == "path" else functions).add(bound)
                    found.append((node.lineno, f"from {module} import {alias.name}"))

    # A plain assignment of a tracked name binds its target to the same thing.
    for _ in range(3):
        for node in ast.walk(tree):
            if not (isinstance(node, ast.Assign) and isinstance(node.value, ast.Name)):
                continue
            if node.value.id == "open":
                functions.update(t.id for t in node.targets if isinstance(t, ast.Name))
            for names in (os_names, modules, opens, functions):
                if node.value.id in names:
                    names.update(t.id for t in node.targets if isinstance(t, ast.Name))

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr in DISK_METHODS:
                found.append((node.lineno, f".{func.attr}()"))
            elif isinstance(func, ast.Name) and func.id == "open":
                found.append((node.lineno, "open()"))
            elif (
                isinstance(func, ast.Attribute)
                and func.attr == "open"
                and isinstance(func.value, ast.Name)
                and func.value.id in opens
            ):
                found.append((node.lineno, f"{func.value.id}.open()"))
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            name = node.value.id
            if name in os_names and (node.attr in OS_NAMES or node.attr == "path"):
                found.append((node.lineno, f"os.{node.attr}"))
            elif name in modules:
                found.append((node.lineno, f"{name}.{node.attr}"))
        elif isinstance(node, ast.Name) and node.id in functions and isinstance(node.ctx, ast.Load):
            found.append((node.lineno, node.id))

    return [f"{line}: {what}" for line, what in sorted(set(found))]


def screen_files() -> list[Path]:
    return sorted(path for path in TUI.rglob("*.py") if path != HELPER)


def test_the_screen_code_asks_the_disk_only_through_the_helper() -> None:
    assert HELPER.is_file()
    found = {
        str(path.relative_to(TUI)): calls
        for path in screen_files()
        if (calls := disk_calls(path.read_text(encoding="utf-8")))
    }
    assert found == {}


@pytest.mark.parametrize(
    ("source", "expected"),
    [
        ("Path('x').resolve()", ["1: .resolve()"]),
        ("Path.cwd()", ["1: .cwd()"]),
        ("Path.home()", ["1: .home()"]),
        ("folder.iterdir()", ["1: .iterdir()"]),
        ("folder.rglob('*')", ["1: .rglob()"]),
        ("path.read_text()", ["1: .read_text()"]),
        ("source.rename(target)", ["1: .rename()"]),
        ("open('x')", ["1: open()"]),
        ("import builtins\nbuiltins.open('x')", ["2: builtins.open()"]),
        ("import os\nos.scandir('.')", ["2: os.scandir"]),
        ("import os\nos.getcwd()", ["2: os.getcwd"]),
        ("import os\nos.path.isdir('.')", ["2: os.path"]),
        ("import os as system\nsystem.listdir('.')", ["2: os.listdir"]),
        (
            "import os.path\nos.path.exists('.')",
            ["1: import os.path", "2: .exists()", "2: os.path"],
        ),
        ("from os import stat\nstat('.')", ["1: from os import stat", "2: stat"]),
        ("from os.path import isdir\nisdir('.')", ["1: from os.path import isdir", "2: isdir"]),
        ("import shutil\nshutil.move('a', 'b')", ["1: import shutil", "2: shutil.move"]),
        ("from shutil import rmtree\nrmtree('a')", ["1: from shutil import rmtree", "2: rmtree"]),
        ("import builtins as b\nb.open('x')", ["2: b.open()"]),
        ("import io\nio.open('x')", ["2: io.open()"]),
        ("reader = open\nreader('x')", ["2: reader"]),
        ("import os\nfs = os\nfs.listdir('.')", ["3: os.listdir"]),
        ("import shutil\ncopy = shutil\ncopy.move('a', 'b')", ["1: import shutil", "3: copy.move"]),
        ("from os import path as p\np.isdir('.')", ["1: from os import path", "2: p.isdir"]),
        ("import os\nos.sep", []),
        ("import os\nos.environ.get('X')", []),
        ("Path('a') / 'b'", []),
        ("path.name, path.parent, path.suffix", []),
    ],
)
def test_the_rule_names_each_kind_of_disk_call(source: str, expected: list[str]) -> None:
    assert disk_calls(source) == expected
