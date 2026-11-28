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
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from textual_fspicker.parts import drive_navigation

from termrenamer.tui.words import error_reason

__all__ = [
    "Answer",
    "ask",
    "ask_later",
    "expand_user",
    "home_folder",
    "is_folder",
    "is_regular_file",
    "list_drives",
    "list_folder",
    "on_windows",
    "start_folder",
    "unreadable",
    "working_folder",
]


@dataclass(frozen=True, slots=True)
class Answer[T]:
    """The disk's answer (``value``), or why there is none (``reason``)."""

    value: T | None = None
    reason: str | None = None


FAILURES = (OSError, ValueError, RuntimeError)
"""What a disk call can raise: the disk failed or refused, no path can be the text
(a NUL character), or the system cannot say which folder is home."""


def ask[T](question: Callable[[], T]) -> Answer[T]:
    """``question``'s answer, or the reason the disk gave none. The file and folder
    dialogs call into their package through this: the package asks the disk."""
    try:
        return Answer(question())
    except FAILURES as exc:
        return Answer(reason=error_reason(exc))


async def ask_later[T](question: Callable[[], Awaitable[T]]) -> Answer[T]:
    """:func:`ask` for a question that is awaited, as the package's suggester is."""
    try:
        return Answer(await question())
    except FAILURES as exc:
        return Answer(reason=error_reason(exc))


def working_folder() -> Answer[Path]:
    """The working folder; a reason when it is gone (Apply may have removed it)."""
    return ask(Path.cwd)


def home_folder() -> Answer[Path]:
    """The home folder; a reason when the system cannot say which it is."""
    return ask(Path.home)


def is_folder(path: Path) -> Answer[bool]:
    """Whether ``path`` is a folder. From Python 3.14 pathlib reads any error asking the
    disk as "not a folder", so a "no" is asked again for its reason."""
    answer = ask(path.is_dir)
    if answer.value is False and (why := unreadable(path)) is not None:
        return Answer(reason=why)
    return answer


def is_regular_file(path: Path) -> Answer[bool]:
    """Whether ``path`` is a file."""
    return ask(path.is_file)


def unreadable(path: Path) -> str | None:
    """Why the disk cannot say what ``path`` is, or ``None`` when it can, or when it is
    a link to nothing. pathlib reads such an error as "not a folder" and "not a file";
    this keeps the reason."""
    try:
        path.stat()
    except FileNotFoundError:
        return None  # a link to nothing: neither a folder nor a file
    except FAILURES as exc:
        return error_reason(exc)
    return None


def on_windows() -> bool:
    """Whether the screen runs on Windows, where the dialogs list the drives."""
    return sys.platform == "win32"


def list_drives() -> Answer[tuple[str, ...]]:
    """The drives the system has (Windows), as the dialogs' package lists them."""
    # The package lists the drives with ``os.listdrives``, or its own stand-in before
    # Python 3.12; it is looked up at each call, as a test gives drives of its own.
    drives: Callable[[], list[str]] = drive_navigation.listdrives  # type: ignore[attr-defined]
    return ask(lambda: tuple(drives()))


def expand_user(path: Path) -> Answer[Path]:
    """``path`` with a leading ``~`` or ``~user`` made the home folder it names."""
    return ask(path.expanduser)


def list_folder(folder: Path) -> Answer[tuple[Path, ...]]:
    """The entries of ``folder``, in the order the disk gives them."""
    return ask(lambda: tuple(folder.iterdir()))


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
