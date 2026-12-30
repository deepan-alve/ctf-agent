import { el, h, Fragment, useRef, useState } from "./dom.js";
import { ACTIVE, SAID, STATE, STATUS, VERDICT, plural, span } from "./format.js";
import { useNow } from "./store.js";

// Tabler Icons, MIT licence.
const ICONS = {
  check: ["M5 12l5 5l10 -10"],
  x: ["M18 6l-12 12", "M6 6l12 12"],
  pause: ["M9 5v14", "M15 5v14"],
  question: ["M8 8a3.5 3 0 0 1 3.5 -3h1a3.5 3 0 0 1 3.5 3a3 3 0 0 1 -2 3a3 4 0 0 0 -2 4", "M12 19v.01"],
  clock: ["M3 12a9 9 0 1 0 18 0a9 9 0 0 0 -18 0", "M12 7v5l3 3"],
  alert: ["M12 9v4", "M12 17v.01", "M12 3l9.5 17h-19z"],
  copy: ["M7 9.667a2.667 2.667 0 0 1 2.667 -2.667h8.666a2.667 2.667 0 0 1 2.667 2.667v8.666a2.667 2.667 0 0 1 -2.667 2.667h-8.666a2.667 2.667 0 0 1 -2.667 -2.667z", "M4.012 16.737a2.005 2.005 0 0 1 -1.012 -1.737v-10c0 -1.1 .9 -2 2 -2h10c.75 0 1.158 .385 1.5 1"],
  back: ["M5 12h14", "M5 12l6 6", "M5 12l6 -6"],
  claude: ["M12 12h-8.84", "M12 12l-7.48 -4.86", "M12 12l-3.95 -8.09", "M12 12l1.48 -8.41", "M12 12l5.85 -6.72", "M12 12l8.69 -1.22", "M12 12l8.68 2.33", "M12 12l6.89 5.79", "M12 12l4.12 7.76", "M12 12l-.47 8.93", "M12 12l-4.96 7.36", "M12 12l-7 4.72"],
  openai: ["M11.217 19.384a3.501 3.501 0 0 0 6.783 -1.217v-5.167l-6 -3.35", "M5.214 15.014a3.501 3.501 0 0 0 4.446 5.266l4.34 -2.534v-6.946", "M6 7.63c-1.391 -.236 -2.787 .395 -3.534 1.689a3.474 3.474 0 0 0 1.271 4.745l4.263 2.514l6 -3.348", "M12.783 4.616a3.501 3.501 0 0 0 -6.783 1.217v5.067l6 3.45", "M18.786 8.986a3.501 3.501 0 0 0 -4.446 -5.266l-4.34 2.534v6.946", "M18 16.302c1.391 .236 2.787 -.395 3.534 -1.689a3.474 3.474 0 0 0 -1.271 -4.745l-4.308 -2.514l-5.955 3.42"],
  deepseek: ["M11.8 5.2c1.9 .8 3.6 2.3 5 4.4c1 .9 1.7 2.4 1.7 4c0 1.7 -1.3 3.2 -3.5 4.2c-1.6 1 -3.5 1.5 -5.5 1.4c-3.8 -.2 -6.6 -3.4 -6.5 -7.2c0 -2.3 1 -4.3 2.6 -5.6c1.8 -1.4 4 -1.9 6.2 -1.2", "M16.8 9.6c-.9 -1.3 -1.2 -3 -.8 -4.8c.9 .6 1.7 1.5 2.1 2.6c.9 -.9 2.1 -1.4 3.4 -1.4c-.4 2 -2.3 3.5 -4.7 3.6", "M3.1 11c3.6 0 6.2 1.6 8 4.2c1 1.5 2.3 2.4 3.9 2.6", "M12.8 11.6h.01"],
  gemini: ["M12 3a12 12 0 0 0 9 9a12 12 0 0 0 -9 9a12 12 0 0 0 -9 -9a12 12 0 0 0 9 -9"],
  coordinator: ["M4 5h16v11h-9l-4 4v-4h-3z", "M8 9h8", "M8 12h5"],
  other: ["M6 6h12v12h-12z", "M9 3v3", "M15 3v3", "M9 18v3", "M15 18v3", "M3 9h3", "M3 15h3", "M18 9h3", "M18 15h3"],
  spin: ["M12 3a9 9 0 1 0 9 9"],
  right: ["M5 12h14", "M13 18l6 -6", "M13 6l6 6"],
  down: ["M6 9l6 6l6 -6"],
  search: ["M3 10a7 7 0 1 0 14 0a7 7 0 1 0 -14 0", "M21 21l-6 -6"],
  note: ["M8 9h8", "M8 13h6", "M18 4a3 3 0 0 1 3 3v8a3 3 0 0 1 -3 3h-5l-5 3v-3h-2a3 3 0 0 1 -3 -3v-8a3 3 0 0 1 3 -3z"],
  play: ["M7 4v16l13 -8z"],
  overview: ["M5 4h4a1 1 0 0 1 1 1v6a1 1 0 0 1 -1 1h-4a1 1 0 0 1 -1 -1v-6a1 1 0 0 1 1 -1", "M5 16h4a1 1 0 0 1 1 1v2a1 1 0 0 1 -1 1h-4a1 1 0 0 1 -1 -1v-2a1 1 0 0 1 1 -1", "M15 12h4a1 1 0 0 1 1 1v6a1 1 0 0 1 -1 1h-4a1 1 0 0 1 -1 -1v-6a1 1 0 0 1 1 -1", "M15 4h4a1 1 0 0 1 1 1v2a1 1 0 0 1 -1 1h-4a1 1 0 0 1 -1 -1v-2a1 1 0 0 1 1 -1"],
  challenges: ["M4 4h6", "M14 4h6", "M4 10a2 2 0 0 1 2 -2h2a2 2 0 0 1 2 2v8a2 2 0 0 1 -2 2h-2a2 2 0 0 1 -2 -2z", "M14 10a2 2 0 0 1 2 -2h2a2 2 0 0 1 2 2v2a2 2 0 0 1 -2 2h-2a2 2 0 0 1 -2 -2z"],
  agents: ["M6 6a2 2 0 0 1 2 -2h8a2 2 0 0 1 2 2v4a2 2 0 0 1 -2 2h-8a2 2 0 0 1 -2 -2z", "M12 2v2", "M9 12v9", "M15 12v9", "M5 16l4 -2", "M15 14l4 2", "M9 18h6", "M10 8v.01", "M14 8v.01"],
  flags: ["M5 5a5 5 0 0 1 7 0a5 5 0 0 0 7 0v9a5 5 0 0 1 -7 0a5 5 0 0 0 -7 0z", "M5 21v-7"],
  writeups: ["M14 3v4a1 1 0 0 0 1 1h4", "M17 21h-10a2 2 0 0 1 -2 -2v-14a2 2 0 0 1 2 -2h7l5 5v11a2 2 0 0 1 -2 2z", "M9 9h1", "M9 13h6", "M9 17h6"],
  sites: ["M3 7a3 3 0 0 1 3 -3h12a3 3 0 0 1 3 3v2a3 3 0 0 1 -3 3h-12a3 3 0 0 1 -3 -3z", "M3 15a3 3 0 0 1 3 -3h12a3 3 0 0 1 3 3v2a3 3 0 0 1 -3 3h-12a3 3 0 0 1 -3 -3z", "M7 8v.01", "M7 16v.01"],
  system: ["M3 12h4l3 8l4 -16l3 8h4"],
  docker: ["M22 12.54c-1.804 -.345 -2.701 -1.08 -3.523 -2.94c-.487 .696 -1.102 1.568 -.92 2.4c.028 .238 -.32 1 -.557 1h-14c0 5.208 3.164 7 6.196 7c4.124 .022 7.828 -1.376 9.854 -5c1.146 -.101 2.296 -1.505 2.95 -2.46z", "M5 10h3v3h-3z", "M8 10h3v3h-3z", "M11 10h3v3h-3z", "M8 7h3v3h-3z", "M11 7h3v3h-3z", "M11 4h3v3h-3z", "M4.571 18c1.5 0 2.047 -.074 2.958 -.78", "M10 16l0 .01"],
  more: ["M5 12v.01", "M12 12v.01", "M19 12v.01"],
  plus: ["M12 5v14", "M5 12h14"],
  folder: ["M5 4h4l3 3h7a2 2 0 0 1 2 2v8a2 2 0 0 1 -2 2h-14a2 2 0 0 1 -2 -2v-11a2 2 0 0 1 2 -2"],
  chevron: ["M9 6l6 6l-6 6"],
  trophy: ["M8 21h8", "M12 17v4", "M7 4h10v5a5 5 0 0 1 -10 0z", "M5 9a2 2 0 0 1 -2 -2v-1h4", "M19 9a2 2 0 0 1 2 -2v-1h-4"],
  competitions: ["M8 21h8", "M12 17v4", "M7 4h10v5a5 5 0 0 1 -10 0z", "M5 9a2 2 0 0 1 -2 -2v-1h4", "M19 9a2 2 0 0 1 2 -2v-1h-4"],
  again: ["M20 11a8.1 8.1 0 0 0 -15.5 -2m-.5 -4v4h4", "M4 13a8.1 8.1 0 0 0 15.5 2m.5 4v-4h-4"],
  download: ["M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2 -2v-2", "M7 11l5 5l5 -5", "M12 4v12"],
  edit: ["M7 7h-1a2 2 0 0 0 -2 2v9a2 2 0 0 0 2 2h9a2 2 0 0 0 2 -2v-1", "M20.385 6.585a2.1 2.1 0 0 0 -2.97 -2.97l-8.415 8.385v3h3z", "M16 5l3 3"],
  out: ["M12 6h-6a2 2 0 0 0 -2 2v10a2 2 0 0 0 2 2h10a2 2 0 0 0 2 -2v-6", "M11 13l9 -9", "M15 4h5v5"],
  web: ["M3 12a9 9 0 1 0 18 0a9 9 0 0 0 -18 0", "M3.6 9h16.8", "M3.6 15h16.8", "M11.5 3a17 17 0 0 0 0 18", "M12.5 3a17 17 0 0 1 0 18"],
  crypto: ["M5 13a2 2 0 0 1 2 -2h10a2 2 0 0 1 2 2v6a2 2 0 0 1 -2 2h-10a2 2 0 0 1 -2 -2z", "M11 16a1 1 0 1 0 2 0a1 1 0 0 0 -2 0", "M8 11v-4a4 4 0 1 1 8 0v4"],
  pwn: ["M9 9v-1a3 3 0 0 1 6 0v1", "M8 9h8a6 6 0 0 1 1 3v3a5 5 0 0 1 -10 0v-3a6 6 0 0 1 1 -3", "M3 13h4", "M17 13h4", "M12 20v-6", "M4 19l3.35 -2", "M20 19l-3.35 -2", "M4 7l3.75 2.4", "M20 7l-3.75 2.4"],
  rev: ["M5 6a1 1 0 0 1 1 -1h12a1 1 0 0 1 1 1v12a1 1 0 0 1 -1 1h-12a1 1 0 0 1 -1 -1z", "M9 9h6v6h-6z", "M3 10h2", "M3 14h2", "M10 3v2", "M14 3v2", "M21 10h-2", "M21 14h-2", "M14 21v-2", "M10 21v-2"],
  forensics: ["M14 3v4a1 1 0 0 0 1 1h4", "M12 21h-5a2 2 0 0 1 -2 -2v-14a2 2 0 0 1 2 -2h7l5 5v4.5", "M14 17.5a2.5 2.5 0 1 0 5 0a2.5 2.5 0 1 0 -5 0", "M18.5 19.5l2.5 2.5"],
  misc: ["M4 7h3a1 1 0 0 0 1 -1v-1a2 2 0 0 1 4 0v1a1 1 0 0 0 1 1h3a1 1 0 0 1 1 1v3a1 1 0 0 0 1 1h1a2 2 0 0 1 0 4h-1a1 1 0 0 0 -1 1v3a1 1 0 0 1 -1 1h-3a1 1 0 0 1 -1 -1v-1a2 2 0 0 0 -4 0v1a1 1 0 0 1 -1 1h-3a1 1 0 0 1 -1 -1v-3a1 1 0 0 1 1 -1h1a2 2 0 0 0 0 -4h-1a1 1 0 0 1 -1 -1v-3a1 1 0 0 1 1 -1"],
};
export const Icon = ({ name, size = 16, stroke = 2 }) =>
  h("svg", { width: size, height: size, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", "stroke-width": stroke, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" },
    ICONS[name].map((d) => h("path", { d })));

