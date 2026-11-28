"""Every control is on screen: each Stage, dialog and view, at each supported size, with
the worst content the screen meets.

The smallest supported screen is 90 columns by 28 rows. Each place is driven by keys
with 40 queued Sources, a Title with 40 videos, long names, a long typed search and
many not-renamed lines. Then every button, input, switch and choice shown lies wholly
inside the screen, uncovered, or inside its own scrolling container that is itself on
screen; and the selected row of each list is in view.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from textual.pilot import Pilot
from textual.widget import Widget
from textual.widgets import Button, Input, OptionList, Switch, Tree

from termrenamer.core.models import Candidate
from termrenamer.tui.app import TermRenamerApp
from termrenamer.tui.dialogs import ApplyConfirm, FilePicker, FolderPicker, UndoConfirm
from termrenamer.tui.dialogs.match_picker import ChoiceRow, MatchPicker, PickerTile
from termrenamer.tui.stage import Stage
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
    pick_in_dialog,
    press,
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


def scroller(widget: Widget) -> Widget | None:
    """The nearest container of ``widget`` that scrolls, or ``None``."""
    for node in widget.ancestors:
        if isinstance(node, Widget) and (node.max_scroll_y > 0 or node.max_scroll_x > 0):
            return node
    return None


def reachable(app: TermRenamerApp, widget: Widget, container: Widget) -> bool:
    """Whether scrolling ``container``, itself drawn whole, brings ``widget`` whole into
    view: along an axis the container does not scroll, the widget lies inside it."""
    if not wholly_drawn(app, container):
        return False
    view, region = container.scrollable_content_region, widget.region
    if not region.area:
        return False
    axes = (
        (region.x, region.width, view.x, view.width, container.scroll_x, container.max_scroll_x),
        (region.y, region.height, view.y, view.height, container.scroll_y, container.max_scroll_y),
    )
    for start, size, view_start, view_size, scrolled, most in axes:
        at = start - view_start + round(scrolled)  # where it lies in the scrolled content
        if not (at >= 0 and at + size <= view_size + round(most)):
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


def off_screen(app: TermRenamerApp, required: tuple[str | tuple[str, ...], ...]) -> list[str]:
    """Each control of the top screen that is shown but not on screen, each list whose
    selected row is out of view, and each of ``required`` (a selector, or selectors of
    which one will do) that is not shown at all."""
    missing = []
    for need in required:
        choices = (need,) if isinstance(need, str) else need
        if not any(shown(widget) for choice in choices for widget in app.screen.query(choice)):
            missing.append(" or ".join(choices))
    for widget in app.screen.query("*"):
        if not shown(widget):
            continue
        name = f"{type(widget).__name__}#{widget.id}"
        if isinstance(widget, CONTROLS):
            if wholly_drawn(app, widget):
                continue
            container = scroller(widget)
            if container is None or not reachable(app, widget, container):
                missing.append(name)
        elif isinstance(widget, (OptionList, Tree)) and (
            not wholly_drawn(app, widget) or not selected_row_in_view(app, widget)
        ):
            missing.append(f"{name} selection")
    return missing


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
    """Press down until the longest list shown has its last row selected."""
    lists = [
        widget
        for widget in pilot.app.screen.query("*")
        if isinstance(widget, OptionList) and shown(widget)
    ]
    rows = max((widget.option_count for widget in lists), default=0)
    await press(pilot, *["down"] * rows)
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
        found[place] = off_screen(app, REQUIRED[place])

    for source in sources:
        await pick_in_dialog(pilot, "f", source)
    await settle(pilot)
    await look("Queue, last Source selected")
    await press(pilot, *["up"] * SOURCES)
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

    await press(pilot, *["right"] * VIDEOS)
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
    assert len(found) == (14 if show_posters else 6)


PREVIEW = ("#preview-titles", "#change-match", "#leave-out", ("#apply", "#apply-under"))
REQUIRED: dict[str, tuple[str | tuple[str, ...], ...]] = {
    "Queue, last Source selected": (
        "#source-tree",
        "#queue-build",
        "#queue-clear",
        "#queue-add-file",
        "#queue-add-folder",
    ),
    "Settings": (
        "#tv-root",
        "#film-root",
        "#folder-rename",
        "#season-folder",
        "#name-taken",
        "#show-posters",
        "#theme",
        "#settings-close",
    ),
    "Help": ("HelpView VerticalScroll",),
    "File dialog": ("DirectoryNavigation", "Input", "#select", "#cancel"),
    "Folder dialog": ("DirectoryNavigation", "#select", "#cancel"),
    "Plan": ("#plan-titles", "#plan-status ActionButton"),
    "Preview, the Title of 40 videos on its last file": PREVIEW,
    "Preview, last row selected": PREVIEW,
    "Match picker as tiles": (
        "#picker-tile-0",
        "#picker-tile-1",
        "#picker-tile-type",
        "#picker-typed",
    ),
    "Match picker as a list": (
        "#picker-choice-0",
        "#picker-choice-1",
        "#picker-type",
        "#picker-typed",
    ),
    "Apply confirm": ("#confirm-yes", "#confirm-no"),
    "Applied": ("#undo", "#applied-summary ActionButton.-plain"),
    "Logs": ("#log-lines",),
    "Undo confirm": ("#confirm-yes", "#confirm-no"),
}
"""What each place must show: each selector matches a widget shown there."""
REQUIRED["Queue, first Source selected"] = REQUIRED["Queue, last Source selected"]
