"use strict";
/* Main window: library, playlists, tracks, empty window */

/** What a screen (app.screen) shows in the slots "top" and "middle". */
const screens = {};

ui.view("top", ["app", "library", "manage"], (s) => screens[s.app.screen] && screens[s.app.screen].top(s));
ui.view("middle", ["app", "library", "playlists", "tracks", "statuses", "manage", "convert"],
  (s) => screens[s.app.screen] && screens[s.app.screen].middle(s));

screens.main = (() => {
  const { button, link, icon } = ui.parts;

  const isLocked = (s) => s.app.locked !== "";
  const openAnother = (s, props) => button("Open another…", () => ui.send("openLibrary"), { disabled: isLocked(s), ...props });
  const reload = (s, props) => button("Reload", () => ui.send("reloadLibrary"), { disabled: isLocked(s), ...props });

  const top = (s) => (s.library.error && !s.library.loading) && h("div", { key: "failed", class: "bar plain" },
    h("span", { class: "strong clip" }, s.library.name), h("span", { class: "small tone-error" }, "Did not load"));

  /** The library's name; its menu has the rest. */
  function library(s) {
    const { name, folder, playlists, loading } = s.library;
    const about = loading ? "Loading…" : `${playlists.toLocaleString("en")} ${playlists === 1 ? "playlist" : "playlists"} · ${folder}`;
    return h("button", {
      type: "button", key: "library", id: "library", class: "library", title: `${folder}/${name}`,
      "aria-haspopup": "menu", "aria-label": `Library ${name}, ${about}`,
      onClick: (e) => ui.openMenu(e, [
        ["Open another…", () => ui.send("openLibrary"), isLocked(ui.state), "⌘O"],
        ["Reload", () => ui.send("reloadLibrary"), isLocked(ui.state), "⌘R"],
      ], { under: e.currentTarget, about: `${folder}/${name}` }),
    },
      h("span", { class: "grow stack" }, h("span", { class: "big clip" }, name), h("span", { class: "muted clip" }, about)),
      icon("down", 14));
  }

  /** There is one as soon as the output folder holds a converted library. */
  const manageButton = (s, look) => s.convert && s.convert.hasConverted && h("button", {
    type: "button", class: look, disabled: !s.convert.canManage, onClick: () => ui.send("openManage"),
  }, look === "manage" && icon("sliders"), h("span", { class: "clip" }, "Manage converted library…"));

  function failed(s) {
    return h("div", { key: "failed", class: "center" }, h("div", { class: "message" },
      h("h1", { class: "title" }, "This library did not load"),
      h("p", { class: "soft path selectable", role: "alert" }, s.library.error),
      h("div", { class: "row" }, reload(s, { class: "primary" }), openAnother(s)),
      manageButton(s, "button")));
  }

  // A box that holds no search is in the way while nothing can be ticked.
  const searchBox = (s, name) => (s.app.locked !== "converting" || s[name].query !== "") && lists.search(name);

  function middle(s) {
    if (s.library.error && !s.library.loading) return failed(s);
    const following = lists.hasStatuses(s);
    const converting = s.app.locked === "converting";
    const { summary, hidden, missing, scanning } = s.tracks;
    return lists.panes(s,
      [
        library(s),
        searchBox(s, "playlists"),
        h("div", { key: "titles", class: "titles" },
          h("h2", { class: "small strong muted" }, "Playlists"),
          h("span", { class: "muted figures" }, converting ? "Locked while converting" : s.playlists.summary)),
        lists.framed(lists.playlists({ key: "main" }), s.playlists.hint, { key: "list" }),
        !converting && h("div", { key: "links", class: "links" },
          link("Select all", () => ui.send("tickAllPlaylists"), { disabled: isLocked(s) }),
          link("Clear", () => ui.send("clearPlaylists"), { disabled: isLocked(s), "aria-label": "Clear selection", title: "Clear selection" })),
        s.convert && s.convert.hasConverted && h("div", { key: "foot", class: "foot" }, manageButton(s, "manage")),
      ],
      [
        h("div", { key: "heading", class: "heading" },
          h("div", { class: "about" },
            h("h1", { class: "title" }, "Tracks"),
            following ? lists.following() : [
              h("span", { key: "summary", class: "muted", role: "status" }, summary),
              hidden && h("span", { key: "hidden", class: "tone-warn" }, hidden),
              missing > 0 && h("span", { key: "missing", class: "tone-error" }, `${missing.toLocaleString("en")} ${missing === 1 ? "file" : "files"} not found`),
              scanning && h("span", { key: "scanning", class: "muted scanning" }, "Reading files…"),
            ]),
          searchBox(s, "tracks")),
        lists.framed(lists.tracks({ key: "main", columns }), s.tracks.hint, { key: "list" }),
      ]);
  }

  const { tick, gap, number, track, source, rating, status } = lists.columns;
  const boxes = tick("Include");
  const columns = (s, width) => (
    lists.hasStatuses(s) ? [gap(width < 600 ? "16px" : "44px"), number, track, width < 600 ? { ...source, width: "140px" } : source, status]
    : [boxes, number, track, source, (width >= 600 || s.tracks.sort === "rating") && rating].filter(Boolean));

  return { top, middle };
})();

screens.empty = (() => {
  const { button, link, step } = ui.parts;
  const top = () => h("div", { key: "empty", class: "bar plain" },
    step(1, "Rekordbox library"), h("span", { class: "muted" }, "No library open yet"));

  const middle = (s) => h("div", { key: "empty", class: "center" }, h("div", { class: "message" },
    h("svg", { viewBox: "0 0 48 48", width: 48, height: 48, "aria-hidden": "true", class: "sheet" },
      h("path", { d: "M12 5h16l10 10v28H12z", "stroke-linejoin": "round" }),
      h("path", { d: "M28 5v10h10M19 27h12M19 34h8", "stroke-linecap": "round" })),
    h("h1", { class: "title" }, "Open your Rekordbox library"),
    h("p", { class: "soft" }, "Export it from Rekordbox first: File → Export Collection in xml format. Then open that file here."),
    h("div", { class: "row" },
      button("Open XML…", () => ui.send("openLibrary"), { class: "primary large" }),
      button("Find it for me", () => ui.send("findLibrary"), { class: "find", disabled: s.library.searching })),
    h("p", { class: "path " + (s.library.message ? "soft" : "muted"), role: "status" },
      s.library.searching ? "Looking in Documents and your home folder…"
        : s.library.message || "Find it for me looks in Documents and your home folder. Nothing in the file is changed."),
    link("How to export from Rekordbox", () => ui.send("openGuide"))));

  return { top, middle };
})();

/* A button that is switched off loses the keyboard's focus, and so does one
 * that goes away. Give it back when the button returns, else to the playlists. */
(() => {
  let last = null;
  addEventListener("focusin", (e) => { if (!e.target.closest("#dialogs, #menu, #bottom .bar.running")) last = e.target; });
  function rescue() {
    if (!last) return;  // nothing had it yet
    // Drawn anew, it is another element with the same id.
    const again = last.isConnected ? last : last.id && document.getElementById(last.id);
    const list = document.getElementById("playlist-list") || document.querySelector("#middle button:not(:disabled)");
    if (again && !again.disabled) again.focus();
    else if (list) list.focus();
  }
  ui.onLostFocus(rescue);
  ui.watch(["app", "library", "playlists"], (s) => {
    if (document.activeElement === document.body && !s.dialogs.length && !s.app.locked) rescue();
  });
})();
