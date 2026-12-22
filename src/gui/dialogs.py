"""Dialog widget builders for Simple Rekordbox Converter.

Callers keep thin ConverterApp._show_* methods so patch.object seams stay valid.
Pass open_in_finder / other namespace-bound callables from gui.runtime (via app mixins).
"""

from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from collections.abc import Callable
from pathlib import Path
from tkinter import ttk
from typing import Any

from convert.models import FinishResultGroup
from usage_guide import Guide
from gui.layout import (
    ACTION_BUTTON_WIDTH,
    bind_wraplength,
    error_foreground,
    listbox_with_yscroll,
    make_default_button,
    make_dialog,
    message_view,
    place_dialog_over_parent,
    tree_with_yscroll,
)

# Narrow enough for a 1024 px wide screen; the stretchy columns give way.
PREVIEW_MIN_WIDTH = 760
# Preview rows whose source cannot be converted.
PREVIEW_PROBLEM_TAG = "problem"
PREVIEW_PROBLEM_ACTIONS = frozenset({"missing_source", "unreadable_source"})
# Done table: rows that need a look, and the groups opened to show them.
DONE_PROBLEM_TAG = "problem"
DONE_PROBLEM_STATUSES = frozenset({"Failed", "Missing", "Conflict", "State changed"})
DONE_COPY_PATH_LABEL = "Copy Import XML path"
DONE_STEPS_WIDTH = 440
DONE_STEPS_MAX_HEIGHT = 170
_DONE_TRACK_COL_MIN = 520
_DONE_STATUS_COL_W = 120
_DONE_DETAIL_COL_W = 200
# Frame padding, fixed columns, and vertical scrollbar (see show_done_dialog table).
_DONE_DIALOG_CHROME_W = 32 + _DONE_STATUS_COL_W + _DONE_DETAIL_COL_W + 20


def _treeview_font(tree: ttk.Treeview) -> tkfont.Font:
    spec = ttk.Style(tree).lookup("Treeview", "font") or "TkDefaultFont"
    try:
        return tkfont.Font(font=spec)
    except tk.TclError:
        return tkfont.nametofont("TkDefaultFont")


def show_xml_choice_dialog(
    parent: tk.Tk,
    paths: list[Path],
    *,
    on_open: Callable[[Path], None],
) -> None:
    """Modal list of Rekordbox XML paths; calls *on_open* with the chosen path."""
    dlg, frm = make_dialog(
        parent, "Choose Rekordbox XML", grab=True, resizable=True
    )
    frm.rowconfigure(1, weight=1)

    intro = ttk.Label(
        frm,
        text="Several Rekordbox XML files were found. Choose one to load:",
    )
    intro.grid(row=0, column=0, sticky="w", pady=(0, 8))
    bind_wraplength(intro, frm, inset=32)

    list_frame = ttk.Frame(frm)
    list_frame.grid(row=1, column=0, sticky="nsew")
    list_frame.columnconfigure(0, weight=1)
    list_frame.rowconfigure(0, weight=1)
    listbox, scroll = listbox_with_yscroll(
        list_frame, height=min(8, max(3, len(paths))), width=72
    )
    listbox.grid(row=0, column=0, sticky="nsew")
    scroll.grid(row=0, column=1, sticky="ns")
    for path in paths:
        listbox.insert(tk.END, str(path))
    listbox.selection_set(0)

    btns = ttk.Frame(frm)
    btns.grid(row=2, column=0, sticky="e", pady=(12, 0))

    def close() -> None:
        dlg.destroy()

    def open_selected() -> None:
        selection = listbox.curselection()
        if not selection:
            return
        on_open(paths[int(selection[0])])
        close()

    ttk.Button(btns, text="Cancel", command=close).pack(side=tk.LEFT, padx=(0, 8))
    ttk.Button(btns, text="Open", command=open_selected).pack(side=tk.LEFT)
    listbox.bind("<Double-Button-1>", lambda _e: open_selected())
    dlg.bind("<Return>", lambda _e: open_selected())
    dlg.bind("<Escape>", lambda _e: close())
    dlg.protocol("WM_DELETE_WINDOW", close)
    place_dialog_over_parent(dlg, parent)
    dlg.wait_window()


