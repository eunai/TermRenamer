"""Every control is on screen: each Stage, dialog and view, at each supported size, with
the worst content the screen meets.

The smallest supported screen is 90 columns by 28 rows. Each place is driven by keys
with 40 queued Sources, a Title with 40 videos, long names, a long typed search and
many not-renamed lines. At each place one table, :data:`INVENTORY`, gives the exact
set of controls that must be shown, by id, and whether each is enabled. The check
fails on a listed control that is missing, not displayed, or disabled where the table
says enabled (or the reverse); on a shown control the table does not list; and on a
control that does not lie wholly inside the screen, uncovered, and inside the viewport
of every container around it, as it is now: a control larger than its viewport fails,
and scrolling would not help. Only the rows of a list scroll: the selected row of each
list must be wholly in view.

A control is any shown widget that takes focus, and each button, input, switch,
choice, Match picker row and tile; it is named ``#id``.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest
from textual.pilot import Pilot
from textual.widget import Widget
from textual.widgets import Button, Input, OptionList, Static, Switch, Tree

from termrenamer.core.models import Candidate
from termrenamer.tui.app import TermRenamerApp
from termrenamer.tui.dialogs import ApplyConfirm, FilePicker, FolderPicker, UndoConfirm
from termrenamer.tui.dialogs.match_picker import ChoiceRow, MatchPicker, PickerTile
from termrenamer.tui.stage import Stage
from termrenamer.tui.stages.preview import PreviewStage
from termrenamer.tui.views import HelpView, LogsView, SettingsView
from termrenamer.tui.views.settings import Choice
from termrenamer.tui.widgets.action_button import ActionButton

from .screen_driver import (
    FERRY,
    POSTERS_AVAILABLE,
    SHOW,
    ImageHost,
    TvStandIn,
    make_app,
    marked_cell,
    press,
    pretend_windows,
    settings,
    settle,
    until,
    wiring,
)

SIZES = [(90, 28), (100, 30), (100, 35), (120, 36)]
"""The smallest supported screen, the sizes where the Poster panel hides and shows,
and the design size."""

CONTROLS = (Button, ActionButton, Input, Switch, Choice, ChoiceRow, PickerTile)

LONG = "Harbour Lights, the whole series as kept on the old shelf drive, with every extra"
"""A long folder name: longer than the widest supported screen's columns for a name."""

VIDEOS = 40
SOURCES = 40
TYPED = "harbour lights the complete series as it was first shown on the coast " * 3


def shown(widget: Widget) -> bool:
    """Whether the widget and each of its ancestors is displayed."""
    nodes = [widget, *widget.ancestors]
    return all(node.display and node.visible for node in nodes if isinstance(node, Widget))


def wholly_drawn(app: TermRenamerApp, widget: Widget) -> bool:
    """Whether ``widget`` is drawn whole inside the terminal: no edge cut off, clipped
    by its container, or covered by another widget."""
    visible = app.screen._compositor.visible_widgets  # noqa: SLF001
    if widget not in visible:
        return False
    region, clip = visible[widget]
    width, height = app.size
    if not region.area or region.right > width or region.bottom > height:
        return False
    if clip.intersection(region) != region:
        return False
    for x, y in ((region.x, region.y), (region.right - 1, region.bottom - 1)):
        try:
            found, _ = app.screen.get_widget_at(x, y)
        except Exception:  # noqa: BLE001 - nothing drawn there
            return False
        if found is not widget and widget not in found.ancestors:
            return False
    return True


def inside_every_viewport(widget: Widget) -> bool:
    """Whether ``widget`` lies wholly inside the viewport of each container around it,
    at its scroll now: a widget scrolled out of view, or larger than its viewport,
    does not."""
    region = widget.region
    for node in widget.ancestors:
        if (
            isinstance(node, Widget)
            and node.scrollable_content_region.intersection(region) != region
        ):
            return False
    return True


def selected_row_in_view(app: TermRenamerApp, widget: Widget) -> bool:
    """Whether a list's selected row is inside the list's shown rows."""
    if isinstance(widget, OptionList):
        if widget.highlighted is None:
            return widget.option_count == 0
        line = widget._index_to_line[widget.highlighted]  # noqa: SLF001
        lines = widget._heights[widget.highlighted]  # noqa: SLF001
    elif isinstance(widget, Tree):
        line, lines = widget.cursor_line, 1
    else:
        return True
    top = round(widget.scroll_offset.y)
    rows = widget.scrollable_content_region.height
    return top <= line and line + lines <= top + rows