const KIND = { reverse: "rev", reversing: "rev", "reverse engineering": "rev", cryptography: "crypto", binary: "pwn", forensic: "forensics", miscellaneous: "misc" };
export const Kind = ({ category, size = 16 }) => {
  const c = (category || "").toLowerCase(), key = KIND[c] || c;
  return el.span({ class: "kind", title: category || undefined }, h(Icon, { name: ["web", "crypto", "pwn", "rev", "forensics", "misc"].includes(key) ? key : "flags", size, stroke: 1.8 }));
};

/** How far a challenge is. The shape says it too, so colour is never alone. */
export const StateIcon = ({ state, size = 16 }) => h("svg", { class: "state", "data-s": state, width: size, height: size, viewBox: "0 0 16 16", role: "img", "aria-label": STATE[state] },
  state === "accepted" ? [h("circle", { cx: 8, cy: 8, r: 7, class: "full" }), h("path", { d: "M5 8.2l2.1 2.1L11 6.2", class: "cut" })]
    : state === "found" ? [h("circle", { cx: 8, cy: 8, r: 6.2 }), h("path", { d: "M6.2 11.6V4.9h4.4l-1.3 1.7 1.3 1.7H6.2" })]
      : state === "working" ? [h("circle", { cx: 8, cy: 8, r: 6.2 }), h("path", { d: "M8 4.4a3.6 3.6 0 0 1 0 7.2z", class: "full" })]
        : state === "stopped" ? [h("circle", { cx: 8, cy: 8, r: 6.2 }), h("path", { d: "M6.4 6v4M9.6 6v4" })]
          : h("circle", { cx: 8, cy: 8, r: 6.2, "stroke-dasharray": "2.4 2.47" }));

