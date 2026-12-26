"use strict";
/* The page's core: state from Python, drawing, lists, dialogs, menus.
 *
 *   ui.state                 what Python last sent, by section (messages.py)
 *   ui.send(action, data)    tell Python; it answers with new state
 *   ui.view(slot, needs, fn) redraw a slot of index.html when a section changes
 *   ui.dialog(kind, spec)    how to draw one kind of dialog
 *   ui.command(name, fn)     what a menu item does in the page
 *   h(tag, props, ...kids)   one element; strings are always text, never HTML
 */
const ui = (() => {
  const state = {
    app: null, library: null, playlists: null, tracks: null, convert: null, run: null,
    manage: null, dialogs: [], notice: null,
    playlistTicks: {}, groups: {}, groupTicks: {}, trackRows: {}, trackTicks: {}, statuses: {}, marks: {},
  };
  const views = [];
  const commands = {};
  const kinds = {};

  // --- elements ------------------------------------------------------------
  // h() describes an element, patch() makes the page look like it. Elements
  // are kept where tag and key match, so focus, scrolling and typing survive.

  const SVG = "http://www.w3.org/2000/svg";
  const SVG_TAGS = new Set(["svg", "path", "circle"]);

  function h(tag, props, ...kids) {
    return { tag, props: props || {}, kids: kids.flat(Infinity).filter((k) => k !== null && k !== undefined && k !== false && k !== "") };
  }

  function make(v) {
    if (typeof v !== "object") return document.createTextNode(String(v));
    const el = SVG_TAGS.has(v.tag) ? document.createElementNS(SVG, v.tag) : document.createElement(v.tag);
    el.$props = {};
    update(el, v);
    if (v.props.mount) v.props.mount(el);  // once, for something that fills it itself
    return el;
  }

  function same(el, v) {
    if (typeof v !== "object") return el.nodeType === 3;
    return el.nodeType === 1 && el.localName === v.tag && (el.$props || {}).key === v.props.key;
  }

  function setProp(el, name, value) {
    if (name === "key" || name === "mount") return;
    if (name.startsWith("on")) {
      const type = name.slice(2).toLowerCase();
      el.$on = el.$on || {};
      if (!(type in el.$on)) el.addEventListener(type, (e) => el.$on[type] && el.$on[type](e));
      el.$on[type] = value;
    } else if (name === "style") {
      el.style.cssText = "";
      Object.entries(value || {}).forEach(([k, val]) => el.style.setProperty(k, val));
    } else if (name === "value") {
      // Typing goes ahead of Python: never overwrite a box being typed in.
      if (value !== undefined && el.value !== value && document.activeElement !== el) el.value = value;
      if (el.localName === "select" && value !== undefined) el.value = value;
    } else if (value === undefined || value === null || value === false) {
      el.removeAttribute(name);
    } else {
      el.setAttribute(name, value === true ? "" : String(value));
    }
  }

  function update(el, v) {
    const old = el.$props;
    for (const name in old) if (!(name in v.props)) setProp(el, name, undefined);
    for (const name in v.props) {
      if (name !== "value" && old[name] !== v.props[name]) setProp(el, name, v.props[name]);
    }
    el.$props = v.props;
    if (!v.props.own) fill(el, v.kids);  // "own": something else fills it
    if ("value" in v.props) setProp(el, "value", v.props.value);  // a select needs its options first
  }

  function fill(parent, kids) {
    const keyed = new Map();
    for (const el of parent.childNodes) if (el.$props && el.$props.key !== undefined) keyed.set(el.$props.key, el);
    let at = parent.firstChild;
    for (const v of kids) {
      const key = typeof v === "object" ? v.props.key : undefined;
      const found = key === undefined ? at : keyed.get(key);
      if (found && same(found, v)) {
        if (found === at) at = at.nextSibling;
        else parent.insertBefore(found, at);
        if (typeof v === "object") update(found, v);
        else if (found.data !== String(v)) found.data = String(v);
      } else {
        parent.insertBefore(make(v), at);
      }
    }
    while (at) {
      const next = at.nextSibling;
      at.remove();
      at = next;
    }
  }

  const draw = (el, content) => fill(el, [content].flat(Infinity).filter(Boolean));

  // --- state in, actions out --------------------------------------------------

  function receive(patch) {
    const changed = new Set();
    for (const [name, value] of Object.entries(patch.set || {})) {
      state[name] = value;
      changed.add(name);
    }
    for (const [name, changes] of Object.entries(patch.merge || {})) {
      for (const [key, value] of Object.entries(changes)) {
        if (value === null) delete state[name][key];
        else state[name][key] = value;
      }
      changed.add(name);
    }
    for (const view of views) if (view.needs.some((n) => changed.has(n))) view.run();
  }

  function view(slot, needs, render) {
    const el = document.getElementById(slot);
    views.push({ needs, run: () => state.app && draw(el, render(state)) });
  }

  /** Run *fn* itself when one of the sections changes; for lists. */
  const watch = (needs, fn) => views.push({ needs, run: () => state.app && fn(state) });

  // Numbered, as the bridge may swap two quick ones. A page that is loaded again
  // counts from 1, so it needs another name.
  const page = String(Math.random());
  let sent = 0;
  const send = (action, data) => window.pywebview.api.send(page, ++sent, action, data || {});
  const command = (name, fn) => { commands[name] = fn; };
  const runCommand = (name) => { if (!state.dialogs.length && commands[name]) commands[name](); };

  // --- shared pieces -----------------------------------------------------------

  const SIGNS = {
    down: "M4 6l4 4 4-4", right: "M6 4l4 4-4 4", folder: "M2 12.5v-9h4l1.5 2H14v7z",
    lens: "M7 11.5a4.5 4.5 0 100-9 4.5 4.5 0 000 9zM10.4 10.4L13.5 13.5",
    sliders: "M2.5 4.5h7M12.5 4.5h1M2.5 11.5h1M6.5 11.5h7M11 3v3M5 10v3",
    check: "M3 8.5l3 3 7-7", turning: "M8 2a6 6 0 106 6",
  };
  const icon = (name, size = 16, props) => h("svg", { viewBox: "0 0 16 16", width: size, height: size, "aria-hidden": "true", ...props },
    h("path", { d: SIGNS[name], fill: "none", stroke: "currentColor", "stroke-width": 16 / size * 1.4, "stroke-linecap": "round", "stroke-linejoin": "round" }));

  const parts = {
    icon,
    step: (number, text) => h("h2", { class: "step" }, number && h("span", { class: "number" }, number), text),
    button: (text, onClick, props) => h("button", { type: "button", ...props, class: "button " + ((props || {}).class || ""), onClick }, text),
    link: (text, onClick, props) => h("button", { type: "button", ...props, class: "link", onClick }, text),
    /** tick: "on", "some" or undefined. Lists handle keys themselves, so their boxes take no focus. */
    box: (tick, label, onClick, props) => h("button", {
      type: "button", class: "box", role: "checkbox", "aria-label": label,
      "aria-checked": tick === "on" ? "true" : tick === "some" ? "mixed" : "false", onClick, ...props,
    }),
    arrow: (open) => icon(open ? "down" : "right", 12, { style: { flex: "none", color: "var(--muted)" } }),
    badge: (kind) => {  // the round sign of a finish: "good" or "warn"
      const d = kind === "good" ? "M12 20.5l5.5 5.5L28.5 14" : "M20 11v11M20 28.5v.5";
      return h("svg", { viewBox: "0 0 40 40", width: 40, height: 40, "aria-hidden": "true", style: { flex: "none" } },
        h("circle", { cx: 20, cy: 20, r: 19, fill: `var(--${kind}-ground)` }),
        h("path", { d, fill: "none", stroke: kind === "good" ? "var(--good)" : "var(--warn)", "stroke-width": 3, "stroke-linecap": "round", "stroke-linejoin": "round" }));
    },
    stars: (n) => n > 0 && h("span", { role: "img", "aria-label": `${n} of 5 stars`, style: { color: "var(--star)", "letter-spacing": "1px" } }, "★".repeat(n)),
    meter: (percent, label) => h("div", {
      class: percent === null ? "meter unknown" : "meter", role: "progressbar", "aria-label": label,
      "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuenow": percent === null ? undefined : Math.round(percent),
    }, h("div", { style: percent === null ? {} : { width: percent + "%" } })),
  };

  // --- long lists ----------------------------------------------------------------

  /** A scrolling list that only has the rows in view.
   *
   * spec: el (class "list"), height(item), render(item, isCursor) -> h() with a
   * key, onKey(event, item, index) -> true when it handled the key.
   * The cursor is the row the keyboard is on; it stays on its key.
   * What el already holds stays above the rows, like a sticky row of heads.
   */
  class List {
    constructor(spec) {
      this.spec = spec;
      this.items = [];
      this.tops = [0];
      this.cursor = 0;
      this.rows = document.createElement("div");
      this.rows.className = "rows";
      spec.el.append(this.rows);
      spec.el.tabIndex = 0;
      // Both can still come after the list has left the page, and its rows the state.
      const repaint = () => { if (spec.el.isConnected) this.paint(); };
      spec.el.addEventListener("scroll", repaint, { passive: true });
      spec.el.addEventListener("keydown", (e) => this.key(e));
      new ResizeObserver(repaint).observe(spec.el);
    }

    /** Show other items. What is in view stays where it is, unless at the top. */
    set(items) {
      const { el } = this.spec;
      const was = this.items[this.cursor];
      const above = el.scrollTop > 0 ? this.indexAt(el.scrollTop) : -1;
      const top = this.items[above];
      const cut = el.scrollTop - this.tops[Math.max(0, above)];
      this.items = items;
      this.tops = [0];
      for (const item of items) this.tops.push(this.tops[this.tops.length - 1] + this.spec.height(item));
      const at = was ? items.findIndex((i) => i.id === was.id) : -1;
      this.cursor = at >= 0 ? at : Math.max(0, Math.min(this.cursor, items.length - 1));
      this.rows.style.height = this.tops[items.length] + "px";
      const stays = top ? items.findIndex((i) => i.id === top.id) : -1;
      if (stays >= 0) el.scrollTop = this.tops[stays] + cut;
      this.paint();
    }

    indexAt(y) {
      let low = 0;
      let high = this.items.length;
      while (low < high) {
        const middle = (low + high) >> 1;
        if (this.tops[middle + 1] <= y) low = middle + 1;
        else high = middle;
      }
      return low;
    }

    paint() {
      const { el, render, height } = this.spec;
      const first = Math.max(0, this.indexAt(el.scrollTop) - 8);
      const last = Math.min(this.items.length, this.indexAt(el.scrollTop + el.clientHeight) + 9);
      const kids = [];
      for (let i = first; i < last; i++) {
        const v = render(this.items[i], i === this.cursor);
        v.props.id = this.rowId(i);
        v.props.class = (v.props.class || "") + (i === this.cursor ? " cursor" : "");
        v.props.style = { ...v.props.style, top: this.tops[i] + "px", height: height(this.items[i]) + "px" };
        v.props["aria-posinset"] = i + 1;
        v.props["aria-setsize"] = this.items.length;
        kids.push(v);
      }
      fill(this.rows, kids);
      if (this.items.length) el.setAttribute("aria-activedescendant", this.rowId(this.cursor));
      else el.removeAttribute("aria-activedescendant");
    }

    rowId(i) { return `${this.spec.el.id}-${i}`; }

    move(to) {
      this.cursor = Math.max(0, Math.min(to, this.items.length - 1));
      this.reveal(this.cursor);
      this.paint();
    }

    /** Scroll a row into view, no further than needed. */
    reveal(i) {
      const { el } = this.spec;
      const room = el.clientHeight - this.rows.offsetTop;
      if (this.tops[i] < el.scrollTop) el.scrollTop = this.tops[i];
      else if (this.tops[i + 1] > el.scrollTop + room) el.scrollTop = this.tops[i + 1] - room;
    }

    /** The row one page below or above the cursor; the cursor's row stays in view. */
    page(down) {
      const { tops, cursor } = this;
      const height = this.spec.el.clientHeight;
      if (down) return Math.max(cursor + 1, this.indexAt(tops[cursor] + height) - 1);
      const top = tops[cursor + 1] - height;
      const at = this.indexAt(top);
      return Math.min(cursor - 1, tops[at] < top ? at + 1 : at);
    }

    key(e) {
      if (e.target !== this.spec.el) return;  // a button in the heads has its own keys
      if (e.metaKey || e.ctrlKey || e.altKey || !this.items.length) return;
      const steps = { ArrowUp: -1, ArrowDown: 1 };
      if (this.spec.onKey && this.spec.onKey(e, this.items[this.cursor], this.cursor)) e.preventDefault();
      else if (e.key in steps) { this.move(this.cursor + steps[e.key]); e.preventDefault(); }
      else if (e.key === "PageUp" || e.key === "PageDown") { this.move(this.page(e.key === "PageDown")); e.preventDefault(); }
      else if (e.key === "Home") { this.move(0); e.preventDefault(); }
      else if (e.key === "End") { this.move(this.items.length - 1); e.preventDefault(); }
    }
  }

  // --- menus -------------------------------------------------------------

  let menuFrom = null;

  function closeMenu() {
    draw(document.getElementById("menu"), []);
    if (menuFrom) menuFrom.focus();
    menuFrom = null;
  }

  /** items: [text, onClick, disabled, key], where key is what a Mac's menu bar
   * shows for it; null draws a line. From a right-click the menu opens at the
   * mouse. From a button, {under} or {over} is that button, and *about* stands on top. */
  function openMenu(event, items, { under, over, about } = {}) {
    event.preventDefault();
    if (!items.length) return;
    const button = under || over;
    menuFrom = button || document.activeElement;
    const slot = document.getElementById("menu");
    draw(slot, h("div", { class: "veil", style: { background: "none" }, onMousedown: (e) => {
      if (e.target !== e.currentTarget) return;
      e.preventDefault();  // it would take the focus away again
      closeMenu();
    } },
      h("div", { class: "menu", role: "menu", tabindex: -1, "aria-label": button && button.getAttribute("aria-label"), onKeydown: menuKey },
        about && h("div", { class: "about muted path" }, about), about && h("hr", {}),
        items.map((item) => (!item ? h("hr", {}) : h("button", {
          type: "button", role: "menuitem", disabled: item[2], onClick: () => { closeMenu(); item[1](); },
        }, item[0], item[3] && state.app.mac && h("span", { class: "muted", "aria-hidden": "true" }, item[3])))))));
    const menu = slot.querySelector(".menu");
    let [left, top] = [event.clientX, event.clientY];
    if (button) {
      const place = button.getBoundingClientRect();
      menu.style.minWidth = Math.min(320, place.width) + "px";
      left = place.left;
      top = under ? place.bottom + 4 : place.top - menu.offsetHeight - 4;
    }
    menu.style.left = Math.max(8, Math.min(left, innerWidth - menu.offsetWidth - 8)) + "px";
    menu.style.top = Math.max(8, Math.min(top, innerHeight - menu.offsetHeight - 8)) + "px";
    (menu.querySelector("button:not(:disabled)") || menu).focus();
  }

  function menuKey(e) {
    const all = [...e.currentTarget.querySelectorAll("button:not(:disabled)")];
    const at = all.indexOf(document.activeElement);
    if (e.key === "Escape" || e.key === "Tab") closeMenu();
    else {
      const last = all.length - 1;
      const to = { ArrowDown: at < last ? at + 1 : 0, ArrowUp: at > 0 ? at - 1 : last, Home: 0, End: last }[e.key];
      if (to === undefined) return;
      if (all[to]) all[to].focus();
    }
    e.preventDefault();
    e.stopPropagation();
  }

  // --- dialogs --------------------------------------------------------------------------

  /** spec: width, render(dialog, answer) -> content below the title,
   * heading(dialog) instead of the title, drawn(el, dialog, answer) for what
   * fills itself, like a List. Mark one button "data-default": it has the focus
   * and Return presses it. */
  const dialog = (kind, spec) => { kinds[kind] = spec; };
  const focusBefore = [];  // for each open dialog, what had the focus before it
  let rescue = () => {};

  /** *fn* gives the focus a place when what had it is gone. */
  const onLostFocus = (fn) => { rescue = fn; };

  function drawDialogs() {
    const slot = document.getElementById("dialogs");
    while (focusBefore.length < state.dialogs.length) focusBefore.push(document.activeElement);
    const answerTo = (d) => (name, data) => send("dialogAnswer", { id: d.id, answer: name, data: data || {} });
    draw(slot, state.dialogs.map((d) => {
      const spec = kinds[d.kind];
      const answer = answerTo(d);
      return h("div", { key: d.id, class: "veil" },
        h("div", {
          class: "dialog", role: "dialog", "aria-modal": "true", "aria-labelledby": `dialog-${d.id}`,
          style: { width: (spec.width || 460) + "px" }, tabindex: -1, onKeydown: (e) => dialogKey(e, answer),
        }, spec.heading ? spec.heading(d) : h("h1", { id: `dialog-${d.id}` }, d.title), spec.render(d, answer)));
    }));
    state.dialogs.forEach((d, i) => {
      const { drawn } = kinds[d.kind];
      if (drawn) drawn(slot.children[i].firstElementChild, d, answerTo(d));
    });
    document.getElementById("window").setAttribute("aria-hidden", state.dialogs.length ? "true" : "false");
    const top = slot.lastElementChild;
    const back = focusBefore[state.dialogs.length];
    focusBefore.length = state.dialogs.length;
    if (top && top.contains(document.activeElement)) return;
    if (back && back.isConnected && (!top || top.contains(back))) back.focus();
    if (top && !top.contains(document.activeElement)) {
      (top.querySelector("[data-default]:not(:disabled)") || top.firstElementChild).focus();
    } else if (back && document.activeElement === document.body) rescue();
  }

  function dialogKey(e, answer) {
    const box = e.currentTarget;
    if (e.key === "Escape") answer("cancel");
    else if (e.key === "Enter" && !e.target.closest("button, select")) {
      const button = box.querySelector("[data-default]:not(:disabled)");
      if (button) button.click();
    } else return;
    e.preventDefault();
    e.stopPropagation();
  }

  /** Tab, done here because on a Mac it skips buttons by default. Stays inside
   * the dialog on top. Things that a list handles have tabindex -1. */
  function moveFocus(e) {
    if (e.key !== "Tab" || e.metaKey || e.ctrlKey || e.altKey || e.defaultPrevented) return;
    e.preventDefault();
    const scope = document.getElementById("dialogs").lastElementChild || document.getElementById("window");
    const all = [...scope.querySelectorAll("button, input, select, [tabindex]")]
      .filter((el) => !el.disabled && el.tabIndex >= 0 && el.offsetParent);
    if (!all.length) return;
    // Where the focus is now need not be in the list, so compare places.
    const here = document.activeElement;
    const after = all.filter((el) => here.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING);
    const before = all.filter((el) => here.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_PRECEDING);
    const next = e.shiftKey ? before[before.length - 1] || all[all.length - 1] : after[0] || all[0];
    next.focus();
    if (next.select) next.select();
  }

  /** Clicking a button gives it the focus, as in other browsers; on a Mac it
   * does not. Those with tabindex -1 belong to a list, which keeps the focus. */
  function focusClicked(e) {
    const button = e.target.closest("button");
    if (button && button.tabIndex >= 0) button.focus();
  }

  const TITLE_BAR = 52;  // px at the top of the window that move it, as a title bar would

  /** The page fills the window up to its top edge, so an empty place there has
   * to do what a title bar does. */
  function useTitleBar(e) {
    if (!state.app.mac || e.button !== 0 || e.ctrlKey || e.clientY > TITLE_BAR) return;
    if (e.target.closest("button, input, select, [tabindex], .selectable")) return;
    e.preventDefault();
    if (e.detail <= 2) send("titleBar", { double: e.detail === 2 });
  }

  /** A held key ticks and presses once: what it opened is not answered by it. */
  function ignoreHeldKey(e) {
    if (!e.repeat || (e.key !== "Enter" && e.key !== " ") || e.target.localName === "input") return;
    e.preventDefault();
    e.stopPropagation();
  }

  /** The browser would show a file that is dropped on the window, in place of the page. */
  const refuseFiles = (e) => { if (e.dataTransfer && [...e.dataTransfer.types].includes("Files")) e.preventDefault(); };

  dialog("message", {
    render: (d, answer) => [
      h("div", { class: "soft path selectable", style: { "white-space": "pre-wrap" } }, d.props.text),
      h("div", { class: "buttons" }, parts.button("OK", () => answer("ok"), { class: "primary", "data-default": true })),
    ],
  });
  const question = {
    render: (d, answer) => [
      h("div", { class: "soft path", style: { "white-space": "pre-wrap" } }, d.props.text),
      h("div", { class: "buttons" },
        parts.button(d.props.no, () => answer("no"), { "data-default": true }),
        parts.button(d.props.yes, () => answer("yes"), { class: "danger" })),
    ],
  };
  dialog("question", question);
  dialog("close", question);

  function start() {
    views.push({ needs: ["dialogs"], run: drawDialogs });
    view("notice", ["notice"], (s) => s.notice && h("span", { class: "tone-" + s.notice.tone }, s.notice.text));
    addEventListener("keydown", ignoreHeldKey, true);
    addEventListener("keydown", moveFocus);
    addEventListener("mousedown", useTitleBar);
    addEventListener("dragover", refuseFiles);
    addEventListener("drop", refuseFiles);
    addEventListener("click", focusClicked, true);
    addEventListener("contextmenu", (e) => { if (!e.defaultPrevented) e.preventDefault(); });
    send("ready");
  }
  // pywebview adds its bridge after the page has loaded.
  addEventListener("load", () => (window.pywebview && window.pywebview.api && window.pywebview.api.send
    ? start() : addEventListener("pywebviewready", start, { once: true })));

  return { state, h, draw, view, watch, send, receive, command, runCommand, dialog, onLostFocus, openMenu, parts, List };
})();
const { h } = ui;
