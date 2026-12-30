import { el, h, Fragment, useRef } from "../dom.js";
import { Score } from "../chart.js";
import { ACTIVE, VERDICT, count, iso, money, plural, short, span, time, when } from "../format.js";
import { Doing, Empty, Icon, Kind, Mark, Num, Split, Status, Ticks, Verdict, Who, nameOf } from "../parts.js";
import { url, useNow, useSize } from "../store.js";

const MAKER = { claude: "Claude", openai: "OpenAI", deepseek: "DeepSeek", gemini: "Gemini", other: "Other" };
/** What each maker's models used, largest first. */
const byMaker = (agents, use, say) => {
  const sum = {};
  for (const a of agents) { const b = MAKER[a.brand] ? a.brand : "other"; sum[b] = (sum[b] || 0) + use(a); }
  return Object.entries(sum).sort((a, b) => b[1] - a[1]).map(([b, n]) => ({ key: b, n, color: `var(--${b})`, title: `${MAKER[b]}: ${say(n)}`, brand: b, label: MAKER[b], said: say(n) }));
};
const Makers = ({ parts }) => parts.length === 1 ? `All ${parts[0].label}` : el.span({ class: "makers" }, parts.filter((p) => p.n > 0).slice(0, 3).map((p) => el.span({ key: p.key, title: p.title }, h(Mark, { a: p, size: 13 }), p.said)));

// Tokens and cost change every few seconds, so those two do not roll.
const Stat = ({ label, value, of, sub, parts, title, still }) => el.div({ class: "card stat", title }, el.h2(null, label),
  el.p({ class: "value" }, still ? el.span({ class: "num" }, value) : h(Num, null, value), of && el.span(null, of)), h(Split, { parts, label: parts.map((p) => p.title).join(", ") }), el.div({ class: "sub" }, sub));

function Stats({ s }) {
  const t = s.totals, part = (key, n, color, word) => ({ key, n, color: `var(--${color})`, title: `${n} ${word}` });
  const at = (state) => s.challenges.filter((c) => c.state === state).length, live = at("working"), held = at("found");
  const unsent = t.flags_found - t.flags_sent;
  const tokens = byMaker(s.agents, (a) => a.tokens_in + a.tokens_out, short), cost = byMaker(s.agents, (a) => a.cost, money);
  return el.section({ class: "stats", "aria-label": "Totals" },
    h(Stat, { label: "Solved", value: t.solved, of: `of ${t.challenges}`, sub: t.left ? `${t.left} left` : "Every challenge is done",
      parts: [part("s", t.solved, "green", "solved"), part("w", live, "blue", "being worked on"), part("h", held, "amber", "with a flag not accepted yet"), part("l", t.left - live - held, "line-2", "not being worked on")] }),
    h(Stat, { label: "Agents working", value: t.working, sub: `${t.waiting ? `${t.waiting} waiting, ` : ""}${t.done} done`,
      parts: [part("w", t.working, "blue", "working"), part("p", t.waiting, "amber", "waiting"), part("d", t.done, "line-2", "done")] }),
    h(Stat, { label: "Flags accepted", value: t.flags_accepted, of: t.flags_found ? `of ${t.flags_found} found` : "", sub: [t.flags_rejected && `${t.flags_rejected} rejected`, unsent > 0 && `${unsent} not submitted`].filter(Boolean).join(", ") || (t.flags_found ? "None rejected" : "None found yet"),
      parts: [part("a", t.flags_accepted, "green", "accepted"), part("r", t.flags_rejected, "red", "rejected"), part("u", unsent, "amber", "not submitted")] }),
    h(Stat, { label: "Tokens", still: true, value: t.tokens_known ? short(t.tokens_in + t.tokens_out) : "None", title: `${count(t.tokens_in)} in, ${count(t.tokens_out)} out`,
      sub: !t.tokens_known ? "These runs did not record them" : t.tokens_known < t.agents / 2 ? `Recorded by ${t.tokens_known} of ${t.agents} runs` : h(Makers, { parts: tokens }), parts: tokens }),
    h(Stat, { label: "Cost", still: true, value: money(t.cost), title: "At API prices. Agents on a subscription are not billed per token.", sub: h(Makers, { parts: cost }), parts: cost }));
}