def picker_selection_problems(app: TermRenamerApp, found: dict[str, Widget]) -> list[str]:
    """In the Match picker, what is wrong with the shown selection: exactly one shown
    row or tile is marked, and it is the picker's selected one (a row by its mark and
    its highlight, a tile by its frame)."""
    picker = app.screen
    if not isinstance(picker, MatchPicker):
        return []
    rows = [w for w in found.values() if isinstance(w, ChoiceRow | PickerTile)]
    marked = [f"#{w.id}" for w in rows if is_marked(w)]
    selected = rows[picker._selected] if picker._selected < len(rows) else None  # noqa: SLF001
    wanted = [] if selected is None else [f"#{selected.id}"]
    return [] if marked == wanted else [f"Match picker marks {marked}, not {wanted}"]


def is_marked(widget: Widget) -> bool:
    if not widget.has_class("-selected"):
        return False
    if isinstance(widget, ChoiceRow):
        mark = widget.query_one(".choice-mark", Static)
        return str(mark.render().plain) == "▸"  # type: ignore[union-attr]
    return True


LISTS = (OptionList, Tree)
"""The widgets whose rows scroll: the selected row of each must be in view."""


def controls(app: TermRenamerApp) -> tuple[dict[str, Widget], list[str]]:
    """Each control shown on the top screen, by ``#id``; and what is wrong with the
    names: a control with no id, or two with one."""
    found: dict[str, Widget] = {}
    wrong: list[str] = []
    for widget in app.screen.query("*"):
        if not shown(widget) or not (widget.can_focus or isinstance(widget, (*CONTROLS, *LISTS))):
            continue
        if widget.id is None:
            wrong.append(f"a {type(widget).__name__} with no id")
            continue
        name = f"#{widget.id}"
        if name in found:
            wrong.append(f"two controls named {name}")
        found[name] = widget
    return found, wrong


def inventory_problems(app: TermRenamerApp, inventory: dict[str, bool]) -> list[str]:
    """What is wrong at the top screen against ``inventory``: each control's id, and
    whether it is enabled."""
    found, problems = controls(app)
    for name, enabled in inventory.items():
        widget = found.get(name)
        if widget is None:
            problems.append(f"{name} not shown")
        elif widget.is_disabled == enabled:
            problems.append(f"{name} {'disabled' if enabled else 'enabled'}")
    problems += [f"{name} not in the table" for name in found if name not in inventory]
    for name, widget in found.items():
        if not (wholly_drawn(app, widget) and inside_every_viewport(widget)):
            problems.append(f"{name} not wholly on screen")
        elif isinstance(widget, LISTS) and not selected_row_in_view(app, widget):
            problems.append(f"{name} selection out of view")
    problems += picker_selection_problems(app, found)
    return problems


DUMP = os.environ.get("ON_SCREEN_DUMP")
"""A file to write each place's controls to, to read when the table changes."""


def dump(place: str, app: TermRenamerApp, size: tuple[int, int], posters: bool) -> None:
    if not DUMP:
        return
    found, _ = controls(app)
    with open(DUMP, "a", encoding="utf-8") as out:  # noqa: PTH123
        row = {"size": size, "posters": posters, "place": place}
        row["controls"] = {name: not widget.is_disabled for name, widget in found.items()}
        out.write(json.dumps(row) + "\n")


# ------------------------------------------------------------------ worst-case content


def backups(parent: Path) -> tuple[list[Path], TvStandIn]:
    """40 Sources: a folder with a long name holding a Title of 40 videos, another
    show's episode and many videos whose names cannot be read; and 39 more folders,
    each with one such video. And the TV stand-in that knows both shows."""
    first = parent / LONG
    first.mkdir()
    for episode in range(1, VIDEOS + 1):
        (first / f"Harbour Lights S01E{episode:02d}.mkv").write_bytes(b"x")
    (first / "Night Ferry S01E01.mkv").write_bytes(b"x")
    for n in range(20):
        (first / f"a summer by the sea, filmed on the old camera, tape {n:02d}.mkv").write_bytes(
            b"x"
        )
    sources = [first]
    for n in range(1, SOURCES):
        folder = parent / f"Backups {n:02d} from the second shelf drive, kept as they were"
        folder.mkdir()
        (folder / f"birthday party in the garden, the long version {n:02d}.mkv").write_bytes(b"x")
        sources.append(folder)
    tv = TvStandIn(
        shows={
            "harbour lights": (SHOW, Candidate(id="13", name=LONG, year=2001)),
            "night ferry": (FERRY,),
        },
        episodes={("11", 1, e): f"Episode {e} of the long season" for e in range(1, VIDEOS + 1)}
        | {("12", 1, 1): "Cast Off"},
    )
    return [source.resolve() for source in sources], tv


