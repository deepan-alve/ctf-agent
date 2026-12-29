import { el, h, Fragment, useEffect, useLayoutEffect, useRef, useState } from "../dom.js";
import { ACTIVE, STATE, VERDICT, count, iso, money, plural, short, time, when } from "../format.js";
import { Activity, Doing, Empty, Facts, Status, Verdict, Who, rung } from "../parts.js";
import { Cloth, Pennant } from "../signals.js";
import { url } from "../store.js";

/** One pole per challenge. The flag says the category, its height says how far. */
function Line({ challenges }) {
  const box = useRef(null);
  const [width, setWidth] = useState(0);
  const [up, setUp] = useState(false);
  useLayoutEffect(() => {
    const seen = new ResizeObserver(([e]) => setWidth(e.contentRect.width));
    seen.observe(box.current);
    return () => seen.disconnect();
  }, []);
  useEffect(() => { const t = setTimeout(() => setUp(true), 60); return () => clearTimeout(t); }, []);
  const each = width / Math.max(1, challenges.length);
  const dense = width > 700 && each < 74, roomy = each > 300;
  return el.div({ class: "line" },
    el.ul({ class: "rungs", "aria-hidden": "true" },
      [["Accepted", 3], ["Flag found", 2], ["Working", 1], ["Idle", 0]].map(([w, at]) => el.li({ style: { "--at": at } }, w))),
    el.div({ class: `poles${dense ? " dense" : roomy ? " roomy" : ""}`, ref: box, style: { "--pole-w": dense ? "24px" : "84px" } },
      challenges.map((c, i) => {
        const at = rung(c.state), sub = c.active ? `${c.active} on it` : `${count(c.value)} pts`;
        return el.a({ class: "pole", key: c.name, href: url("challenges", c.name), "data-state": c.state,
          title: `${c.name}: ${STATE[c.state]}, ${c.value} points`,
          "aria-label": `${c.name}, ${c.category}, ${c.value} points, ${STATE[c.state]}${c.active ? `, ${plural(c.active, "agent")} on it` : ""}` },
          el.div({ class: "mast" }, roomy && el.p({ class: "tell" }, c.lead || c.about),
            el.div({ class: "cloth", style: { "--at": up ? at : 0, transitionDelay: up ? `${Math.min(i * 35, 500)}ms` : "0ms" } },
              h(Cloth, { category: c.category, flying: at > 0, dim: c.state === "idle", seed: i, width: dense ? 20 : 52, height: dense ? 15 : 38 }))),
          el.div({ class: "foot" }, el.span({ class: "name" }, c.name), el.span({ class: "sub" }, dense ? c.value : sub)));
      })));
}

function Row({ a, flag, anyLive }) {
  const live = ACTIVE.has(a.status);
  return el.tr({ class: live ? "" : "over" },
    el.td(null, el.a({ class: "rowlink", href: url("agents", a.id) }, h(Who, { a }))),
    el.td(null, h(Status, { a })),
    el.td({ class: "wide" }, el.span({ class: "where" }, h(Pennant, { category: a.category }), el.span({ class: "clip" }, a.challenge))),
    el.td({ class: "fluid" }, h(Doing, { a, flag })),
    anyLive && el.td({ class: "wide-only" }, h(Activity, { bins: a.activity })),
    el.td({ class: "r", "data-label": "Steps" }, count(a.steps)),
    el.td({ class: "r wide-only" }, a.has_tokens ? short(a.tokens_in + a.tokens_out) : el.span({ class: "quiet", title: "This run did not record its tokens" }, "unknown")),
    el.td({ class: "r wide-only" }, money(a.cost)));
}

export function AgentTable({ agents, flags, grouped }) {
  const flagOf = (id) => flags.find((f) => f.agents.includes(id))?.flag;
  const anyLive = agents.some((a) => ACTIVE.has(a.status));
  const row = (a) => h(Row, { key: a.id, a, anyLive, flag: a.status === "found" ? flagOf(a.id) : undefined });
  const live = agents.filter((a) => ACTIVE.has(a.status)), over = agents.filter((a) => !ACTIVE.has(a.status));
  return el.table({ class: "grid cards" },
    el.caption({ class: "sr" }, "Agents, what each one is doing, and what it has used"),
    el.thead(null, el.tr(null, ["Agent", "Status", "Challenge", anyLive ? "Doing now" : "Result", anyLive && "Last 10 min"].filter(Boolean).map((t) => el.th({ scope: "col" }, t)),
      ["Steps", "Tokens", "Cost"].map((t) => el.th({ scope: "col", class: "r" }, t)))),
    el.tbody(null, grouped
      ? h(Fragment, null, live.map(row),
        over.length > 0 && live.length > 0 && el.tr({ class: "group", key: "over" }, el.td({ colspan: 8 }, "Finished")), over.map(row))
      : agents.map(row)));
}

