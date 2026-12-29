import { el, h, Fragment } from "../dom.js";
import { ACTIVE, STATE, VERDICT, count, iso, money, plural, span, time, timeSec, when } from "../format.js";
import { Copy, Empty, Facts, Icon, Status, Verdict, Who } from "../parts.js";
import { Cloth, Pennant } from "../signals.js";
import { url, useJson } from "../store.js";

function Index({ challenges, open }) {
  const groups = Map.groupBy ? Map.groupBy(challenges, (c) => c.category) : challenges.reduce((m, c) => m.set(c.category, [...(m.get(c.category) || []), c]), new Map());
  return el.nav({ class: "index", "aria-label": "Challenges" }, [...groups].map(([category, items]) => h(Fragment, { key: category },
    el.h2(null, category || "No category"),
    items.map((c) => el.a({ key: c.name, href: url("challenges", c.name), "aria-current": c.name === open ? "page" : undefined, "data-dim": c.state === "idle" ? "" : undefined },
      h(Pennant, { category: c.category, size: 24 }), el.span({ class: "name clip" }, c.name), el.span({ class: "pts" }, `${count(c.value)} pts`),
      el.span({ class: "sub clip" }, c.active ? `${plural(c.active, "agent")} on it` : c.solver && c.state === "accepted" ? `Accepted, ${c.solver.label}` : STATE[c.state]))))));
}

const Bars = ({ bins }) => {
  const top = Math.max(2, ...bins);
  return h("svg", { class: "bars", viewBox: `0 0 ${bins.length} 1`, preserveAspectRatio: "none", "aria-hidden": "true" },
    bins.map((n, i) => n > 0 && h("rect", { x: i + 0.12, width: 0.7, y: 1 - (n / top) * 0.62, height: (n / top) * 0.62 })));
};
const WORD = { finding: "Shared a note", handoff: "Handed over", error: "Error", wait: "Paused", flag: "Flag" };

function Race({ round, agents, number }) {
  return h(Fragment, null,
    el.div({ class: "race" }, round.lanes.map((lane) => {
      const a = agents.get(lane.agent);
      return a && el.a({ class: "lane", key: a.id, href: url("agents", a.id), "data-on": ACTIVE.has(a.status) ? "" : undefined, "aria-label": `${a.label} ${a.effort || ""}, ${plural(a.steps, "step")}. Open its trace.` },
        h(Who, { a }),
        el.div({ class: "track" }, h(Bars, { bins: lane.bins }),
          el.span({ class: "ran", style: { left: `${lane.from * 100}%`, width: `${Math.max(0, lane.to - lane.from) * 100}%` } }),
          lane.marks.map((m, i) => el.span({ class: "mark", key: i, "data-k": m.kind, "data-v": m.verdict, style: { left: `${Math.min(99.6, m.at * 100)}%` },
            title: `${timeSec(m.ts)}  ${WORD[m.kind]}${m.verdict ? ` ${VERDICT[m.verdict][0].toLowerCase()}` : ""}${m.text ? `: ${m.text}` : ""}` }))),
        h(Status, { a }));
    })),
    el.div({ class: "clock" }, el.time({ datetime: iso(round.start) }, time(round.start)), el.span(null, span(round.end - round.start)), el.time({ datetime: iso(round.end) }, time(round.end))));
}

/** What each agent ran last, side by side. Live while the round is. */
function Latest({ round, agents }) {
  const all = round.lanes.map((l) => ({ ...l, a: agents.get(l.agent) })).filter((l) => l.a && l.tail.length);
  const live = all.filter((l) => ACTIVE.has(l.a.status)), shown = live.length ? live : all;
  return shown.length > 0 && el.section(null, el.h2(null, live.length ? "Running now" : "Last steps"),
    el.div({ class: "tails" }, shown.map((l) => el.div({ class: "tail", key: l.agent },
      el.a({ href: url("agents", l.agent) }, h(Who, { a: l.a })),
      el.ol(null, l.tail.map((t) => el.li({ key: `${t.step}${t.ts}` }, el.time({ datetime: iso(t.ts) }, timeSec(t.ts)), el.span({ class: "clip", title: t.text }, t.text))))))));
}