def render_guide(parent: tk.Misc, guide: Guide | str, *, height: int) -> tk.Text:
    """A read-only, scrolling guide in the system font: a bold title and
    headings, numbered bold step titles, wrapped and indented step text.

    The caller grids the returned widget's master (a frame with a scrollbar).
    """
    holder = ttk.Frame(parent)
    holder.columnconfigure(0, weight=1)
    holder.rowconfigure(0, weight=1)
    base = tkfont.nametofont("TkTextFont")
    size = int(base.cget("size")) or 13
    family = base.cget("family")
    background = ttk.Style(parent).lookup("TFrame", "background") or None
    text = tk.Text(
        holder,
        wrap=tk.WORD,
        height=height,
        width=60,
        font=base,
        relief=tk.FLAT,
        borderwidth=0,
        highlightthickness=0,
        padx=4,
        pady=4,
        cursor="arrow",
    )
    if background:
        text.configure(background=background)
    scroll = ttk.Scrollbar(holder, orient=tk.VERTICAL, command=text.yview)
    text.configure(yscrollcommand=scroll.set)
    text.grid(row=0, column=0, sticky="nsew")
    scroll.grid(row=0, column=1, sticky="ns")
    # Step text lines up under the step title, past its "1. ".
    indent = tkfont.Font(family=family, size=size, weight="bold").measure("0. ")
    text.tag_configure(
        "title", font=(family, size + 4, "bold"), spacing3=8
    )
    text.tag_configure("intro", spacing3=6)
    text.tag_configure(
        "heading", font=(family, size + 1, "bold"), spacing1=12, spacing3=4
    )
    text.tag_configure(
        "step", font=(family, size, "bold"), spacing1=6, lmargin2=indent
    )
    text.tag_configure("body", lmargin1=indent, lmargin2=indent, spacing3=2)
    text.tag_configure("paragraph", spacing1=6)
    text.tag_configure("footer", spacing1=12)
    if isinstance(guide, str):
        text.insert(tk.END, guide.strip(), "paragraph")
    else:
        text.insert(tk.END, guide.title + "\n", "title")
        text.insert(tk.END, guide.intro + "\n", "intro")
        for section in guide.sections:
            if section.heading:
                text.insert(tk.END, section.heading + "\n", "heading")
            number = 0
            for step in section.steps:
                if step.title:
                    if section.numbered:
                        number += 1
                        mark = f"{number}. "
                    else:
                        mark = "• "
                    text.insert(tk.END, mark + step.title + "\n", "step")
                    if step.body:
                        text.insert(tk.END, step.body + "\n", "body")
                elif step.body:
                    text.insert(tk.END, step.body + "\n", "paragraph")
        if guide.footer:
            text.insert(tk.END, guide.footer, "footer")
    text.configure(state=tk.DISABLED)
    return text


def show_usage_guide_dialog(
    parent: tk.Tk,
    guide_text: Guide | str,
    *,
    existing: tk.Toplevel | None,
    on_closed: Callable[[], None],
) -> tk.Toplevel:
    """Non-modal usage guide; returns the dialog window."""
    if existing is not None and existing.winfo_exists():
        existing.lift()
        existing.focus_force()
        return existing

    dlg, frm = make_dialog(
        parent, "How to use", resizable=True, padding=12, grab=False
    )
    dlg.geometry("640x600")
    dlg.minsize(480, 360)
    frm.rowconfigure(0, weight=1)

    text = render_guide(frm, guide_text, height=28)
    text.master.grid(row=0, column=0, sticky="nsew")

    def close() -> None:
        on_closed()
        dlg.destroy()

    btns = ttk.Frame(frm)
    btns.grid(row=1, column=0, sticky="e", pady=(12, 0))
    ttk.Button(btns, text="Close", command=close).pack(side=tk.RIGHT)
    dlg.bind("<Escape>", lambda _e: close())
    dlg.protocol("WM_DELETE_WINDOW", close)
    place_dialog_over_parent(dlg, parent)
    dlg.focus_force()
    return dlg


