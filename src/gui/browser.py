"""Browser pane builders for playlist tree and tracklist (explicit callbacks)."""

from __future__ import annotations

import sys
import tkinter as tk
from collections.abc import Callable
from dataclasses import dataclass, field
from tkinter import ttk
from typing import Any

from gui.layout import (
    ACTION_BUTTON_WIDTH,
    PLACEHOLDER_FOREGROUND,
    HoverTooltip,
    bind_wraplength,
    tree_with_yscroll,
)
from gui.tracklist import TRACKLIST_VALUE_COLUMNS, tracklist_display_columns


QUALITY_HELPER_TEXT = "A maximum: 16-bit stays 16-bit, 44.1 kHz stays 44.1 kHz."


def build_menubar(
    root: tk.Tk,
    *,
    on_open: Callable[[], None],
    on_refresh: Callable[[], None],
    on_find: Callable[[], None],
    on_search_xml: Callable[[], None],
    on_usage: Callable[[], None],
    on_updates: Callable[[], None],
    analytics_var: tk.BooleanVar,
    on_analytics_toggle: Callable[[], None],
) -> tk.Menu:
    """Attach the menu bar; returns the empty Open Recent menu to fill."""
    menubar = tk.Menu(root)
    file_menu = tk.Menu(menubar, tearoff=0)
    file_menu.add_command(
        label="Open…", command=on_open, accelerator=f"{ACCEL_MODIFIER}-O"
    )
    recent_menu = tk.Menu(file_menu, tearoff=0)
    file_menu.add_cascade(label="Open Recent", menu=recent_menu)
    file_menu.add_command(
        label="Refresh", command=on_refresh, accelerator=f"{ACCEL_MODIFIER}-R"
    )
    file_menu.add_separator()
    file_menu.add_command(
        label="Find", command=on_find, accelerator=f"{ACCEL_MODIFIER}-F"
    )
    file_menu.add_separator()
    file_menu.add_command(
        label="Search for Rekordbox XML…",
        command=on_search_xml,
    )
    menubar.add_cascade(label="File", menu=file_menu)
    help_menu = tk.Menu(menubar, tearoff=0)
    help_menu.add_command(
        label="How to Use…",
        command=on_usage,
        accelerator="Command-?",
    )
    help_menu.add_command(
        label="Check for Updates…",
        command=on_updates,
    )
    help_menu.add_separator()
    help_menu.add_checkbutton(
        label="Share anonymous usage analytics",
        variable=analytics_var,
        command=on_analytics_toggle,
    )
    menubar.add_cascade(label="Help", menu=help_menu)
    root.config(menu=menubar)
    return recent_menu


# Command on macOS, Control elsewhere: the modifier for Select All.
ACCEL_MODIFIER = "Command" if sys.platform == "darwin" else "Control"


_TREE_SELECTION_KEYS = (
    "<Left>",
    "<Right>",
    "<Prior>",
    "<Next>",
    "<Home>",
    "<End>",
    "<space>",
    "<Return>",
)


@dataclass(frozen=True)
class SelectionControls:
    """Callbacks shared by both browser panes."""

    on_select_all: Callable[[], object]
    on_select_none: Callable[[], object]
    # Returns "break" to swallow a key or click while converting or loading.
    block_while_locked: Callable[..., str | None]
    # The pane adds its All / None buttons here, for the caller to disable
    # while selection is locked.
    buttons: list[ttk.Button] = field(default_factory=list)


def _search_row(
    pane: ttk.Frame,
    *,
    search_var: tk.StringVar,
    bind_search: Callable[[ttk.Entry], None],
    controls: SelectionControls,
    what: str,
) -> tuple[ttk.Entry, ttk.Button, ttk.Button]:
    """Search box with Select all / Select none buttons on its right."""
    row = ttk.Frame(pane)
    row.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, 4))
    row.columnconfigure(0, weight=1)
    search_entry = ttk.Entry(row, textvariable=search_var)
    search_entry.grid(row=0, column=0, sticky="ew")
    bind_search(search_entry)
    all_btn = ttk.Button(
        row, text="All", width=5, command=controls.on_select_all
    )
    all_btn.grid(row=0, column=1, padx=(4, 0))
    HoverTooltip(all_btn, f"Select all listed {what}")
    none_btn = ttk.Button(
        row, text="None", width=5, command=controls.on_select_none
    )
    none_btn.grid(row=0, column=2, padx=(4, 0))
    HoverTooltip(none_btn, f"Select no {what}")
    return search_entry, all_btn, none_btn