const Catch = ({ f, now }) => el.li({ class: "catch" },
  h(Pennant, { category: f.category, size: 26 }),
  el.span({ class: "flagtext clip", "data-v": f.verdict, title: f.flag }, f.flag), h(Verdict, { v: f.verdict }),
  el.span({ class: "by clip" }, el.a({ class: "link", href: url("challenges", f.challenge) }, f.challenge), `, ${f.label}${f.effort ? ` ${f.effort}` : ""}${f.agents.length > 1 ? ` and ${f.agents.length - 1} more` : ""}`),
  el.time({ class: "when", datetime: iso(f.found) }, when(f.found, now)));

function LogLine({ e }) {
  const who = el.b(null, `${e.label}${e.effort ? ` ${e.effort}` : ""}`), on = el.a({ class: "link", href: url("challenges", e.challenge) }, e.challenge);
  const said = {
    start: () => [who, " joined ", on],
    finding: () => [who, " shared a note on ", on, el.q(null, e.text)],
    handoff: () => [who, " handed ", on, " to ", el.b(null, e.text), e.why === "refusal" ? " after refusing a step" : e.why === "quota" ? " when its quota ran out" : ""],
    error: () => [who, " hit an error on ", on, el.q(null, e.text)],
    flag: () => [who, " found a flag for ", on, `. ${VERDICT[e.verdict][0]}.`],
    spawn: () => [who, ` sent ${plural(+e.text || 0, "agent")} to `, on],
    kill: () => [who, " called off ", on],
    broadcast: () => [who, " told everyone on ", on, el.q(null, e.text)],
  }[e.kind];
  return el.li(null, el.time({ datetime: iso(e.ts) }, time(e.ts)), el.div(null, said()));
}

export function Overview({ s }) {
  const t = s.totals;
  const facts = [
    ["Agents", `${t.working} working, ${t.waiting} waiting, ${t.done} done`],
    ["Challenges", `${t.left} left${t.found ? `, ${t.found} of them with a flag found` : ""}`],
    ["Flags", `${t.flags_found} found, ${t.flags_sent} sent, ${t.flags_accepted} accepted`],
    ["Tokens", t.tokens_known ? short(t.tokens_in + t.tokens_out) : "Not recorded", `${count(t.tokens_in)} in, ${count(t.tokens_out)} out${t.tokens_known < t.agents ? `. Recorded for ${t.tokens_known} of ${t.agents} agents.` : ""}`],
    ["Cost", money(t.cost), "At API prices. Agents on a subscription are not billed per token."],
  ];
  if (!t.challenges) {
    return h(Empty, { title: "No challenges yet" }, el.p(null, "Start a solve and the agents show up here as they work."),
      el.code(null, "ctf-solve --challenge challenges/<name> --platform local"));
  }
  return el.div({ class: "overview" },
    el.h1({ class: "sr" }, "Overview"),
    el.section({ class: "top", "aria-label": "Challenges" },
      el.div({ class: "score" },
        el.div(null, el.div({ class: "hero" }, t.solved, el.span(null, ` of ${t.challenges}`)), el.p(null, `solved, ${count(t.points)} of ${count(t.points_total)} points`)),
        h(Facts, { rows: facts })),
      h(Line, { challenges: s.challenges })),
    el.div({ class: "floor" },
      el.section({ class: "panel", "aria-label": "Agents" },
        el.div({ class: "panel-head" }, el.h2(null, "Agents"), el.a({ class: "more link", href: "/agents" }, "All agents")),
        el.div({ class: "scroll" }, h(AgentTable, { agents: s.agents.slice(0, 60), flags: s.flags, grouped: true }))),
      el.div({ class: "side" },
        el.section({ class: "panel", "aria-label": "Flags" },
          el.div({ class: "panel-head" }, el.h2(null, "Flags"), el.a({ class: "more link", href: "/flags" }, "All flags")),
          el.div({ class: "scroll" }, s.flags.length
            ? el.ul(null, s.flags.slice(0, 20).map((f) => h(Catch, { key: `${f.agent}${f.flag}`, f, now: s.now })))
            : h(Empty, { title: "No flags yet" }, el.p(null, "Every flag an agent finds lands here, sent or not.")))),
        el.section({ class: "panel", "aria-label": "Log" },
          el.div({ class: "panel-head" }, el.h2(null, "Log")),
          el.div({ class: "scroll" }, el.ol({ class: "log" }, s.feed.slice(0, 40).map((e) => h(LogLine, { key: `${e.ts}${e.kind}${e.agent}`, e }))))))));
}
