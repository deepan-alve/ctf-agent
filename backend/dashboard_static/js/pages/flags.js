import { el, h } from "../dom.js";
import { SENT, STATE, byState, count, iso, plural, span, when } from "../format.js";
import { Copy, Empty, StateIcon, Tabs, Verdict, Who } from "../parts.js";
import { go, url } from "../store.js";

const SHOW = {
  all: ["All", () => true],
  accepted: ["Accepted", (f) => f.verdict === "accepted"],
  rejected: ["Rejected", (f) => f.verdict === "rejected"],
  unsent: ["Not submitted", (f) => !SENT.has(f.verdict)],
};
const Finder = ({ f }) => el.div({ class: "finder" }, h(Who, { a: f }), f.agents.length > 1 && el.span({ class: "quiet" }, `and ${f.agents.length - 1} more`));

const Found = ({ rows, now }) => el.table({ class: "grid tall cards" }, el.caption({ class: "sr" }, "Flags found and submitted"),
  el.thead(null, el.tr(null, ["Flag", "Result", "Challenge", "Found by"].map((t) => el.th({ scope: "col" }, t)), ["Points", "Took", "Found"].map((t) => el.th({ scope: "col", class: t === "Found" ? "r" : "r spare" }, t)))),
  el.tbody(null, rows.map((f) => el.tr({ key: `${f.challenge}${f.flag}` },
    el.td({ class: "fluid" }, el.span({ class: "where" }, el.span({ class: "flagtext clip", "data-v": f.verdict, title: f.flag }, f.flag), h(Copy, { text: f.flag }))),
    el.td({ class: "end" }, h(Verdict, { v: f.verdict })),
    el.td({ class: "wide" }, el.a({ class: "link", href: url("challenges", f.challenge) }, f.challenge)),
    el.td({ class: "end" }, f.agent ? el.a({ href: url("agents", f.agent) }, h(Finder, { f })) : h(Finder, { f })),
    el.td({ class: "r spare wide-only" }, count(f.value)), el.td({ class: "r spare wide-only" }, f.took === null ? "" : span(f.took)),
    el.td({ class: "r when" }, el.time({ datetime: iso(f.found), title: SENT.has(f.verdict) ? `Submitted ${when(f.answered, now)}` : "Not submitted" }, when(f.found, now)))))));

function Missing({ challenges }) {
  const left = challenges.filter((c) => c.state !== "accepted").sort(byState), worth = left.reduce((n, c) => n + c.value, 0);
  return el.section({ class: "card missing" },
    el.div({ class: "title" }, el.h2(null, "Still to find"), worth > 0 && el.span({ class: "quiet" }, `${count(worth)} pts`)),
    !left.length ? h(Empty, { title: "Nothing. Every flag is in." }) : el.ul({ class: "list" }, left.map((c) => el.li({ key: c.name }, el.a({ class: "todo", href: url("challenges", c.name) },
      h(StateIcon, { state: c.state }), el.span({ class: "name clip" }, c.name), c.value > 0 && el.span({ class: "pts" }, count(c.value)),
      el.span({ class: "sub" }, c.lead || (c.active ? `${plural(c.active, "agent")} on it` : STATE[c.state])))))));
}

export function Flags({ s, query }) {
  const show = SHOW[query.get("show")] ? query.get("show") : "all";
  const rows = s.flags.filter(SHOW[show][1]);
  return el.div({ class: "page" },
    el.header({ class: "head" }, el.h1(null, "Flags"), h(Tabs, { label: "Show flags", value: show, onPick: (k) => go(k === "all" ? "/flags" : `/flags?show=${k}`, true),
      options: Object.entries(SHOW).map(([k, [word, test]]) => [k, word, s.flags.filter(test).length]) })),
    el.div({ class: "beside even" },
      rows.length ? el.div({ class: "card table" }, h(Found, { rows, now: s.now }))
        : el.div({ class: "card" }, h(Empty, { title: "No flags here" }, el.p(null, show === "all" ? "Every flag an agent finds lands here, sent or not." : "No flag matches this filter."))),
      h(Missing, { challenges: s.challenges })));
}
