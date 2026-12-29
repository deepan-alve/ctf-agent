import { el, h } from "../dom.js";
import { ACTIVE, money, plural, short, span } from "../format.js";
import { Empty, Facts, Tabs, Who } from "../parts.js";
import { go } from "../store.js";
import { AgentTable } from "./overview.js";

const SHOW = {
  all: ["All", () => true],
  active: ["Working", (a) => a.status === "working" || a.status === "starting"],
  waiting: ["Waiting", (a) => a.status === "waiting"],
  found: ["Found a flag", (a) => a.status === "found"],
  over: ["Ended without one", (a) => !ACTIVE.has(a.status) && a.status !== "found"],
};

const Model = ({ m }) => el.section({ class: "card model", "aria-label": `${m.label} ${m.effort || ""}` },
  el.header(null, h(Who, { a: m, size: 20 }), m.active > 0 && el.span({ class: "quiet" }, `on ${m.active} now`)),
  el.p({ class: "value" }, m.won, el.span(null, `of ${plural(m.challenges, "challenge")}`)),
  el.div({ class: "meter", "aria-hidden": "true" }, Array.from({ length: m.challenges }, (_, i) => el.i({ key: i, "data-on": i < m.won ? "" : undefined }))),
  h(Facts, { rows: [["Time to flag", m.median_took === null ? "none yet" : span(m.median_took), "The middle value of its solves"], ["Tokens", m.tokens ? short(m.tokens) : "unknown"], ["Cost", money(m.cost)]] }));

export function Agents({ s, query }) {
  const show = SHOW[query.get("show")] ? query.get("show") : "all";
  const rows = s.agents.filter(SHOW[show][1]);
  return el.div({ class: "page" },
    el.header({ class: "head" }, el.h1(null, "Agents")),
    s.models.length > 1 && el.div({ class: "title" }, el.h2(null, "Flags won by each model")),
    s.models.length > 1 && el.div({ class: "models" }, s.models.map((m) => h(Model, { key: m.spec, m }))),
    el.div({ class: "title" }, el.h2(null, "Runs"), h(Tabs, { label: "Show agents", value: show, onPick: (k) => go(k === "all" ? "/agents" : `/agents?show=${k}`, true),
      options: Object.entries(SHOW).map(([k, [word, test]]) => [k, word, s.agents.filter(test).length]) })),
    rows.length ? el.div({ class: "card table" }, h(AgentTable, { agents: rows, flags: s.flags }))
      : h(Empty, { title: "No agents here" }, el.p(null, show === "all" ? "Start a solve and they show up here." : "No agent matches this filter.")));
}