def show_conversion_preview_dialog(
    parent: tk.Tk,
    *,
    summary: str,
    items: list[Any],
    action_labels: dict[str, str],
    bit_depth_labels: dict[str, str],
    sample_rate_labels: dict[str, str],
    info_message: str | None,
    block_message: str | None,
    on_back: Callable[[], None],
    on_convert: Callable[[], None],
    place_over: Callable[[tk.Toplevel], None],
    conflicts: list[int] | None = None,
    on_resolve: Callable[
        [list[int], str], tuple[list[Any], str | None, str | None]
    ]
    | None = None,
    summarize: Callable[[], str] | None = None,
) -> tk.Toplevel:
    """Conversion preview table; caller owns Back/Convert semantics.

    *conflicts* are the rows whose file was changed outside this app.
    *on_resolve* applies "keep" or "overwrite" to rows and returns the updated
    items, info message and block message; *summarize* then rewords the
    summary line. Missing and unreadable rows are marked with "⚠" and the
    error colour.
    """
    from convert.preview import format_preview_row

    dlg = tk.Toplevel(parent)
    dlg.title("Conversion preview")
    dlg.geometry("1280x540")
    dlg.minsize(PREVIEW_MIN_WIDTH, 420)
    dlg.resizable(True, True)
    dlg.transient(parent)

    frm = ttk.Frame(dlg, padding=16)
    frm.grid(row=0, column=0, sticky="nsew")
    dlg.columnconfigure(0, weight=1)
    dlg.rowconfigure(0, weight=1)
    frm.columnconfigure(0, weight=1)
    frm.rowconfigure(1, weight=1)

    summary_label = ttk.Label(frm, text=summary)
    summary_label.grid(row=0, column=0, sticky="w", pady=(0, 8))
    bind_wraplength(summary_label, frm, inset=32)

    table_frame = ttk.Frame(frm)
    table_frame.grid(row=1, column=0, sticky="nsew")
    table_frame.columnconfigure(0, weight=1)
    table_frame.rowconfigure(0, weight=1)

    columns = ("format", "action", "reason", "quality", "size")
    table, yscroll = tree_with_yscroll(
        table_frame,
        columns=columns,
        show="tree headings",
        selectmode="extended",
        height=18,
    )
    table.heading("#0", text="Input file", anchor="w")
    table.heading("format", text="Format", anchor="w")
    table.heading("action", text="Action", anchor="w")
    table.heading("reason", text="Reason", anchor="w")
    table.heading("quality", text="Quality", anchor="w")
    table.heading("size", text="Size", anchor="e")
    table.column("#0", width=380, stretch=True, minwidth=160)
    table.column("format", width=60, stretch=False, anchor="w")
    table.column("action", width=140, stretch=False, anchor="w")
    table.column("reason", width=380, stretch=True, minwidth=120, anchor="w")
    table.column("quality", width=130, stretch=False, anchor="w")
    table.column("size", width=100, stretch=False, minwidth=80, anchor="e")
    table.grid(row=0, column=0, sticky="nsew")
    yscroll.grid(row=0, column=1, sticky="ns")

    table.tag_configure(PREVIEW_PROBLEM_TAG, foreground=error_foreground(frm))

    def row_values(item: Any) -> tuple[str, tuple[str, ...]]:
        row = format_preview_row(item)
        text = row.source_display
        if item.action in PREVIEW_PROBLEM_ACTIONS:
            text = f"⚠ {text}"
        return text, (
            row.output_format,
            row.action_label,
            row.reason,
            row.quality,
            row.size_display,
        )

    for index, item in enumerate(items):
        text, values = row_values(item)
        tags = (PREVIEW_PROBLEM_TAG,) if item.action in PREVIEW_PROBLEM_ACTIONS else ()
        table.insert(
            "", tk.END, iid=str(index), text=text, values=values, tags=tags
        )

    info_label = ttk.Label(frm)
    bind_wraplength(info_label, frm, inset=32)
    issue_label = ttk.Label(frm, foreground=error_foreground(frm))
    bind_wraplength(issue_label, frm, inset=32)

    btns = ttk.Frame(frm)
    btns.grid(row=5, column=0, sticky="ew", pady=(12, 0))
    btns.columnconfigure(0, weight=1)

    ttk.Button(
        btns, text="Back", command=on_back, width=ACTION_BUTTON_WIDTH
    ).grid(row=0, column=0, sticky="w")
    convert_btn = ttk.Button(
        btns, text="Convert", command=on_convert, width=ACTION_BUTTON_WIDTH
    )
    convert_btn.grid(row=0, column=1, sticky="e")

    def show_messages(info: str | None, block: str | None) -> None:
        for label, message, row in ((info_label, info, 3), (issue_label, block, 4)):
            if message:
                label.configure(text=message)
                label.grid(row=row, column=0, sticky="w", pady=(8, 0))
            else:
                label.grid_remove()
        convert_btn.configure(state=tk.DISABLED if block else tk.NORMAL)

    show_messages(info_message, block_message)

    if conflicts and on_resolve is not None:
        conflict_rows = {str(index) for index in conflicts}
        bar = ttk.Frame(frm)
        bar.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        bar.columnconfigure(0, weight=1)
        count = len(conflicts)
        ttk.Label(
            bar,
            text=(
                f"{count} converted file{'' if count == 1 else 's'} changed outside "
                "this app. For the selected rows:"
            ),
        ).grid(row=0, column=0, sticky="w")

        def choose(choice: str) -> None:
            picked = [int(i) for i in table.selection() if i in conflict_rows]
            updated, info, block = on_resolve(picked, choice)
            for index in picked:
                text, values = row_values(updated[index])
                table.item(str(index), text=text, values=values)
            show_messages(info, block)
            if summarize is not None:
                summary_label.configure(text=summarize())

        choice_btns = [
            ttk.Button(bar, text=text, command=lambda c=choice: choose(c))
            for text, choice in (("Keep my file", "keep"), ("Overwrite", "overwrite"))
        ]
        for column, button in enumerate(choice_btns, 1):
            button.grid(row=0, column=column, padx=(8, 0))

        def sync_choices(_event: object = None) -> None:
            usable = any(i in conflict_rows for i in table.selection())
            for button in choice_btns:
                button.configure(state=tk.NORMAL if usable else tk.DISABLED)

        table.bind("<<TreeviewSelect>>", sync_choices, add="+")
        table.selection_set([str(index) for index in conflicts])
        table.see(str(conflicts[0]))
        sync_choices()
    dlg.protocol("WM_DELETE_WINDOW", on_back)
    dlg.bind("<Escape>", lambda _e: on_back())
    place_over(dlg)
    return dlg


