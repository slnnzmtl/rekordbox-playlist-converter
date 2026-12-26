"""What macOS does and pywebview does not: menus with shortcuts, frames, panels.

Everything here runs on the main thread. ``on_main`` gets it there.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

import AppKit
import Foundation
import objc
from PyObjCTools import AppHelper

from ui.geometry import Bounds, Frame
from ui.menu import Item, Menu

log = logging.getLogger("rb.ui")
APP_NAME = "Simple Rekordbox Converter"


def on_main(task: Callable[[], object]) -> None:
    def run() -> None:
        try:
            task()
        except Exception:  # macOS would drop it without a trace
            log.exception("a task on the main thread failed")

    AppHelper.callAfter(run)


def watch_files(changed: Callable[[], object]) -> None:
    """Call *changed* when files may have come or gone: a drive was connected or
    removed, or the user comes back from another app."""
    space = AppKit.NSWorkspace.sharedWorkspace().notificationCenter()
    own = Foundation.NSNotificationCenter.defaultCenter()
    for center, name in (
        (space, AppKit.NSWorkspaceDidMountNotification),
        (space, AppKit.NSWorkspaceDidUnmountNotification),
        (own, AppKit.NSApplicationDidBecomeActiveNotification),
    ):
        center.addObserverForName_object_queue_usingBlock_(name, None, None, lambda _note: changed())


# --- the window ---------------------------------------------------------------


def _from_top(y: float, height: float) -> float:
    """macOS counts from the bottom of the main screen; so the same sum turns
    either way of counting into the other."""
    return AppKit.NSScreen.screens()[0].frame().size.height - y - height


def screens() -> list[Bounds]:
    """Usable area of every screen, the one with the active window first."""
    found = []
    main = AppKit.NSScreen.mainScreen()
    for screen in sorted(AppKit.NSScreen.screens(), key=lambda s: s != main):
        area = screen.visibleFrame()
        left, top = area.origin.x, _from_top(area.origin.y, area.size.height)
        found.append(
            (int(left), int(top), int(left + area.size.width), int(top + area.size.height))
        )
    return found


def get_frame(window: Any) -> Frame | None:
    """Size of the content and place of the window; None in full screen."""
    if window.styleMask() & AppKit.NSWindowStyleMaskFullScreen:
        return None
    frame = window.frame()
    content = window.contentRectForFrameRect_(frame).size
    return (
        int(content.width), int(content.height),
        int(frame.origin.x), int(_from_top(frame.origin.y, frame.size.height)),
    )


def set_frame(window: Any, frame: Frame) -> None:
    width, height, x, y = frame
    window.setContentSize_(AppKit.NSMakeSize(width, height))
    window.setFrameTopLeftPoint_(AppKit.NSMakePoint(x, _from_top(y, 0)))


def join_title_bar(window: Any) -> None:
    """Let the page reach the top edge. Only the three round buttons stay on it;
    core.js moves the window when an empty place up there is dragged."""
    window.setTitlebarAppearsTransparent_(True)  # first, or WebKit moves the page down
    window.setTitleVisibility_(AppKit.NSWindowTitleHidden)
    window.setStyleMask_(window.styleMask() | AppKit.NSWindowStyleMaskFullSizeContentView)
    # pywebview has painted the bar, so that it keeps its colour.
    bar = window.contentView().superview().subviews().lastObject()
    if bar.respondsToSelector_("setBackgroundColor:"):
        bar.setBackgroundColor_(AppKit.NSColor.clearColor())


def drag(window: Any) -> None:
    """Move the window along with the mouse, whose button the page saw go down."""
    if not AppKit.NSEvent.pressedMouseButtons() & 1:
        return  # released in the meantime
    make = AppKit.NSEvent.mouseEventWithType_location_modifierFlags_timestamp_windowNumber_context_eventNumber_clickCount_pressure_
    window.performWindowDragWithEvent_(
        make(
            AppKit.NSEventTypeLeftMouseDown, window.mouseLocationOutsideOfEventStream(), 0,
            Foundation.NSProcessInfo.processInfo().systemUptime(), window.windowNumber(), None, 0, 1, 1.0,
        )
    )


def double_click_title(window: Any) -> None:
    """What System Settings says a double click on a title bar does."""
    wanted = AppKit.NSUserDefaults.standardUserDefaults().stringForKey_("AppleActionOnDoubleClick")
    if wanted == "Minimize":
        window.performMiniaturize_(None)
    elif wanted != "None":
        window.performZoom_(None)


def match_ground(window: Any) -> None:
    """Before the page is drawn, show its background and not a white flash."""
    names = [AppKit.NSAppearanceNameAqua, AppKit.NSAppearanceNameDarkAqua]
    best = window.effectiveAppearance().bestMatchFromAppearancesWithNames_(names)
    level = (0x1C, 0x1C, 0x1F) if best == names[1] else (0xFF, 0xFF, 0xFF)
    window.setBackgroundColor_(
        AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(*(v / 255 for v in level), 1.0)
    )


def copy_text(text: str) -> None:
    board = AppKit.NSPasteboard.generalPasteboard()
    board.clearContents()
    board.setString_forType_(text, AppKit.NSPasteboardTypeString)


def choose(title: str, folder: str, *, directory: bool) -> Path | None:
    """The system's open dialog, for one XML file or one folder."""
    panel = AppKit.NSOpenPanel.openPanel()
    panel.setMessage_(title)
    panel.setCanChooseFiles_(not directory)
    panel.setCanChooseDirectories_(directory)
    panel.setCanCreateDirectories_(directory)
    panel.setAllowsMultipleSelection_(False)
    if folder:
        panel.setDirectoryURL_(Foundation.NSURL.fileURLWithPath_(folder))
    if not directory:
        panel.setAllowedFileTypes_(["xml"])
    if panel.runModal() != AppKit.NSModalResponseOK:
        return None
    return Path(str(panel.URLs()[0].path()))