def worst_app(tmp_path: Path, tv: TvStandIn, *, show_posters: bool = True) -> TermRenamerApp:
    store = ImageHost().store(tmp_path / "posters")
    roots = tmp_path / "Library" / LONG
    loaded = settings(
        folder_rename=True,
        season_folders=True,
        tv_root=roots / "TV",
        film_root=roots / "Film",
        show_posters=show_posters,
    )
    return make_app(wiring(tv=tv, posters=store), loaded, posters=POSTERS_AVAILABLE)


async def to_last_row(pilot: Pilot[None]) -> None:
    """Select the last row of each list shown, as pressing down to it would: the list's
    own cursor moves, and it scrolls the row into view as it does for a key."""
    for widget in pilot.app.screen.query("*"):
        if isinstance(widget, OptionList) and shown(widget) and widget.option_count:
            widget.highlighted = widget.option_count - 1
    await pilot.pause()


async def walk(
    pilot: Pilot[None], sources: list[Path], tv: TvStandIn, *, show_posters: bool
) -> dict[str, list[str]]:
    """Drive the app through each place; what :func:`off_screen` finds at each."""
    app = pilot.app
    assert isinstance(app, TermRenamerApp)
    found: dict[str, list[str]] = {}

    async def look(place: str, screen: type | None = None) -> None:
        await pilot.pause()
        if screen is not None:
            assert isinstance(app.screen, screen), place
        dump(place, app, app.size, show_posters)
        inventory = INVENTORY[place]
        if place.startswith("Preview"):
            width, height = app.size
            panel = show_posters and width >= 100 and height >= 35
            inventory = inventory | enabled(APPLY[panel])
        found[place] = inventory_problems(app, inventory)

    await look("Queue, empty")
    # Each Source as the folder dialog hands it over, without opening the dialog 40
    # times: the dialog itself is checked below.
    for source in sources:
        app._source_picked(source)  # noqa: SLF001
    await settle(pilot)
    await look("Queue, last Source selected")
    # As pressing up to the first Source: the tree's own cursor moves and scrolls.
    app.screen.query_one("#source-tree", Tree).cursor_line = 0
    await pilot.pause()
    await look("Queue, first Source selected")

    if show_posters:
        await press(pilot, "s")
        await look("Settings", SettingsView)
        await press(pilot, "escape", "question_mark")
        await look("Help", HelpView)
        await press(pilot, "escape", "a")
        await settle(pilot)
        await to_last_row(pilot)
        await look("File dialog", FilePicker)
        await press(pilot, "escape", "f")
        await settle(pilot)
        await to_last_row(pilot)
        await look("Folder dialog", FolderPicker)
        await press(pilot, "escape")

    tv.hold = True
    await press(pilot, "b")
    await until(pilot, tv.first_done.is_set)
    await to_last_row(pilot)
    await look("Plan")
    tv.go.set()
    await settle(pilot)
    assert app.stage is Stage.PREVIEW

    # As pressing right 40 times: the action the key is bound to, without the wait.
    preview = app.screen.query_one(PreviewStage)
    for _ in range(VIDEOS):
        preview.action_next_file()
    await look("Preview, the Title of 40 videos on its last file")
    if marked_cell(app) != VIDEOS:
        found["Preview, the Title of 40 videos on its last file"].append("the selected file's mark")
    await press(pilot, "t")
    await settle(pilot)
    await press(pilot, "slash")
    app.screen.query_one("#picker-typed", Input).value = TYPED
    await settle(pilot)
    # The tiles need the room the Poster panel needs.
    width, height = app.size
    tiles = show_posters and width >= 100 and height >= 35
    picker = "Match picker as tiles" if tiles else "Match picker as a list"
    await look(picker, MatchPicker)
    assert any(shown(tile) for tile in app.screen.query(PickerTile)) is tiles
    assert any(shown(row) for row in app.screen.query(ChoiceRow)) is not tiles
    while isinstance(app.screen, MatchPicker):
        await press(pilot, "escape")
    await settle(pilot)
    assert app.stage is Stage.PREVIEW
    await to_last_row(pilot)
    await look("Preview, last row selected")
    if not show_posters:
        return found

    await press(pilot, "enter")
    await look("Apply confirm", ApplyConfirm)
    await press(pilot, "y")
    await settle(pilot)
    assert app.stage is Stage.APPLIED
    await look("Applied")
    await press(pilot, "l")
    await look("Logs", LogsView)
    await press(pilot, "escape", "u")
    await look("Undo confirm", UndoConfirm)
    return found