def show_edit_confirm_dialog(
    parent: tk.Tk,
    *,
    title: str,
    summary: str,
    rows: list[Any],
    confirm_label: str,
    destructive: bool,
    place_over: Callable[[tk.Toplevel], None],
) -> bool:
    """Preview table of edit actions; Back cancels, confirm returns True.

    With *destructive*, Back has the focus and Return goes back.
    """
    result = False
    dlg = tk.Toplevel(parent)
    dlg.title(title)
    dlg.geometry("760x480")
    dlg.minsize(640, 360)
    dlg.resizable(True, True)
    dlg.transient(parent)
    dlg.grab_set()

    frm = ttk.Frame(dlg, padding=16)
    frm.grid(row=0, column=0, sticky="nsew")
    dlg.columnconfigure(0, weight=1)
    dlg.rowconfigure(0, weight=1)
    frm.columnconfigure(0, weight=1)
    frm.rowconfigure(1, weight=1)

    summary_label = ttk.Label(frm, text=summary)
    summary_label.grid(row=0, column=0, sticky="w", pady=(0, 8))
    bind_wraplength(summary_label, frm, inset=32)

    table_frame = ttk.Frame(frm)
    table_frame.grid(row=1, column=0, sticky="nsew")
    table_frame.columnconfigure(0, weight=1)
    table_frame.rowconfigure(0, weight=1)

    table, yscroll = tree_with_yscroll(
        table_frame,
        columns=("action", "playlist"),
        show="tree headings",
        selectmode="browse",
        height=14,
    )
    table.heading("#0", text="Track", anchor="w")
    table.heading("action", text="Action", anchor="w")
    table.heading("playlist", text="Playlist", anchor="w")
    table.column("#0", width=320, stretch=True, minwidth=140)
    table.column("action", width=180, stretch=False, anchor="w")
    table.column("playlist", width=200, stretch=True, minwidth=120)
    table.grid(row=0, column=0, sticky="nsew")
    yscroll.grid(row=0, column=1, sticky="ns")

    for row in rows:
        table.insert(
            "",
            tk.END,
            text=row.track,
            values=(row.action, row.playlist),
        )

    btns = ttk.Frame(frm)
    btns.grid(row=2, column=0, sticky="ew", pady=(12, 0))
    btns.columnconfigure(0, weight=1)

    def on_back() -> None:
        nonlocal result
        result = False
        dlg.destroy()

    def on_confirm() -> None:
        nonlocal result
        result = True
        dlg.destroy()

    back_btn = ttk.Button(
        btns, text="Back", command=on_back, width=ACTION_BUTTON_WIDTH
    )
    back_btn.grid(row=0, column=0, sticky="w")
    confirm_btn = ttk.Button(
        btns, text=confirm_label, command=on_confirm, width=ACTION_BUTTON_WIDTH
    )
    confirm_btn.grid(row=0, column=1, sticky="e")
    make_default_button(dlg, back_btn if destructive else confirm_btn)
    dlg.protocol("WM_DELETE_WINDOW", on_back)
    dlg.bind("<Escape>", lambda _e: on_back())
    place_over(dlg)
    dlg.wait_window()
    return result