# --- the menu bar -------------------------------------------------------------


class _MenuTarget(AppKit.NSObject):
    """Receives every click on one of our own items."""

    def initWithRun_(self, run):
        self = objc.super(_MenuTarget, self).init()
        self.run = run
        self.items = {}
        return self

    def choose_(self, sender):
        self.run(self.items[sender.tag()])


class MenuBar:
    def __init__(self, run: Callable[[Item], object]) -> None:
        self._target = _MenuTarget.alloc().initWithRun_(run)

    def show(self, menus: tuple[Menu, ...]) -> None:
        """Replace the whole menu bar. File comes first, Help last."""
        self._target.items = {}
        bar = AppKit.NSMenu.alloc().init()
        first, *rest = menus
        app = AppKit.NSApplication.sharedApplication()
        self._add(bar, "", self._app_menu(app))
        self._add(bar, first.title, self._build(first))
        self._add(bar, "Edit", self._edit_menu())
        self._add(bar, "View", _standard("View", [
            ("Enter Full Screen", "toggleFullScreen:", "f", _COMMAND | _CONTROL)]))
        window = _standard("Window", [
            ("Minimize", "performMiniaturize:", "m", _COMMAND), ("Zoom", "performZoom:", "", 0)])
        self._add(bar, "Window", window)
        for menu in rest:
            self._add(bar, menu.title, self._build(menu))
        app.setMainMenu_(bar)
        app.setWindowsMenu_(window)

    @staticmethod
    def _add(bar, title, menu) -> None:
        holder = AppKit.NSMenuItem.alloc().init()
        holder.setTitle_(title)
        menu.setTitle_(title)
        holder.setSubmenu_(menu)
        bar.addItem_(holder)

    @staticmethod
    def _app_menu(app):
        services = AppKit.NSMenu.alloc().init()
        menu = _standard("", [
            (f"About {APP_NAME}", "orderFrontStandardAboutPanel:", "", 0),
            None, ("Services", "", "", 0), None,
            (f"Hide {APP_NAME}", "hide:", "h", _COMMAND),
            ("Hide Others", "hideOtherApplications:", "h", _COMMAND | _OPTION),
            ("Show All", "unhideAllApplications:", "", 0),
            None, (f"Quit {APP_NAME}", "terminate:", "q", _COMMAND),
        ])
        menu.itemWithTitle_("Services").setSubmenu_(services)
        app.setServicesMenu_(services)
        return menu

    def _edit_menu(self):
        menu = _standard("Edit", [
            ("Undo", "undo:", "z", _COMMAND), ("Redo", "redo:", "Z", _COMMAND), None,
            ("Cut", "cut:", "x", _COMMAND), ("Copy", "copy:", "c", _COMMAND),
            ("Paste", "paste:", "v", _COMMAND),
        ])
        # Ours: in a list it ticks rows, where the system would mark text.
        menu.addItem_(self._item(Item("Select All", command="selectAll", key="a")))
        return menu

    def _build(self, menu: Menu):
        native = AppKit.NSMenu.alloc().init()
        native.setAutoenablesItems_(False)
        for item in menu.items:
            if item is None:
                native.addItem_(AppKit.NSMenuItem.separatorItem())
            elif isinstance(item, Menu):
                self._add(native, item.title, self._build(item))
            else:
                native.addItem_(self._item(item))
        if menu.title == "File":
            native.addItem_(AppKit.NSMenuItem.separatorItem())
            native.addItem_(_native("Close", "performClose:", "w", _COMMAND))
        return native

    def _item(self, item: Item):
        native = _native(item.title, "choose:", item.key, _COMMAND)
        native.setTarget_(self._target)
        native.setTag_(len(self._target.items) + 1)
        native.setEnabled_(item.enabled)
        native.setState_(1 if item.checked else 0)
        self._target.items[native.tag()] = item
        return native


