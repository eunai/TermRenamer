"""Every way into the file and folder dialogs' package is guarded.

Each entry point (opening the dialog, the listing, moving up, going into a folder by
Enter or by a double click, Enter and Select on a typed path, the suggester, showing
hidden entries, and choosing a drive) meets each of the three errors (``OSError``,
``ValueError`` and ``RuntimeError``) raised by each ``Path`` method the package calls
there. Each time the dialog stays open, its error line says why, the entries the disk
can read stay listed, and the app keeps running.

The disk fails only for a path that holds ``Lock`` (``Locked``, ``Locked tape.mkv``),
or for a pattern that does; the test names and their ids hold no ``Lock``, so the
temporary folder never does.
"""

from __future__ import annotations

import errno
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
from textual.pilot import Pilot
from textual.widgets import Input
from textual_fspicker import FileOpen, SelectDirectory
from textual_fspicker.base_dialog import Dialog
from textual_fspicker.parts import DirectoryNavigation
from textual_fspicker.parts.directory_navigation import DirectoryEntry
from textual_fspicker.parts.drive_navigation import DriveNavigation

from .screen_driver import make_app, press, pretend_windows

WIDE = (200, 36)

ERRORS: dict[str, tuple[BaseException, str]] = {
    "OSError": (OSError(errno.EIO, os.strerror(errno.EIO)), os.strerror(errno.EIO)),
    "ValueError": (ValueError("embedded null byte"), "embedded null byte"),
    "RuntimeError": (
        RuntimeError("Could not determine home directory."),
        "Could not determine home directory.",
    ),
}

READ = "This folder cannot be read: {reason}"
USE = "This path cannot be used: {reason}"
DRIVES = "The drives cannot be listed: {reason}"
ENTRY = "cannot be read: {reason}"
"""The end of the line for an entry the disk cannot read; the entry's name comes first."""

LISTING = ("iterdir", "is_dir", "is_file", "is_symlink", "stat", "absolute")
"""What the listing asks the disk: the folder's entries, then each entry's kind, its
link mark and its size and time."""


def backups(tmp_path: Path) -> Path:
    """A folder of backups with two readable entries and two the disk fails on."""
    folder = (tmp_path / "Backups").resolve()
    for inside in ("Night Ferry", "Locked/Inner", "Locked/Night Ferry/Inner"):
        (folder / inside).mkdir(parents=True, exist_ok=True)
    for name in ("Harbour Lights S01E01.mkv", "Locked tape.mkv"):
        (folder / name).write_bytes(b"x")
    return folder


def listed(app: object) -> list[str]:
    listing = app.screen.query_one(DirectoryNavigation)  # type: ignore[attr-defined]
    names = []
    for index in range(listing.option_count):
        option = listing.get_option_at_index(index)
        assert isinstance(option, DirectoryEntry)
        names.append(option.location.name)
    return names


def error_line(app: object) -> str:
    return str(app.screen.query_one(Dialog).border_subtitle or "")  # type: ignore[attr-defined]


async def settled(pilot: Pilot[None]) -> None:
    """Let the app go idle, then again while any worker (the listing, the suggester)
    is still at work, so work a finished worker starts is finished too."""
    await pilot.pause()
    while any(not worker.is_finished for worker in pilot.app.workers):
        await pilot.app.workers.wait_for_complete()
        await pilot.pause()


async def highlight(pilot: Pilot[None], name: str) -> DirectoryNavigation:
    listing = pilot.app.screen.query_one(DirectoryNavigation)
    listing.focus()
    listing.highlighted = listed(pilot.app).index(name)
    await pilot.pause()
    return listing


async def by_enter(pilot: Pilot[None]) -> None:
    await highlight(pilot, "Locked")
    await press(pilot, "enter")


async def by_double_click(pilot: Pilot[None]) -> None:
    listing = await highlight(pilot, "Locked")
    line = listing._index_to_line[listing.highlighted]  # noqa: SLF001
    top = listing.content_region.y - listing.region.y
    clicked = await pilot.click(listing, offset=(4, top + line - round(listing.scroll_y)), times=2)
    assert clicked
    await pilot.pause()