def show_list_dialog(
    parent: tk.Tk,
    title: str,
    intro: str,
    lines: list[str],
    *,
    summary: str | None = None,
    wait: bool = True,
    place_over: Callable[[tk.Toplevel], None],
) -> None:
    """Scrollable list dialog (errors / missing tracks)."""
    dlg, frm = make_dialog(parent, title, grab=True, resizable=True)
    frm.rowconfigure(2 if summary else 1, weight=1)

    row = 0
    if summary:
        summary_label = ttk.Label(frm, text=summary, justify=tk.LEFT)
        summary_label.grid(row=row, column=0, sticky="w", pady=(0, 8))
        bind_wraplength(summary_label, frm, inset=32)
        row += 1

    intro_label = ttk.Label(frm, text=intro)
    intro_label.grid(row=row, column=0, sticky="w", pady=(0, 8))
    bind_wraplength(intro_label, frm, inset=32)
    row += 1

    list_frame = ttk.Frame(frm)
    list_frame.grid(row=row, column=0, sticky="nsew")
    list_frame.columnconfigure(0, weight=1)
    list_frame.rowconfigure(0, weight=1)
    listbox, scroll = listbox_with_yscroll(
        list_frame, height=min(12, max(4, len(lines))), width=72
    )
    listbox.grid(row=0, column=0, sticky="nsew")
    scroll.grid(row=0, column=1, sticky="ns")
    for line in lines:
        listbox.insert(tk.END, line)

    btns = ttk.Frame(frm)
    btns.grid(row=row + 1, column=0, sticky="e", pady=(12, 0))

    def close() -> None:
        dlg.destroy()

    ttk.Button(btns, text="OK", command=close).pack(side=tk.RIGHT)
    dlg.bind("<Return>", lambda _e: close())
    dlg.bind("<Escape>", lambda _e: close())
    dlg.protocol("WM_DELETE_WINDOW", close)
    place_over(dlg)
    if wait:
        dlg.wait_window()