function Detail({ c, s }) {
  const { data } = useJson(`/api/lanes?challenge=${encodeURIComponent(c.name)}`, s);
  const agents = new Map(s.agents.filter((a) => a.challenge === c.name).map((a) => [a.id, a]));
  const flags = s.flags.filter((f) => f.challenge === c.name);
  const [last, ...earlier] = data?.rounds || [];
  const notes = (data?.rounds || []).flatMap((r) => r.lanes.flatMap((l) => l.marks.filter((m) => m.kind === "finding").map((m) => ({ ...m, a: agents.get(l.agent) })))).filter((n) => n.a).sort((a, b) => b.ts - a.ts);
  return el.article({ class: "detail" },
    el.a({ class: "back btn", href: "/challenges" }, h(Icon, { name: "back" }), "All challenges"),
    el.header({ class: "detail-head" },
      h(Cloth, { category: c.category, flying: c.state !== "idle" && c.state !== "stopped", dim: c.state === "idle", width: 92, height: 68, seed: 1 }),
      el.div(null, el.h1(null, c.name), el.p(null, c.about || `A ${c.category || "CTF"} challenge.`)),
      h(Facts, { rows: [["State", STATE[c.state]], ["Points", count(c.value)], ["Agents", c.agents ? `${c.active} working, ${c.agents} in all` : "none sent"], ["Cost", money(c.cost)]] })),
    flags.length > 0 && el.section(null, el.h2(null, "Flags tried"), el.ul({ class: "notes" }, flags.map((f) => el.li({ key: `${f.agent}${f.flag}` },
      h(Who, { a: f }), el.div({ class: "where" }, el.span({ class: "flagtext", "data-v": f.verdict }, f.flag), h(Copy, { text: f.flag }), h(Verdict, { v: f.verdict }), f.agents.length > 1 && el.span({ class: "quiet" }, `found by ${f.agents.length} runs`)),
      el.time({ datetime: iso(f.found) }, when(f.found, s.now)))))),
    last && el.section({ key: last.swarm }, el.h2(null, last.lanes.length > 1 ? "The race" : "The run"), h(Race, { round: last, agents }),
      el.div({ class: "key", "aria-hidden": "true" }, el.span(null, el.i({ class: "tick" }), "steps taken"), el.span(null, el.i(), "flag, handover or error"), el.span(null, el.i({ class: "short" }), "note or pause"))),
    last && h(Latest, { round: last, agents }),
    !c.agents && el.section(null, h(Empty, { title: "No agent has tried this yet" }, el.p(null, "The coordinator sends a team when a slot is free."))),
    notes.length > 0 && el.section(null, el.h2(null, "What the agents told each other"), el.ul({ class: "notes" }, notes.slice(0, 20).map((n, i) => el.li({ key: i },
      h(Who, { a: n.a }), el.p(null, n.text), el.time({ datetime: iso(n.ts) }, when(n.ts, s.now)))))),
    earlier.map((r) => el.section({ key: r.swarm }, el.h2(null, `Earlier run, ${when(r.start, s.now)}`), h(Race, { round: r, agents }))));
}

export function Challenges({ s, name }) {
  if (!s.challenges.length) return h(Empty, { title: "No challenges yet" }, el.p(null, "Add one with ctf-ingest, or connect to a CTFd."));
  const busiest = [...s.challenges].sort((a, b) => b.active - a.active || (b.last || 0) - (a.last || 0))[0];
  const c = name ? s.challenges.find((x) => x.name === name) : busiest;
  return el.div({ class: "split", "data-open": name ? "" : undefined }, h(Index, { challenges: s.challenges, open: c?.name }),
    c ? h(Detail, { key: c.name, c, s }) : h(Empty, { title: "No such challenge" }, el.p(null, `Nothing here is called \u201c${name}\u201d.`)));
}
