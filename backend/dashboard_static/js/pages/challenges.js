import { el, h, Fragment } from "../dom.js";
import { ACTIVE, STATE, VERDICT, byState, count, iso, money, plural, span, time, timeSec, when } from "../format.js";
import { Command, Copy, Empty, Facts, Kind, Mark, StateIcon, Status, Team, Verdict, Who, nameOf } from "../parts.js";
import { url, useJson } from "../store.js";

const COLUMNS = [["idle", "Not started"], ["working", "Working"], ["stopped", "Stuck"], ["found", "Flag found, not accepted"], ["accepted", "Solved"]];

const Card = ({ c, agents }) => el.li(null, el.a({ class: "card ticket", href: url("challenges", c.name) },
  el.div({ class: "row" }, h(Kind, { category: c.category }), el.h3({ class: "clip" }, c.name), c.value > 0 && el.span({ class: "pts" }, count(c.value))),
  (c.lead && c.state !== "accepted" ? c.lead : c.about) && el.p(null, c.lead && c.state !== "accepted" ? c.lead : c.about),
  c.agents > 0 && el.div({ class: "row foot" }, c.solver && c.state === "accepted" ? h(Who, { a: c.solver, size: 15 }) : h(Team, { agents }),
    el.span({ class: "quiet" }, c.solver?.took ? `in ${span(c.solver.took)}` : c.active ? plural(c.active, "agent") : `${plural(c.agents, "agent")} tried`))));

/** Every challenge, in the column that says how far it is. */
function Board({ s }) {
  const columns = COLUMNS.map(([state, word]) => ({ state, word, all: s.challenges.filter((c) => c.state === state).sort(byState) })).map((c) => ({ ...c, worth: c.all.reduce((n, x) => n + x.value, 0) })).filter((c) => c.all.length || c.state === "working" || c.state === "accepted");
  return el.div({ class: "page board-page" }, el.header({ class: "head" }, el.h1(null, "Challenges")),
    el.div({ class: "board" }, columns.map(({ state, word, all, worth }) => el.section({ key: state, class: "column" },
      el.div({ class: "title" }, h(StateIcon, { state }), el.h2(null, word), el.span({ class: "quiet" }, all.length), worth > 0 && el.span({ class: "pts" }, `${count(worth)} pts`)),
      all.length ? el.ul(null, all.map((c) => h(Card, { key: c.name, c, agents: s.agents.filter((a) => a.challenge === c.name && (!c.active || ACTIVE.has(a.status))) }))) : el.p({ class: "none" }, state === "working" ? "Nobody is working." : "None yet.")))));
}

const Bars = ({ bins }) => {
  const top = Math.max(2, ...bins);
  return h("svg", { class: "bars", viewBox: `0 0 ${bins.length} 1`, preserveAspectRatio: "none", "aria-hidden": "true" },
    bins.map((n, i) => n > 0 && h("rect", { x: i + 0.12, width: 0.7, y: 1 - (n / top) * 0.62, height: (n / top) * 0.62 })));
};
const WORD = { finding: "Shared a note", handoff: "Handed over", error: "Error", wait: "Paused", flag: "Flag" };

function Race({ round, agents }) {
  return h(Fragment, null,
    el.div({ class: "race" }, round.lanes.map((lane) => {
      const a = agents.get(lane.agent);
      return a && el.a({ class: "lane", key: a.id, href: url("agents", a.id), "data-on": ACTIVE.has(a.status) ? "" : undefined, "aria-label": `${a.label} ${a.effort || ""}, ${plural(a.steps, "step")}. Open its trace.` },
        h(Who, { a }),
        el.div({ class: "track" }, h(Bars, { bins: lane.bins }),
          el.span({ class: "ran", style: { left: `${lane.from * 100}%`, width: `${Math.max(0, lane.to - lane.from) * 100}%` } }),
          lane.marks.map((m, i) => el.span({ class: "mark", key: i, "data-k": m.kind, "data-v": m.verdict, style: { left: `${Math.min(99.6, m.at * 100)}%` },
            title: `${timeSec(m.ts)}  ${WORD[m.kind]}${m.verdict ? ` ${VERDICT[m.verdict][0].toLowerCase()}` : ""}${m.text ? `: ${m.text}` : ""}` }))),
        h(Status, { a, timed: true }));
    })),
    el.div({ class: "clock" }, el.time({ datetime: iso(round.start) }, time(round.start)), el.span(null, span(round.end - round.start)), el.time({ datetime: iso(round.end) }, time(round.end))));
}

