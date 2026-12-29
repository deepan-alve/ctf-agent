import { el, h, useEffect, useLayoutEffect, useRef, useState } from "../dom.js";
import { ACTIVE, count, iso, money, plural, short, span, timeSec, when } from "../format.js";
import { Copy, Empty, Facts, Icon, Kind, Status, Verdict, Who } from "../parts.js";
import { store, url } from "../store.js";

/** Tool results arrive as text. Claude's shell results are a printed Python dict. */
export function output(result) {
  const m = /^\{'stdout': (['"])/.exec(result);
  if (!m) return result;
  const q = m[1], unescape = (t) => t.replace(/\\(n|t|r|\\|'|")/g, (_, c) => ({ n: "\n", t: "\t", r: "" })[c] ?? c);
  const rest = result.slice(m[0].length), end = rest.indexOf(`${q}, 'stderr': `);
  if (end < 0) return unescape(rest);
  const err = /^(['"])(.*?)\1, 'interrupted'/s.exec(rest.slice(end + `${q}, 'stderr': `.length));
  return [unescape(rest.slice(0, end)), err && unescape(err[2])].filter(Boolean).join("\n");
}

const NOTE = {
  start: () => ["Started"],
  finding: (e) => ["Shared a note", e.text],
  wait: (e) => ["Cooling down", `tries again ${timeSec(e.until)}`],
  wait_operator: () => ["Paused, waiting for you"],
  paused: () => ["You paused it"],
  resumed: () => ["You set it going again"],
  bump: () => ["Went again, with notes from the other agents"],
  handoff: (e) => ["Handed over", `to ${e.to}${e.reason ? ` (${e.reason})` : ""}`],
  handoff_requested: (e) => ["Asked to hand off to the specialist", e.reason],
  refusal_detected: () => ["Refused a step"],
  loop_break: () => ["Stopped a loop", "it kept running the same command"],
  error: (e) => ["Error", e.error],
  turn_failed: (e) => ["Turn failed", e.error],
  finish: (e) => ({ flag_found: ["Finished with a flag"], gave_up: ["Out of ideas for now"], cancelled: ["Called off"], refusal: ["Ended on a refusal"], quota_error: ["Out of quota"], error: ["Ended with an error"] })[e.status],
};

const LOOKS = { start: "play", finding: "note", wait: "clock", wait_operator: "pause", paused: "pause", resumed: "play", bump: "play", handoff: "right", handoff_requested: "right", finish: "flags" };

/** Operator messages carry a hidden mark so a challenge can't forge them. Hide it in the UI. */
const unmark = (text) => String(text || "").replace(/^\[operator [0-9a-f]{6}\]\s*/, "");

/** Join each call with its result, and drop bookkeeping events. */
export function readSteps(events) {
  const out = [];
  for (const e of events) {
    if (e.type === "tool_call") {
      let args = {};
      try { args = JSON.parse(e.args); } catch { args = { text: e.args }; }
      out.push({ kind: "step", n: e.step, ts: e.ts, tool: e.tool, args });
    } else if (e.type === "tool_result") {
      const call = out.findLast((x) => x.kind === "step" && x.n === e.step);
      if (call) { call.result = output(e.result || ""); call.took = e.ts - call.ts; }
    } else if (e.type === "model_response") { if (e.text?.trim()) out.push({ kind: "say", ts: e.ts, text: e.text.trim() }); }
    else if (e.type === "thinking") { if (e.text?.trim()) out.push({ kind: "think", ts: e.ts, text: e.text.trim() }); }
    else if (e.type === "said") out.push({ kind: "said", ts: e.ts, text: unmark(e.text) });
    else if (e.type === "submission") out.push({ kind: "flag", ts: e.ts, flag: e.flag, verdict: e.verdict });
    else if (NOTE[e.type]) { const note = NOTE[e.type](e); if (note) out.push({ kind: "note", ts: e.ts, title: note[0], text: note[1], icon: LOOKS[e.type] || "alert" }); }
  }
  return out;
}

/** What a step ran, in the terms the tool uses. */
export function ran({ tool, args }) {
  if (tool === "StructuredOutput") return args.method || "";
  return args.command ?? args.url ?? args.path ?? args.flag ?? args.message ?? args.text ?? JSON.stringify(args);
}

export const RUNS_ON = { "claude-sdk": "Claude subscription", codex: "Codex subscription", deepseek: "DeepSeek API", bedrock: "Amazon Bedrock", azure: "Azure OpenAI", google: "Gemini API", zen: "OpenCode Zen" };
const LONG = 600;
export function Step({ x }) {
  if (x.kind === "said") return el.li({ class: "step said" }, el.time({ datetime: iso(x.ts) }, timeSec(x.ts)), el.div({ class: "bubble" }, el.span({ class: "from" }, "You"), el.p(null, x.text)));
  if (x.kind === "think") return el.li({ class: "step think" }, el.span({ class: "n" }, h(Icon, { name: "misc", size: 14 })), el.time({ datetime: iso(x.ts) }, timeSec(x.ts)), el.details(null, el.summary(null, "Thinking"), el.p(null, x.text)));
  if (x.kind === "say") return el.li({ class: "step say" }, el.span({ class: "n" }, h(Icon, { name: "coordinator", size: 15 })), el.time({ datetime: iso(x.ts) }, timeSec(x.ts)), el.p(null, x.text));
  if (x.kind !== "step") {
    return el.li({ class: "step note", "data-v": x.verdict }, el.span({ class: "n" }, h(Icon, { name: x.kind === "flag" ? "flags" : x.icon, size: 15 })), el.time({ datetime: iso(x.ts) }, timeSec(x.ts)),
      x.kind === "flag" ? el.div({ class: "where" }, el.strong(null, "Flag"), el.span({ class: "flagtext", "data-v": x.verdict }, x.flag), h(Verdict, { v: x.verdict }))
        : el.div(null, el.strong(null, x.title), x.text && el.span({ class: "soft" }, ` ${x.text}`)));
  }
  const body = ran(x);
  const long = x.result?.length > LONG;
  return el.li({ class: "step" }, el.span({ class: "n" }, x.n), el.time({ datetime: iso(x.ts) }, timeSec(x.ts)),
    el.div(null, el.div({ class: "cmd" }, !/^bash$/i.test(x.tool) && el.span({ class: "tool" }, x.tool === "StructuredOutput" ? "Final answer" : x.tool), body),
      x.result && (long ? el.details(null, el.summary(null, `Output, ${plural(x.result.split("\n").length, "line")}`), el.pre(null, x.result)) : el.pre(null, x.result)),
      x.took > 20 && el.span({ class: "quiet", style: { fontSize: "var(--t-s)" } }, `took ${span(x.took)}`)));
}

export function useTrace(id, tick) {
  const [t, set] = useState({ id: null, events: [], missing: false });
  const ref = useRef(t);
  useEffect(() => {
    let live = true;
    const have = ref.current.id === id ? ref.current.events : [];
    fetch(`/api/trace/${encodeURIComponent(id)}?after=${have.length}`).then(async (r) => {
      if (!live) return;
      if (!r.ok) { ref.current = { id, events: have, missing: r.status === 404 }; set(ref.current); return; }
      const data = await r.json();
      if (ref.current.id !== id || data.events.length) { ref.current = { id, events: [...have, ...data.events], missing: false }; set(ref.current); }
    }).catch(() => {});
    return () => { live = false; };
  }, [id, tick]);
  return t.id === id ? t : { events: null, missing: false };
}

export function Run({ s, id }) {
  const a = s.agents.find((x) => x.id === id);
  const { events, missing } = useTrace(id, a && ACTIVE.has(a.status) ? store.etag : a?.status);
  const box = useRef(null), follow = useRef(true);
  const n = events?.length || 0;
  useLayoutEffect(() => { const b = box.current; if (b && follow.current && a && ACTIVE.has(a.status)) b.scrollTop = b.scrollHeight; }, [n]);
  if (!a) return h(Empty, { title: "No such agent" }, el.p(null, missing ? "Its trace is not in the logs folder." : "Looking for its trace."));
  const flags = s.flags.filter((f) => f.agents.includes(id));
  const team = s.agents.filter((x) => x.swarm === a.swarm && x.id !== id);
  return el.div({ class: "page run" },
    el.header({ class: "head" }, el.nav({ class: "crumbs", "aria-label": "You are here" }, el.a({ class: "link", href: url("challenges", a.challenge) }, h(Kind, { category: a.category, size: 15 }), a.challenge), el.span({ "aria-hidden": "true" }, "/"), el.h1(null, h(Who, { a, size: 20 }))), h(Status, { a, timed: true })),
    el.div({ class: "beside" },
      el.section({ class: "card trace", ref: box, onScroll: (e) => { const b = e.currentTarget; follow.current = b.scrollHeight - b.scrollTop - b.clientHeight < 80; }, "aria-label": "Trace", tabindex: 0 },
        events === null ? null : el.ol(null, readSteps(events).map((x, i) => h(Step, { key: i, x })))),
      el.div({ class: "stack" },
        el.section({ class: "card" }, el.div({ class: "title" }, el.h2(null, "This run")), h(Facts, { rows: [
          ["Started", when(a.started, s.now)], a.ended && ["Ran for", span(a.elapsed)], ["Steps", count(a.steps)], ["Tries", count(a.tries)],
          ["Tokens", a.has_tokens ? `${short(a.tokens_in)} in, ${short(a.tokens_out)} out` : "not recorded"], a.tokens_cached > 0 && ["From cache", short(a.tokens_cached), "Input the model had already read. It costs about a tenth."], ["Cost", money(a.cost), "At API prices. Agents on a subscription are not billed per token."],
          a.container && ["Container", el.code(null, a.container)], a.provider && ["Runs on", RUNS_ON[a.provider] || `${a.provider} API`],
          a.takes_over && ["Took over", "from another agent"], a.handed_to && ["Handed to", a.handed_to],
        ] })),
        flags.length > 0 && el.section({ class: "card" }, el.div({ class: "title" }, el.h2(null, flags.length === 1 ? "Flag" : "Flags")), el.ul({ class: "list" }, flags.map((f) => el.li({ class: "tried", key: f.flag },
          el.div({ class: "where" }, el.span({ class: "flagtext", "data-v": f.verdict }, f.flag), h(Copy, { text: f.flag })), h(Verdict, { v: f.verdict }))))),
        team.length > 0 && el.section({ class: "card" }, el.div({ class: "title" }, el.h2(null, "Same challenge")), el.ul({ class: "list" }, team.map((x) => el.li({ key: x.id }, el.a({ class: "mate", href: url("agents", x.id) }, h(Who, { a: x }), h(Status, { a: x })))))))));
}
