"""The screen's guarded disk helper: each function gives an answer or a reason, and no
error from the disk gets out of it."""

from __future__ import annotations

import errno
import os
import sys
from collections.abc import Callable
from pathlib import Path

import pytest

from termrenamer.tui import disk

# Each function of the helper, the Path method it asks, and a call of it.
CALLS: dict[str, tuple[str, Callable[[Path], disk.Answer[object]]]] = {
    "working_folder": ("cwd", lambda _: disk.working_folder()),
    "home_folder": ("home", lambda _: disk.home_folder()),
    "is_folder": ("is_dir", disk.is_folder),
    "is_regular_file": ("is_file", disk.is_regular_file),
    "expand_user": ("expanduser", disk.expand_user),
    "list_folder": ("iterdir", disk.list_folder),
}

ERRORS: dict[str, tuple[BaseException, str]] = {
    "OSError": (
        PermissionError(errno.EACCES, os.strerror(errno.EACCES), "Backups"),
        os.strerror(errno.EACCES),
    ),
    "ValueError": (ValueError("embedded null byte"), "embedded null byte"),
    "RuntimeError": (
        RuntimeError("Could not determine home directory."),
        "Could not determine home directory.",
    ),
}


def test_the_helper_names_each_function_the_test_drives() -> None:
    assert sorted(CALLS) == sorted(
        name
        for name in disk.__all__
        if name not in {"Answer", "ask", "ask_later", "start_folder", "unreadable"}
    )


@pytest.mark.parametrize("error", sorted(ERRORS))
@pytest.mark.parametrize("function", sorted(CALLS))
def test_each_function_gives_the_reason_for_each_error(
    function: str, error: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    method, call = CALLS[function]
    raised, reason = ERRORS[error]

    def failing(*_: object, **__: object) -> object:
        raise raised

    monkeypatch.setattr(Path, method, failing)
    answer = call(tmp_path)
    assert (answer.value, answer.reason) == (None, reason)


def test_the_answers_when_the_disk_answers(tmp_path: Path) -> None:
    backups = tmp_path / "TV Backups"
    backups.mkdir()
    video = backups / "Harbour Lights S01E01.mkv"
    video.write_bytes(b"x")
    assert disk.working_folder().value == Path.cwd()
    assert disk.home_folder().value == Path.home()
    assert disk.is_folder(backups) == disk.Answer(True)
    assert disk.is_folder(video) == disk.Answer(False)
    assert disk.is_regular_file(video) == disk.Answer(True)
    assert disk.list_folder(backups) == disk.Answer((video,))
    assert disk.unreadable(video) is None
    assert disk.expand_user(Path("~")).value == Path.home()
    gone = disk.list_folder(backups / "gone")
    # The system's own words: Windows gives its own text for a missing folder.
    assert gone.value is None
    assert gone.reason


@pytest.mark.parametrize("error", sorted(ERRORS))
def test_the_start_folder_is_the_top_of_the_disk_when_no_folder_answers(
    error: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    raised, _ = ERRORS[error]

    def failing(*_: object, **__: object) -> object:
        raise raised

    for method in ("cwd", "home"):
        monkeypatch.setattr(Path, method, failing)
    # Windows asks for the working folder to make a path with no drive whole.
    monkeypatch.setattr(os, "getcwd", failing)
    start = disk.start_folder()
    assert start.is_absolute()
    assert start == Path(start.anchor)


def test_the_start_folder_is_the_working_folder_then_the_home_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    assert disk.start_folder() == Path.cwd()

    def gone() -> Path:
        raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT))

    monkeypatch.setattr(Path, "cwd", gone)
    assert disk.start_folder() == Path.home()


@pytest.mark.parametrize("error", sorted(ERRORS))
async def test_ask_and_ask_later_give_the_reason_for_each_error(error: str) -> None:
    raised, reason = ERRORS[error]

    def failing() -> object:
        raise raised

    async def failing_later() -> object:
        raise raised

    assert disk.ask(failing) == disk.Answer(reason=reason)
    assert await disk.ask_later(failing_later) == disk.Answer(reason=reason)
    assert disk.ask(lambda: 3) == disk.Answer(3)


@pytest.mark.parametrize("error", sorted(ERRORS))
def test_unreadable_gives_the_reason_for_each_error(
    error: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raised, reason = ERRORS[error]

    def failing(*_: object, **__: object) -> object:
        raise raised

    monkeypatch.setattr(Path, "stat", failing)
    assert disk.unreadable(tmp_path) == reason


@pytest.mark.skipif(sys.platform == "win32", reason="a link needs a privilege on Windows")
def test_a_link_to_nothing_is_not_unreadable(tmp_path: Path) -> None:
    link = tmp_path / "Harbour Lights S01E01.mkv"
    link.symlink_to(tmp_path / "gone")
    assert disk.unreadable(link) is None
