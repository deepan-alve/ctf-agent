import { el, h } from "../dom.js";
import { SENT, STATE, count, iso, plural, span, when } from "../format.js";
import { Copy, Empty, Tabs, Verdict, Who } from "../parts.js";
import { Pennant } from "../signals.js";
import { go, url } from "../store.js";

const SHOW = {
  all: ["All", () => true],
  accepted: ["Accepted", (f) => f.verdict === "accepted"],
  rejected: ["Rejected", (f) => f.verdict === "rejected"],
  unsent: ["Not submitted", (f) => !SENT.has(f.verdict)],
};

const Finder = ({ f }) => el.div({ class: "finder" }, h(Who, { a: f }), f.agents.length > 1 && el.span({ class: "quiet" }, `and ${f.agents.length - 1} more`));

function Found({ rows, now }) {
  return el.table({ class: "grid tall cards" }, el.caption({ class: "sr" }, "Flags found and submitted"),
    el.colgroup(null, [31, 16, 16, 11, 6, 7, 6, 7].map((w, i) => el.col({ key: i, style: { width: `${w}%` } }))),
    el.thead(null, el.tr(null, ["Flag", "Challenge", "Found by", "Result"].map((t) => el.th({ scope: "col" }, t)),
      ["Points", "Took", "Found", "Submitted"].map((t) => el.th({ scope: "col", class: "r" }, t)))),
    el.tbody(null, rows.map((f) => el.tr({ key: `${f.challenge}${f.flag}`, class: f.verdict === "accepted" ? "" : "over" },
      el.td({ class: "full" }, el.span({ class: "where" }, h(Pennant, { category: f.category, size: 34 }),
        el.span({ class: "flagtext clip", "data-v": f.verdict, title: f.flag }, f.flag), h(Copy, { text: f.flag }))),
      el.td({ class: "clip" }, el.a({ class: "link", href: url("challenges", f.challenge) }, f.challenge)),
      el.td(null, f.agent ? el.a({ href: url("agents", f.agent) }, h(Finder, { f })) : h(Finder, { f })),
      el.td(null, h(Verdict, { v: f.verdict })),
      el.td({ class: "r wide-only" }, count(f.value)),
      el.td({ class: "r", "data-label": "Took" }, f.took === null ? "" : span(f.took)),
      el.td({ class: "r wide-only" }, el.time({ datetime: iso(f.found) }, when(f.found, now))),
      el.td({ class: "r", "data-label": "Submitted" }, SENT.has(f.verdict) ? el.time({ datetime: iso(f.answered) }, when(f.answered, now)) : el.span({ class: "quiet" }, "not sent"))))));
}

function Missing({ challenges }) {
  const left = challenges.filter((c) => c.state !== "accepted").sort((a, b) => b.active - a.active || b.value - a.value);
  return el.aside({ class: "panel missing", "aria-label": "Still to find" },
    el.div({ class: "panel-head" }, el.h2(null, "Still to find"), el.span({ class: "more quiet" }, `${count(left.reduce((n, c) => n + c.value, 0))} pts`)),
    el.div({ class: "scroll" }, !left.length ? h(Empty, { title: "Nothing. Every flag is in." })
      : el.ul(null, left.map((c) => el.li({ key: c.name }, el.a({ href: url("challenges", c.name) },
        h(Pennant, { category: c.category, size: 26 }), el.span({ class: "name clip" }, c.name), el.span({ class: "pts" }, `${count(c.value)} pts`),
        el.span({ class: "sub" }, c.active ? `${plural(c.active, "agent")} on it` : STATE[c.state]),
        c.lead && el.span({ class: "lead" }, c.lead)))))));
}

export function Flags({ s, query }) {
  const show = SHOW[query.get("show")] ? query.get("show") : "all";
  const rows = s.flags.filter(SHOW[show][1]);
  return el.div({ class: "sheet beside" },
    el.div({ class: "sheet-main" },
      el.header({ class: "sheet-head" }, el.div(null, el.h1(null, "Flags"), el.p(null, "Everything the agents found, and what the platform said.")),
        h(Tabs, { label: "Show flags", value: show, onPick: (k) => go(k === "all" ? "/flags" : `/flags?show=${k}`, true),
          options: Object.entries(SHOW).map(([k, [word, test]]) => [k, word, s.flags.filter(test).length]) })),
      el.div({ class: "scroll" }, rows.length ? h(Found, { rows, now: s.now })
        : h(Empty, { title: "No flags here" }, el.p(null, show === "all" ? "Every flag an agent finds lands here, sent or not." : "No flag matches this filter.")))),
    h(Missing, { challenges: s.challenges }));
}
