// The International Code of Signals. Each category flies the flag of its first
// letter: P for pwn, W for web, C for crypto. The patterns are the real ones.
import { h } from "./dom.js";

const box = (x0, y0, x1, y1) => [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
const field = (c) => [c, box(0, 0, 1, 1)];
const columns = (...cs) => cs.map((c, i) => [c, box(i / cs.length, 0, (i + 1) / cs.length, 1)]);
const rows = (...cs) => cs.map((c, i) => [c, box(0, i / cs.length, 1, (i + 1) / cs.length)]);
const quarters = (a, b, c, d) => [
  [a, box(0, 0, 0.5, 0.5)], [b, box(0.5, 0, 1, 0.5)], [c, box(0, 0.5, 0.5, 1)], [d, box(0.5, 0.5, 1, 1)],
];
const cross = (c, w = 0.13) => [[c, box(0.5 - w, 0, 0.5 + w, 1)], [c, box(0, 0.5 - w * 1.3, 1, 0.5 + w * 1.3)]];
const saltire = (c, w = 0.16) => [
  [c, [[0, 0], [w, 0], [1, 1 - w], [1, 1], [1 - w, 1], [0, w]]],
  [c, [[1, 0], [1, w], [w, 1], [0, 1], [0, 1 - w], [1 - w, 0]]],
];
const swallow = (c) => [c, [[0, 0], [1, 0], [0.74, 0.5], [1, 1], [0, 1]]];
const disc = Array.from({ length: 24 }, (_, i) => {
  const a = (i / 24) * 2 * Math.PI;
  return [0.5 + 0.21 * Math.cos(a), 0.5 + 0.28 * Math.sin(a)];
});
const checks = Array.from({ length: 16 }, (_, i) => {
  const x = i % 4, y = Math.floor(i / 4);
  return [(x + y) % 2 ? "w" : "b", box(x / 4, y / 4, (x + 1) / 4, (y + 1) / 4)];
});
const slants = Array.from({ length: 5 }, (_, i) => {
  const a = i * 0.4 - 0.0, b = a + 0.2;
  const cut = (t) => (t <= 1 ? [[t, 0], [0, t]] : [[1, t - 1], [t - 1, 1]]);
  const [p, q] = cut(a), [r, s] = cut(b);
  return ["r", a < 1 && b > 1 ? [p, [1, 0], r, s, [0, 1], q] : [p, r, s, q]];
});

const FLAGS = {
  A: [["w", box(0, 0, 0.5, 1)], ["b", [[0.5, 0], [1, 0], [0.74, 0.5], [1, 1], [0.5, 1]]]],
  B: [swallow("r")],
  C: rows("b", "w", "r", "w", "b"),
  D: [field("y"), ["b", box(0, 0.25, 1, 0.75)]],
  E: rows("b", "r"),
  F: [field("w"), ["r", [[0.5, 0], [1, 0.5], [0.5, 1], [0, 0.5]]]],
  G: columns("y", "b", "y", "b", "y", "b"),
  H: columns("w", "r"),
  I: [field("y"), ["k", disc]],
  J: rows("b", "w", "b"),
  K: columns("y", "b"),
  L: quarters("y", "k", "k", "y"),
  M: [field("b"), ...saltire("w")],
  N: checks,
  O: [field("y"), ["r", [[0, 0], [1, 0], [1, 1]]]],
  P: [field("b"), ["w", box(0.3, 0.3, 0.7, 0.7)]],
  Q: [field("y")],
  R: [field("r"), ...cross("y")],
  S: [field("w"), ["b", box(0.3, 0.3, 0.7, 0.7)]],
  T: columns("r", "w", "b"),
  U: quarters("r", "w", "w", "r"),
  V: [field("w"), ...saltire("r")],
  W: [field("b"), ["w", box(0.19, 0.21, 0.81, 0.79)], ["r", box(0.36, 0.38, 0.64, 0.62)]],
  X: [field("w"), ...cross("b")],
  Y: [field("y"), ...slants],
  Z: [["y", [[0, 0], [1, 0], [0.5, 0.5]]], ["b", [[1, 0], [1, 1], [0.5, 0.5]]],
    ["r", [[0, 1], [1, 1], [0.5, 0.5]]], ["k", [[0, 0], [0.5, 0.5], [0, 1]]]],
};
const CLOTH = { r: "var(--cloth-red)", b: "var(--cloth-blue)", y: "var(--cloth-yellow)", w: "var(--cloth-white)", k: "var(--cloth-black)" };

export const letterOf = (category) => {
  const letter = (category || "").trim().charAt(0).toUpperCase();
  return FLAGS[letter] ? letter : "U";
};

const path = (points, at) => {
  const out = [];
  points.forEach((p, i) => {
    const q = points[(i + 1) % points.length];
    const n = Math.max(1, Math.ceil(Math.hypot(q[0] - p[0], q[1] - p[1]) * 12));
    for (let k = 0; k < n; k++) out.push(at(p[0] + ((q[0] - p[0]) * k) / n, p[1] + ((q[1] - p[1]) * k) / n));
  });
  return `M${out.map(([x, y]) => `${x.toFixed(1)} ${y.toFixed(1)}`).join("L")}Z`;
};

// Cloth in wind, and cloth without it. Both map the flat flag onto a surface, so
// the pattern bends with the fabric.
const wind = (w, hgt, phase) => ({
  at: (x, y) => [x * w, 4 + y * hgt + Math.sin(x * 5.4 + phase) * 3.2 * x ** 0.6 + x * 1.5],
  shade: (x) => Math.cos(x * 5.4 + phase),
});
const still = (w, hgt, phase) => ({
  at: (x, y) => [x * w * 0.36 + Math.sin(y * 5 + x * 8 + phase) * 1.3 * x, 4 + y * hgt * 0.86 + x * hgt * 0.42],
  shade: (x) => Math.sin(x * 11 + phase),
});

/** A flag on a pole. Limp when nobody is working on it. */
export function Cloth({ category, flying = true, dim = false, width = 52, height = 38, seed = 0, ...rest }) {
  const { at, shade } = (flying ? wind : still)(width, height, seed * 1.7);
  const folds = Array.from({ length: 12 }, (_, i) => {
    const s = shade((i + 0.5) / 12);
    return h("path", {
      d: path(box(i / 12, 0, (i + 1) / 12 + 0.004, 1), at),
      fill: s > 0 ? "#000" : "#fff", opacity: (Math.abs(s) * (s > 0 ? 0.26 : 0.1)).toFixed(3),
    });
  });
  const letter = letterOf(category);
  const id = `cut-${letter}-${seed}-${width}`;
  const swallowtail = letter === "A" || letter === "B";
  return h("svg", {
    ...rest, width: width + 4, height: height + 12, viewBox: `0 0 ${width + 4} ${height + 12}`,
    "aria-hidden": "true", style: dim ? "filter:grayscale(1);opacity:.45" : undefined,
  },
    FLAGS[letter].map(([c, pts]) => h("path", { d: path(pts, at), fill: CLOTH[c] })),
    swallowtail
      ? [h("clipPath", { id }, h("path", { d: path(swallow("r")[1], at) })), h("g", { "clip-path": `url(#${id})` }, folds)]
      : folds);
}

/** The same flag, flat, as a small mark in lists. */
export function Pennant({ category, size = 20 }) {
  const w = size, t = Math.round(size * 0.74);
  return h("svg", { class: "mark", width: w, height: t, viewBox: `0 0 ${w} ${t}`, role: "img", "aria-label": category || "no category" },
    h("title", null, category || "no category"),
    FLAGS[letterOf(category)].map(([c, pts]) =>
      h("path", { d: `M${pts.map(([x, y]) => `${(x * w).toFixed(2)} ${(y * t).toFixed(2)}`).join("L")}Z`, fill: CLOTH[c] })));
}
