import { el, h, Fragment, useState } from "./dom.js";
import { ACTIVE, RUNG, SAID, STATUS, VERDICT, plural, span } from "./format.js";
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
};
export const Icon = ({ name, size = 16, stroke = 2 }) =>
  h("svg", { width: size, height: size, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", "stroke-width": stroke, "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" },
    ICONS[name].map((d) => h("path", { d })));

export const Logo = () => h("svg", { width: 28, height: 28, viewBox: "0 0 24 24", "aria-hidden": "true" },
  h("rect", { width: 24, height: 24, rx: 5, fill: "var(--mulberry)" }),
  h("path", { d: "M6 4.5v15", stroke: "#fff", "stroke-width": 2, "stroke-linecap": "round" }),
  h("path", { d: "M8.2 5.2h10.3l-3 3.6 3 3.6H8.2z", fill: "#fff" }));

export const Who = ({ a, size = 18 }) => el.span({ class: "who" },
  h(Icon, { name: ICONS[a.brand] ? a.brand : "other", size, stroke: 1.7 }),
  el.span({ class: "clip" }, el.span({ class: "name" }, a.label), a.effort && el.span({ class: "effort" }, ` ${a.effort}`)));

const Elapsed = ({ a }) => el.small(null, span(useNow() - a.started));
const Retry = ({ until }) => {
  const left = until - useNow();
  return el.small(null, left > 0 ? `${span(left)} left` : "about to retry");
};
export const Status = ({ a, timed = true }) => {
  const [word, why] = STATUS[a.status];
  return el.span({ class: "status", "data-s": a.status, title: why || undefined }, word,
    timed && a.status === "working" && h(Elapsed, { a }),
    timed && a.status === "waiting" && a.wait_until && h(Retry, { until: a.wait_until }));
};

export const Verdict = ({ v }) => {
  const [word, icon] = VERDICT[v];
  return el.span({ class: "verdict", "data-v": v, title: SAID[v] }, h(Icon, { name: icon, size: 14, stroke: 2.4 }), word);
};

/** What an agent is running, or how its run ended. */
export const Doing = ({ a, flag }) => {
  if (a.status === "found" && flag) return el.span({ class: "doing" }, el.span({ class: "clip", title: flag }, flag));
  if (a.status === "handed_over") {
    return el.span({ class: "doing" }, el.span({ class: "idea" }, `To ${a.handed_to || "another model"}${a.handed_why === "refusal" ? ", after a refusal" : a.handed_why === "quota" ? ", out of quota" : ""}`));
  }
  if (a.status === "failed" && a.error) return el.span({ class: "doing" }, el.span({ class: "idea clip", title: a.error }, a.error));
  if (a.status === "starting") return el.span({ class: "doing" }, el.span({ class: "idea" }, "Waiting for a container"));
  if (!ACTIVE.has(a.status) || !a.doing) return null;
  const text = a.doing.text || a.doing.tool;
  return el.span({ class: "doing", title: text },
    !a.doing.running && a.status === "working" && el.span({ class: "idea" }, "Thinking after"),
    a.status === "waiting" && el.span({ class: "idea" }, "Last ran"),
    el.span({ class: "clip" }, text));
};

/** Steps per ten seconds over the last ten minutes. */
export const Activity = ({ bins }) => {
  if (!bins) return null;
  const top = Math.max(3, ...bins), total = bins.reduce((a, b) => a + b, 0);
  const label = `${plural(total, "step")} in the last 10 minutes`;
  return h("svg", { class: "activity", width: 120, height: 20, viewBox: "0 0 120 20", role: "img", "aria-label": label },
    h("title", null, label), h("rect", { class: "base", x: 0, y: 19, width: 120, height: 1 }),
    bins.map((n, i) => n > 0 && h("rect", { x: i * 2, y: 19 - (n / top) * 17, width: 1.4, height: (n / top) * 17 })));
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

export const Empty = ({ title, children }) => el.div({ class: "empty" }, el.h2(null, title), children);
export const rung = (state) => RUNG[state];