const ROWS = 5;
function AgentRow({ a, team, flag }) {
  const before = a.takes_over && team.find((x) => x.status === "handed_over" && x.swarm === a.swarm && x.spec === a.takes_over);
  return el.li(null, el.a({ class: "agent", href: url("agents", a.id) },
    h(Mark, { a }), el.span({ class: "clip" }, el.span({ class: "name" }, a.label), a.effort && el.span({ class: "effort" }, ` ${a.effort}`), before && el.span({ class: "after", title: `Took over from ${nameOf(before)}` }, "after", h(Mark, { a: before, size: 13 }))),
    h(Status, { a }), h(Doing, { a, flag }), ACTIVE.has(a.status) ? h(Ticks, { bins: a.activity }) : el.span({ class: "used" }, `${span(a.elapsed)}, ${money(a.cost)}`)));
}
const Note = ({ e }) => el.li({ class: "heard" }, h(Icon, { name: "note", size: 15, stroke: 1.8 }), el.p({ title: e.text }, el.b(null, nameOf(e)), ` ${e.text}`));

const Since = ({ from }) => span(useNow() - from);
/** One challenge and the agents on it. Notes fill the rows a smaller team leaves free. */
function Work({ c, s, rows, solo }) {
  const all = s.agents.filter((a) => a.challenge === c.name), live = all.filter((a) => ACTIVE.has(a.status));
  const team = (live.length ? live : all).slice(0, rows);
  const notes = s.feed.filter((e) => e.kind === "finding" && e.challenge === c.name).slice(0, solo ? 5 : rows - team.length + 1);
  const more = (live.length || all.length) - team.length;
  return el.article({ class: "card work" },
    el.header(null, h(Kind, { category: c.category, size: 18 }), el.h3({ class: "clip" }, el.a({ href: url("challenges", c.name) }, c.name)), c.value > 0 && el.span({ class: "pts" }, `${count(c.value)} pts`),
      el.p({ class: "clip" }, live.length ? h(Since, { from: Math.min(...live.map((a) => a.started)) }) : `Last run ${when(c.last, s.now)}`, `, ${plural(c.steps, "step")}, ${money(c.cost)}`)),
    el.ul(null, team.map((a) => h(AgentRow, { key: a.id, a, team: all, flag: s.flags.find((f) => f.agents.includes(a.id))?.flag })),
      more > 0 && el.li({ class: "more" }, el.a({ class: "link", href: url("challenges", c.name) }, `${more} more`))),
    notes.length > 0 && el.ul({ class: "notes", "aria-label": "Latest notes" }, notes.map((e) => h(Note, { key: `${e.ts}${e.agent}`, e }))));
}

function LogLine({ e }) {
  const who = el.b(null, nameOf(e)), on = el.a({ class: "link", href: url("challenges", e.challenge) }, e.challenge);
  const said = {
    start: () => [who, " joined ", on], finding: () => [who, " shared a note on ", on],
    handoff: () => [who, " handed ", on, " to ", el.b(null, e.text), e.why === "refusal" ? " after refusing a step" : e.why === "quota" ? " when its quota ran out" : ""],
    error: () => [who, " hit an error on ", on], flag: () => [who, " found a flag for ", on],
    spawn: () => [who, ` sent ${plural(+e.text || 0, "agent")} to `, on], kill: () => [who, " called off ", on], broadcast: () => [who, " told everyone on ", on, `: ${e.text}`],
  }[e.kind];
  const icon = { start: "play", finding: "note", handoff: "right", error: "alert", flag: VERDICT[e.verdict]?.[1], spawn: "agents", kill: "x", broadcast: "coordinator" }[e.kind];
  return el.li({ "data-k": e.kind, "data-v": e.verdict, title: e.kind === "finding" || e.kind === "error" ? e.text : undefined }, h(Icon, { name: icon, size: 14 }), el.p(null, said()), el.time({ datetime: iso(e.ts) }, time(e.ts)));
}

/** As many columns as fit, but never one card alone on the last row if a tighter grid avoids it. */
export function columns(n, width) {
  const most = Math.min(n, Math.max(1, Math.floor((width + 12) / 332))), spare = (c) => Math.ceil(n / c) * c - n;
  let best = most;
  for (let c = most - 1; c >= 2; c--) if (spare(c) < spare(best)) best = c;
  return best;
}
function Works({ list, s, rows }) {
  const box = useRef(null), { w } = useSize(box), solo = list.length === 1;
  return el.div({ class: solo ? "works solo" : "works", ref: box, style: { "--cols": columns(list.length, w) } }, list.map((c) => h(Work, { key: c.name, c, s, rows, solo })));
}

