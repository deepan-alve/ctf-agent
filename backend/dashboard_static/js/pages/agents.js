import { el, h } from "../dom.js";
import { ACTIVE, count, money, plural, short, span } from "../format.js";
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

export function Agents({ s, query }) {
  const show = SHOW[query.get("show")] ? query.get("show") : "all";
  const rows = s.agents.filter(SHOW[show][1]);
  return el.div({ class: "sheet" },
    el.header({ class: "sheet-head" }, el.div(null, el.h1(null, "Agents"), el.p(null, "Each model at each effort level, across every challenge.")),
      h(Tabs, { label: "Show agents", value: show, onPick: (k) => go(k === "all" ? "/agents" : `/agents?show=${k}`, true),
        options: Object.entries(SHOW).map(([k, [word, test]]) => [k, word, s.agents.filter(test).length]) })),
    el.div({ class: "models" }, s.models.map((m) => el.section({ class: "model", key: m.spec, "aria-label": `${m.label} ${m.effort || ""}` },
      h(Who, { a: m, size: 20 }),
      el.div({ class: "big" }, m.won, el.span(null, `${m.won === 1 ? "flag" : "flags"} from ${plural(m.challenges, "challenge")}`)),
      h(Facts, { rows: [
        ["Now", m.active ? `on ${plural(m.active, "challenge")}` : "off duty"],
        ["Time to flag", m.median_took === null ? "none yet" : span(m.median_took), "The middle value of its solves"],
        ["Steps", count(m.steps)], ["Tokens", m.tokens ? short(m.tokens) : "not recorded"], ["Cost", money(m.cost)],
      ] })))),
    el.div({ class: "scroll" }, rows.length ? h(AgentTable, { agents: rows, flags: s.flags, grouped: show === "all" })
      : h(Empty, { title: "Nobody here" }, el.p(null, "No agent matches this filter right now."))));
}