def _centered_message_shell(
    parent: tk.Tk, title: str, message: str
) -> tuple[tk.Toplevel, ttk.Frame]:
    dlg, frm = make_dialog(parent, title, grab=True, resizable=False)
    message_view(frm, message).grid(row=0, column=0, sticky="w")
    btns = ttk.Frame(frm)
    btns.grid(row=1, column=0, sticky="e", pady=(16, 0))
    return dlg, btns


def show_centered_message(parent: tk.Tk, title: str, message: str) -> None:
    """Centered OK dialog (replaces macOS system alerts)."""
    dlg, btns = _centered_message_shell(parent, title, message)

    def close() -> None:
        dlg.destroy()

    ttk.Button(btns, text="OK", command=close).pack(side=tk.RIGHT)
    dlg.bind("<Return>", lambda _e: close())
    dlg.bind("<Escape>", lambda _e: close())
    dlg.protocol("WM_DELETE_WINDOW", close)
    place_dialog_over_parent(dlg, parent)
    dlg.wait_window()


def ask_centered_yesno(parent: tk.Tk, title: str, message: str) -> bool:
    """Centered Yes/No question before something is lost: No is the default,
    so Return never confirms."""
    result = False
    dlg, btns = _centered_message_shell(parent, title, message)

    def on_no() -> None:
        nonlocal result
        result = False
        dlg.destroy()

    def on_yes() -> None:
        nonlocal result
        result = True
        dlg.destroy()

    ttk.Button(btns, text="Yes", command=on_yes).pack(side=tk.LEFT, padx=(0, 8))
    no_btn = ttk.Button(btns, text="No", command=on_no)
    no_btn.pack(side=tk.LEFT)
    make_default_button(dlg, no_btn)
    dlg.bind("<Escape>", lambda _e: on_no())
    dlg.protocol("WM_DELETE_WINDOW", on_no)
    place_dialog_over_parent(dlg, parent)
    dlg.wait_window()
    return result


