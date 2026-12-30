import { el, h, useRef, useState } from "./dom.js";
import { count, plural, time, when } from "./format.js";
import { Mark, nameOf } from "./parts.js";
import { useSize } from "./store.js";

const PAD = { left: 40, right: 16, top: 26, foot: 22 };
const PACE_H = 46;

/** Round numbers for an axis: 0, 500, 1000. */
export function ticks(top, want = 3) {
  const raw = top / want, unit = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].find((m) => m * unit >= raw) * unit;
  const out = [];
  for (let v = 0; v < top + step * 0.999; v += step) out.push(v);
  return out;
}

/** Points after each solve. Solves with no known time are already in at the start. */
export function score(challenges, start) {
  const solved = challenges.filter((c) => c.state === "accepted" && c.value > 0);
  const timed = solved.filter((c) => c.solver?.found >= start).sort((a, b) => a.solver.found - b.solver.found);
  let sum = solved.reduce((n, c) => n + c.value, 0) - timed.reduce((n, c) => n + c.value, 0);
  const from = sum;
  return { from, steps: timed.map((c) => ({ c, ts: c.solver.found, sum: (sum += c.value) })) };
}

export function Score({ s }) {
  const box = useRef(null);
  const size = useSize(box), [over, setOver] = useState(null);
  const { start, end, bins } = s.pace, long = Math.max(1, end - start), { w } = size;
  const { from, steps } = score(s.challenges, start), scored = steps.length > 0;
  const x = (ts) => PAD.left + ((ts - start) / long) * (w - PAD.left - PAD.right);
  const base = size.h - PAD.foot, paceTop = scored ? base - PACE_H : PAD.top, floor = paceTop - 14;
  // With no points to show, the steps get the whole chart and the scale.
  const marks = ticks(scored ? steps.at(-1).sum : Math.max(4, ...bins)), top = marks.at(-1), ground = scored ? floor : base;
  const y = (v) => ground - (v / top) * (ground - PAD.top);
  const line = scored && `M${x(start)} ${y(from)}` + steps.map((p, i) => `H${x(p.ts)}V${y(p.sum)}`).join("") + `H${x(end)}`;
  const most = scored ? Math.max(1, ...bins) : top, each = (w - PAD.left - PAD.right) / bins.length;
  const every = Math.max(1, Math.round(5 / Math.max(1, w / 220)));
  const clock = [0, 1, 2, 3, 4].filter((i) => i % every === 0).map((i) => start + (long * i) / 4);
  let last = -Infinity; // name a solve only where its name has room
  const names = steps.map((p) => { const at = x(p.ts), need = p.c.name.length * 6.4 + 12; const ok = at - need > last && at - need > PAD.left; if (ok) last = at; return ok; });

  const move = (e) => {
    const r = box.current.getBoundingClientRect(), at = Math.min(1, Math.max(0, (e.clientX - r.left - PAD.left) / (w - PAD.left - PAD.right)));
    const ts = start + at * long, near = steps.reduce((b, p) => (Math.abs(x(p.ts) - x(ts)) < Math.min(14, b ? Math.abs(x(b.ts) - x(ts)) : 14) ? p : b), null);
    setOver({ ts: near?.ts ?? ts, near, sum: steps.findLast((p) => p.ts <= (near?.ts ?? ts))?.sum ?? from, bin: Math.min(bins.length - 1, Math.floor(at * bins.length)) });
  };
  return el.div({ class: "chart", ref: box, onPointerMove: move, onPointerLeave: () => setOver(null) },
    w > 0 && size.h > 0 && h("svg", { width: w, height: size.h, role: "img", "aria-label": scored ? `${count(steps.at(-1).sum)} points from ${plural(steps.length, "solve")} between ${time(start)} and ${time(end)}` : `Steps taken between ${time(start)} and ${time(end)}` },
      marks.map((v) => h("g", { key: v }, h("line", { class: "rule", x1: PAD.left, x2: w - PAD.right, y1: y(v), y2: y(v) }), h("text", { x: PAD.left - 10, y: y(v) + 4, "text-anchor": "end" }, count(v)))),
      scored && h("path", { class: "area", d: `${line}V${floor}H${x(start)}Z` }), scored && h("path", { class: "score", d: line }),
      bins.map((n, i) => n > 0 && h("rect", { key: i, class: over?.bin === i ? "pace on" : "pace", x: PAD.left + i * each + 1, width: Math.max(1, each - 2), y: base - Math.max(2, (n / most) * (base - paceTop)), height: Math.max(2, (n / most) * (base - paceTop)), rx: 1.5 })),
      h("line", { class: "rule", x1: PAD.left, x2: w - PAD.right, y1: base, y2: base }),
      scored && h("text", { x: PAD.left - 10, y: base - 2, "text-anchor": "end" }, "Steps"),
      clock.map((t, i) => h("text", { key: i, x: x(t), y: size.h - 5, "text-anchor": i === 0 ? "start" : t === end ? "end" : "middle" }, time(t))),
      over && h("line", { class: "cross", x1: x(over.ts), x2: x(over.ts), y1: PAD.top - 8, y2: base }),
      steps.map((p, i) => h("g", { key: p.c.name }, h("circle", { class: "solve", cx: x(p.ts), cy: y(p.sum), r: over?.near === p ? 6 : 4.5 }),
        names[i] && h("text", { class: "name", x: x(p.ts) - 6, y: y(p.sum) - 9, "text-anchor": "end" }, p.c.name)))),
    over && el.div({ class: "tip", style: { left: `${x(over.ts)}px`, "--flip": x(over.ts) > w * 0.7 ? "calc(-100% - 12px)" : "12px" } },
      over.near ? [el.b(null, `${over.near.c.name}, +${count(over.near.c.value)}`), el.span({ class: "by" }, h(Mark, { a: over.near.c.solver, size: 14 }), nameOf(over.near.c.solver))] : null,
      scored && el.span(null, `${count(over.sum)} points`), el.span({ class: "quiet" }, `${when(over.ts, s.now)}, ${plural(bins[over.bin], "step")}`)));
}
