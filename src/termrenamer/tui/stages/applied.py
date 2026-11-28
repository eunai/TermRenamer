"""The Applied Stage: what Apply did, counted in videos, and each file it did not rename.

The left column holds the counts and the actions: Undo, while the outcome records
anything Undo reverses and Undo has not run, and New batch. The right lists each
skipped, failed and left out video with its reason, each Sidecar that was not renamed
while its video was, and each Straggler not merged.
Every result, Sidecars and Stragglers included, is also in the Logs.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import PurePath

from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.content import Content
from textual.message import Message
from textual.widgets import Static

from termrenamer.core.models import ApplyOutcome, ApplyResult, ApplyStatus, Plan, PlanEntry
from termrenamer.core.title_rows import AppliedCounts
from termrenamer.tui.stages.base import StageView
from termrenamer.tui.widgets.action_button import ActionButton
from termrenamer.tui.words import agree, folder_text, plural, why_not_renamed

_APPLIED = frozenset({ApplyStatus.RENAMED, ApplyStatus.UNCHANGED})


class AppliedStage(StageView):
    """The counts, Undo and New batch on the left; the files not renamed on the right."""

    DEFAULT_CSS = """
    AppliedStage #applied-summary {
        width: 39;
        height: 1fr;
        padding: 1 1 0 3;
        border-right: solid $tr-line;
    }
    AppliedStage #applied-title {
        text-style: bold;
        margin-bottom: 1;
    }
    AppliedStage #applied-counts {
        margin-bottom: 2;
    }
    AppliedStage #applied-summary ActionButton {
        margin: 0 0 1 0;
    }
    AppliedStage #applied-files {
        height: 1fr;
        padding: 1 2 0 2;
    }
    AppliedStage #applied-heading {
        height: 2;
        padding: 0 2;
        border-bottom: solid $tr-line;
        text-style: bold;
    }
    AppliedStage #applied-scroll {
        height: 1fr;
        padding: 1 2 0 2;
        scrollbar-size-vertical: 1;
    }
    AppliedStage #applied-list {
        text-wrap: nowrap;
        text-overflow: ellipsis;
    }
    """

    class UndoRequested(Message):
        """``u``: the person asks to undo the Apply shown."""

    def __init__(self, **kwargs: object) -> None:
        super().__init__(**kwargs)  # type: ignore[arg-type]
        self._counts: AppliedCounts | None = None
        self._undo_offered = False

    def compose(self) -> ComposeResult:
        with Horizontal():
            with Vertical(id="applied-summary"):
                yield Static("The Plan is applied.", id="applied-title")
                yield Static("", id="applied-counts")
                yield ActionButton(
                    "u", "Undo last Apply", press_key="u", id="undo", classes="-plain"
                )
                yield ActionButton(
                    "n", "New batch", press_key="n", id="new-batch", classes="-plain"
                )
            with Vertical(id="applied-files"):
                yield Static("", id="applied-heading")
                with VerticalScroll(id="applied-scroll"):
                    yield Static("", id="applied-list")

    def on_mount(self) -> None:
        self.query_one("#undo").display = self._undo_offered

    @property
    def counts(self) -> AppliedCounts | None:
        return self._counts

    @property
    def undo_offered(self) -> bool:
        """Whether ``u`` offers Undo now."""
        return self._undo_offered

    def offer_undo(self, offered: bool) -> None:
        """Offer Undo, or stop offering it (it has run, or it is running)."""
        self._undo_offered = offered
        self.query_one("#undo").display = offered
        self.changed()

    def action_undo(self) -> None:
        self.post_message(self.UndoRequested())

    def key_enabled(self, action: str) -> bool:
        return action != "undo" or self._undo_offered

    def show_results(self, plan: Plan, outcome: ApplyOutcome) -> None:
        counts = AppliedCounts.of(plan, outcome)
        results = outcome.results
        self._counts = counts
        self.offer_undo(has_anything_to_undo(outcome))
        line = (
            f"[$success]{counts.renamed} renamed[/] [$tr-dim]·[/] "
            f"[$warning]{counts.skipped} skipped[/] [$tr-dim]·[/] "
            f"[{'$error' if counts.failed else '$tr-dim'}]{counts.failed} failed[/]"
        )
        if counts.unchanged:
            had = agree(counts.unchanged, "had its name", "had their names")
            line += f"\n[$tr-dim]{counts.unchanged} already {had}[/]"
        if counts.left_out:
            line += f"\n[$tr-dim]{counts.left_out} left out[/]"
        if counts.stragglers_merged or counts.stragglers_not_merged:
            merged = f"{plural(counts.stragglers_merged, 'Straggler')} merged"
            if counts.stragglers_not_merged:
                merged += f" · {counts.stragglers_not_merged} not merged"
            line += f"\n[$tr-dim]{merged}[/]"
        self.query_one("#applied-counts", Static).update(line)
        self.query_one("#applied-title", Static).update(
            "The Plan is applied." + ("" if counts.anything_failed else "\nNothing failed.")
        )
        files = not_renamed(plan, results)
        stayed = [r for r in outcome.stragglers if r.status is not ApplyStatus.RENAMED]
        self.query_one("#applied-heading", Static).update(
            f"[$foreground]Not renamed[/]  [$tr-dim]{len(files) + len(stayed)}[/]"
        )
        lines = [_lines_for(entry, result) for entry, result in files]
        lines += [_straggler_lines(result) for result in stayed]
        self.query_one("#applied-list", Static).update(
            Content("\n").join(lines)
            if lines
            else Content.from_markup(f"[$tr-dim]{_all_applied(counts)}[/]")
        )
        self.changed()

    def count_text(self) -> str:
        if self._counts is None:
            return ""
        return f"{self._counts.renamed} renamed"


def _all_applied(counts: AppliedCounts) -> str:
    """What the list says when no file is listed: every video was renamed, already had
    its name, or one or the other."""
    if not counts.unchanged:
        return "Every video was renamed."
    if not counts.renamed:
        return "Every video already had its name."
    return "Every video was renamed or already had its name."


def has_anything_to_undo(outcome: ApplyOutcome) -> bool:
    """Whether the outcome records anything Undo reverses: a file moved, a folder
    removed or a folder made (which Undo removes when it is left empty)."""
    return bool(outcome.moves or outcome.folders_removed or outcome.folders_created)


def not_renamed(plan: Plan, results: Sequence[ApplyResult]) -> list[tuple[PlanEntry, ApplyResult]]:
    """Each video Apply skipped, failed or found left out, then each Sidecar it did not rename while
    renaming its video (or finding it already named), in Apply's order."""
    entries = {entry.source: entry for entry in plan.entries}
    status = {result.source: result.status for result in results}
    files = []
    for result in results:
        entry = entries.get(result.source)
        if entry is None or result.status in _APPLIED:
            continue
        if entry.video is None or status.get(entry.video) in _APPLIED:
            files.append((entry, result))
    return files


