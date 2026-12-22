"""Shared Tk layout helpers for Simple Rekordbox Converter."""

from __future__ import annotations

from collections.abc import Callable
import subprocess
import sys
import tkinter as tk
from tkinter import ttk

ACTION_BUTTON_WIDTH = 9
# Error text on a light and on a dark window background.
ERROR_FOREGROUND_LIGHT = "#a40000"
ERROR_FOREGROUND_DARK = "#ff6b6b"


def error_foreground(widget: tk.Misc) -> str:
    """A red that reads well on the window background (light or dark mode)."""
    try:
        background = ttk.Style(widget).lookup("TFrame", "background") or str(
            widget.winfo_toplevel().cget("background")
        )
        red, green, blue = widget.winfo_rgb(background)
    except tk.TclError:
        return ERROR_FOREGROUND_LIGHT
    # Relative luminance on the 16-bit channels Tk returns.
    luminance = (0.2126 * red + 0.7152 * green + 0.0722 * blue) / 65535
    return ERROR_FOREGROUND_DARK if luminance < 0.5 else ERROR_FOREGROUND_LIGHT


def fit_window_geometry(
    width: int,
    height: int,
    left: int,
    top: int,
    right: int,
    bottom: int,
) -> str:
    """Return WxH+X+Y centered and fully inside the given display rect."""
    avail_w = max(1, right - left)
    avail_h = max(1, bottom - top)
    w = min(width, avail_w)
    h = min(height, avail_h)
    x = left + (avail_w - w) // 2
    y = top + (avail_h - h) // 2
    return f"{w}x{h}+{x}+{y}"