def _bind_tree_selection_keys(
    tree: ttk.Treeview,
    controls: SelectionControls,
) -> None:
    tree.bind(
        f"<{ACCEL_MODIFIER}-a>", lambda _e: controls.on_select_all(), add="+"
    )
    # The other keys the Treeview class uses to move or select; Up and Down
    # have their own handlers, which also stop while locked. Not <KeyPress>:
    # that would also swallow Tab and app-wide shortcuts.
    for key in _TREE_SELECTION_KEYS:
        tree.bind(key, controls.block_while_locked, add="+")


def build_playlist_pane(
    parent: ttk.Frame,
    *,
    search_var: tk.StringVar,
    bind_search: Callable[[ttk.Entry], None],
    on_select: Callable[..., None],
    on_button1: Callable[..., str | None],
    controls: SelectionControls,
) -> tuple[ttk.Frame, ttk.Entry, ttk.Treeview]:
    """Left browser: playlist search + tree. Returns (pane, search_entry, tree)."""
    left = ttk.Frame(parent)
    left.columnconfigure(0, weight=1)
    left.rowconfigure(1, weight=1)
    search_entry, *buttons = _search_row(
        left,
        search_var=search_var,
        bind_search=bind_search,
        controls=controls,
        what="playlists",
    )
    controls.buttons.extend(buttons)
    playlist_tree, scroll = tree_with_yscroll(
        left, show="tree", selectmode="extended", height=12
    )
    playlist_tree.grid(row=1, column=0, sticky="nsew")
    scroll.grid(row=1, column=1, sticky="ns")
    playlist_tree.bind("<<TreeviewSelect>>", on_select, add="+")
    playlist_tree.bind("<Button-1>", on_button1, add="+")
    _bind_tree_selection_keys(playlist_tree, controls)
    return left, search_entry, playlist_tree


