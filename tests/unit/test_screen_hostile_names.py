"""Outside text is never read as markup: a name or a path shows as written.

Each hostile name is a Match's name from the Provider and, where the system allows
it, the name of a folder of backups, of a video in it and of a Destination root. The
app is driven through every place that shows a path or a name. Each place is read from
its own widget alone (a footer line, a dialog's current folder, one row) and compared
whole with the text it should show, the name as written, spaces kept. Nothing raises.
"""

from __future__ import annotations

import io
import os
import re
import sys
from pathlib import Path

import pytest
from rich.console import Console
from rich.text import Text
from textual.content import Content
from textual.widget import Widget
from textual.widgets import Input, OptionList, RichLog, Tree

from termrenamer.core.models import Candidate
from termrenamer.tui.app import TermRenamerApp
from termrenamer.tui.dialogs import ApplyConfirm, FilePicker, FolderPicker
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


def text(app: TermRenamerApp, selector: str | type[Widget]) -> str:
    """The text the place's own widget shows, read from that widget alone: the plain
    text it renders (so markup read as markup has lost its brackets), unwrapped; an
    input's value; a tree's rows, a list's rows and a log's entries, one per line."""
    widget = app.screen.query_one(selector, Widget)  # type: ignore[arg-type]
    if isinstance(widget, Input):
        return widget.value
    if isinstance(widget, Tree):
        return "\n".join(str(node.label.plain) for node in widget.root.children)
    if isinstance(widget, OptionList):
        return "\n".join(row(widget, index) for index in range(widget.option_count))
    if isinstance(widget, RichLog):
        # The log wraps each entry at its width, keeping each space: joined, each entry
        # is whole again, and each starts with its time.
        joined = "".join(strip.text for strip in widget.lines)
        return "\n".join(entry.strip() for entry in re.split(LOGGED_AT, joined) if entry)
    return str(widget.render().plain)  # type: ignore[union-attr]


LOGGED_AT = r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3} "


def row(listing: OptionList, index: int) -> str:
    """Row ``index`` of ``listing`` as it renders: a dialog's row is a table."""
    prompt = listing.get_option_at_index(index).prompt
    if isinstance(prompt, Content | Text):
        return prompt.plain
    console = Console(width=240, file=io.StringIO(), record=True, color_system=None)
    console.print(prompt)
    return console.export_text().rstrip("\n")


def first_cell(line: str) -> str:
    """A row's first cell: its text up to two spaces, an icon before it dropped."""
    return re.split(r" {2,}", line.strip())[0]


