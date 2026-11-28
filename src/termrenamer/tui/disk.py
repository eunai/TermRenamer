"""The screen's one way to ask the disk.

Each function gives an :class:`Answer`: the disk's answer, or the reason it gave none.
No ``OSError``, ``ValueError`` or ``RuntimeError`` gets out: a folder that is gone or
refuses to be read, a path holding a NUL character, a home folder the system does not
know (``~someone`` for an unknown user), or a disk that fails, each ends as a reason
the screen can show. ``tests/unit/test_screen_disk_rule.py`` keeps every other disk
call out of the screen code.

Calls into ``termrenamer.core`` and ``termrenamer.persistence`` do not go through here:
they run in guarded workers and have their own tests.

The rule bans every binding of ``os`` and the other modules that reach the disk in
the screen code, so what the screen needs from them is here. It re-exports none of
their names: the screen needs none today.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from termrenamer.tui.words import error_reason

__all__ = [
    "Answer",
    "expand_user",
    "home_folder",
    "is_folder",
    "is_regular_file",
    "list_folder",
    "start_folder",
    "working_folder",
]


@dataclass(frozen=True, slots=True)
class Answer[T]:
    """The disk's answer (``value``), or why there is none (``reason``)."""

    value: T | None = None
    reason: str | None = None


def _ask[T](question: Callable[[], T]) -> Answer[T]:
    try:
        return Answer(question())
    except (OSError, ValueError, RuntimeError) as exc:
        return Answer(reason=error_reason(exc))


def working_folder() -> Answer[Path]:
    """The working folder; a reason when it is gone (Apply may have removed it)."""
    return _ask(Path.cwd)


def home_folder() -> Answer[Path]:
    """The home folder; a reason when the system cannot say which it is."""
    return _ask(Path.home)


def is_folder(path: Path) -> Answer[bool]:
    """Whether ``path`` is a folder."""
    return _ask(path.is_dir)


def is_regular_file(path: Path) -> Answer[bool]:
    """Whether ``path`` is a file."""
    return _ask(path.is_file)


def expand_user(path: Path) -> Answer[Path]:
    """``path`` with a leading ``~`` or ``~user`` made the home folder it names."""
    return _ask(path.expanduser)


def list_folder(folder: Path) -> Answer[tuple[Path, ...]]:
    """The entries of ``folder``, in the order the disk gives them."""
    return _ask(lambda: tuple(folder.iterdir()))


def start_folder() -> Path:
    """The folder the file and folder dialogs open in: the working folder, or the home
    folder when the working folder is gone (Apply may have removed it), or the top of
    the disk Python runs from when the system cannot say which folder is home. On
    Windows that top has its drive, as a path with no drive needs the working folder
    to be whole."""
    for answer in (working_folder(), home_folder()):
        if answer.value is not None:
            return answer.value
    return Path(Path(sys.executable).anchor or os.sep)
