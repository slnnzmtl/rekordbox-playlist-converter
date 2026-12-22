"use strict";
/* Main window: library, playlists, tracks, empty window */
ui.view("top", ["app", "library"], (s) => h("div", { class: "bar" },
  h("div", { class: "grow stack", style: { gap: "6px" } },
    ui.parts.step(1, "Rekordbox library"),
    h("span", { class: "big muted" }, "No library open yet")),
  h("span", { class: "muted" }, s.app.version)));