export const Logo = ({ size = 24 }) => h("svg", { width: size, height: size, viewBox: "0 0 24 24", "aria-hidden": "true" },
  h("rect", { width: 24, height: 24, rx: 6, fill: "var(--mulberry)" }),
  h("path", { d: "M7 5v14", stroke: "#fff", "stroke-width": 2, "stroke-linecap": "round" }),
  h("path", { d: "M9 5.6h9l-2.6 3.3L18 12.2H9z", fill: "#fff" }));

const brand = (b) => (ICONS[b] ? b : "other");
export const Mark = ({ a, size = 18 }) => el.span({ class: "mark", "data-b": brand(a.brand), title: a.label }, h(Icon, { name: brand(a.brand), size, stroke: 1.8 }));
export const nameOf = (a) => `${a.label}${a.effort ? ` ${a.effort}` : ""}`;
export const Who = ({ a, size = 18 }) => el.span({ class: "who" }, h(Mark, { a, size }),
  el.span({ class: "clip" }, el.span({ class: "name" }, a.label), a.effort && el.span({ class: "effort" }, ` ${a.effort}`)));

/** The makers on a challenge, once each. */
export const Team = ({ agents }) => {
  const seen = new Map();
  for (const a of agents) seen.set(a.brand, a);
  return el.span({ class: "team" }, [...seen.values()].map((a) => h(Mark, { key: a.brand, a, size: 16 })));
};

