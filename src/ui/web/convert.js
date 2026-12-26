"use strict";
/* The bar at the bottom, preview, progress, reports */
(() => {
  const { step, button, link, meter, badge, icon } = ui.parts;

  // --- the bar --------------------------------------------------------------------

  const WAYS_OUT = { changeOutput: ["Change…", "changeOutput"], reload: ["Reload", "reloadLibrary"] };

  /** Why Convert is off, above the controls, with the button that helps. */
  function why(c, locked) {
    const { text, tone, action } = c.reason;
    if (c.enabled || !text) return null;  // else it is the button's tooltip
    const more = c.outputError;
    const ways = [action, more && locked !== "loading" && "changeOutput"].filter((a, i, all) => a && all.indexOf(a) === i);
    return h("div", { key: "why", class: "why" },
      locked === "loading" && meter(null, text),
      h("div", { class: "small grow" },
        h("p", { class: tone === "plain" ? "soft" : `tone-${tone}`, id: "why", role: "status" }, text),
        more && h("p", { class: (action === "changeOutput" ? "soft" : "tone-error") + " path", title: more }, more.split("\n")[0])),
      ways.map((way) => button(WAYS_OUT[way][0], () => ui.send(WAYS_OUT[way][1]), { key: way })));
  }

  /** Why the folder is not the one the user has saved, also when Convert is ready. */
  const standIn = (c, locked) => c.outputNote && h("div", { key: "stand-in", class: "why" },
    h("p", { class: "small grow tone-warn path", role: "status" }, c.outputNote),
    // With a bad folder the reason has this button already.
    !c.outputError && button("Change…", () => ui.send("changeOutput"), { disabled: locked }));

  // By its own width: the sidebar can take much of the window.
  const bar = document.getElementById("bottom");
  const fit = () => bar.classList.toggle("narrow", bar.clientWidth < 640);
  // In the next frame, as this may change sizes that are being measured now.
  new ResizeObserver(() => requestAnimationFrame(fit)).observe(bar);

  const start = (c) => button(c.button, () => ui.send("startConvert"), {
    id: "start", class: "primary large go", disabled: !c.enabled,
    title: c.reason.text || undefined, "aria-describedby": !c.enabled && c.reason.text ? "why" : undefined,
  });

  function choices(c, locked) {
    const select = (label, value, action, options) => h("span", { class: "choice" }, h("select", {
      "aria-label": label, title: "Files above this limit are reduced. Files below it stay as they are.",
      value, disabled: locked, onChange: (e) => ui.send(action, { value: e.target.value }),
    }, options.map(([id, text]) => h("option", { value: id }, text))), icon("down", 12));
    return h("div", { class: "quality" },
      h("div", { class: "segments", role: "group", "aria-label": "Format" },
        [["wav", "WAV"], ["aiff", "AIFF"]].map(([id, text]) => h("button", {
          type: "button", key: id, disabled: locked, "aria-pressed": c.format === id ? "true" : "false",
          onClick: () => c.format !== id && ui.send("setFormat", { value: id }),
        }, text))),
      h("span", { class: "muted upto" }, "up to"),
      select("Maximum bit depth", c.bitDepth, "setBitDepth", [["16", "16-bit"], ["24", "24-bit"]]),
      select("Maximum sample rate", c.sampleRate, "setSampleRate", [["44100", "44.1 kHz"], ["48000", "48 kHz"]]));
  }

  const target = (c, locked) => h("div", { class: "target" },
    h("span", { class: "muted", "aria-hidden": "true" }, "Save to"),
    h("span", { class: "choice" }, h("button", {
      type: "button", id: "folder", title: c.output, "aria-haspopup": "menu", "aria-label": `Save to ${c.output}`,
      onClick: (e) => ui.openMenu(e, [
        ["Change folder…", () => ui.send("changeOutput"), locked],
        ["Show in Finder", () => ui.send("revealImport"), !c.canReveal],
        ["Copy path of the import file", () => ui.send("copyImportPath"), !!c.outputError],
      ], { over: e.currentTarget, about: c.output }),
    }, icon("folder"), h("span", { class: "clip" }, c.output.split("/").pop() || c.output)), icon("down", 12)));

  const ready = (c, locked) => h("div", { key: "ready", class: "bar convert", tabindex: -1 },
    standIn(c, !!locked),
    why(c, locked),
    h("div", { class: "controls" }, h("div", { class: "setup" }, choices(c, !!locked), target(c, !!locked)), start(c)));

  const empty = (c) => h("div", { key: "empty", class: "bar convert waiting", tabindex: -1 },
    h("div", { class: "row steps" }, step(2, "Choose playlists"), step(3, "Convert to")),
    h("div", { class: "row" }, h("span", { class: "muted", id: "why" }, c.reason.text), start(c)));

  const running = (r) => h("div", { key: "run", class: "bar convert running", tabindex: -1 },
    h("div", { class: "grow stack" },
      h("div", { class: "row" },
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

  // A row has two lines, and more when its reason needs them: a reason is never cut.
  // They are measured in the page, all at once, as there can be thousands of rows.
  let reasons = { width: 0, heights: new Map() };
  const rowHeight = (row) => Math.max(52, 36 + reasons.heights.get(row.reason));

  function measure(at, rows) {
    if (reasons.width !== at.clientWidth) reasons = { width: at.clientWidth, heights: new Map() };
    const fresh = new Map(rows.filter((row) => !reasons.heights.has(row.reason)).map((row) => [row.reason, row]));
    if (!fresh.size) return;
    const probe = document.createElement("div");
    probe.className = "probe";
    probe.style.width = at.clientWidth + "px";
    at.append(probe);
    ui.draw(probe, [...fresh.values()].map((row) => previewRow(row)));
    for (const el of probe.querySelectorAll(".reason")) reasons.heights.set(el.textContent, el.offsetHeight);
    probe.remove();
  }

  function fillPreview(at, rows) {
    measure(at, rows);
    const head = 34;  // with the frame
    at.parentElement.style.flexBasis = Math.min(460, rows.reduce((sum, row) => sum + rowHeight(row), head)) + "px";
    at.$list.set(rows);
  }

  const CHOICES = [["keep", "Keep my file"], ["overwrite", "Overwrite"]];

  function previewRow(row, answer) {
    return h("div", { key: row.id, class: "line-row" + (row.problem ? " problem" : row.groups.includes("write") || row.choice ? "" : " idle"), role: "row" },
      h("span", { class: "track", role: "gridcell", title: `${row.track}\n${row.path}` }, row.track),
      h("span", { class: "what", role: "gridcell" },
        h("span", { class: "action" }, row.action), " ", h("span", { class: "reason small" }, row.reason)),
      row.choice
        ? h("span", { class: "choose", role: "gridcell" }, h("span", { class: "segments", role: "group", "aria-label": `Your file for ${row.track}` },
          CHOICES.map(([id, text]) => h("button", {
            type: "button", tabindex: -1, "aria-pressed": row.choice === id ? "true" : "false", onClick: () => answer(id, { rows: [row.id] }),
          }, text))))
        : [h("span", { class: "result", role: "gridcell" },
            h("span", {}, row.result), " ", row.note && h("span", { class: "small tone-warn" }, row.note)),
          h("span", { class: "size figures", role: "gridcell" }, row.size)]);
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
        h("p", { class: "soft" }, p.summary),
        p.conflicts && h("div", { class: "card conflicts" },
          h("span", { class: "grow path" }, p.conflicts),
          button(p.rows.filter((row) => row.choice).length > 1 ? "Keep all my files" : "Keep my file", () => answer("keep")),
          button(p.rows.filter((row) => row.choice).length > 1 ? "Overwrite all" : "Overwrite", () => answer("overwrite"), { class: "danger" })),
        h("div", { class: "row filters", role: "group", "aria-label": "Show" },
          p.filters.map((f) => h("button", {
            type: "button", key: f.id, class: "pill" + (f.id === "attention" ? " alert" : ""), "aria-pressed": f.id === filter ? "true" : "false", onClick: () => choose(d, f.id),
          }, f.text, " ", h("span", { class: "figures" }, f.count.toLocaleString("en-US"))))),
        h("div", { class: "framed preview" },
          h("div", { class: "line-row head", "aria-hidden": "true" },
            [["track", "Track"], ["what", "What happens"], ["result", "Result"], ["size", "Size"]]
              .map(([name, text]) => h("span", { class: name }, text))),
          h("div", { id: "preview-list", class: "list", role: "grid", "aria-label": "Files", own: true,
            "data-default": !!p.block })),  // Convert is off, so the focus starts here
        line && h("p", { class: "muted order" }, line),
        h("div", { class: "row foot" },
          h("p", { class: p.block ? "grow small tone-error" : "grow muted", role: "status" }, p.block || p.hint),
          h("div", { class: "buttons" },
            button("Back", () => answer("back")),
            button(p.button, () => answer("convert"), { class: "primary", disabled: !!p.block, "data-default": true }))),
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
        // Another width wraps the reasons elsewhere. In the next frame, as this changes sizes.
        new ResizeObserver(() => requestAnimationFrame(() => {
          if (at.isConnected && at.clientWidth !== reasons.width) fillPreview(at, at.$list.items);
        })).observe(at);
      }
      fillPreview(at, rowsOf(d));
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
          p.canReveal && button("Show in Finder", () => answer("reveal")),
          button("Done", () => answer("done"), { class: "primary", "data-default": true })),
      ];
    },
  });
})();
