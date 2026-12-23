"use strict";
/* The converted library: removing playlists and tracks */
screens.manage = (() => {
  const { state, send, parts } = ui;
  const { button, link, box } = parts;

  const locked = () => state.app.locked !== "";
  const undo = (mark) => link("Undo", (e) => { e.stopPropagation(); send("undoChange", { id: mark.undo }); }, { disabled: locked() });

  function top(s) {
    const m = s.manage;
    return h("div", { key: "manage", class: "bar mode" },
      h("div", { class: "grow about" },
        h("h1", { class: "big" }, "Managing the converted library"),
        h("p", { class: "path" }, `${m.folder} · Nothing changes on disk until you save.`)),
      h("span", { class: "strong", role: "status" }, m.changes),
      h("div", { class: "row" },
        button("Cancel", () => send("leaveManage"), { disabled: locked() }),
        button("Save changes", () => send("saveManage"), { class: "primary", disabled: !m.canSave || locked() })));
  }

  // --- the lists -------------------------------------------------------------------

  const rowClass = (id) => (state.marks[id] ? "struck" : "");

  const trackClass = (id) => rowClass(id) || (state.trackTicks[id] ? "picked-row" : "");

  function playlistMenu({ id, kind }) {
    if (locked() || kind === "folder" || id === state.manage.unknown) return [];
    const mark = state.marks[id];
    return [mark ? ["Undo", () => send("undoChange", { id: mark.undo })] : ["Remove playlist", () => send("removePlaylists", { id })]];
  }

  /** Like the buttons, it acts on all that is ticked, and first ticks the row alone if it is not. */
  function trackMenu({ id, group }) {
    if (group) return playlistMenu({ id });
    if (locked()) return [];
    const m = state.manage;
    const mark = state.marks[id];
    const { path } = state.trackRows[id];
    const reveal = path && ["Show in Finder", () => send("revealTrack", { id })];
    if (mark) return [reveal, mark.undo && ["Undo", () => send("undoChange", { id: mark.undo })]].filter(Boolean);
    const alone = !state.trackTicks[id];
    if (alone) send("pickTrack", { id });
    const inUnknown = id.slice(0, id.lastIndexOf(".")) === m.unknown;  // a row's id starts with its playlist's
    return [
      reveal,
      (alone ? !inUnknown : m.canRemoveTracks) && ["Remove from playlist", () => send("removeTracks")],
      ["Move to Trash", () => send("trashTracks"), alone ? !path : !m.canTrash],
    ].filter(Boolean);
  }

  const { number, track, source, rating } = lists.columns;
  const tick = {
    id: "tick", width: "44px", label: "",
    cell: (row, id) => box(state.trackTicks[id], `Select ${row.title}`, undefined, { tabindex: -1, "aria-disabled": state.marks[id] ? "true" : undefined }),
  };
  const change = {
    id: "change", width: "190px", label: "Change",
    cell(_row, id) {
      const mark = state.marks[id];
      return mark && h("span", { class: "change" },
        h("span", { class: "clip " + (mark.trash ? "tone-error" : "soft") }, mark.text), mark.undo && undo(mark));
    },
  };
  const file = {
    id: "source", width: "104px", label: "File", sort: "source",
    cell: (row) => h("span", { class: "clip " + (row.missing ? "tone-error" : "soft") }, row.missing ? row.note : row.format),
  };
  const narrow = matchMedia("(max-width: 900px)");
  const columns = () => (narrow.matches ? [tick, number, track, file, { ...change, width: "124px" }]
    : [tick, number, track, { ...source, label: "Converted file" }, rating, change]);
  narrow.addEventListener("change", () => state.app && state.app.screen === "manage" && lists.shown.tracks.paint());

  const undoPlaylist = (id) => state.marks[id] && undo(state.marks[id]);
  const groupEnd = (id) => {
    const mark = state.marks[id];
    return mark && [h("span", { class: "clip said " + (mark.trash ? "tone-error" : "soft") }, mark.text), undo(mark)];
  };

  function middle(s) {
    const m = s.manage;
    return lists.panes(s,
      [
        lists.search("playlists", { class: "first" }),
        h("div", { key: "titles", class: "titles" }, h("h2", { class: "small strong muted" }, "Converted playlists")),
        lists.framed(lists.playlists({ key: "manage", stays: false, single: true, rowClass, end: undoPlaylist, menu: playlistMenu }), s.playlists.hint, { key: "list" }),
        h("div", { key: "remove", class: "stack remove" },
          h("p", { class: "muted" }, "Tracks that no other playlist has go to the Trash too."),
          button(m.removePlaylist, () => send("removePlaylists"), { class: "danger", disabled: !m.canRemovePlaylist || locked() })),
      ],
      [
        h("div", { key: "heading", class: "heading picked-title" },
          h("h1", { class: "title clip", role: "status", title: m.selected || undefined }, m.selected || "Tracks"),
          lists.search("tracks"),
          h("div", { class: "row actions" },
            button("Remove from playlist", () => send("removeTracks"), { disabled: !m.canRemoveTracks || locked() }),
            button("Move to Trash…", () => send("trashTracks"), { class: "danger", disabled: !m.canTrash || locked() }))),
        lists.framed(lists.tracks({ key: "manage", stays: false, verb: "Select", columns, rowClass: trackClass, end: groupEnd, menu: trackMenu }), s.tracks.hint, { key: "list" }),
        h("div", { key: "meaning", class: "meaning muted" },
          h("p", {}, h("span", { class: "strong" }, "Remove from playlist"), " takes the track out of this playlist. The converted file stays in the folder."),
          h("p", {}, h("span", { class: "strong" }, "Move to Trash"), " also puts the converted file in the Trash. Your original files are never touched.")),
      ]);
  }

  // --- keys and focus -----------------------------------------------------------------

  const here = () => state.app && state.app.screen === "manage" && !state.dialogs.length;
  addEventListener("keydown", (e) => {
    if (e.key !== "Escape" || e.defaultPrevented || e.repeat || !here()) return;
    if (document.getElementById("menu").firstChild) return;
    e.preventDefault();
    send("leaveManage");
  });
  // A button that did its work is switched off or gone, and loses the focus.
  ui.watch(["manage", "marks"], () => {
    const at = document.activeElement;
    if (here() && !locked() && (at === document.body || at.disabled)) document.getElementById("track-list").focus();
  });

  // --- before saving ----------------------------------------------------------------------

  const ROW = 36;
  ui.dialog("confirmSave", {
    width: 720,
    heading: (d) => h("div", { class: "stack confirm-title" },
      h("h1", { id: `dialog-${d.id}` }, d.title),
      h("p", { class: "soft" }, d.props.text)),
    render: (d, answer) => [
      h("div", { class: "framed confirm", style: { "flex-basis": Math.min(420, 32 + ROW * d.props.rows.length) + 2 + "px" } },
        h("div", { class: "confirm-row head", "aria-hidden": "true" }, ["Track", "Change", "Playlist"].map((text) => h("span", { class: "clip" }, text))),
        h("div", { id: "confirm-list", class: "list", role: "grid", "aria-label": "Changes", own: true })),
      h("div", { class: "buttons" },
        h("span", { class: "muted grow" }, "Pressing Return goes back."),
        button("Back", () => answer("cancel"), { class: "back", "data-default": true }),
        button(d.props.yes, () => answer("save"), { class: d.props.danger ? "danger" : "" })),
    ],
    drawn(el, d) {
      const at = el.querySelector("#confirm-list");
      if (at.$list) return;  // it never changes
      at.$list = new ui.List({
        el: at,
        height: () => ROW,
        render: (row) => h("div", { key: row.id, class: "confirm-row", role: "row", title: `${row.track}\n${row.change}\n${row.playlist}` },
          h("span", { class: "clip", role: "gridcell" }, row.track),
          h("span", { class: "clip " + (row.trash ? "strong tone-error" : ""), role: "gridcell" }, row.change),
          h("span", { class: "clip soft", role: "gridcell" }, row.playlist)),
      });
      at.$list.set(d.props.rows.map((row, id) => ({ ...row, id })));
    },
  });

  return { top, middle };
})();