def typing(text: str, key: str | None) -> Callable[[Pilot[None]], Awaitable[None]]:
    async def act(pilot: Pilot[None]) -> None:
        field = pilot.app.screen.query_one(Input)
        field.focus()
        await pilot.pause()
        # As typed: the field's value changes, which runs the suggester and clears the
        # error line, as a key does.
        field.value = text
        field.cursor_position = len(text)
        await settled(pilot)
        if key == "enter":
            await press(pilot, "enter")
        elif key == "select":
            button = pilot.app.screen.query_one("#select")
            middle = (button.region.width // 2, button.region.height // 2)
            assert await pilot.click(button, offset=middle)
            await pilot.pause()

    return act


async def moving_up(pilot: Pilot[None]) -> None:
    pilot.app.screen.query_one(DirectoryNavigation).focus()
    await press(pilot, "backspace")


async def showing_hidden(pilot: Pilot[None]) -> None:
    pilot.app.screen.query_one(DirectoryNavigation).focus()
    await press(pilot, "full_stop")


def choosing_drive(root: str) -> Callable[[Pilot[None]], Awaitable[None]]:
    async def act(pilot: Pilot[None]) -> None:
        start = pilot.app.screen.query_one(DirectoryNavigation).location
        pilot.app.screen.post_message(DriveNavigation.DriveSelected(start.parent / root))
        await pilot.pause()

    return act


async def nothing(pilot: Pilot[None]) -> None:
    del pilot


@dataclass(frozen=True)
class Entry:
    """One way into the package: where the dialog opens, inside the folder of backups;
    whether the disk fails from the start or only before the action; the action; what
    the error line then says; and what stays listed."""

    start: str
    from_the_start: bool
    act: Callable[[Pilot[None]], Awaitable[None]]
    says: str
    kept: tuple[str, ...]


def entries() -> list[tuple[str, str, str, Entry]]:
    """Each (dialog key, entry point, Path method, entry)."""
    readable = ("Night Ferry", "Harbour Lights S01E01.mkv")
    cases: list[tuple[str, str, str, Entry]] = []
    for key in ("a", "f"):
        kept = readable if key == "a" else readable[:1]
        for method in LISTING:
            gone = method == "iterdir"
            cases += [
                (
                    key,
                    "listing",
                    method,
                    Entry(
                        "Locked" if gone else ".",
                        True,
                        nothing,
                        READ if gone else ENTRY,
                        () if gone else kept,
                    ),
                ),
                (
                    key,
                    "moving up",
                    method,
                    Entry(
                        "Locked/Inner" if gone else "Night Ferry",
                        False,
                        moving_up,
                        READ if gone else ENTRY,
                        () if gone else kept,
                    ),
                ),
            ]
        for method in ("is_dir", "resolve", "iterdir"):
            says = READ if method == "iterdir" else USE
            stays = () if method == "iterdir" else kept
            cases += [
                (key, "Enter on a folder", method, Entry(".", False, by_enter, says, stays)),
                (key, "double click", method, Entry(".", False, by_double_click, says, stays)),
            ]
        for method in ("absolute", "is_symlink", "stat"):
            # ``..`` of a folder the disk fails on; its own entry stays.
            cases.append(
                (
                    key,
                    "showing hidden",
                    method,
                    Entry("Locked", False, showing_hidden, READ, ("Inner", "Night Ferry")),
                )
            )
        for method in ("expanduser", "absolute"):
            # The listing is built for the folder the dialog opens in.
            cases.append((key, "opening", method, Entry("Locked", True, nothing, READ, ())))
            cases.append(
                (
                    key,
                    "choosing a drive",
                    method,
                    Entry(".", False, choosing_drive("Locked"), USE, kept),
                )
            )
    for how in ("enter", "select"):
        for method in ("resolve", "is_dir", "exists"):
            cases.append(
                (
                    "a",
                    f"typed, {how}",
                    method,
                    Entry(".", False, typing("Locked tape.mkv", how), USE, readable),
                )
            )
        cases.append(
            (
                "a",
                f"typed, {how}",
                "expanduser",
                Entry(".", False, typing("~/Locked tape.mkv", how), USE, readable),
            )
        )
    for method, text in (("exists", "Locked"), ("glob", "Lock")):
        cases.append(
            ("a", "suggester", method, Entry(".", False, typing(text, None), USE, readable))
        )
    return cases


CASES = entries()


def problems(key: str, method: str, entry: Entry, reason: str, seen: Seen) -> list[str]:
    """What is wrong with one case: the dialog closed, the reason not said, a readable
    entry gone, an unreadable one listed, or the dialog not closing after."""
    wrong = []
    if not isinstance(seen.dialog, FileOpen if key == "a" else SelectDirectory):
        wrong.append(f"the dialog is {type(seen.dialog).__name__}")
    expected = entry.says.format(reason=reason)
    if not seen.said.endswith(expected):
        wrong.append(f"said {seen.said!r}")
    elif entry.says == ENTRY and "Lock" not in seen.said.removesuffix(expected):
        wrong.append(f"named no entry: {seen.said!r}")
    wrong += [f"{name} not listed" for name in entry.kept if name not in seen.shown]
    if entry.says == ENTRY:
        # ``is_file`` is asked of files only: the folder the disk fails on is listed.
        unreadable = {"Locked tape.mkv"} | (set() if method == "is_file" else {"Locked"})
        wrong += [f"{name} listed" for name in sorted(unreadable & set(seen.shown))]
    if not seen.closed:
        wrong.append("Escape left the dialog open")
    return wrong


@dataclass(frozen=True)
class Seen:
    dialog: object
    said: str
    shown: list[str]
    closed: bool


@pytest.mark.parametrize("error", sorted(ERRORS))
@pytest.mark.parametrize("key", ["a", "f"])
async def test_each_way_into_the_dialogs_says_why_and_keeps_the_rest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: str, error: str
) -> None:
    """Each case of this dialog, one after another in one app: each opens the dialog
    on a folder of its own, meets the error, and closes the dialog."""
    raised, reason = ERRORS[error]
    cases = [(point, method, entry) for k, point, method, entry in CASES if k == key]
    found: dict[str, list[str]] = {}
    app = make_app()
    async with app.run_test(size=WIDE) as pilot:
        for number, (point, method, entry) in enumerate(cases):
            folder = backups(tmp_path / f"case {number}")
            monkeypatch.chdir(folder / entry.start)
            real = getattr(Path, method)

            def failing(
                path: Path, *args: object, _real: object = real, **kwargs: object
            ) -> object:
                if any("Lock" in str(part) for part in (path, *args)):
                    raise raised
                return _real(path, *args, **kwargs)  # type: ignore[operator]

            if entry.from_the_start:
                monkeypatch.setattr(Path, method, failing)
            await press(pilot, key)
            await settled(pilot)
            monkeypatch.setattr(Path, method, failing)
            await entry.act(pilot)
            await settled(pilot)
            dialog = app.screen
            said = error_line(app) if isinstance(dialog, FileOpen | SelectDirectory) else ""
            shown = listed(app) if isinstance(dialog, FileOpen | SelectDirectory) else []
            monkeypatch.setattr(Path, method, real)
            await press(pilot, "escape")
            await settled(pilot)
            closed = not isinstance(app.screen, FileOpen | SelectDirectory)
            seen = Seen(dialog, said, shown, closed)
            found[f"{point}, {method}"] = problems(key, method, entry, reason, seen)
            if not app.is_running:
                found[f"{point}, {method}"].append("the app ended")
                break
        running = app.is_running

    assert {case: wrong for case, wrong in found.items() if wrong} == {}
    assert len(found) == len(cases)
    assert running


@pytest.mark.parametrize("error", sorted(ERRORS))
@pytest.mark.parametrize("key", ["a", "f"])
async def test_a_drive_list_the_system_cannot_give_is_said_and_the_dialog_opens(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: str, error: str
) -> None:
    """On Windows the dialogs list the drives as they open: when the system cannot list
    them, the dialog opens on its folder all the same and says why."""
    raised, reason = ERRORS[error]

    def failing() -> list[str]:
        raise raised

    monkeypatch.chdir(backups(tmp_path))
    pretend_windows(monkeypatch, failing)
    app = make_app()
    async with app.run_test(size=WIDE) as pilot:
        await press(pilot, key)
        await settled(pilot)
        dialog = app.screen
        said = error_line(app) if isinstance(dialog, FileOpen | SelectDirectory) else ""
        shown = listed(app) if isinstance(dialog, FileOpen | SelectDirectory) else []
        await press(pilot, "escape")
        await settled(pilot)
        running = app.is_running

    assert isinstance(dialog, FileOpen if key == "a" else SelectDirectory)
    assert said == DRIVES.format(reason=reason)
    assert "Night Ferry" in shown
    assert running