_COMMAND = AppKit.NSEventModifierFlagCommand
_CONTROL = AppKit.NSEventModifierFlagControl
_OPTION = AppKit.NSEventModifierFlagOption


def _native(title: str, selector: str, key: str, modifiers: int):
    item = AppKit.NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(
        title, selector or None, key
    )
    item.setKeyEquivalentModifierMask_(modifiers)
    return item


def _standard(title: str, items: list[tuple[str, str, str, int] | None]):
    """A menu of items that macOS itself handles and greys out."""
    menu = AppKit.NSMenu.alloc().initWithTitle_(title)
    for item in items:
        menu.addItem_(_native(*item) if item else AppKit.NSMenuItem.separatorItem())
    return menu


# --- for the self check ---------------------------------------------------------


def shortcuts() -> dict[str, str]:
    """Title -> key of every item in the present menu bar that has one."""
    found: dict[str, str] = {}

    def walk(menu) -> None:
        for item in menu.itemArray():
            if item.keyEquivalent():
                found[str(item.title())] = str(item.keyEquivalent())
            if item.hasSubmenu():
                walk(item.submenu())

    walk(AppKit.NSApp.mainMenu())
    return found


def bring_to_front(window: Any) -> bool:
    """Is this the window that gets clicks and keys? If not, ask macOS for that,
    which takes it a moment. Only for the self check: it takes the user's focus."""
    if AppKit.NSApp.isActive() and window.isKeyWindow():
        return True
    AppKit.NSApp.activateIgnoringOtherApps_(True)
    window.makeKeyAndOrderFront_(None)
    return False


def press(window: Any, key: str, code: int, *, shift: bool = False) -> None:
    """Send Command-*key* to the window, the way a real key press arrives."""
    flags = _COMMAND | (AppKit.NSEventModifierFlagShift if shift else 0)
    for kind in (AppKit.NSEventTypeKeyDown, AppKit.NSEventTypeKeyUp):
        make = AppKit.NSEvent.keyEventWithType_location_modifierFlags_timestamp_windowNumber_context_characters_charactersIgnoringModifiers_isARepeat_keyCode_
        AppKit.NSApp.postEvent_atStart_(
            make(kind, AppKit.NSMakePoint(0, 0), flags, 0, window.windowNumber(), None, key, key, False, code),
            False,
        )


def click(window: Any, x: float, y: float) -> None:
    """Click at a place counted from the window's top left, as a mouse does."""
    make = AppKit.NSEvent.mouseEventWithType_location_modifierFlags_timestamp_windowNumber_context_eventNumber_clickCount_pressure_
    place = AppKit.NSMakePoint(x, window.frame().size.height - y)
    for kind in (AppKit.NSEventTypeLeftMouseDown, AppKit.NSEventTypeLeftMouseUp):
        now = Foundation.NSProcessInfo.processInfo().systemUptime()
        AppKit.NSApp.postEvent_atStart_(
            make(kind, place, 0, now, window.windowNumber(), None, 0, 1, 1.0), False
        )


def say_active() -> None:
    """What macOS posts when the user comes back to the app."""
    Foundation.NSNotificationCenter.defaultCenter().postNotificationName_object_(
        AppKit.NSApplicationDidBecomeActiveNotification, AppKit.NSApp
    )


def quit_app() -> None:
    AppKit.NSApp.terminate_(None)
