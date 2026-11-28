"""Outside text is never read as markup: a name or a path shows as written.

Each hostile name is a Match's name from the Provider and, where the system allows
it, the name of a folder of backups, of a video in it and of a Destination root. The
app is driven through every place that shows a path or a name; at each, the text on
screen holds the name as written, and nothing raises.
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import pytest
from textual.widget import Widget
from textual.widgets import Input
from textual_fspicker.parts import CurrentDirectory, DirectoryNavigation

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
    settle,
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


def wrapped_in(expected: str, text: str) -> bool:
    """Whether ``text`` holds ``expected`` exactly, where a line may have been wrapped
    anywhere in it: between two characters, or at a space."""
    gap = r"[ ]*\n[ ]*"
    pattern = "".join(
        f"(?: |{gap})" if character == " " else re.escape(character) + f"(?:{gap})?"
        for character in expected
    )
    return re.search(pattern, text) is not None


def cells(text: str) -> set[str]:
    """Each piece of each line, split where two or more spaces stand: a table's cells,
    or a line's text alone."""
    return {piece for line in text.splitlines() for piece in re.split(r" {2,}", line.strip())}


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
    cut: dict[str, tuple[set[str], list[str]]] = {}

    def text_at(selector: str | type[Widget]) -> str:
        return region_text(app, app.screen.query_one(selector, Widget))  # type: ignore[arg-type]

    def look(place: str, selector: str | type[Widget], *expected: str) -> None:
        """Keep the text ``selector`` shows; each of ``expected`` must be in it, as
        written, wrapped or not."""
        seen[place] = (text_at(selector), list(expected))

    def look_cells(place: str, selector: str | type[Widget], *expected: str) -> None:
        """Keep the cells ``selector`` shows; each of ``expected`` must be one of them,
        whole: no more, no less."""
        cut[place] = (cells(text_at(selector)), list(expected))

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
        listed = {piece.split(" ", 1)[-1] for piece in cells(text_at(DirectoryNavigation))}
        cut["file dialog, the listing"] = (listed, [video])
        look("file dialog, the current folder", CurrentDirectory, str(backups))
        await press(pilot, "escape")
        # The folder dialog opens where the folder of backups is listed.
        monkeypatch.chdir(tmp_path)
        await press(pilot, "f")
        await settle(pilot)
        assert isinstance(app.screen, FolderPicker)
        listed = {piece.split(" ", 1)[-1] for piece in cells(text_at(DirectoryNavigation))}
        cut["folder dialog, the listing"] = (listed, [on_disk])
        await press(pilot, "escape")

        await press(pilot, "b")
        await settle(pilot)
        assert app.stage is Stage.PREVIEW
        look_cells("Title list", "#preview-titles", name, video)
        look_cells("details", "#details-heading", name)
        look("footer at the Preview", "#stage-lines", str(backups / "Harbour Lights S01E01.mkv"))

        await press(pilot, "t")
        await settle(pilot)
        assert isinstance(app.screen, MatchPicker)
        assert app.screen.query_one("#picker-tiles").display
        look_cells("Match picker, the first tile", "#picker-tile-0 .tile-name", name)
        look_cells("Match picker, the second tile", "#picker-tile-1 .tile-name", f"{name} again")
        await press(pilot, "escape", "i", "t")
        await settle(pilot)
        assert isinstance(app.screen, MatchPicker)
        assert app.screen.query_one("#picker-rows").display
        first, second = f"{name} (2019) (current)", f"{name} again (2020)"
        look_cells("Match picker, the first row", "#picker-choice-0 .choice-text", first)
        look_cells("Match picker, the second row", "#picker-choice-1 .choice-text", second)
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
        place: [text for text in expected if not wrapped_in(text, shown)]
        for place, (shown, expected) in seen.items()
    } | {
        place: [text for text in expected if text not in pieces]
        for place, (pieces, expected) in cut.items()
    }
    assert {place: lost for place, lost in missing.items() if lost} == {}
    assert running


@pytest.mark.skipif(sys.platform == "win32", reason="Windows allows no \\ in a name")
def test_the_name_ending_in_a_backslash_is_a_name_on_this_system() -> None:
    assert disk_name(ENDS_IN_BACKSLASH) == ENDS_IN_BACKSLASH