def restored_window_geometry(
    window: tuple[int, int, int, int], bounds: tuple[int, int, int, int]
) -> str:
    """Saved width, height, x and y, made to fit the display (left, top, right,
    bottom); a window whose middle lies outside that display is centred on it."""
    width, height, x, y = window
    left, top, right, bottom = bounds
    if not (left <= x + width // 2 < right and top <= y + height // 2 < bottom):
        return fit_window_geometry(width, height, *bounds)
    width, height = min(width, right - left), min(height, bottom - top)
    x = max(left, min(x, right - width))
    y = max(top, min(y, bottom - height))
    return f"{width}x{height}+{x}+{y}"


def center_over_window_geometry(
    parent_x: int,
    parent_y: int,
    parent_w: int,
    parent_h: int,
    child_w: int,
    child_h: int,
) -> str:
    """Return +X+Y that centers a child window over its parent."""
    x = parent_x + (parent_w - child_w) // 2
    y = parent_y + (parent_h - child_h) // 2
    return f"+{x}+{y}"


# Space kept free around a dialog that would not fit on the screen (menu bar,
# Dock, window title bar).
SCREEN_MARGIN = 40


def clamp_dialog_rect(
    x: int,
    y: int,
    width: int,
    height: int,
    screen: tuple[int, int, int, int],
    *,
    keep_position: bool = True,
) -> tuple[int, int, int, int]:
    """Shrink a dialog to fit *screen* (left, top, right, bottom) less a margin
    and, with *keep_position*, move it fully onto that screen."""
    left, top, right, bottom = screen
    width = max(1, min(width, right - left - 2 * SCREEN_MARGIN))
    height = max(1, min(height, bottom - top - 2 * SCREEN_MARGIN))
    if keep_position:
        x = max(left, min(x, right - width))
        y = max(top + SCREEN_MARGIN // 2, min(y, bottom - height - SCREEN_MARGIN))
    return x, y, width, height


def active_display_bounds() -> tuple[int, int, int, int] | None:
    """Usable bounds of the display under the pointer (Tk left, top, right, bottom)."""
    if sys.platform != "darwin":
        return None
    script = (
        "ObjC.import('AppKit');\n"
        "var screens = $.NSScreen.screens;\n"
        "var primary = screens.objectAtIndex(0);\n"
        "var ph = primary.frame.size.height;\n"
        "var mouse = $.NSEvent.mouseLocation;\n"
        "var chosen = primary;\n"
        "for (var i = 0; i < screens.count; i++) {\n"
        "  var s = screens.objectAtIndex(i);\n"
        "  var f = s.frame;\n"
        "  if (mouse.x >= f.origin.x && mouse.x <= f.origin.x + f.size.width &&\n"
        "      mouse.y >= f.origin.y && mouse.y <= f.origin.y + f.size.height) {\n"
        "    chosen = s;\n"
        "    break;\n"
        "  }\n"
        "}\n"
        "var vf = chosen.visibleFrame;\n"
        "var tkL = Math.round(vf.origin.x);\n"
        "var tkT = Math.round(ph - vf.origin.y - vf.size.height);\n"
        "var tkR = Math.round(tkL + vf.size.width);\n"
        "var tkB = Math.round(tkT + vf.size.height);\n"
        "tkL + ',' + tkT + ',' + tkR + ',' + tkB;\n"
    )
    try:
        proc = subprocess.run(
            ["osascript", "-l", "JavaScript", "-e", script],
            capture_output=True,
            text=True,
            timeout=2,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    parts = (proc.stdout or "").strip().split(",")
    if len(parts) != 4:
        return None
    try:
        left, top, right, bottom = (int(p.strip()) for p in parts)
    except ValueError:
        return None
    if right <= left or bottom <= top:
        return None
    return left, top, right, bottom


def bind_wraplength(
    label: tk.Widget,
    container: tk.Widget,
    *,
    inset: int = 0,
) -> None:
    """Keep *label* wraplength equal to container width minus *inset*.

    *inset* is a padding allowance (typically dialog frame padding × 2).
    """

    def _on_configure(event: tk.Event) -> None:
        width = int(getattr(event, "width", 0) or 0)
        if width <= 1:
            try:
                width = int(container.winfo_width())
            except tk.TclError:
                return
        if width <= 1:
            return
        wrap = max(1, width - inset)
        try:
            label.configure(wraplength=wrap)
        except tk.TclError:
            return

    container.bind("<Configure>", _on_configure, add="+")
    try:
        width = int(container.winfo_width())
    except tk.TclError:
        width = 0
    if width > 1:
        try:
            label.configure(wraplength=max(1, width - inset))
        except tk.TclError:
            pass


def make_dialog(
    parent: tk.Tk | tk.Toplevel,
    title: str,
    *,
    resizable: bool = True,
    padding: int = 16,
    grab: bool = False,
    transient: bool = True,
) -> tuple[tk.Toplevel, ttk.Frame]:
    """Create a standard Toplevel with a padded content frame."""
    dlg = tk.Toplevel(parent)
    dlg.title(title)
    if transient:
        dlg.transient(parent)
    if grab:
        dlg.grab_set()
    dlg.resizable(resizable, resizable)

    frm = ttk.Frame(dlg, padding=padding)
    frm.grid(row=0, column=0, sticky="nsew")
    dlg.columnconfigure(0, weight=1)
    dlg.rowconfigure(0, weight=1)
    frm.columnconfigure(0, weight=1)
    return dlg, frm


def make_default_button(dlg: tk.Toplevel, button: ttk.Button) -> None:
    """Focus *button* and mark it as the default: Return presses it, or the
    button the user moved the focus to."""
    button.configure(default="active")
    button.focus_set()

    def press(_event: object) -> str:
        focused = dlg.focus_get()
        (focused if isinstance(focused, ttk.Button) else button).invoke()
        return "break"

    dlg.bind("<Return>", press)


def message_view(
    parent: tk.Misc, text: str, *, wrap: int = 560, max_height: int | None = None
) -> tk.Widget:
    """A wrapped message; one taller than *max_height* (default: half the
    screen) scrolls, so that the buttons below it stay in the window.

    The wrap width is fixed: a dialog is measured before a label could follow
    the window's width. The caller grids the returned widget.
    """
    wrap = max(200, min(wrap, parent.winfo_screenwidth() - 4 * SCREEN_MARGIN))
    if max_height is None:
        max_height = parent.winfo_screenheight() // 2
    label = ttk.Label(parent, text=text, justify=tk.LEFT, wraplength=wrap)
    if label.winfo_reqheight() <= max_height:
        return label
    label.destroy()
    holder = ttk.Frame(parent, width=wrap, height=max_height)
    holder.grid_propagate(False)
    holder.columnconfigure(0, weight=1)
    holder.rowconfigure(0, weight=1)
    box = tk.Text(
        holder,
        wrap=tk.WORD,
        font="TkDefaultFont",
        width=1,
        height=1,
        relief=tk.FLAT,
        borderwidth=0,
        highlightthickness=0,
        cursor="arrow",
    )
    background = ttk.Style(parent).lookup("TFrame", "background")
    if background:
        box.configure(background=background)
    scroll = ttk.Scrollbar(holder, orient=tk.VERTICAL, command=box.yview)
    box.configure(yscrollcommand=scroll.set)
    box.insert("1.0", text)
    box.configure(state=tk.DISABLED)
    box.grid(row=0, column=0, sticky="nsew")
    scroll.grid(row=0, column=1, sticky="ns")
    return holder


def _toplevel_intended_size(dlg: tk.Toplevel) -> tuple[int, int]:
    """Width/height to use when centering; prefer mapped size, else geometry."""
    dlg.update_idletasks()
    w, h = dlg.winfo_width(), dlg.winfo_height()
    if w > 1 and h > 1:
        return w, h
    geom = dlg.wm_geometry()
    wh = geom.split("+", 1)[0].split("-", 1)[0]
    parts = wh.split("x")
    if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
        gw, gh = int(parts[0]), int(parts[1])
        if gw > 1 and gh > 1:
            return gw, gh
    return max(dlg.winfo_reqwidth(), 1), max(dlg.winfo_reqheight(), 1)


def place_dialog_over_parent(dlg: tk.Toplevel, parent: tk.Misc) -> None:
    """Center *dlg* over *parent* after layout, keeping an explicit size."""

    def _apply(_event: object | None = None) -> None:
        try:
            if not dlg.winfo_exists() or not parent.winfo_exists():
                return
        except tk.TclError:
            return
        parent.update_idletasks()
        child_w, child_h = _toplevel_intended_size(dlg)
        px, py = parent.winfo_rootx(), parent.winfo_rooty()
        pw, ph = max(parent.winfo_width(), 1), max(parent.winfo_height(), 1)
        offset = center_over_window_geometry(px, py, pw, ph, child_w, child_h)
        x, y = (int(part) for part in offset.lstrip("+").split("+"))
        screen = (0, 0, parent.winfo_screenwidth(), parent.winfo_screenheight())
        # Tk only knows the main screen's size: move the dialog onto it only
        # when most of the window is there, so one on a second display stays put.
        on_main = 0 <= px + pw // 2 < screen[2] and 0 <= py + ph // 2 < screen[3]
        x, y, child_w, child_h = clamp_dialog_rect(
            x, y, child_w, child_h, screen, keep_position=on_main
        )
        try:
            min_w, min_h = (int(v) for v in dlg.minsize())
            if min_w > child_w or min_h > child_h:
                dlg.minsize(min(min_w, child_w), min(min_h, child_h))
        except (tk.TclError, TypeError, ValueError):
            pass
        dlg.geometry(f"{child_w}x{child_h}+{x}+{y}")

    _apply()
    dlg.after_idle(_apply)


def tree_with_yscroll(
    parent: tk.Widget,
    *,
    columns: tuple[str, ...] = (),
    show: str = "tree",
    selectmode: str = "extended",
    height: int = 12,
) -> tuple[ttk.Treeview, ttk.Scrollbar]:
    """Create a Treeview with a vertical scrollbar; caller grids them."""
    tree = ttk.Treeview(
        parent,
        columns=columns,
        show=show,
        selectmode=selectmode,
        height=height,
    )
    scroll = ttk.Scrollbar(parent, orient=tk.VERTICAL, command=tree.yview)
    tree.configure(yscrollcommand=scroll.set)
    return tree, scroll


def listbox_with_yscroll(
    parent: tk.Widget,
    *,
    height: int = 8,
    width: int = 72,
) -> tuple[tk.Listbox, ttk.Scrollbar]:
    """Create a Listbox with a vertical scrollbar; caller grids them."""
    listbox = tk.Listbox(parent, height=height, width=width)
    scroll = ttk.Scrollbar(parent, orient=tk.VERTICAL, command=listbox.yview)
    listbox.configure(yscrollcommand=scroll.set)
    return listbox, scroll


def path_row(
    parent: tk.Widget,
    *,
    row: int,
    label: str,
    textvariable: tk.StringVar,
    pad: dict | None = None,
    entry_state: str | None = None,
    entry_cursor: str | None = None,
) -> tuple[ttk.Label, ttk.Entry, ttk.Frame]:
    """Labeled entry spanning the middle column plus a trailing button frame."""
    pad = pad or {"padx": 10, "pady": 4}
    lbl = ttk.Label(parent, text=label)
    lbl.grid(row=row, column=0, sticky="w", **pad)
    entry_kw: dict = {"textvariable": textvariable}
    if entry_state is not None:
        entry_kw["state"] = entry_state
    if entry_cursor is not None:
        entry_kw["cursor"] = entry_cursor
    entry = ttk.Entry(parent, **entry_kw)
    entry.grid(row=row, column=1, sticky="ew", **pad)
    btns = ttk.Frame(parent)
    btns.grid(row=row, column=2, sticky="e", **pad)
    return lbl, entry, btns


class HoverTooltip:
    """Minimal Tk Enter/Leave balloon (no third-party tooltip library)."""

    def __init__(self, widget: tk.Widget, text: str) -> None:
        self.widget = widget
        self.text = text
        self._tip: tk.Toplevel | None = None
        widget.bind("<Enter>", self._show, add="+")
        widget.bind("<Leave>", self._hide, add="+")

    def _show(self, _event: object = None) -> None:
        if self._tip is not None or not self.text:
            return
        x = self.widget.winfo_rootx() + 16
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 4
        tip = tk.Toplevel(self.widget)
        tip.wm_overrideredirect(True)
        tip.wm_geometry(f"+{x}+{y}")
        label = ttk.Label(
            tip,
            text=self.text,
            relief=tk.SOLID,
            borderwidth=1,
            padding=(6, 3),
            wraplength=320,
        )
        label.pack()
        self._tip = tip

    def _hide(self, _event: object = None) -> None:
        if self._tip is not None:
            self._tip.destroy()
            self._tip = None


class RowHoverTooltip:
    """Motion tooltip for a Treeview row; text comes from *text_for_iid*."""

    def __init__(
        self,
        tree: ttk.Treeview,
        text_for_iid: Callable[[str], str | None],
    ) -> None:
        self.tree = tree
        self.text_for_iid = text_for_iid
        self._tip: tk.Toplevel | None = None
        self._iid: str | None = None
        tree.bind("<Motion>", self._on_motion, add="+")
        tree.bind("<Leave>", self._hide, add="+")

    def _on_motion(self, event: object) -> None:
        y = getattr(event, "y", None)
        if y is None:
            return
        iid = self.tree.identify_row(y)
        text = self.text_for_iid(iid) if iid else None
        if not text:
            self._iid = None
            self._hide()
            return
        if iid == self._iid and self._tip is not None:
            return
        self._hide()
        self._iid = iid
        x = self.tree.winfo_rootx() + int(getattr(event, "x", 0)) + 16
        y_root = self.tree.winfo_rooty() + int(y) + 20
        tip = tk.Toplevel(self.tree)
        tip.wm_overrideredirect(True)
        tip.wm_geometry(f"+{x}+{y_root}")
        ttk.Label(
            tip,
            text=text,
            relief=tk.SOLID,
            borderwidth=1,
            padding=(6, 3),
            wraplength=480,
        ).pack()
        self._tip = tip

    def _hide(self, _event: object = None) -> None:
        if self._tip is not None:
            self._tip.destroy()
            self._tip = None
        self._iid = None


PLACEHOLDER_ENTRY_STYLE = "Placeholder.TEntry"
PLACEHOLDER_FOREGROUND = "gray55"  # readable on light and dark backgrounds


class SearchPlaceholder:
    """Grey hint text for a StringVar; query ignores the hint itself."""

    def __init__(self, var: tk.StringVar, text: str) -> None:
        self.var = var
        self.text = text
        self.showing = False
        self.entry: ttk.Entry | None = None

    def _restyle(self) -> None:
        if self.entry is None:
            return
        style = PLACEHOLDER_ENTRY_STYLE if self.showing else "TEntry"
        try:
            self.entry.configure(style=style)
        except tk.TclError:
            pass

    def show(self) -> None:
        self.showing = True
        self.var.set(self.text)
        self._restyle()

    def clear(self) -> None:
        if not self.showing:
            return
        self.showing = False
        self.var.set("")
        self._restyle()

    def set_text(self, text: str) -> None:
        """Put *text* in the box, or the hint when it is empty."""
        if not text:
            self.show()
            return
        self.showing = False
        self.var.set(text)
        self._restyle()

    def query(self) -> str:
        raw = self.var.get()
        if self.showing and raw == self.text:
            return ""
        self.showing = False
        return raw.strip()

    def _on_write(self, *_args: object) -> None:
        # Typing over the hint (or pasting) ends it without a FocusIn.
        if self.showing and self.var.get() != self.text:
            self.showing = False
            self._restyle()

    def bind(self, entry: ttk.Entry) -> None:
        self.entry = entry
        ttk.Style(entry).configure(
            PLACEHOLDER_ENTRY_STYLE, foreground=PLACEHOLDER_FOREGROUND
        )
        self.var.trace_add("write", self._on_write)
        entry.bind("<FocusIn>", lambda _e: self.clear())
        entry.bind(
            "<FocusOut>",
            lambda _e: self.show() if not self.var.get().strip() else None,
        )
        self._restyle()
