"""The file and folder dialogs: textual_fspicker's, made safe for any folder.

Parts of the package's dialogs are swapped for, or wrapped by, the app's own:

- The folder listing reads its entry styles on the app's thread only. The dialog lists
  its folder in a thread, and that thread reads the listing widget's component
  styles; the app empties and refills that table each time it restyles the widget
  (focus, hover, a theme), so a read from the thread in between would fail the worker
  and stop the app.
- A folder that cannot be listed or entered (it is gone, the disk refuses to list it,
  or its names can be read but not looked at) leaves the dialog open with an empty
  listing and says why, in place of ending the app; backspace goes up. A listing is
  shown only while its folder is the one the dialog is on: one the person left before
  it ended changes nothing.
- Enter (or a click) on a listed entry that the disk cannot say is a folder or a file
  keeps the dialog on its folder and says why.
- The file dialog's name field suggests a path as the person types; a path the disk
  cannot answer for gets no suggestion, and Enter on it says why on the error line,
  in place of ending the app.
- The current folder is shown as written: a folder named ``[$accent]x`` is never read
  as markup.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterable, Iterator
from functools import partial
from pathlib import Path

from rich.cells import cell_len
from textual import on, work
from textual.app import ComposeResult
from textual.containers import Horizontal
from textual.content import Content
from textual.dom import DOMNode
from textual.message import Message
from textual.widget import Widget
from textual.widgets import Button, Input, OptionList
from textual.worker import Worker, get_current_worker
from textual_fspicker import FileOpen, SelectDirectory
from textual_fspicker.base_dialog import Dialog, FileSystemPickerScreen, InputBar
from textual_fspicker.file_dialog import BaseFileDialog
from textual_fspicker.parts import CurrentDirectory, DirectoryNavigation, drive_navigation
from textual_fspicker.parts.directory_navigation import DirectoryEntry, DirectoryEntryStyling
from textual_fspicker.parts.drive_navigation import DriveEntry, DriveNavigation
from textual_fspicker.path_maker import MakePath
from textual_fspicker.suggest_path import SuggestPath

from termrenamer.tui import disk
from termrenamer.tui.words import NO_NUL, NUL


class _Listing(DirectoryNavigation):
    """The dialog's folder listing, reading its entry styles on the app's thread only,
    showing only the listing of the folder it is on, and saying why when the disk
    fails it. Every call into the package's listing goes through :func:`disk.ask`."""

    def __init__(self, location: Path) -> None:
        super().__init__(location)
        # Built during the dialog's compose, so on the app's thread.
        self._app_thread = threading.get_ident()
        self._folders: frozenset[Path] = frozenset()
        """The listed entries that are folders, as the listing found them."""
        self.opening: str | None = None
        """Why the listing is not on the folder the dialog was opened in, to say with
        its first listing."""

    @property
    def _styles(self) -> DirectoryEntryStyling:
        def read() -> DirectoryEntryStyling:
            return super(_Listing, self)._styles

        if threading.get_ident() == self._app_thread:
            return read()
        return self.app.call_from_thread(read)

    @work(exclusive=True, thread=True)
    def _load(self) -> None:
        """List the current folder off the app's thread, as the package does, into a
        list of this listing's own; the app's thread shows it if it is still wanted.
        An entry the disk cannot read is left out, and the dialog names it; the
        entries it can read stay listed."""
        worker = get_current_worker()
        location = self._location
        styles = self._styles
        entries: list[DirectoryEntry] = []
        folders: set[Path] = set()
        unread: list[tuple[str, str]] = []
        listed = disk.list_folder(location)  # gone, refused, or the disk failed
        for entry in listed.value or ():
            if worker.is_cancelled:
                return
            folder = disk.is_folder(entry)
            file = disk.is_regular_file(entry) if folder.value is False else folder
            why = folder.reason or file.reason
            if why is None and not (folder.value or file.value):
                # Neither: pathlib answers so when it cannot look, too.
                why = disk.unreadable(entry)
            if why is None and (folder.value or (self.show_files and file.value)):
                # The package's entry asks the disk again: its link mark, size and time.
                made = disk.ask(partial(DirectoryEntry, location / entry.name, styles))
                why = made.reason
                if made.value is not None:
                    entries.append(made.value)
                    if folder.value:
                        folders.add(made.value.location)
            if why is not None:
                unread.append((entry.name, why))
        if listed.reason is not None:
            said: str | None = _CANNOT_READ.format(reason=listed.reason)
        elif unread:
            said = _unread(unread)
        else:
            said = None
        self.app.call_from_thread(self._listed, worker, location, entries, frozenset(folders), said)

    def _listed(
        self,
        worker: Worker[None],
        location: Path,
        entries: list[DirectoryEntry],
        folders: frozenset[Path],
        said: str | None,
    ) -> None:
        """Show ``entries``, read by ``worker`` from ``location``, unless the person
        has moved on since: a later listing was started, or the folder changed."""
        if worker.is_cancelled or location != self._location:
            return
        self._entries = entries
        self._folders = folders
        up = self._show()
        opening, self.opening = self.opening, None
        if (text := opening or up or said) is not None:
            self.post_message(self.Says(text))

    class Says(Message):
        """The line the dialog's error line should show, as plain text.

        A folder's reason reaches the dialog after the ``Changed`` that cleared the
        error line for that folder, as both travel the same way, so the reason stays
        shown."""

        def __init__(self, text: str) -> None:
            super().__init__()
            self.text = text

    def _sort(self, entries: Iterable[DirectoryEntry]) -> Iterable[DirectoryEntry]:
        """Folders first, then by name, as the package sorts, from what the listing
        found: the package asks the disk again here, on the app's thread."""
        if not self.sort_display:
            return entries
        return sorted(
            entries, key=lambda entry: (entry.location not in self._folders, entry.location.name)
        )

    def _show(self) -> str | None:
        """List the entries read, with ``..`` first; the reason when ``..`` cannot be
        looked at (the folder can be listed but not entered). The other entries stay
        listed then."""
        styles = self._styles
        up = (
            None
            if self.is_root
            else disk.ask(partial(DirectoryEntry, self._location / "..", styles))
        )
        with self.app.batch_update():
            self.clear_options()
            if up is not None and up.value is not None:
                self.add_option(up.value)
            self.add_options(
                self._sort(entry for entry in self._entries if not self.hide(entry.location))
            )
        self._settle_highlight()
        if up is not None and up.reason is not None:
            return _CANNOT_READ.format(reason=up.reason)
        return None

    def _repopulate_display(self) -> None:
        """The package's redraw (hidden entries shown or not, the order changed)."""
        if (text := self._show()) is not None:
            self.post_message(self.Says(text))

    def action_navigate_up(self) -> None:
        _guarded(self, _CANNOT_READ, super().action_navigate_up)

    def _on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        """Enter or a double click on an entry: the package's going in or choosing, in
        place of its own handler; when the disk cannot say what the entry is, the
        dialog says why and stays on its folder. The package's own check reads a refused
        permission as "not a folder", so the kind is asked here first."""
        event.prevent_default()
        option = event.option
        if isinstance(option, DirectoryEntry) and (why := disk.is_folder(option.location).reason):
            self.post_message(self.Says(_CANNOT_USE.format(reason=why)))
            return
        _guarded(
            self,
            _CANNOT_USE,
            partial(DirectoryNavigation._on_option_list_option_selected, self, event),  # noqa: SLF001
        )


