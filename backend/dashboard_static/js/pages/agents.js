import { el, h, useRef } from "../dom.js";
import { ACTIVE, money, plural, short, span, when } from "../format.js";
import { Empty, Facts, Icon, Kind, Status, Tabs, Ticks, Verdict, Who } from "../parts.js";
import { go, url, useNow, usePoll, useSize } from "../store.js";
import { AgentTable } from "./overview.js";
import { ran, readSteps } from "./run.js";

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

/** The last lines of an output, where the answer usually is. */
export function tail(text, lines) {
  const all = text.replace(/\s+$/, "").split("\n");
  return all.length > lines ? `\u2026\n${all.slice(-lines).join("\n")}` : all.join("\n");
}

/** As many tiles side by side as stay readable, with no tile alone on the last row when one column less avoids it. */
export function across(n, width) {
  const most = Math.max(1, Math.min(n, 4, Math.floor((width + 12) / 392)));
  return most > 2 && n % most === 1 && n % (most - 1) !== 1 ? most - 1 : most;
}

const Since = ({ ts }) => span(useNow() - ts);
function Line({ x, last, on }) {
  if (x.kind === "say") return el.p({ class: "says" }, x.text);
  if (x.kind === "flag") return el.div({ class: "event" }, h(Icon, { name: "flags", size: 14 }), el.span({ class: "flagtext", "data-v": x.verdict }, x.flag), h(Verdict, { v: x.verdict }));
  if (x.kind === "note") return el.div({ class: "event" }, h(Icon, { name: x.icon, size: 14 }), el.p(null, el.b(null, x.title), x.text && ` ${x.text}`));
  return el.div({ class: "ran" }, el.p({ class: "cmd" }, ran(x)),
    x.result ? el.pre(null, tail(x.result, last ? 9 : 4)) : x.result === undefined && last && on && el.p({ class: "wait" }, h(Icon, { name: "spin", size: 12, stroke: 2.6 }), "running for ", h(Since, { ts: x.ts })));
}

/** One agent at work: what it says, runs and gets back, newest at the bottom. */
function Tile({ a, events, now }) {
  const steps = readSteps(events || []), on = a.status === "working", lastStep = steps.findLastIndex((x) => x.kind === "step");
  return el.article({ class: "card tile", "data-on": ACTIVE.has(a.status) ? "" : undefined },
    el.header(null, el.h2(null, el.a({ class: "rowlink", href: url("agents", a.id) }, h(Who, { a, size: 18 }))), h(Status, { a, timed: true }),
      el.p({ class: "where" }, h(Kind, { category: a.category, size: 14 }), el.span({ class: "clip" }, a.challenge),
        a.machine && el.span({ class: "machine", title: `Running on ${a.machine}` }, h(Icon, { name: "docker", size: 12 }), a.machine))),
    el.div({ class: "screen" }, steps.length ? el.div(null, steps.map((x, i) => h(Line, { key: `${x.kind}${x.ts}${i}`, x, last: i === lastStep, on })))
      : el.p({ class: "quiet" }, a.status === "starting" ? "Waiting for a container." : ACTIVE.has(a.status) ? "Reading the challenge." : "It ended before its first command.")),
    el.footer(null, el.span(null, plural(a.steps, "step")), a.has_tokens && el.span(null, `${short(a.tokens_in + a.tokens_out)} tokens`), el.span(null, money(a.cost)),
      a.activity ? h(Ticks, { bins: a.activity }) : el.span({ class: "end" }, when(a.last, now))));
}

function Live({ s, on }) {
  const [data] = usePoll("/api/live");
  const box = useRef(null), { w } = useSize(box);
  const events = new Map((data?.agents || []).map((x) => [x.id, x.events]));
  const active = s.agents.filter((a) => ACTIVE.has(a.status));
  const all = active.length ? active : s.agents.filter((a) => events.has(a.id));
  const teams = [...Map.groupBy(all, (a) => a.challenge)].sort((a, b) => b[1].length - a[1].length || a[0].localeCompare(b[0]));
  const shown = teams.filter(([name]) => !on || !teams.some(([n]) => n === on) || name === on).flatMap(([, team]) => team.sort((a, b) => a.started - b.started));
  const picked = teams.some(([n]) => n === on) ? on : "";
  return [
    (teams.length > 1 || (!active.length && all.length > 0)) && el.div({ class: "title" }, el.h2(null, active.length ? `${plural(active.length, "agent")} at work` : "Nobody is working. These ran last."),
      teams.length > 1 && h(Tabs, { label: "Show one challenge", value: picked, onPick: (k) => go(k ? `/agents?on=${encodeURIComponent(k)}` : "/agents", true), options: [["", "Everyone", all.length], ...teams.map(([n, t]) => [n, n, t.length])] })),
    el.div({ class: "tiles", ref: box, style: { "--cols": across(shown.length, w) } }, shown.map((a) => h(Tile, { key: a.id, a, events: events.get(a.id), now: s.now }))),
    data && !all.length && h(Empty, { title: "No agents yet" }, el.p(null, "Start a solve and you can watch each one here."), el.a({ class: "btn", href: "/sites" }, "Pick a CTF site")),
  ];
}

function Runs({ s, show }) {
  const rows = s.agents.filter(SHOW[show][1]);
  return [
    s.models.length > 1 && el.div({ class: "title" }, el.h2(null, "Flags won by each model")),
    s.models.length > 1 && el.div({ class: "models" }, s.models.map((m) => h(Model, { key: m.spec, m }))),
    el.div({ class: "title" }, el.h2(null, "Runs"), h(Tabs, { label: "Show runs", value: show, onPick: (k) => go(`/agents?show=${k}`, true),
      options: Object.entries(SHOW).map(([k, [word, test]]) => [k, word, s.agents.filter(test).length]) })),
    rows.length ? el.div({ class: "card table" }, h(AgentTable, { agents: rows, flags: s.flags }))
      : h(Empty, { title: "No agents here" }, el.p(null, show === "all" ? "Start a solve and they show up here." : "No agent matches this filter.")),
  ];
}

export function Agents({ s, query }) {
  const show = SHOW[query.get("show")] ? query.get("show") : null;
  return el.div({ class: "page" },
    el.header({ class: "head" }, el.h1(null, "Agents"), h(Tabs, { label: "View", value: show ? "runs" : "live", onPick: (k) => go(k === "runs" ? "/agents?show=all" : "/agents"), options: [["live", "Live"], ["runs", "All runs"]] })),
    show ? h(Runs, { s, show }) : h(Live, { s, on: query.get("on") }));
}