def show_done_dialog(
    parent: tk.Tk,
    message: str,
    *,
    output_folder: Path | None,
    reveal: Callable[[Path], None],
    on_open_guide: Callable[[], None],
    place_over: Callable[[tk.Toplevel], None],
    title: str = "Done",
    result_rows: list[Any] | None = None,
    result_groups: list[Any] | None = None,
    guidance: str | None = None,
    on_copy_import_path: Callable[[], object] | None = None,
) -> None:
    """Finish report with optional track-status table, or a scrollable line list.

    With a table, the Rekordbox import steps (*guidance*) come first, beside a
    "Copy Import XML path" button; playlist groups with a failed, missing or
    conflicting track open, the others stay collapsed.
    """
    dlg, frm = make_dialog(parent, title, grab=True, resizable=True)
    dlg.minsize(640, 420)
    frm.columnconfigure(0, weight=1)

    row = 0
    groups = result_groups
    if groups is None and result_rows:
        groups = [FinishResultGroup(header="", rows=list(result_rows))]

    if groups and guidance:
        steps = ttk.Frame(frm)
        steps.grid(row=row, column=0, sticky="ew", pady=(0, 12))
        steps.columnconfigure(0, weight=1)
        # Fits beside the button, above table and buttons, at the minimum size.
        message_view(
            steps, guidance, wrap=DONE_STEPS_WIDTH, max_height=DONE_STEPS_MAX_HEIGHT
        ).grid(row=0, column=0, sticky="nw")
        if on_copy_import_path is not None:
            copy_btn = ttk.Button(steps, text=DONE_COPY_PATH_LABEL)

            def copy_path() -> None:
                on_copy_import_path()
                copy_btn.configure(text="Copied ✓")
                copy_btn.after(
                    1500,
                    lambda: copy_btn.winfo_exists()
                    and copy_btn.configure(text=DONE_COPY_PATH_LABEL),
                )

            copy_btn.configure(command=copy_path)
            copy_btn.grid(row=0, column=1, sticky="ne", padx=(12, 0))
        row += 1

    if groups:
        header_texts = [group.header for group in groups if group.header]
        frm.rowconfigure(row, weight=1)
        table_frame = ttk.Frame(frm)
        table_frame.grid(row=row, column=0, sticky="nsew")
        table_frame.columnconfigure(0, weight=1)
        table_frame.rowconfigure(0, weight=1)
        leaf_count = sum(len(g.rows) for g in groups)
        table, yscroll = tree_with_yscroll(
            table_frame,
            columns=("status", "detail"),
            show="tree headings",
            selectmode="browse",
            height=min(16, max(6, leaf_count + len(groups))),
        )
        table.heading("#0", text="Track", anchor="w")
        table.heading("status", text="Status", anchor="w")
        table.heading("detail", text="Detail", anchor="w")
        track_col_w = _DONE_TRACK_COL_MIN
        if header_texts:
            font = _treeview_font(table)
            track_col_w = max(
                _DONE_TRACK_COL_MIN,
                max(font.measure(text) for text in header_texts) + 56,
            )
        dlg.geometry(f"{max(900, _DONE_DIALOG_CHROME_W + track_col_w)}x480")
        table.column("#0", width=track_col_w, stretch=True, minwidth=240)
        table.column(
            "status", width=_DONE_STATUS_COL_W, stretch=False, anchor="w", minwidth=100
        )
        table.column(
            "detail", width=_DONE_DETAIL_COL_W, stretch=True, minwidth=120
        )
        table.grid(row=0, column=0, sticky="nsew")
        yscroll.grid(row=0, column=1, sticky="ns")
        table.tag_configure(DONE_PROBLEM_TAG, foreground=error_foreground(frm))
        for group in groups:
            problem = any(item.status in DONE_PROBLEM_STATUSES for item in group.rows)
            if group.header:
                parent = table.insert(
                    "",
                    tk.END,
                    text=group.header,
                    values=("", ""),
                    open=problem,
                )
            else:
                parent = ""
            for item in group.rows:
                bad = item.status in DONE_PROBLEM_STATUSES
                table.insert(
                    parent,
                    tk.END,
                    text=f"⚠ {item.track}" if bad else item.track,
                    values=(item.status, item.detail),
                    tags=(DONE_PROBLEM_TAG,) if bad else (),
                )
        row += 1
    else:
        lines = message.splitlines() or [""]
        frm.rowconfigure(row, weight=1)
        list_frame = ttk.Frame(frm)
        list_frame.grid(row=row, column=0, sticky="nsew")
        list_frame.columnconfigure(0, weight=1)
        list_frame.rowconfigure(0, weight=1)
        listbox, scroll = listbox_with_yscroll(
            list_frame, height=min(12, max(4, len(lines))), width=72
        )
        listbox.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")
        for line in lines:
            listbox.insert(tk.END, line)
        row += 1

    btns = ttk.Frame(frm)
    btns.grid(row=row, column=0, sticky="e", pady=(16, 0))

    def close() -> None:
        dlg.destroy()

    def reveal_output() -> None:
        if output_folder is not None:
            reveal(output_folder)
        close()

    def open_guide() -> None:
        close()
        on_open_guide()

    if output_folder is not None:
        ttk.Button(
            btns, text="Reveal output folder", command=reveal_output
        ).pack(side=tk.LEFT, padx=(0, 8))
    ttk.Button(btns, text="Open usage guide", command=open_guide).pack(
        side=tk.LEFT, padx=(0, 8)
    )
    ttk.Button(btns, text="OK", command=close).pack(side=tk.LEFT)
    dlg.bind("<Return>", lambda _e: close())
    dlg.bind("<Escape>", lambda _e: close())
    dlg.protocol("WM_DELETE_WINDOW", close)
    place_over(dlg)
    dlg.wait_window()