const Elapsed = ({ a }) => span(useNow() - a.started);
const Retry = ({ until }) => { const left = until - useNow(); return left > 0 ? `Waiting ${span(left)}` : "Back soon"; };
export const Badge = ({ tone, icon, children, title }) => el.span({ class: "badge", "data-tone": tone, title }, h(Icon, { name: icon, size: 12, stroke: 2.6 }), children);
const LOOK = { starting: ["blue", "spin"], working: ["blue", "spin"], waiting: ["amber", "clock"], paused: ["amber", "pause"], found: ["green", "check"], handed_over: ["grey", "right"], gave_up: ["grey", "pause"], failed: ["red", "x"], stopped: ["grey", "x"], lost: ["red", "alert"] };
export const Status = ({ a, timed = false }) => {
  const [word, why] = STATUS[a.status], [tone, icon] = LOOK[a.status];
  return h(Badge, { tone, icon, title: why || undefined }, a.status === "waiting" && a.wait_until ? h(Retry, { until: a.wait_until })
    : timed && a.status === "working" ? [word, " ", h(Elapsed, { a })] : word);
};
const TONE = { accepted: "green", rejected: "red", error: "red", unverified: "amber", dry_run: "amber", held: "amber" };
export const Verdict = ({ v }) => h(Badge, { tone: TONE[v] || "grey", icon: VERDICT[v][1], title: SAID[v] }, VERDICT[v][0]);