def _guarded(node: Widget, template: str, call: Callable[[], object]) -> None:
    """Run ``call``, a call into the dialogs' package; when the disk fails it, ``node``
    says why on its dialog's error line."""
    answer = disk.ask(call)
    if answer.reason is not None:
        node.post_message(_Listing.Says(template.format(reason=answer.reason)))


def _unread(unread: list[tuple[str, str]]) -> str:
    """The line for the entries the disk could not read: the first, by name."""
    (name, reason), *others = unread
    more = f" and {len(others)} more" if others else ""
    return _CANNOT_READ_ENTRY.format(name=name, more=more, reason=reason)


class _Folder(CurrentDirectory):
    """The current folder, shown as written."""

    def _watch_current_directory(self) -> None:
        folder = "" if self.current_directory is None else str(self.current_directory)
        self.update(Content(_tail(folder, self.size.width)))


def _tail(text: str, width: int) -> str:
    """``text`` when it fits in ``width`` cells, else its end after "…", in ``width``
    cells at most; a wide character counts as two."""
    if not width or cell_len(text) <= width:
        return text
    kept, used = [], 1
    for character in reversed(text):
        used += cell_len(character)
        if used > width:
            break
        kept.append(character)
    return "…" + "".join(reversed(kept))


_CANNOT_USE = "This path cannot be used: {reason}"
"""What the file dialog's error line says when the disk cannot tell what a typed path
is."""