def build_tracklist_pane(
    parent: ttk.Frame,
    *,
    search_var: tk.StringVar,
    bind_search: Callable[[ttk.Entry], None],
    on_select: Callable[..., None],
    on_button1: Callable[..., str | None],
    on_group_open: Callable[..., None],
    on_sort: Callable[[str], None],
    header_selected_tag: str,
    header_selected_bg: str,
    header_selected_fg: str,
    controls: SelectionControls,
    hint_var: tk.StringVar,
) -> tuple[ttk.Frame, ttk.Entry, ttk.Treeview, ttk.Label]:
    """Right browser: track search + tree.

    Returns (pane, search_entry, tree, hint); the caller places *hint* over
    the tree while it has no rows.
    """
    right = ttk.Frame(parent)
    right.columnconfigure(0, weight=1)
    right.rowconfigure(1, weight=1)
    search_entry, *buttons = _search_row(
        right,
        search_var=search_var,
        bind_search=bind_search,
        controls=controls,
        what="tracks",
    )
    controls.buttons.extend(buttons)
    tracklist_tree, track_scroll = tree_with_yscroll(
        right,
        columns=TRACKLIST_VALUE_COLUMNS,
        show="headings",
        selectmode="extended",
        height=12,
    )
    # Nested leaves still indent under the first value column; zero that out so
    # the ! / # columns stay narrow (groups still open/close via twisty).
    style = ttk.Style(tracklist_tree)
    style.configure("Tracklist.Treeview", indent=0)
    tracklist_tree.configure(style="Tracklist.Treeview")
    tracklist_tree.column("#0", width=0, stretch=False, minwidth=0)
    tracklist_tree.heading(
        "missing",
        text="!",
        anchor="center",
        command=lambda: on_sort("missing"),
    )
    tracklist_tree.heading(
        "index",
        text="#",
        anchor="center",
        command=lambda: on_sort("index"),
    )
    tracklist_tree.heading("twisty", text="", anchor="center")
    tracklist_tree.heading(
        "track",
        text="Track",
        anchor="w",
        command=lambda: on_sort("track"),
    )
    tracklist_tree.heading(
        "format",
        text="Format",
        anchor="w",
        command=lambda: on_sort("format"),
    )
    tracklist_tree.heading(
        "bit_depth",
        text="Bit depth",
        anchor="w",
        command=lambda: on_sort("bit_depth"),
    )
    tracklist_tree.heading(
        "sample_rate",
        text="Sample rate",
        anchor="w",
        command=lambda: on_sort("sample_rate"),
    )
    tracklist_tree.heading(
        "rating",
        text="Rating",
        anchor="w",
        command=lambda: on_sort("rating"),
    )
    # show=headings hides the native #0 expander; the twisty value column
    # after # is the only expand/collapse control.
    tracklist_tree.column(
        "missing", width=28, stretch=False, anchor="center", minwidth=28
    )
    tracklist_tree.column(
        "index", width=48, stretch=False, anchor="center", minwidth=48
    )
    tracklist_tree.column(
        "twisty", width=22, stretch=False, anchor="center", minwidth=22
    )
    tracklist_tree.column("track", stretch=True, minwidth=120)
    tracklist_tree.column("format", width=70, stretch=False, anchor="center")
    tracklist_tree.column("bit_depth", width=90, stretch=False, anchor="center")
    tracklist_tree.column("sample_rate", width=90, stretch=False, anchor="center")
    tracklist_tree.column("rating", width=90, stretch=False, anchor="w")
    tracklist_tree.configure(
        displaycolumns=tracklist_display_columns(show_missing=False)
    )
    tracklist_tree.tag_configure(
        header_selected_tag,
        background=header_selected_bg,
        foreground=header_selected_fg,
    )
    tracklist_tree.grid(row=1, column=0, sticky="nsew")
    track_scroll.grid(row=1, column=1, sticky="ns")
    tracklist_tree.bind("<<TreeviewSelect>>", on_select, add="+")
    tracklist_tree.bind("<Button-1>", on_button1, add="+")
    tracklist_tree.bind("<<TreeviewOpen>>", on_group_open, add="+")
    tracklist_tree.bind("<<TreeviewClose>>", on_group_open, add="+")
    _bind_tree_selection_keys(tracklist_tree, controls)
    # Same background as the empty tree it sits on (a system colour on macOS,
    # so it follows light and dark mode).
    tree_bg = style.lookup("Treeview", "fieldbackground") or style.lookup(
        "Treeview", "background"
    )
    hint_style = "TracklistHint.TLabel"
    style.configure(hint_style, foreground=PLACEHOLDER_FOREGROUND)
    if tree_bg:
        style.configure(hint_style, background=tree_bg)
    hint = ttk.Label(
        right,
        textvariable=hint_var,
        justify=tk.LEFT,
        style=hint_style,
        wraplength=420,
    )
    return right, search_entry, tracklist_tree, hint