/** What each agent ran last, side by side. Live while the round is. */
function Latest({ round, agents }) {
  const all = round.lanes.map((l) => ({ ...l, a: agents.get(l.agent) })).filter((l) => l.a && l.tail.length);
  const live = all.filter((l) => ACTIVE.has(l.a.status)), shown = live.length ? live : all;
  return shown.length > 0 && el.section({ class: "card" }, el.div({ class: "title" }, el.h2(null, live.length ? "Running now" : "Last steps")),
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
  return el.div({ class: "page" },
    el.header({ class: "head" }, el.nav({ class: "crumbs", "aria-label": "You are here" }, el.a({ class: "link", href: "/challenges" }, "Challenges"), el.span({ "aria-hidden": "true" }, "/"), el.h1({ class: "clip" }, c.name)),
      el.span({ class: "statefull" }, h(StateIcon, { state: c.state }), STATE[c.state])),
    el.div({ class: "about" }, (c.about || c.category) && [h(Kind, { category: c.category, size: 20 }), el.p(null, c.about || `A ${c.category} challenge.`)],
      h(Facts, { rows: [c.value > 0 && ["Points", count(c.value)], ["Agents", c.active ? `${c.active} of ${c.agents} working` : c.agents ? count(c.agents) : "none sent"], ["Steps", count(c.steps)], ["Cost", money(c.cost)]] })),
    el.div({ class: "beside" },
      el.div({ class: "stack" },
        !c.agents && el.section({ class: "card" }, h(Empty, { title: "No agent has tried this yet" }, el.p(null, c.folder ? "The coordinator sends a team when a slot is free. To send one now:" : "The coordinator sends a team when a slot is free."),
          c.folder && h(Command, { text: `${s.solve} ${c.site ? `--site ${c.site}` : "--platform local"} --challenge ${c.folder}` }))),
        last && el.section({ class: "card", key: last.swarm }, el.div({ class: "title" }, el.h2(null, last.lanes.length > 1 ? "The race" : "The run"), el.div({ class: "key", "aria-hidden": "true" }, el.span(null, el.i({ class: "tick" }), "steps"), el.span(null, el.i(), "flag, handover or error"), el.span(null, el.i({ class: "short" }), "note or pause"))),
          h(Race, { round: last, agents })),
        last && h(Latest, { round: last, agents }),
        earlier.length > 0 && el.section({ class: "card earlier" }, el.div({ class: "title" }, el.h2(null, "Earlier runs")), earlier.map((r) => el.div({ key: r.swarm }, el.h3(null, when(r.start, s.now)), h(Race, { round: r, agents }))))),
      el.div({ class: "stack" },
        el.section({ class: "card" }, el.div({ class: "title" }, el.h2(null, "Flags tried")), flags.length ? el.ul({ class: "list" }, flags.map((f) => el.li({ class: "tried", key: `${f.agent}${f.flag}` },
          el.div({ class: "where" }, el.span({ class: "flagtext", "data-v": f.verdict }, f.flag), h(Copy, { text: f.flag })), h(Verdict, { v: f.verdict }),
          el.span({ class: "by" }, h(Mark, { a: f, size: 14 }), el.span({ class: "clip" }, `${nameOf(f)}${f.agents.length > 1 ? ` and ${f.agents.length - 1} more` : ""}`)), el.time({ datetime: iso(f.found) }, when(f.found, s.now)))))
          : el.p({ class: "none" }, "None yet.")),
        notes.length > 0 && el.section({ class: "card" }, el.div({ class: "title" }, el.h2(null, "What they told each other")), el.ul({ class: "list" }, notes.slice(0, 20).map((n, i) => el.li({ class: "told", key: i },
          h(Mark, { a: n.a, size: 16 }), el.p(null, el.b(null, nameOf(n.a)), el.time({ datetime: iso(n.ts) }, when(n.ts, s.now)), el.span(null, n.text)))))))));
}

export function Challenges({ s, name }) {
  if (!name) return s.challenges.length ? h(Board, { s }) : h(Empty, { title: "No challenges yet" }, el.p(null, "Add the CTF you are playing, or bring in a file with ctf-ingest."), el.a({ class: "btn", href: "/sites" }, "Add a CTF site"));
  const c = s.challenges.find((x) => x.name === name);
  return c ? h(Detail, { key: c.name, c, s }) : h(Empty, { title: "No such challenge" }, el.p(null, `Nothing here is called \u201c${name}\u201d.`), el.a({ class: "btn", href: "/challenges" }, "All challenges"));
}
