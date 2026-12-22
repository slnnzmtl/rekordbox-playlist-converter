"use strict";
/* Welcome, usage guide, update notice, XML chooser */
(() => {
  const { button, link, box } = ui.parts;

  const steps = (section) => h(section.numbered ? "ol" : "ul", { class: "guide-steps" },
    section.steps.map((s) => h("li", {},
      s.title && h("div", { class: "strong" }, s.title),
      s.body && h("div", { class: "soft" }, s.body))));

  ui.dialog("welcome", {
    width: 600,
    heading: (d) => h("div", { class: "welcome stack" },
      h("h1", { id: `dialog-${d.id}` }, d.title),
      h("p", { class: "soft" }, d.props.intro)),
    render: (d, answer) => {
      const { statistics } = d.props;
      const toggle = () => answer("statistics", { on: !statistics });
      return [
        h("div", { class: "card welcome-steps" }, d.props.sections[0].steps.map((s, i) => h("div", {},
          h("span", { class: "number" }, i + 1),
          h("div", { class: "grow" }, h("div", { class: "strong" }, s.title), h("div", { class: "soft" }, s.body))))),
        h("div", { class: "welcome-offer" },
          box(statistics ? "on" : undefined, d.props.offer, toggle, { "aria-describedby": "welcome-privacy" }),
          h("div", { class: "grow" },
            h("div", { onClick: toggle }, d.props.offer),
            h("div", { id: "welcome-privacy", class: "muted" }, d.props.privacy))),
        h("div", { class: "buttons" },
          h("span", { class: "muted welcome-footer" }, d.props.footer),
          button("Open full guide…", () => answer("guide")),
          button("Get started", () => answer("start"), { class: "primary", "data-default": true })),
      ];
    },
  });

  // The guide scrolls by keyboard wherever the focus is in its dialog.
  function scrollGuide(e) {
    const text = e.currentTarget.querySelector(".guide-text");
    const page = text.clientHeight - 40;
    const steps = { ArrowDown: 40, ArrowUp: -40, PageDown: page, PageUp: -page, Home: -text.scrollHeight, End: text.scrollHeight };
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.key in steps) text.scrollTop += steps[e.key];
    else if (e.key === " " && e.target === text) text.scrollTop += e.shiftKey ? -page : page;
    else return;
    e.preventDefault();
  }

  function jumpTo(e, index) {
    const text = e.currentTarget.closest(".guide").querySelector(".guide-text");
    text.scrollTop = text.querySelectorAll("section")[index].offsetTop;
    text.focus();  // Safari gives a clicked button no focus
  }

  ui.dialog("guide", {
    width: 820,
    render: (d, answer) => h("div", { class: "guide", onKeydown: scrollGuide },
      h("div", { class: "guide-columns" },
        h("nav", { "aria-label": "Sections" }, d.props.sections.map((s, i) =>
          h("button", { type: "button", onClick: (e) => jumpTo(e, i) }, s.heading))),
        h("div", { class: "guide-text selectable", tabindex: 0, role: "region", "aria-label": "Guide" },
          h("p", {}, d.props.intro),
          d.props.sections.map((s) => h("section", {}, h("h2", {}, s.heading), steps(s))),
          d.props.footer && h("p", {}, d.props.footer))),
      h("div", { class: "buttons" },
        h("div", { class: "grow row" }, d.props.links.map((text, index) => link(text, () => answer("link", { index })))),
        button("Close", () => answer("ok"), { class: "primary", "data-default": true }))),
  });

  ui.dialog("update", {
    render: (d, answer) => [
      h("div", { class: "soft" }, d.props.text),
      d.props.notes && h("div", { class: "card scroll selectable update-notes", tabindex: 0, role: "region", "aria-label": "What is new" }, d.props.notes),
      h("div", { class: "buttons" },
        button("Later", () => answer("later")),
        button("View release", () => answer("view"), { class: "primary", "data-default": true })),
    ],
  });

  const chosen = (e) => ({ index: Number(e.currentTarget.closest(".dialog").querySelector(".found input:checked").value) });

  // Up and Down work at once, also while the button has the focus.
  function moveChoice(e) {
    const step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (!step || e.metaKey || e.ctrlKey || e.altKey) return;
    const all = [...e.currentTarget.querySelectorAll("input")];
    const to = all[all.findIndex((el) => el.checked) + step];
    if (to) {
      to.checked = true;
      to.focus();
    }
    e.preventDefault();
  }

  ui.dialog("chooser", {
    width: 620,
    render: (d, answer) => h("div", { class: "found", onKeydown: moveChoice },
      h("p", { class: "soft" }, "Several Rekordbox XML files were found. Which one do you want to open?"),
      h("div", { class: "framed scroll", role: "radiogroup", "aria-label": d.title }, d.props.paths.map((path, i) =>
        h("label", { onClick: (e) => e.currentTarget.firstChild.focus(), onDblclick: () => answer("open", { index: i }) },
          h("input", { type: "radio", name: "found", value: String(i), checked: i === 0 }),
          h("span", { class: "path" }, path)))),
      h("div", { class: "buttons" },
        button("Cancel", () => answer("cancel")),
        button("Open", (e) => answer("open", chosen(e)), { class: "primary", "data-default": true }))),
  });
})();