def build_format_quality_controls(
    frm: ttk.Frame,
    *,
    pad: dict[str, Any],
    format_var: tk.StringVar,
    bit_depth_var: tk.StringVar,
    sample_rate_var: tk.StringVar,
    bit_depth_labels: dict[str, str],
    sample_rate_labels: dict[str, str],
    bit_depth_tooltip: str,
    sample_rate_tooltip: str,
    on_persist: Callable[[], None],
    on_bit_depth: Callable[..., None],
    on_sample_rate: Callable[..., None],
) -> tuple[ttk.Radiobutton, ttk.Radiobutton, ttk.Combobox, ttk.Combobox]:
    """Format radios + max-quality comboboxes on rows 5–6."""
    ttk.Label(frm, text="Format").grid(row=5, column=0, sticky="w", **pad)
    format_opts = ttk.Frame(frm)
    format_opts.grid(row=5, column=1, sticky="w", **pad)
    format_wav_radio = ttk.Radiobutton(
        format_opts,
        text="WAV",
        variable=format_var,
        value="wav",
        command=on_persist,
    )
    format_wav_radio.pack(side=tk.LEFT)
    format_aiff_radio = ttk.Radiobutton(
        format_opts,
        text="AIFF",
        variable=format_var,
        value="aiff",
        command=on_persist,
    )
    format_aiff_radio.pack(side=tk.LEFT, padx=(8, 0))

    ttk.Label(frm, text="Max. quality").grid(row=6, column=0, sticky="w", **pad)
    quality = ttk.Frame(frm)
    quality.grid(row=6, column=1, sticky="w", **pad)
    bit_depth_combo = ttk.Combobox(
        quality,
        values=list(bit_depth_labels.values()),
        state="readonly",
        width=8,
    )
    bit_depth_combo.set(bit_depth_labels.get(bit_depth_var.get(), "24-bit"))
    bit_depth_combo.pack(side=tk.LEFT)
    bit_depth_combo.bind("<<ComboboxSelected>>", on_bit_depth, add="+")
    HoverTooltip(bit_depth_combo, bit_depth_tooltip)
    sample_rate_combo = ttk.Combobox(
        quality,
        values=list(sample_rate_labels.values()),
        state="readonly",
        width=9,
    )
    sample_rate_combo.set(sample_rate_labels.get(sample_rate_var.get(), "48 kHz"))
    sample_rate_combo.pack(side=tk.LEFT, padx=(8, 0))
    sample_rate_combo.bind("<<ComboboxSelected>>", on_sample_rate, add="+")
    HoverTooltip(sample_rate_combo, sample_rate_tooltip)
    ttk.Label(
        quality, text=QUALITY_HELPER_TEXT, foreground=PLACEHOLDER_FOREGROUND
    ).pack(side=tk.LEFT, padx=(12, 0))
    return format_wav_radio, format_aiff_radio, bit_depth_combo, sample_rate_combo


def build_progress_convert_row(
    frm: ttk.Frame,
    *,
    pad: dict[str, Any],
    on_convert: Callable[[], None],
    on_cancel: Callable[[], None],
    reason_var: tk.StringVar,
) -> tuple[ttk.Progressbar, ttk.Button, ttk.Button, ttk.Label]:
    """Progress bar + Convert/Cancel buttons on row 7.

    The returned label shares the progress bar's cell: the caller shows it in
    place of the idle bar to say why Convert is disabled.
    """
    progress = ttk.Progressbar(frm, mode="determinate", maximum=100)
    progress.grid(row=7, column=0, columnspan=2, sticky="ew", **pad)
    progress["value"] = 0
    reason = ttk.Label(
        frm,
        textvariable=reason_var,
        foreground=PLACEHOLDER_FOREGROUND,
        anchor="e",
        justify=tk.RIGHT,
    )
    reason.grid(row=7, column=0, columnspan=2, sticky="ew", **pad)
    reason.grid_remove()
    bind_wraplength(reason, frm, inset=140)
    convert_btn = ttk.Button(
        frm,
        text="Convert",
        width=ACTION_BUTTON_WIDTH,
        command=on_convert,
    )
    convert_btn.grid(row=7, column=2, sticky="e", **pad)
    cancel_btn = ttk.Button(
        frm,
        text="Cancel",
        width=ACTION_BUTTON_WIDTH,
        command=on_cancel,
        state=tk.DISABLED,
    )
    cancel_btn.grid(row=7, column=2, sticky="e", **pad)
    cancel_btn.grid_remove()
    return progress, convert_btn, cancel_btn, reason


def build_status_row(
    frm: ttk.Frame,
    *,
    pad: dict[str, Any],
    status_var: tk.StringVar,
    scan_status_var: tk.StringVar,
) -> ttk.Frame:
    """Bottom status line with wraplength binding."""
    status_row = ttk.Frame(frm)
    status_row.grid(row=8, column=0, columnspan=3, sticky="ew", **pad)
    status_row.columnconfigure(0, weight=1)
    status_label = ttk.Label(status_row, textvariable=status_var)
    status_label.pack(side=tk.LEFT, fill=tk.X, expand=True)
    bind_wraplength(status_label, status_row, inset=12)
    ttk.Label(status_row, textvariable=scan_status_var).pack(
        side=tk.LEFT, padx=(12, 0)
    )
    return status_row
