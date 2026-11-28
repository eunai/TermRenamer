"""Outside text is never read as markup: a name or a path shows as written.

Each hostile name is a Match's name from the Provider and, where the system allows
it, the name of a folder of backups, of a video in it and of a Destination root. The
app is driven through every place that shows a path or a name; at each, the text on
screen holds the name as written, and nothing raises.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
from textual.pilot import Pilot
from textual.widget import Widget
from textual.widgets import Input

from termrenamer.core.models import Candidate
from termrenamer.tui.app import TermRenamerApp
from termrenamer.tui.dialogs import ApplyConfirm, FilePicker, FolderPicker, UndoConfirm
from termrenamer.tui.dialogs.match_picker import MatchPicker
from termrenamer.tui.stage import Stage
from termrenamer.tui.views import LogsView, SettingsView

from .screen_driver import (
    POSTERS_AVAILABLE,
    ImageHost,
    TvStandIn,
    make_app,
    pick_in_dialog,
    press,
    screen_lines,
    settings,
    wiring,
)

WIDE = (240, 60)
"""Wide enough that no place cuts a name short."""

ENDS_IN_BACKSLASH = "Harbour Lights\\"
"""A name that ends in ``\\``: before a closing tag it would escape the tag."""

HOSTILE = [
    "[/]",
    "[bold]x",
    "[$primary]",
    "a[b",
    "x]",
    "[link=y]z",
    ENDS_IN_BACKSLASH,
    f"Backups{os.sep}",
]
"""The hostile names; the last is a folder path that ends in the system's separator."""


def disk_name(name: str) -> str:
    """The folder and file name ``name`` gives on this system: itself where the system
    allows it as a name, else a plain one. A folder path that ends in the separator is
    its folder's name, which the screen writes with the separator after it."""
    if name.endswith(os.sep) and name != ENDS_IN_BACKSLASH:
        return name.removesuffix(os.sep)
    separators = {os.sep, os.altsep} - {None}
    if any(sep in name for sep in separators):
        return "Backups"
    return name


def region_text(app: TermRenamerApp, widget: Widget) -> str:
    """The characters the screen draws in ``widget``'s region, its lines joined."""
    region = widget.region
    lines = screen_lines(app)[region.y : region.bottom]
    return "\n".join(line[region.x : region.right] for line in lines)


def unwrapped(text: str) -> str:
    """``text`` with no space or line break, so a line wrapped anywhere still holds
    the name it wraps."""
    return "".join(text.split())


async def settle(pilot: Pilot[None]) -> None:
    app = pilot.app
    for _ in range(3):
        await app.workers.wait_for_complete()
        for screen in app.screen_stack:
            await screen.workers.wait_for_complete()
        await pilot.pause()


@pytest.mark.parametrize("name", HOSTILE)
async def test_a_hostile_name_shows_as_written_in_every_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    on_disk = disk_name(name)
    backups = tmp_path / on_disk
    backups.mkdir()
    for file_name in ("Harbour Lights S01E01.mkv", "Harbour Lights S01E02.mkv"):
        (backups / file_name).write_bytes(b"x")
    video = f"{on_disk} holiday.mkv"
    (backups / video).write_bytes(b"x")
    backups = backups.resolve()
    root = (tmp_path / "Library" / on_disk).resolve()
    shown_root = f"{root}{os.sep}"
    match = Candidate(id="11", name=name, year=2019, poster_ref="/hl.jpg")
    other = Candidate(id="14", name=f"{name} again", year=2020)
    tv = TvStandIn(
        shows={"harbour lights": (match, other)},
        episodes={("11", 1, 1): "The Tide Comes In", ("11", 1, 2): "Salt and Rope"},
    )
    store = ImageHost().store(tmp_path / "posters")
    loaded = settings(folder_rename=True, tv_root=root)
    app = make_app(wiring(tv=tv, posters=store), loaded, posters=POSTERS_AVAILABLE)
    monkeypatch.chdir(backups)

    seen: dict[str, tuple[str, list[str]]] = {}

    def look(place: str, selector: str | None, *expected: str) -> None:
        """Keep the text ``selector`` shows (the whole screen for ``None``)."""
        if selector is None:
            text = "\n".join(screen_lines(app))
        else:
            text = region_text(app, app.screen.query_one(selector, Widget))
        seen[place] = (text, list(expected))

    async with app.run_test(size=WIDE) as pilot:
        await pick_in_dialog(pilot, "f", backups)
        await settle(pilot)
        # The row's path is cut at the Queue's width; the footer shows it whole.
        look("Queue rows", "#source-tree", f"{on_disk}{os.sep}")
        look("header", "#header-root", shown_root)
        look("footer at the Queue", "#stage-lines", str(backups))
        look("message line", "#message", str(backups))

        await press(pilot, "s")
        assert isinstance(app.screen, SettingsView)
        field = app.screen.query_one("#tv-root", Input)
        seen["Settings"] = (field.value, [str(root)])
        look("Settings, the field", "#tv-root", str(root)[-40:])
        await press(pilot, "escape", "a")
        await settle(pilot)
        assert isinstance(app.screen, FilePicker)
        look("file dialog", None, video, on_disk)
        await press(pilot, "escape", "f")
        await settle(pilot)
        assert isinstance(app.screen, FolderPicker)
        look("folder dialog", None, on_disk)
        await press(pilot, "escape")

        await press(pilot, "b")
        await settle(pilot)
        assert app.stage is Stage.PREVIEW
        look("Title list", "#preview-titles", name, video)
        look("details", "#details-heading", name)
        look("footer at the Preview", "#stage-lines", str(backups / "Harbour Lights S01E01.mkv"))

        await press(pilot, "t")
        await settle(pilot)
        assert isinstance(app.screen, MatchPicker)
        assert app.screen.query_one("#picker-tiles").display
        look("Match picker, tiles", "#picker-dialog", name, f"{name} again")
        await press(pilot, "escape", "i", "t")
        await settle(pilot)
        assert isinstance(app.screen, MatchPicker)
        assert app.screen.query_one("#picker-rows").display
        look("Match picker, a list", "#picker-dialog", name, f"{name} again")
        await press(pilot, "escape")
        await settle(pilot)

        await press(pilot, "enter")
        assert isinstance(app.screen, ApplyConfirm)
        look("Apply confirm", "#confirm-lines", shown_root)
        await press(pilot, "y")
        await settle(pilot)
        assert app.stage is Stage.APPLIED
        look("Applied lists", "#applied-list", video, f"{backups}{os.sep}")
        await press(pilot, "l")
        assert isinstance(app.screen, LogsView)
        look("Logs", "#log-lines", str(backups))
        await press(pilot, "escape", "u")
        assert isinstance(app.screen, UndoConfirm)
        await press(pilot, "n")
        running = app.is_running

    missing = {
        place: [text for text in expected if unwrapped(text) not in unwrapped(shown)]
        for place, (shown, expected) in seen.items()
    }
    assert {place: lost for place, lost in missing.items() if lost} == {}
    assert running


@pytest.mark.skipif(sys.platform == "win32", reason="Windows allows no \\ in a name")
def test_the_name_ending_in_a_backslash_is_a_name_on_this_system() -> None:
    assert disk_name(ENDS_IN_BACKSLASH) == ENDS_IN_BACKSLASH