@pytest.mark.parametrize("show_posters", [True, False], ids=["Posters shown", "Posters hidden"])
@pytest.mark.parametrize("size", SIZES, ids=lambda size: f"{size[0]}x{size[1]}")
async def test_every_control_is_on_screen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, size: tuple[int, int], show_posters: bool
) -> None:
    """Each Stage, dialog and view; with Posters hidden, the Stages and the Match
    picker as a list again."""
    sources, tv = backups(tmp_path)
    # The file and folder dialogs open in the folder of 40 videos and more.
    monkeypatch.chdir(sources[0])
    app = worst_app(tmp_path, tv, show_posters=show_posters)
    async with app.run_test(size=size) as pilot:
        try:
            found = await walk(pilot, sources, tv, show_posters=show_posters)
        finally:
            tv.go.set()

    assert {place: missing for place, missing in found.items() if missing} == {}
    assert len(found) == (15 if show_posters else 7)


def enabled(*names: str) -> dict[str, bool]:
    return dict.fromkeys(names, True)


QUEUE = enabled(
    "#source-tree", "#queue-build", "#queue-clear", "#queue-add-file", "#queue-add-folder"
)
PREVIEW = enabled("#preview-titles", "#change-match", "#leave-out")
CONFIRM = enabled("#confirm-yes", "#confirm-no")

INVENTORY: dict[str, dict[str, bool]] = {
    "Queue, empty": enabled("#queue-first-file", "#queue-first-folder"),
    "Queue, last Source selected": QUEUE,
    "Queue, first Source selected": QUEUE,
    "Settings": enabled(
        "#tv-root",
        "#film-root",
        "#folder-rename",
        "#season-folder",
        "#name-taken",
        "#show-posters",
        "#theme",
        "#settings-close",
    ),
    "Help": enabled("#help-scroll"),
    "File dialog": enabled("#listing", "#file-name", "#select", "#cancel"),
    "Folder dialog": enabled("#listing", "#select", "#cancel"),
    "Plan": enabled("#plan-titles", "#plan-cancel"),
    # Apply sits under the summary while the Poster panel shows, else beside it.
    "Preview, the Title of 40 videos on its last file": PREVIEW,
    "Preview, last row selected": PREVIEW,
    "Match picker as tiles": enabled(
        "#picker-tile-0", "#picker-tile-1", "#picker-tile-type", "#picker-typed"
    ),
    "Match picker as a list": enabled(
        "#picker-choice-0", "#picker-choice-1", "#picker-type", "#picker-typed"
    ),
    "Apply confirm": CONFIRM,
    "Applied": enabled("#undo", "#new-batch", "#applied-scroll"),
    "Logs": enabled("#log-lines"),
    "Undo confirm": CONFIRM,
}
"""Each place's controls: each id, and whether it is enabled."""

WINDOWS_DIALOG = enabled("#drive")
"""What the file and folder dialogs add on Windows: the list of drives."""
if sys.platform == "win32":
    for _place in ("File dialog", "Folder dialog"):
        INVENTORY[_place] = INVENTORY[_place] | WINDOWS_DIALOG

APPLY = {True: "#apply-under", False: "#apply"}
"""The Apply button at the Preview, by whether the Poster panel shows."""


@pytest.mark.parametrize(
    ("key", "dialog", "place"),
    [("a", FilePicker, "File dialog"), ("f", FolderPicker, "Folder dialog")],
)
async def test_the_dialogs_list_the_drives_on_windows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, key: str, dialog: type, place: str
) -> None:
    """On Windows the dialogs' package adds a list of drives: it is a control of the
    dialog, and on screen, at the smallest supported size."""
    pretend_windows(monkeypatch, lambda: ["C:\\"])
    monkeypatch.chdir(tmp_path)
    app = make_app()
    async with app.run_test(size=SIZES[0]) as pilot:
        await press(pilot, key)
        await settle(pilot)
        assert isinstance(app.screen, dialog)
        found = inventory_problems(app, INVENTORY[place] | WINDOWS_DIALOG)
        await press(pilot, "escape")

    assert found == []