def show_welcome_dialog(
    parent: tk.Tk,
    guide_text: Guide | str,
    *,
    on_result: Callable[[str, bool], None],
) -> None:
    """First-launch modal with short guide and analytics opt-in checkbox.

    Calls ``on_result(action, analytics_opt_in)`` where *action* is
    ``"continue"`` or ``"guide"`` before destroying the dialog. Dismissing it
    (Escape or the close button) never opts in.
    """
    dlg, frm = make_dialog(parent, "Welcome", grab=True, resizable=True, padding=12)
    dlg.geometry("560x520")
    dlg.minsize(420, 360)
    frm.rowconfigure(0, weight=1)

    text = render_guide(frm, guide_text, height=16)
    text.master.grid(row=0, column=0, sticky="nsew")

    opt_in = tk.BooleanVar(dlg, value=True)
    analytics = ttk.Frame(frm)
    analytics.grid(row=1, column=0, sticky="ew", pady=(12, 0))
    ttk.Checkbutton(
        analytics,
        text=(
            "Help improve Rekordbox Converter by sending anonymous "
            "usage statistics."
        ),
        variable=opt_in,
    ).pack(anchor="w")
    privacy = ttk.Label(
        analytics,
        text=(
            "No track titles, artists, paths, playlist names, XML, or "
            "accounts are collected. Events carry a random install id."
        ),
        justify=tk.LEFT,
    )
    privacy.pack(anchor="w", pady=(4, 0))
    bind_wraplength(privacy, frm, inset=32)

    btns = ttk.Frame(frm)
    btns.grid(row=2, column=0, sticky="e", pady=(12, 0))

    def finish(action: str) -> None:
        on_result(action, bool(opt_in.get()))
        dlg.destroy()

    ttk.Button(
        btns, text="Open full guide…", command=lambda: finish("guide")
    ).pack(side=tk.LEFT, padx=(0, 8))
    ttk.Button(
        btns, text="Continue", command=lambda: finish("continue")
    ).pack(side=tk.LEFT)

    def on_close() -> None:
        opt_in.set(False)
        finish("continue")

    dlg.bind("<Return>", lambda _e: finish("continue"))
    dlg.bind("<Escape>", lambda _e: on_close())
    dlg.protocol("WM_DELETE_WINDOW", on_close)
    place_dialog_over_parent(dlg, parent)
    dlg.lift()
    dlg.focus_force()
    dlg.wait_window()


def show_update_available_dialog(
    parent: tk.Tk,
    *,
    current_version: str,
    latest_version: str,
    release_notes: str,
    html_url: str,
    open_url: Callable[[str], None],
    place_over: Callable[[tk.Toplevel], None],
) -> None:
    """Update-available modal with Later / View release."""
    dlg, frm = make_dialog(
        parent, "Update available", grab=True, resizable=False
    )

    message = (
        f"A new version is available.\n\n"
        f"Current version: {current_version}\n"
        f"Latest version: {latest_version}"
    )
    if release_notes:
        message += f"\n\n{release_notes}"
    message_view(frm, message).grid(row=0, column=0, columnspan=2, sticky="w")

    btns = ttk.Frame(frm)
    btns.grid(row=1, column=0, columnspan=2, sticky="e", pady=(16, 0))

    def close() -> None:
        dlg.destroy()

    def view_release() -> None:
        open_url(html_url)
        close()

    ttk.Button(btns, text="Later", command=close).pack(side=tk.LEFT, padx=(0, 8))
    ttk.Button(btns, text="View release", command=view_release).pack(side=tk.LEFT)
    dlg.bind("<Escape>", lambda _e: close())
    dlg.protocol("WM_DELETE_WINDOW", close)
    place_over(dlg)
    dlg.wait_window()