_CANNOT_READ = "This folder cannot be read: {reason}"
_CANNOT_LIST_DRIVES = "The drives cannot be listed: {reason}"
"""What the dialogs' error line says when a folder cannot be listed."""

_CANNOT_READ_ENTRY = "{name}{more} cannot be read: {reason}"
"""What the dialogs' error line says when the disk cannot read an entry."""


def _say(dialog: FileSystemPickerScreen, text: str) -> None:
    """Show ``text`` on ``dialog``'s error line, as plain text."""
    dialog._set_error(Content(text))  # type: ignore[arg-type]  # noqa: SLF001


def _named(widgets: Iterable[Widget]) -> Iterator[Widget]:
    """The package's header or input bar, its current folder swapped for the app's own
    and its name field named."""
    for widget in widgets:
        if type(widget) is CurrentDirectory:
            yield _Folder(id="current-folder")
        else:
            if isinstance(widget, Input):
                widget.id = "file-name"
            yield widget


class _Drives(DriveNavigation):
    """The package's list of drives (Windows), the drives listed through the guard: a
    list the system cannot give leaves the list empty and is said with the first
    listing."""

    def __init__(self, location: Path) -> None:
        # In place of the package's own start, which lists the drives unguarded.
        OptionList.__init__(self, id="drive")
        # The drive as the package names each listed one, so the two match.
        make: type[MakePath] = drive_navigation.MakePath  # type: ignore[attr-defined]
        self.set_reactive(DriveNavigation.drive, make.of(location).drive)
        found = disk.list_drives()
        self._entries = [DriveEntry(drive) for drive in found.value or ()]
        self.unread: str | None = None
        if found.reason is not None:
            self.unread = _CANNOT_LIST_DRIVES.format(reason=found.reason)

    def highlight_drive(self, drive: str) -> None:
        """Highlight ``drive`` when it is listed. The package's own looks it up and
        fails when it is not: a list the system could not give, or a folder on a
        network share, which has no drive letter."""
        ids = {option.id for option in self._options}
        self.highlighted = self.get_option_index(drive.upper()) if drive.upper() in ids else None


def _top(location: Path) -> Path:
    """The top of the disk ``location`` is on, its drive kept (Windows)."""
    return Path(location.anchor)


class _Suggestions(SuggestPath):
    """The package's path suggestions, with none for a path the disk cannot answer for
    (a folder that refuses to be looked in, a name too long) or that no path can be
    (one holding a NUL character, or text the file system cannot encode). The reason
    is kept with the text it is for, and the dialog says it while that text is typed."""

    def __init__(self) -> None:
        super().__init__()
        self.failed: tuple[str, str] | None = None

    async def get_suggestion(self, value: str) -> str | None:
        answer = await disk.ask_later(partial(SuggestPath.get_suggestion, self, value))
        if answer.reason is not None:
            self.failed = (value, _CANNOT_USE.format(reason=answer.reason))
        elif self.failed is not None and self.failed[0] == value:
            self.failed = None  # the disk answers for it again
        return answer.value

    async def _get_suggestion(self, requester: DOMNode, value: str) -> None:
        await super()._get_suggestion(requester, value)
        # Said only while that text is still the typed one: a lookup can end after the
        # next text is typed.
        typed = requester.value if isinstance(requester, Input) else value
        if self.failed is not None and self.failed[0] == value == typed:
            requester.post_message(_Listing.Says(self.failed[1]))


