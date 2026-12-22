"use strict";
/* Main window: library, playlists, tracks, empty window */

/** What a screen (app.screen) shows in the slots "top" and "middle". */
const screens = {};

ui.view("top", ["app", "library", "manage"], (s) => screens[s.app.screen] && screens[s.app.screen].top(s));
ui.view("middle", ["app", "library", "playlists", "tracks", "statuses", "manage"],
  (s) => screens[s.app.screen] && screens[s.app.screen].middle(s));

screens.main = (() => {
  const { button, link, step } = ui.parts;

  const isLocked = (s) => s.app.locked !== "";
  const openAnother = (s, props) => button("Open another…", () => ui.send("openLibrary"), { disabled: isLocked(s), ...props });
  const reload = (s, props) => button("Reload", () => ui.send("reloadLibrary"), { disabled: isLocked(s), ...props });

  function top(s) {
    const { name, folder, playlists, loading, error } = s.library;
    const about = loading ? "Loading…" : error ? "Did not load"
      : `${folder} · ${playlists.toLocaleString("en")} ${playlists === 1 ? "playlist" : "playlists"}`;
    return h("div", { class: "bar" },
      h("div", { class: "grow stack library" },
        step(1, "Rekordbox library"),
        h("div", { class: "row names" },
          h("span", { class: "big path" }, name),
          h("span", { class: "muted path" + (error && !loading ? " tone-error" : "") }, about))),
      h("div", { class: "row" }, reload(s), openAnother(s)));
  }

  function failed(s) {
    return h("div", { key: "failed", class: "center" }, h("div", { class: "message" },
      h("h1", {}, "This library did not load"),
      h("p", { class: "soft path selectable", role: "alert" }, s.library.error),
      h("div", { class: "row" }, reload(s, { class: "primary" }), openAnother(s))));
  }

  // A box that holds no search is in the way while nothing can be ticked.
  const searchBox = (s, name) => (s.app.locked !== "converting" || s[name].query !== "") && lists.search(name);

  function middle(s) {
    if (s.library.error && !s.library.loading) return failed(s);
    const converting = lists.hasStatuses(s);
    return lists.panes(s,
      [
        h("div", { class: "row spread titles" },
          step(2, s.app.locked === "converting" ? "Playlists" : "Choose playlists"),
          h("span", { class: "muted figures", title: s.app.locked === "converting" ? "Locked while converting" : undefined },
            s.app.locked === "converting" ? "Locked while converting" : s.playlists.summary)),
        searchBox(s, "playlists"),
        lists.framed(lists.playlists({ key: "main" }), s.playlists.hint, { key: "list" }),
        s.app.locked !== "converting" && h("div", { key: "links", class: "links" },
          link("Select all", () => ui.send("tickAllPlaylists"), { disabled: isLocked(s) }),
          link("Clear selection", () => ui.send("clearPlaylists"), { disabled: isLocked(s) })),
      ],
      [
        h("div", { class: "row spread titles tracks-title" },
          h("div", { class: "about" },
            h("h2", { class: "big" }, "Tracks"),
            converting
              ? lists.following()
              : h("span", { key: "summary", class: "muted clip", title: s.tracks.summary, role: "status" }, s.tracks.summary),
            s.tracks.scanning && !converting && h("span", { key: "scanning", class: "muted scanning" }, "Reading files…")),
          searchBox(s, "tracks")),
        lists.framed(lists.tracks({ key: "main", columns }), s.tracks.hint, { key: "list", class: "framed" }),
      ]);
  }

  const { tick, number, track, source, rating, status } = lists.columns;
  const boxes = tick("Include");
  const columns = (s) => (lists.hasStatuses(s) ? [number, track, source, status] : [boxes, number, track, source, rating]);

  return { top, middle };
})();

screens.empty = (() => {
  const { button, link, step } = ui.parts;
  const top = () => h("div", { class: "bar" },
    h("div", { class: "grow stack library" },
      step(1, "Rekordbox library"),
      h("span", { class: "big muted" }, "No library open yet")));

  const middle = (s) => h("div", { key: "empty", class: "center" }, h("div", { class: "message" },
    h("svg", { viewBox: "0 0 48 48", width: 48, height: 48, "aria-hidden": "true", class: "sheet" },
      h("path", { d: "M12 5h16l10 10v28H12z", "stroke-linejoin": "round" }),
      h("path", { d: "M28 5v10h10M19 27h12M19 34h8", "stroke-linecap": "round" })),
    h("h1", {}, "Open your Rekordbox library"),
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
