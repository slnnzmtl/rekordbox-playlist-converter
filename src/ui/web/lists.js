"use strict";
/* The two lists that every screen with a library uses: playlists, and the
 * tracks of those that are ticked. Python decides whose they are (listing.py).
 *
 *   lists.playlists({key, …})              the playlists
 *   lists.tracks({key, columns, …})        the tracks; columns(state, width) -> [column]
 *   lists.search("playlists" | "tracks")   the search box of either
 *   lists.following()                      says whether the list follows a conversion
 *   lists.panes(state, left, right)        both side by side, with a divider
 *
 * A column is {id, width, label, sort, cell(row, id, room)}; the usual ones are
 * in lists.columns. The first is for boxes, the second for numbers and arrows;
 * *room* is how wide the source column is. columns() also gets the list's width. "key" tells screens apart, "verb" is what a tick means. Both
 * lists also take rowClass(id), end(id) for what stands at the end of a playlist's
 * row, menu(item), the right-click menu, to replace the usual one, and stays:
 * whether the place in the list is kept while another screen is shown.
 */
const lists = (() => {
  const { state, send, parts } = ui;
  const PLAYLIST = 32, GROUP = 41, TRACK = 36;
  const SEARCH_WAIT = 150;  // ms after the last key
  const shown = { playlists: null, tracks: null };  // the lists on the page
  const places = {};  // by key: where a list was before another screen took its place
  const follower = { on: false, running: false, at: "" };  // the conversion in view

  const canTick = () => !state.app.locked;
  // On a Mac this is a right-click, which the menu has answered already.
  const isMenuClick = (e) => e.ctrlKey && state.app.mac;
  const checked = (tick) => (tick === "on" ? "true" : tick === "some" ? "mixed" : "false");

  function attach(name, el, spec) {
    const list = new ui.List({ el, ...spec });
    const one = { el, list, screen: state.app.screen, ...spec };
    const place = places[spec.key];
    places[spec.key] = { list, top: 0 };
    el.addEventListener("scroll", () => { if (el.isConnected) places[spec.key].top = el.scrollTop; }, { passive: true });
    // Clicks give the keyboard to the list, never to a box in it. The cursor
    // only shows once a key moves it.
    el.addEventListener("mousedown", (e) => {
      el.classList.add("by-mouse");
      if (e.target.closest(".rows")) { e.preventDefault(); el.focus(); }
    });
    el.addEventListener("keydown", () => el.classList.remove("by-mouse"));
    el.addEventListener("blur", () => el.classList.remove("by-mouse"));
    // The menu key has no row under the mouse: it means the row of the cursor.
    el.addEventListener("contextmenu", (e) => {
      const row = document.getElementById(list.rowId(list.cursor));
      if (e.target !== el || !row) return;
      const box = row.getBoundingClientRect();
      spec.menu({ preventDefault: () => e.preventDefault(), clientX: box.left + 60, clientY: box.bottom }, list.items[list.cursor]);
    });
    shown[name] = one;
    one.fill();
    one.paint();
    new ResizeObserver(() => { if (el.isConnected && one.screen === state.app.screen) one.paint(); }).observe(el);
    const was = place && spec.stays && place.list.items[place.list.cursor];
    if (!was || !list.items.some((i) => i.id === was.id)) return;  // another library
    moveCursor(list, was.id);
    requestAnimationFrame(() => { el.scrollTop = place.top; });  // once it is in the page
  }

  function moveCursor(list, id) {
    const at = list.items.findIndex((i) => i.id === id);
    if (at >= 0) { list.cursor = at; list.paint(); }
  }

  /** Left and Right as in the Finder: close or go out, open or go in. */
  function foldKey(e, list, at, depth, open, fold) {
    if (e.key === "ArrowLeft") {
      if (open) return fold(false);
      for (let i = at - 1; i >= 0; i--) if (depth(list.items[i]) < depth(list.items[at])) return list.move(i);
    } else if (e.key === "ArrowRight") {
      if (open === false) fold(true);
      else if (open && at + 1 < list.items.length) list.move(at + 1);
    }
    return undefined;
  }
  const isFoldKey = (e) => e.key === "ArrowLeft" || e.key === "ArrowRight";

  // --- playlists ---------------------------------------------------------------

  /** With *single* there are no boxes: a click opens that playlist alone, and
   * with the Command or Shift key more of them. */
  function playlists({ key, verb = "Include", stays = true, single = false, rowClass = () => "", end = () => null, menu: ownMenu }) {
    const fold = (item, open) => send("foldPlaylist", { id: item.id, open });
    const tick = (item, through) => canTick() && send("tickPlaylist", { id: item.id, through });
    const choose = (item, e) => {
      if (single && !e.shiftKey && !e.metaKey && !e.ctrlKey) canTick() && send("tickOnly", { id: item.id });
      else tick(item, e.shiftKey);
    };

    function menu(e, item) {
      if (ownMenu) return ui.openMenu(e, ownMenu(item));
      const mark = state.playlistTicks[item.id];
      const set = (on) => send("tickPlaylist", { id: item.id, on });
      return ui.openMenu(e, !canTick() ? [] : [
        [item.kind === "folder" ? "Only this folder" : "Only this playlist", () => send("tickOnly", { id: item.id })],
        mark !== "on" && [mark ? "Tick all" : "Tick", () => set(true)],
        mark && ["Untick", () => set(false)],
      ].filter(Boolean));
    }

    const spec = {
      key: "playlists-" + key,
      stays,
      height: () => PLAYLIST,
      menu,
      render(item) {
        const folder = item.kind === "folder";
        const mark = state.playlistTicks[item.id];
        return h("div", {
          key: item.id, class: `playlist ${folder ? "folder" : ""} ${single && mark === "on" ? "picked" : ""} ${rowClass(item.id)}`, role: "treeitem",
          "aria-level": item.depth + 1, "aria-expanded": folder ? String(item.open) : undefined,
          "aria-checked": single ? undefined : checked(mark), "aria-selected": single ? String(Boolean(mark)) : undefined,
          title: [item.name, (state.marks[item.id] || {}).text].filter(Boolean).join("\n"),
          style: { "padding-left": 8 + 20 * Math.min(item.depth, 6) + "px" },
          onClick: (e) => {
            if (isMenuClick(e)) return;
            moveCursor(shown.playlists.list, item.id);
            choose(item, e);
          },
          onContextmenu: (e) => { moveCursor(shown.playlists.list, item.id); menu(e, item); },
        },
          h("span", { class: "fold", onClick: folder ? (e) => { e.stopPropagation(); fold(item, !item.open); } : undefined },
            folder && parts.arrow(item.open)),
          !single && parts.box(mark, `${verb} ${item.name}`, undefined, { tabindex: -1 }),
          h("span", { class: "clip grow name" }, item.name),
          !folder && (end(item.id) || h("span", { class: "muted figures" }, item.count.toLocaleString("en"))));
      },
      onKey(e, item, at) {
        if (e.key === " ") { if (!e.repeat) choose(item, e); }
        else if (isFoldKey(e)) foldKey(e, shown.playlists.list, at, (i) => i.depth, item.kind === "folder" ? item.open : undefined, (open) => fold(item, open));
        else return false;
        return true;
      },
      fill: () => shown.playlists.list.set(state.playlists.rows),
      paint: () => shown.playlists.list.paint(),
    };
    return h("div", {
      key: "playlists-" + key, id: "playlist-list", class: "list playlists", own: true, tabindex: 0, role: "tree",
      "aria-label": "Playlists", "aria-multiselectable": "true", "aria-disabled": String(!canTick()),
      mount: (el) => attach("playlists", el, spec),
    });
  }

  // --- tracks ----------------------------------------------------------------------

  const STATUS = {
    waiting: ["muted", "Waiting"], converting: ["", "Converting…"], done: ["tone-good", "Done"],
    same: ["tone-good", "Already converted"], failed: ["tone-error", "Failed"], missing: ["tone-error", "Missing"],
  };
  const statusOf = (id) => state.statuses[id] || state.statuses[(state.trackRows[id] || {}).twin];
  const hasStatuses = (s) => { for (const _ in s.statuses) return true; return false; };

  function status(kind) {
    if (!kind) return null;
    const [tone, text] = STATUS[kind];
    return h("span", { class: "status " + tone },
      tone === "tone-good" && parts.icon("check", 14),
      kind === "converting" && parts.icon("turning", 14, { class: "turning" }),
      h("span", { class: "clip" }, text));
  }

  /** "24-bit · 96 kHz → 48 kHz", shorter when it does not fit; a missing file has only that to say. */
  function sourceText(row, room) {
    const fits = (text) => text.length * 6.7 <= room;
    if (row.missing) return h("span", { class: "tone-error" }, row.note);
    if (!row.note) return h("span", { class: "soft" }, row.source || "—");
    const [before, after] = (fits(`${row.source} → ${row.note}`) ? `${row.source} → ${row.note}` : row.short).split("→");
    return [h("span", { class: "soft" }, before), h("span", { class: "tone-warn" }, `→${after}`)];
  }

  const columns = {
    gap: (width) => ({ id: "gap", width, label: "", cell: () => null }),
    tick: (verb) => ({ id: "tick", width: "44px", label: "", cell: (row, id) => parts.box(state.trackTicks[id], `${verb} ${row.title}`, undefined, { tabindex: -1 }) }),
    number: { id: "number", width: "44px", label: "#", cell: (row) => h("span", { class: "muted figures" }, row.n) },
    track: { id: "track", width: "minmax(0, 16fr)", label: "Track", sort: "track", cell: (row) => h("span", { class: "clip" }, row.title) },
    source: {
      id: "source", width: "minmax(180px, 9fr)", label: "Source file", sort: "source",
      cell(row, _id, room) {
        const format = room >= 170;  // else the text needs all of it
        return h("span", { class: "clip" }, format && h("span", { class: "format" }, row.format), " ", sourceText(row, room - (format ? 60 : 16)));
      },
    },
    rating: { id: "rating", width: "96px", label: "Rating", sort: "rating", cell: (row) => parts.stars(row.rating) },
    status: { id: "status", width: "128px", label: "Status", cell: (_row, id) => status(statusOf(id)) },
  };

  function tracks({ key, verb = "Include", stays = true, columns: choose, rowClass = () => "", end = () => null, menu: ownMenu }) {
    const fold = (id, open) => send("foldGroup", { id, open });
    const tick = (id, through) => canTick() && send("tickTrack", { id, through });
    let list, head, now = [], room = 0;  // now: the columns in use
    let query, sort;

    function menu(e, item) {
      if (ownMenu) return ui.openMenu(e, ownMenu(item));
      const mark = item.group ? state.groupTicks[item.id] : state.trackTicks[item.id];
      const all = state.tracks.query ? "Tick all tracks found" : "Tick all tracks";
      return ui.openMenu(e, !canTick() ? [] : [
        [mark === "on" ? "Untick" : "Tick", () => tick(item.id, false)],
        [all, () => send("tickAllTracks")],
        ["Untick all tracks", () => send("clearTracks")],
      ]);
    }

    function row(item, className, props, ...kids) {
      return h("div", {
        key: item.id, role: "row", class: className, ...props,
        onClick: (e) => {
          if (isMenuClick(e)) return;
          moveCursor(list, item.id);
          tick(item.id, e.shiftKey);
        },
        onContextmenu: (e) => { moveCursor(list, item.id); menu(e, item); },
      }, kids);
    }

    function groupCount(group) {
      let total = 0, done = 0, bad = 0;
      for (const id of group.rows) {
        const at = statusOf(id);
        if (at) total++;
        if (at === "done" || at === "same") done++;
        if (at === "failed" || at === "missing") bad++;
      }
      return total ? `${done} of ${total} done` + (bad ? `, ${bad} not converted` : "") : group.count;
    }

    function renderGroup(item) {
      const group = state.groups[item.id];
      const mark = state.groupTicks[item.id];
      return row(item, "group " + rowClass(item.id), {
        "aria-level": 1, "aria-expanded": String(group.open), "aria-selected": String(Boolean(mark)), title: group.name,
      },
        h("span", { class: "cell", role: "gridcell" },
          now[0].id === "tick" && parts.box(mark, `${verb} all of ${group.name}`, undefined, { tabindex: -1 })),
        h("span", { class: "fold", role: "gridcell", onClick: (e) => { e.stopPropagation(); fold(item.id, !group.open); } }, parts.arrow(group.open)),
        h("span", { class: "group-line", role: "gridcell", "aria-colspan": now.length - 2 },
          h("span", { class: "clip strong name" }, group.name),
          h("span", { class: "muted count" }, groupCount(group)),
          end(item.id)));
    }

    function renderTrack(item) {
      const data = state.trackRows[item.id];
      const at = statusOf(item.id);
      const left = hasStatuses(state) && !at;  // not part of this conversion
      return row(item, `track ${at === "converting" ? "active" : ""} ${left ? "left-out" : ""} ${rowClass(item.id)}`, {
        "aria-level": 2, "aria-selected": String(Boolean(state.trackTicks[item.id])),
        title: [data.title, [data.format, data.source].filter(Boolean).join(" · "),
          data.missing || !data.note ? data.note : `Will be reduced to ${data.note}`, "★".repeat(data.rating), at && STATUS[at][1], (state.marks[item.id] || {}).text, data.path].filter(Boolean).join("\n"),
      }, now.map((c) => h("span", { key: c.id, class: "cell cell-" + c.id, role: "gridcell" }, c.cell(data, item.id, room))));
    }

    function drawHead() {
      now = choose(state, list.spec.el.clientWidth);
      list.spec.el.style.setProperty("--columns", now.map((c) => c.width).join(" "));
      const { sort: by, reverse } = state.tracks;
      ui.draw(head, now.map((c) => h("span", {
        key: c.id, class: "cell cell-" + c.id, role: "columnheader",
        "aria-sort": c.sort ? (by !== c.sort ? "none" : reverse ? "descending" : "ascending") : undefined,
        "aria-label": c.id === "tick" ? verb : undefined,
      }, !c.sort ? c.label : h("button", {
        type: "button", disabled: !canTick(), title: by !== c.sort ? "Sort" : reverse ? "Back to playlist order" : "Sort the other way",
        onClick: () => send("sortTracks", { column: c.sort }),
      }, c.label, by === c.sort && h("svg", { viewBox: "0 0 8 8", width: 8, height: 8, "aria-hidden": "true" },
        h("path", { d: reverse ? "M0 2h8L4 7z" : "M0 6h8L4 1z", fill: "currentColor" }))))));
      const source = head.querySelector(".cell-source");
      room = source ? source.clientWidth : 0;
    }

    // --- following a conversion ---

    const stopFollowing = () => { if (follower.on) setFollowing(false); };

    function follow() {
      // A page loaded during a conversion paints once before the list is on it.
      // It paints again when it is, and only then can it scroll.
      if (!list.spec.el.isConnected) return;
      const running = hasStatuses(state);
      if (running !== follower.running) {
        follower.running = running;
        setFollowing(running);
      }
      if (!follower.on) return;
      for (const group of state.tracks.order) {
        const id = state.groups[group].rows.find((i) => state.statuses[i] === "converting");
        if (!id) continue;
        const wanted = state.groups[group].open ? id : group;
        if (wanted === follower.at) return;
        follower.at = wanted;
        const at = list.items.findIndex((i) => i.id === wanted);
        // A few of the next ones in view too.
        list.reveal(Math.min(at + 3, list.items.length - 1));
        list.reveal(at);
        return;
      }
    }

    const spec = {
      key: "tracks-" + key,
      stays,
      height: (item) => (item.group ? GROUP : TRACK),
      menu,
      render: (item) => (item.group ? renderGroup(item) : renderTrack(item)),
      onKey(e, item, at) {
        if (e.key !== " ") stopFollowing();
        if (e.key === " ") { if (!e.repeat) tick(item.id, e.shiftKey); }
        else if (isFoldKey(e)) foldKey(e, list, at, (i) => (i.group ? 0 : 1), item.group ? state.groups[item.id].open : undefined, (open) => fold(item.id, open));
        else return false;
        return true;
      },
      fill() {
        list = shown.tracks.list;
        const items = [];
        for (const id of state.tracks.order) {
          const group = state.groups[id];
          items.push({ id, group: true });
          if (group.open) for (const track of group.rows) items.push({ id: track, group: false });
        }
        const other = query !== state.tracks.query || sort !== state.tracks.sort + state.tracks.reverse;
        query = state.tracks.query;
        sort = state.tracks.sort + state.tracks.reverse;
        if (other) list.spec.el.scrollTop = 0;
        drawHead();
        list.set(items);
      },
      paint() {
        drawHead();
        follow();
        list.paint();
      },
    };

    return h("div", {
      key: "tracks-" + key, id: "track-list", class: "list tracks", own: true, tabindex: 0, role: "treegrid",
      "aria-label": "Tracks", "aria-multiselectable": "true", "aria-disabled": String(!canTick()),
      mount: (el) => {
        head = document.createElement("div");
        head.className = "head";
        head.setAttribute("role", "row");
        el.append(head);
        for (const type of ["wheel", "touchmove"]) el.addEventListener(type, stopFollowing, { passive: true });
        el.addEventListener("mousedown", (e) => e.target === el && stopFollowing());  // the scroll bar
        attach("tracks", el, spec);
      },
    });
  }

  function setFollowing(on) {
    follower.on = on;
    follower.at = "";
    const slot = document.getElementById("following");
    if (slot) sayFollowing(slot);
  }

  function sayFollowing(slot) {
    ui.draw(slot, follower.on ? "The list follows the conversion."
      : parts.link("Follow the conversion", () => { setFollowing(true); shown.tracks.el.focus(); shown.tracks.paint(); }));
  }

  const following = () => h("span", { key: "following", id: "following", class: "muted", own: true, mount: sayFollowing });

  // --- search boxes ------------------------------------------------------------------

  const boxes = { playlists: { action: "searchPlaylists" }, tracks: { action: "searchTracks" } };

  function search(name, props) {
    const box = boxes[name];
    const label = `Search ${name}`;
    const tell = (text) => {
      clearTimeout(box.timer);
      box.timer = 0;
      box.sent.push(text);
      send(box.action, { query: text });
    };
    return h("div", { key: "search", ...props, class: "search " + ((props || {}).class || "") }, parts.icon("lens"), h("input", {
      id: `${name}-search`, class: "field", type: "search", "aria-label": label, placeholder: label,
      autocomplete: "off", spellcheck: "false",
      mount: (el) => { Object.assign(box, { el, timer: 0, sent: [], known: state[name].query }); el.value = box.known; },
      onInput: (e) => {
        const text = e.target.value;
        clearTimeout(box.timer);
        box.timer = setTimeout(() => tell(text), text ? SEARCH_WAIT : 0);
      },
      onKeydown: (e) => {
        if (e.key === "Escape" && e.target.value) { e.target.value = ""; tell(""); }
        else if (e.key === "ArrowDown" || e.key === "Enter") shown[name].el.focus();
        else return;
        e.preventDefault();
      },
    }));
  }

  /** Python can change a search by itself, for another library. But an answer
   * to an older key must not undo what was typed since. */
  function syncSearch(name) {
    const box = boxes[name];
    const query = state[name].query;
    if (!box.el || query === box.known) return;
    box.known = query;
    const at = box.sent.indexOf(query);
    if (at >= 0) box.sent.splice(0, at + 1);
    else if (!box.timer) { box.sent = []; box.el.value = query; }
  }

  // --- side by side --------------------------------------------------------------------

  const NARROWEST = 200;  // as in lists.css
  let dragged = null;  // width while the divider moves

  function panes(s, left, right) {
    const width = dragged === null ? s.playlists.width : dragged;
    const pane = () => document.getElementById("left-pane");
    const now = () => Math.round(pane().getBoundingClientRect().width);
    const move = (to) => { dragged = Math.max(NARROWEST, Math.round(to)); pane().style.width = dragged + "px"; };
    const store = () => {  // what fits, not what was asked for
      if (dragged === null) return;
      dragged = null;
      send("movePlaylistDivider", { width: now() });
    };
    return h("div", { key: "panes", class: "panes" },
      h("section", { id: "left-pane", class: "pane", "aria-label": "Playlists", style: width === null ? {} : { width: width + "px" } }, left),
      h("div", {
        class: "divider", role: "separator", tabindex: 0, "aria-orientation": "vertical", "aria-label": "Width of the playlists",
        "aria-valuenow": width === null ? undefined : width, "aria-valuemin": NARROWEST,
        onPointerdown: (e) => { if (e.button === 0) { e.preventDefault(); e.currentTarget.setPointerCapture(e.pointerId); e.currentTarget.$from = now() - e.clientX; } },
        onPointermove: (e) => { if (e.currentTarget.hasPointerCapture(e.pointerId)) move(e.currentTarget.$from + e.clientX); },
        onPointerup: store,
        onPointercancel: store,
        onDblclick: () => send("movePlaylistDivider", { width: null }),
        onKeydown: (e) => {
          const step = { ArrowLeft: -16, ArrowRight: 16 }[e.key];
          if (!step) return;
          e.preventDefault();
          move(now() + step);
          store();
        },
      }),
      h("section", { class: "pane rest", "aria-label": "Tracks" }, right));
  }

  /** The list in a frame, with the sentence that takes the place of its rows. */
  const framed = (list, hint, props) => h("div", { ...props, class: "holder " + ((props || {}).class || "") },
    list, hint && h("div", { class: "hint soft path", role: "status" }, hint));

  // --- always up to date -------------------------------------------------------------------

  // A list whose screen is about to go stays as it is, for the way back.
  const update = (name, what) => () => {
    const one = shown[name];
    if (one && one.el.isConnected && one.screen === state.app.screen) one[what]();
  };
  ui.watch(["playlists"], update("playlists", "fill"));
  ui.watch(["app", "playlistTicks", "marks"], update("playlists", "paint"));
  ui.watch(["tracks", "groups", "trackRows"], update("tracks", "fill"));
  ui.watch(["app", "groupTicks", "trackTicks", "statuses", "marks"], update("tracks", "paint"));
  ui.watch(["playlists"], () => syncSearch("playlists"));
  ui.watch(["tracks"], () => syncSearch("tracks"));

  ui.command("find", () => {  // once more goes on to the tracks
    const playlists = document.getElementById("playlists-search");
    const again = playlists && document.activeElement === playlists;
    const box = (again && document.getElementById("tracks-search")) || playlists;
    if (box) { box.focus(); box.select(); }
  });
  ui.command("selectAll", () => {
    const at = document.activeElement;
    if (at.localName === "input") at.select();
    else if (!canTick()) return;
    else if (shown.playlists && at === shown.playlists.el) send("tickAllPlaylists");
    else if (shown.tracks && at === shown.tracks.el) send("tickAllTracks");
  });

  return { playlists, tracks, columns, search, following, panes, framed, hasStatuses, shown };
})();