class _Guarded(FileSystemPickerScreen):
    """What both dialogs share: the package's layout, built of the app's own parts in
    place of the package's, each made through the guard; the error line says what the
    listing says; and a chosen drive goes through the guard."""

    ERROR_PERMISSION_ERROR = _CANNOT_READ.format(reason="Permission denied")

    def __init__(self, location: Path) -> None:
        super().__init__(location)
        self._start = location

    def compose(self) -> ComposeResult:
        """The package's layout, as its own compose builds it. The listing for the
        folder the dialog opens in is made through the guard: when the disk fails
        there, it opens at the top of the disk and says why; the drives (Windows) are
        listed through it too."""
        drives = _Drives(self._start) if disk.on_windows() else None
        made = disk.ask(partial(_Listing, self._start))
        listing = made.value or _Listing(_top(self._start))
        listing.id = "listing"
        if made.reason is not None:
            listing.opening = _CANNOT_READ.format(reason=made.reason)
        elif drives is not None:
            listing.opening = drives.unread
        with Dialog() as dialog:
            dialog.border_title = self._title
            yield from _named(self._header_area())
            with Horizontal():
                if drives is not None:
                    yield drives
                yield listing
            with InputBar():
                yield from _named(self._input_bar())
                yield Button(self._label(self._select_button, "Select"), id="select")
                yield Button(self._label(self._cancel_button, "Cancel"), id="cancel")

    @on(_Listing.Says)
    def _on_says(self, event: _Listing.Says) -> None:
        event.stop()
        _say(self, event.text)

    @on(DriveNavigation.DriveSelected)
    def _change_drive(self, event: DriveNavigation.DriveSelected) -> None:
        """A drive chosen (Windows): the package's going there, guarded, in place of its
        own handler."""
        event.prevent_default()
        _guarded(self, _CANNOT_USE, partial(FileSystemPickerScreen._change_drive, self, event))  # noqa: SLF001


class FilePicker(_Guarded, FileOpen):
    """The file dialog, opening at ``location``."""

    # The package gives the name field 2fr, which takes the whole bar and pushes Select
    # and Cancel out of the dialog.
    DEFAULT_CSS = """
    FilePicker InputBar Input {
        width: 1fr;
    }
    """

    def __init__(self, location: Path) -> None:
        super().__init__(location)
        self._suggest_path = _Suggestions()

    @on(Input.Changed)
    def _typed(self, event: Input.Changed) -> None:
        """Typing clears the error line, unless the suggester has already found that
        the disk cannot answer for the text now typed. In place of the package's own
        handler, which would clear it again."""
        event.prevent_default()
        self._set_error()
        suggester = self._suggest_path
        failed = suggester.failed if isinstance(suggester, _Suggestions) else None
        if failed is not None and failed[0] == self.query_one(Input).value:
            _say(self, failed[1])

    @on(Input.Submitted)
    @on(Button.Pressed, "#select")
    def _confirm_or_say_why(self, event: Input.Submitted | Button.Pressed) -> None:
        """Run the package's confirm in place of its own handler; when the disk cannot
        tell what the typed path is (a name too long) or no path can be it (one holding
        a NUL character), say so and keep the dialog."""
        event.prevent_default()
        typed = self.query_one(Input).value
        if NUL in typed:
            _say(self, _CANNOT_USE.format(reason=NO_NUL))
            return
        # The package says a home folder it cannot find in words of its own.
        if typed.startswith("~") and (why := disk.expand_user(Path(typed)).reason):
            _say(self, _CANNOT_USE.format(reason=why))
            return
        _guarded(self, _CANNOT_USE, partial(BaseFileDialog._confirm_file, self, event))  # noqa: SLF001


class FolderPicker(_Guarded, SelectDirectory):
    """The folder dialog, opening at ``location``."""