def entry_name(line: str) -> str:
    """The name in a file or folder dialog's row: after its icon, before the size."""
    return first_cell(line).split(" ", 1)[1]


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
    # A Straggler: Apply merges it into the show's folder, and says so by the name.
    (backups / "notes.txt").write_bytes(b"x")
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

    shown: dict[str, object] = {}
    wanted: dict[str, object] = {}

    def check(place: str, seen: object, expected: object) -> None:
        shown[place], wanted[place] = seen, expected

    def line(place: str, selector: str | type[Widget], number: int, expected: str) -> None:
        lines = text(app, selector).splitlines()
        check(place, lines[number] if number < len(lines) else None, expected)

    async with app.run_test(size=WIDE) as pilot:
        await pick_in_dialog(pilot, "f", backups)
        await settle(pilot)
        sep = os.sep
        line("Queue, the row", "#source-tree", 0, f"{on_disk}{sep}  {backups}")
        check("header", text(app, "#header-root"), f"Destination root {shown_root}")
        line("footer at the Queue, the path", "#stage-lines", 0, f"path  {backups}")
        check("message line", text(app, "#message"), f"Queued {backups}.")

        await press(pilot, "s")
        assert isinstance(app.screen, SettingsView)
        check("Settings, the field", text(app, "#tv-root"), str(root))
        await press(pilot, "escape", "a")
        await settle(pilot)
        assert isinstance(app.screen, FilePicker)
        names = [entry_name(entry) for entry in text(app, "#listing").splitlines()]
        check("file dialog, the row", video in names, True)
        check("file dialog, the current folder", text(app, "#current-folder"), str(backups))
        await press(pilot, "escape")
        # The folder dialog opens where the folder of backups is listed, then goes in.
        monkeypatch.chdir(tmp_path)
        await press(pilot, "f")
        await settle(pilot)
        assert isinstance(app.screen, FolderPicker)
        names = [entry_name(entry) for entry in text(app, "#listing").splitlines()]
        check("folder dialog, the row", on_disk in names, True)
        listing = app.screen.query_one("#listing", OptionList)
        listing.highlighted = names.index(on_disk)
        await press(pilot, "enter")
        await settle(pilot)
        check("folder dialog, the current folder", text(app, "#current-folder"), str(backups))
        await press(pilot, "escape")

        await press(pilot, "b")
        await settle(pilot)
        assert app.stage is Stage.PREVIEW
        rows = [first_cell(entry) for entry in text(app, "#preview-titles").splitlines()]
        check("Title list, the rows", rows, [name, video])
        line("details", "#details-heading", 0, name)
        assert app.plan is not None
        # The footer shows the selected file: the first of the Title.
        selected = backups / "Harbour Lights S01E01.mkv"
        (first,) = [entry for entry in app.plan.entries if entry.source == selected]
        assert first.destination is not None
        line("footer at the Preview, from", "#stage-lines", 0, f"from  {selected}")
        line("footer at the Preview, to", "#stage-lines", 1, f"to    {first.destination}")

        await press(pilot, "t")
        await settle(pilot)
        assert isinstance(app.screen, MatchPicker)
        assert app.screen.query_one("#picker-tiles").display
        check("Match picker, the first tile", text(app, "#picker-tile-0 .tile-name"), name)
        check(
            "Match picker, the second tile", text(app, "#picker-tile-1 .tile-name"), f"{name} again"
        )
        await press(pilot, "escape", "i", "t")
        await settle(pilot)
        assert isinstance(app.screen, MatchPicker)
        assert app.screen.query_one("#picker-rows").display
        check(
            "Match picker, the first row",
            text(app, "#picker-choice-0 .choice-text"),
            f"{name} (2019) (current)",
        )
        check(
            "Match picker, the second row",
            text(app, "#picker-choice-1 .choice-text"),
            f"{name} again (2020)",
        )
        await press(pilot, "escape")
        await settle(pilot)

        await press(pilot, "enter")
        assert isinstance(app.screen, ApplyConfirm)
        check(
            "Apply confirm",
            text(app, "#confirm-lines").splitlines(),
            [
                f"Rename 2 videos into show folders under {shown_root}.",
                "Skip 1 video: 1 not recognised",
                f"Merge 1 Straggler ({name})",
                "",
                "Nothing has been renamed yet.",
            ],
        )
        renamed = sorted(
            (e for e in app.plan.entries if e.destination is not None), key=lambda e: e.source
        )
        stragglers = list(app.plan.stragglers)
        assert len(renamed) == 2
        assert len(stragglers) == 1
        await press(pilot, "y")
        await settle(pilot)
        assert app.stage is Stage.APPLIED
        check(
            "Applied, the not-renamed rows",
            text(app, "#applied-list").splitlines(),
            [f"{video}  {backups}{sep}", "    not recognised: its name could not be read"],
        )
        # Every entry that shows a path, whole, in any order. The log wraps an entry at
        # the console's width, and a wrap at a space drops that space; a test's console
        # is 80 columns, not the screen's width, so it is widened to hold each entry.
        app.console.width = 1000
        await press(pilot, "l")
        assert isinstance(app.screen, LogsView)
        logged = text(app, "#log-lines").splitlines()
        info = "INFO termrenamer.tui:"
        check(
            "Logs, each entry with a path",
            sorted(entry for entry in logged if str(tmp_path) in entry),
            sorted(
                [
                    f"{info} Queued {backups}.",
                    f"{info} skip {backups}{sep}{video}: not recognised",
                    *(f"{info} renamed {e.source} → {e.destination}: ok" for e in renamed),
                    *(
                        f"{info} Straggler renamed {s.source} → {s.destination}: ok"
                        for s in stragglers
                    ),
                ]
            ),
        )
        await press(pilot, "escape")
        running = app.is_running

    assert shown == wanted
    assert running


@pytest.mark.skipif(sys.platform == "win32", reason="Windows allows no \\ in a name")
def test_the_name_ending_in_a_backslash_is_a_name_on_this_system() -> None:
    assert disk_name(ENDS_IN_BACKSLASH) == ENDS_IN_BACKSLASH