export function Overview({ s }) {
  if (!s.totals.challenges) {
    return h(Fragment, null, el.header({ class: "head" }, el.h1(null, "Overview")), h(Empty, { title: "No challenges yet" }, el.p(null, "Add the CTF you are playing and send the agents. They show up here as they work."),
      el.a({ class: "btn", href: "/sites" }, "Add a CTF site")));
  }
  const live = s.challenges.filter((c) => c.active).sort((a, b) => b.active - a.active || b.value - a.value);
  const shown = (live.length ? live : [...s.challenges].filter((c) => c.agents).sort((a, b) => b.last - a.last).slice(0, 4)).slice(0, 8);
  const rows = Math.min(ROWS, Math.max(1, ...shown.map((c) => (live.length ? c.active : c.agents))));
  return el.div({ class: "page overview" },
    el.header({ class: "head" }, el.h1(null, "Overview")),
    h(Stats, { s }),
    shown.length > 0 && el.section({ class: "now", "aria-label": live.length ? "Working now" : "Last runs" },
      el.div({ class: "title" }, el.h2(null, live.length ? "Working now" : "Last runs"), el.a({ class: "link", href: "/agents" }, "All agents")),
      h(Works, { list: shown, s, rows })),
    s.pace && el.div({ class: "lower" },
      el.section({ class: "card score" }, el.div({ class: "title" }, el.h2(null, s.totals.points ? "Score" : "Steps taken"), el.p({ class: "quiet" }, s.totals.points ? [el.b(null, count(s.totals.points)), ` of ${count(s.totals.points_total)} points`] : `every ${span((s.pace.end - s.pace.start) / s.pace.bins.length)}`)), h(Score, { s })),
      el.section({ class: "card" }, el.div({ class: "title" }, el.h2(null, "Latest flags"), el.a({ class: "link", href: "/flags" }, "All flags")),
        s.flags.length ? el.ul({ class: "list" }, s.flags.slice(0, 12).map((f) => el.li({ key: f.challenge + f.flag }, el.a({ class: "catch", href: url("challenges", f.challenge) },
          el.span({ class: "flagtext clip", "data-v": f.verdict, title: f.flag }, f.flag), h(Verdict, { v: f.verdict }),
          el.span({ class: "by" }, h(Mark, { a: f, size: 14 }), el.span({ class: "clip" }, `${nameOf(f)}${f.agents.length > 1 ? ` and ${f.agents.length - 1} more` : ""}, ${f.challenge}`)), el.time({ datetime: iso(f.found) }, when(f.found, s.now))))))
          : h(Empty, { title: "No flags yet" }, el.p(null, "Every flag an agent finds lands here, sent or not."))),
      el.section({ class: "card" }, el.div({ class: "title" }, el.h2(null, "Log")), el.ol({ class: "list log" }, s.feed.slice(0, 40).map((e) => h(LogLine, { key: `${e.ts}${e.kind}${e.agent}`, e }))))));
}

export function AgentTable({ agents, flags }) {
  const flagOf = (a) => (a.status === "found" ? flags.find((f) => f.agents.includes(a.id))?.flag : undefined);
  const live = agents.some((a) => ACTIVE.has(a.status));
  return el.table({ class: "grid cards" }, el.caption({ class: "sr" }, "Agents, what each one is doing, and what it has used"),
    el.thead(null, el.tr(null, ["Agent", "Status", "Challenge", live ? "Doing now" : "Result", live && "Last 10 min"].filter(Boolean).map((t) => el.th({ scope: "col", class: t === "Last 10 min" ? "spare" : undefined }, t)),
      ["Time", "Steps", "Tokens", "Cost"].map((t) => el.th({ scope: "col", class: t === "Time" || t === "Tokens" ? "r spare" : "r" }, t)))),
    el.tbody(null, agents.map((a) => el.tr({ key: a.id, class: ACTIVE.has(a.status) ? "" : "over" },
      el.td(null, el.a({ class: "rowlink", href: url("agents", a.id) }, h(Who, { a }))), el.td({ class: "end" }, h(Status, { a })),
      el.td({ class: "wide" }, el.span({ class: "where" }, h(Kind, { category: a.category, size: 15 }), el.span({ class: "clip" }, a.challenge))),
      el.td({ class: "fluid" }, h(Doing, { a, flag: flagOf(a) })), live && el.td({ class: "spare wide-only" }, ACTIVE.has(a.status) && h(Ticks, { bins: a.activity })),
      el.td({ class: "r spare wide-only" }, span(a.elapsed)), el.td({ class: "r", "data-label": "Steps" }, count(a.steps)),
      el.td({ class: "r spare wide-only" }, a.has_tokens ? short(a.tokens_in + a.tokens_out) : el.span({ class: "quiet", title: "This run did not record its tokens" }, "unknown")),
      el.td({ class: "r end" }, money(a.cost))))));
}
