"use strict";
/* The bar at the bottom, preview, progress, reports */
(() => {
  const { step, button, link, meter, badge } = ui.parts;

  // --- the bar --------------------------------------------------------------------

  function reason(r) {
    const actions = { changeOutput: "Change…", reload: "Reload" };
    const names = { changeOutput: "changeOutput", reload: "reloadLibrary" };
    return h("div", { class: "why" },
      r.text && h("span", { class: r.tone === "plain" ? "muted" : `small tone-${r.tone}`, id: "why", role: "status" }, r.text),
      r.action && button(actions[r.action], () => ui.send(names[r.action])));
  }

  const start = (c) => button(c.button, () => ui.send("startConvert"),
    { id: "start", class: "primary large", disabled: !c.enabled, "aria-describedby": c.reason.text ? "why" : undefined });

  function choices(c, locked) {
    const limit = "Files above this limit are reduced. Files below it stay as they are.";
    const select = (label, value, action, options) => h("select", {
      class: "choice", "aria-label": label, title: limit, value, disabled: locked, onChange: (e) => ui.send(action, { value: e.target.value }),
    }, options.map(([id, text]) => h("option", { value: id }, text)));
    return h("div", { class: "stack choices" },
      step(3, "Convert to"),
      h("div", { class: "row" },
        h("div", { class: "segments", role: "group", "aria-label": "Format" },
          [["wav", "WAV"], ["aiff", "AIFF"]].map(([id, text]) => h("button", {
            type: "button", key: id, disabled: locked, "aria-pressed": c.format === id ? "true" : "false",
            onClick: () => c.format !== id && ui.send("setFormat", { value: id }),
          }, text))),
        h("span", { class: "muted" }, "up to"),
        select("Maximum bit depth", c.bitDepth, "setBitDepth", [["16", "16-bit"], ["24", "24-bit"]]),
        select("Maximum sample rate", c.sampleRate, "setSampleRate", [["44100", "44.1 kHz"], ["48000", "48 kHz"]])),
      h("p", { class: "muted" }, limit));
  }

  const target = (c, locked) => h("div", { class: "stack target" },
    step(null, "Save to"),
    h("div", { class: "row line" },
      h("span", { class: "strong clip", title: c.output }, c.output),
      button("Change…", () => ui.send("changeOutput"), { disabled: locked, "aria-label": "Change the output folder" })),
    c.outputError
      ? h("p", { class: "small tone-error path", title: c.outputError }, c.outputError.split("\n")[0])
      : h("div", { class: "row links" },
        h("span", { class: "muted clip", title: c.importFile }, "Import file for Rekordbox: " + c.importFile.split("/").pop()),
        link("Copy path", () => ui.send("copyImportPath")),
        c.canReveal && link("Show in Finder", () => ui.send("revealImport")),
        c.canManage && link("Manage converted library…", () => ui.send("openManage"))));

  const ready = (c, locked) => h("div", { key: "ready", class: "bar convert", tabindex: -1 },
    choices(c, !!locked), target(c, !!locked),
    h("div", { class: "go" },
      start(c),
      locked === "loading" ? h("div", { class: "why" }, meter(null, c.reason.text), h("span", { class: "muted", id: "why" }, c.reason.text)) : reason(c.reason)));

  const empty = (c) => h("div", { key: "empty", class: "bar convert waiting", tabindex: -1 },
    h("div", { class: "row steps" }, step(2, "Choose playlists"), step(3, "Convert to")),
    h("div", { class: "row" }, h("span", { class: "muted", id: "why" }, c.reason.text), start(c)));

  const running = (r) => h("div", { key: "run", class: "bar convert running", tabindex: -1 },
    h("div", { class: "grow stack" },
      h("div", { class: "row line" },
        h("span", { class: "big figures" }, r.title),
        h("span", { class: "soft clip grow", title: r.detail }, r.detail),
        h("span", { class: "muted figures" }, r.left)),
      meter(r.percent, "Conversion progress"),
      h("p", { class: "muted" }, r.hint)),
    button("Cancel", () => ui.send("cancelConversion"), { class: "large", disabled: r.cancelling }));

  ui.view("bottom", ["app", "convert", "run"], (s) => {
    if (s.run) return running(s.run);
    if (!s.convert || s.app.screen === "manage") return null;
    return s.app.screen === "empty" ? empty(s.convert) : ready(s.convert, s.app.locked);
  });
  // The button that had the focus may be gone with the old bar.
  ui.watch(["run"], () => {
    const bar = document.querySelector("#bottom .bar");
    if (bar && document.activeElement === document.body) bar.focus();
  });

  // --- preview ----------------------------------------------------------------------

  const shown = { dialog: 0, filter: "all" };  // of the open preview
  const filterOf = (d) => (d.props.filters.some((f) => f.id === shown.filter) ? shown.filter : "all");
  const rowsOf = (d) => {
    const filter = filterOf(d);
    return filter === "all" ? d.props.rows : d.props.rows.filter((row) => row.groups.includes(filter));
  };

  function choose(d, filter) {
    shown.filter = filter;
    ui.receive({ set: { dialogs: ui.state.dialogs } });  // draw again
    document.getElementById("preview-list").scrollTop = 0;
  }

  const rowHeight = (row) => (row.note || row.choice ? 48 : 38);
  const CHOICES = [["keep", "Keep my file"], ["overwrite", "Overwrite"]];

  function previewRow(row, answer) {
    const cell = (name, text, more) => h("span", { class: `${name} clip`, role: "gridcell", title: text || undefined }, text, more);
    return h("div", { key: row.id, class: "line-row" + (row.problem ? " problem" : row.groups.includes("write") || row.choice ? "" : " idle"), role: "row" },
      h("span", { class: "track clip", role: "gridcell", title: `${row.track}\n${row.path}` }, row.track),
      cell("action", row.action),
      cell("reason", row.reason),
      row.choice
        ? h("span", { class: "choose", role: "gridcell" }, h("span", { class: "segments", role: "group", "aria-label": `Your file for ${row.track}` },
          CHOICES.map(([id, text]) => h("button", {
            type: "button", tabindex: -1, "aria-pressed": row.choice === id ? "true" : "false", onClick: () => answer(id, { rows: [row.id] }),
          }, text))))
        : [h("span", { class: "result", role: "gridcell", title: row.result || undefined },
            h("span", { class: "clip" }, row.result),
            row.note && h("span", { class: "clip tiny tone-warn", title: row.note }, row.note)),
          cell("size figures", row.size)]);
  }

  ui.dialog("preview", {
    width: 960,
    render(d, answer) {
      const p = d.props;
      if (shown.dialog !== d.id) Object.assign(shown, { dialog: d.id, filter: "all" });
      const filter = filterOf(d);
      const rows = rowsOf(d).length;
      const line = filter !== "all" ? `Showing ${rows} of ${p.rows.length}.`
        : p.filters.some((f) => f.id === "attention") && p.rows.length > 1 ? "What needs attention is listed first." : "";
      return [
        h("p", { class: "summary soft" }, p.summary),
        p.conflicts && h("div", { class: "card conflicts" },
          h("span", { class: "grow path" }, p.conflicts),
          button(p.rows.filter((row) => row.choice).length > 1 ? "Keep all my files" : "Keep my file", () => answer("keep")),
          button(p.rows.filter((row) => row.choice).length > 1 ? "Overwrite all" : "Overwrite", () => answer("overwrite"), { class: "danger" })),
        h("div", { class: "row filters", role: "group", "aria-label": "Show" },
          p.filters.map((f) => h("button", {
            type: "button", key: f.id, class: "pill" + (f.id === "attention" ? " alert" : ""), "aria-pressed": f.id === filter ? "true" : "false", onClick: () => choose(d, f.id),
          }, f.text, " ", h("span", { class: "figures" }, f.count.toLocaleString("en-US"))))),
        h("div", { class: "framed preview", style: { "flex-basis": Math.min(460, p.rows.reduce((sum, row) => sum + rowHeight(row), 36)) + "px" } },
          h("div", { class: "line-row head", "aria-hidden": "true" },
            [["track", "Track"], ["action", "Action"], ["reason", "Reason"], ["result", "Result"], ["size", "Size"]]
              .map(([name, text]) => h("span", { class: `${name} clip` }, text))),
          h("div", { id: "preview-list", class: "list", role: "grid", "aria-label": "Files", own: true,
            "data-default": !!p.block })),  // Convert is off, so the focus starts here
        line && h("p", { class: "muted order" }, line),
        h("div", { class: "row foot" },
          h("p", { class: p.block ? "grow small tone-error" : "grow muted", role: "status" }, p.block || p.hint),
          h("div", { class: "buttons" },
            button("Back", () => answer("back"), { class: "tall" }),
            button(p.button, () => answer("convert"), { class: "primary tall", disabled: !!p.block, "data-default": true }))),
      ];
    },
    drawn(el, d, answer) {
      const at = el.querySelector("#preview-list");
      if (!at.$list) {
        at.$list = new ui.List({
          el: at,
          height: rowHeight,
          render: (row) => previewRow(row, answer),
          onKey(e, row) {
            const id = { ArrowLeft: "keep", ArrowRight: "overwrite" }[e.key];
            if (id && row.choice) answer(id, { rows: [row.id] });
            return !!id;
          },
        });
      }
      at.$list.set(rowsOf(d));
    },
  });

  // --- report -----------------------------------------------------------------------

  const problems = (rows) => h("div", { class: "framed scroll problems", tabindex: 0, role: "region", "aria-label": "What needs attention" },
    h("table", { class: "table" },
      h("thead", {}, h("tr", {}, ["Track", "Problem", "What to do"].map((text) => h("th", { scope: "col" }, text)))),
      h("tbody", {}, rows.map((row) => h("tr", {},
        h("td", { title: row.path }, row.track),
        h("td", { class: "strong tone-error" }, row.problem),
        h("td", {}, row.what, row.detail && h("div", { class: "muted selectable" }, row.detail)))))));

  const importSteps = (p, answer) => h("div", { class: "card" },
    h("h2", { class: "big" }, "Next: import into Rekordbox"),
    h("ol", { class: "todo" },
      h("li", {}, h("span", { class: "number", "aria-hidden": "true" }, 1), h("span", { class: "grow" }, "In Rekordbox, open Preferences → Advanced → Database.")),
      h("li", {}, h("span", { class: "number", "aria-hidden": "true" }, 2),
        h("span", { class: "grow" }, "Set ", h("span", { class: "strong" }, "Imported Library"), ` to this app’s import file, ${p.importFile}.`),
        button("Copy path", () => answer("copy"))),
      h("li", {}, h("span", { class: "number", "aria-hidden": "true" }, 3), h("span", { class: "grow path" }, p.importStep))));

  ui.dialog("done", {
    width: 720,
    heading: (d) => h("div", { class: "row verdict" }, badge(d.props.good ? "good" : "warn"),
      h("div", { class: "grow" },
        h("h1", { id: `dialog-${d.id}` }, d.title),
        h("p", { class: `path ${d.props.subTone === "warn" ? "tone-warn" : "soft"}` }, d.props.sub))),
    render: (d, answer) => {
      const p = d.props;
      return [
        p.lines.length > 0 && h("div", { class: "card scroll selectable path", tabindex: 0, role: "region", "aria-label": "Messages" }, p.lines.map((line) => h("p", {}, line))),
        p.problems.length > 0 && problems(p.problems),
        p.note && h("p", { class: "soft" }, p.note),
        p.steps ? importSteps(p, answer) : p.noSteps && h("p", { class: "soft" }, p.noSteps),
        h("div", { class: "buttons" },
          link("Open the usage guide", () => answer("guide"), { style: { "margin-right": "auto" } }),
          p.canReveal && button("Show in Finder", () => answer("reveal"), { class: "tall" }),
          button("Done", () => answer("done"), { class: "primary tall", "data-default": true })),
      ];
    },
  });
})();