def _straggler_lines(result: ApplyResult) -> Content:
    """Two lines: the Straggler's name and its folder, then why it was not merged."""
    failed = result.status is ApplyStatus.FAIL
    reason = f"failed: {result.reason}" if failed else result.reason
    return _two_lines(
        result.source, f"Straggler not merged: {reason}", "$error" if failed else "$warning"
    )


def _two_lines(source: PurePath, reason: str, colour: str) -> Content:
    return Content.from_markup(
        f"[$foreground]$name[/]  [$tr-dim]$folder[/]\n    [{colour}]$reason[/]",
        name=source.name,
        folder=folder_text(source.parent),
        reason=reason,
    )


def _lines_for(entry: PlanEntry, result: ApplyResult) -> Content:
    """Two lines: the file's name and its folder, then why it was not renamed."""
    if result.status is ApplyStatus.FAIL:
        reason, colour = f"failed: {result.reason}", "$error"
    elif result.status is ApplyStatus.LEFT_OUT:
        reason, colour = "left out of the Plan", "$tr-dim"
    else:
        # A skip for the entry's status gives the Preview's reason; a check at Apply
        # time (a changed source, a taken destination) gives Apply's.
        why = why_not_renamed(entry)
        planned = not entry.has_its_name
        reason = why if why is not None and planned else result.reason
        colour = "$warning"
    if entry.is_sidecar:
        reason = f"Sidecar not renamed: {reason}"
    return _two_lines(entry.source, reason, colour)