/** What an agent is running, or how its run ended. */
export const Doing = ({ a, flag }) => {
  if (a.status === "found" && flag) return el.span({ class: "doing clip", title: flag }, flag);
  if (a.status === "handed_over") return el.span({ class: "doing say clip" }, `To ${a.handed_to || "another model"}${a.handed_why === "refusal" ? ", after a refusal" : a.handed_why === "quota" ? ", out of quota" : ""}`);
  if (a.status === "failed" && a.error) return el.span({ class: "doing say clip", title: a.error }, a.error);
  if (a.status === "starting") return el.span({ class: "doing say clip" }, "Waiting for a container");
  if (!ACTIVE.has(a.status)) return el.span({ class: "doing say clip" }, a.status === "found" ? "" : "No flag");
  if (!a.doing) return el.span({ class: "doing say clip" }, "Reading the challenge");
  const text = a.doing.text || a.doing.tool;
  return el.span({ class: "doing clip", title: text }, text);
};

/** Steps over the last ten minutes, one tick per thirty seconds. */
export const Ticks = ({ bins }) => {
  if (!bins) return null;
  const two = []; for (let i = 0; i < bins.length; i += 3) two.push(bins[i] + (bins[i + 1] || 0) + (bins[i + 2] || 0));
  const top = Math.max(3, ...two), total = bins.reduce((a, b) => a + b, 0), label = `${plural(total, "step")} in the last 10 minutes`;
  return h("svg", { class: "ticks", width: two.length * 4 - 1, height: 16, role: "img", "aria-label": label }, h("title", null, label),
    two.map((n, i) => { const tall = n ? 5 + (n / top) * 11 : 3; return h("rect", { key: i, x: i * 4, y: 16 - tall, width: 3, height: tall, rx: 1, class: n ? "on" : "" }); }));
};

/** One bar cut into shares. Each part has a gap, a title and a number nearby. */
export const Split = ({ parts, label }) => el.div({ class: "split-bar", role: "img", "aria-label": label },
  parts.filter((p) => p.n > 0).map((p) => el.i({ key: p.key, title: p.title, style: { flexGrow: p.n, background: p.color } })));

/** A number that rolls in when it changes, and stays still when it does not. */
export const Num = ({ children }) => {
  const first = useRef(true), was = useRef(children);
  if (was.current !== children) { first.current = false; was.current = children; }
  return el.span({ class: first.current ? "num" : "num pop", key: String(children) }, children);
};

/** Sits beside a .flagtext. If the browser blocks the clipboard, select the flag instead. */
export function Copy({ text, what = "flag" }) {
  const [said, say] = useState("");
  const copy = async (e) => {
    e.preventDefault();
    const near = e.currentTarget.closest(".copy").parentElement.parentElement.querySelector(".flagtext");
    try { await navigator.clipboard.writeText(text); say("Copied"); } catch {
      if (near) getSelection().selectAllChildren(near);
      say(near ? "Selected. Press Ctrl+C" : "The browser blocked the clipboard");
    }
    setTimeout(() => say(""), 2500);
  };
  return el.span({ class: "copy above" },
    el.button({ class: "btn icon", type: "button", onClick: copy, "aria-label": `Copy ${what}`, title: `Copy ${what}` }, h(Icon, { name: said === "Copied" ? "check" : "copy", size: 15 })),
    el.span({ class: "said", role: "status" }, said));
}

export const Tabs = ({ label, value, options, onPick }) => el.div({ class: "tabs", role: "group", "aria-label": label },
  options.map(([key, word, n]) => el.button({ type: "button", key, "aria-pressed": String(key === value), onClick: () => onPick(key) },
    word, n !== undefined && el.span({ class: "n" }, n))));

export const Facts = ({ rows }) => el.dl({ class: "facts" },
  rows.filter(Boolean).map(([k, v, title]) => h(Fragment, { key: k }, el.dt(null, k), el.dd({ title }, v))));

/** A filled bar for a share of a limit. The number always stands beside it. */
export const Gauge = ({ value, label, tone }) => el.div({ class: "gauge", "data-tone": tone, role: "meter", "aria-label": label, "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuenow": Math.round(Math.min(1, value) * 100) },
  el.i({ style: { width: `${Math.min(1, Math.max(0, value)) * 100}%` } }));

/** A command to paste into a terminal. */
export const Command = ({ text }) => el.div({ class: "command" }, el.code({ class: "flagtext" }, text), h(Copy, { text, what: "command" }));

export const Empty = ({ title, children }) => el.div({ class: "empty" }, el.h2(null, title), children);
