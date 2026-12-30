import { el, h, Fragment, useState } from "../dom.js";
import { byState, count, plural, when } from "../format.js";
import { Empty, Icon, Kind, StateIcon, Status, Who } from "../parts.js";
import { url, useJson } from "../store.js";

/** Save a Blob as a file without leaving the page (the SPA router ignores this). */
function save(blob, filename) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

/** Pull a writeup's markdown and save it. */
async function downloadWriteup(name) {
  try {
    const r = await fetch(`/api/writeups/${encodeURIComponent(name)}`);
    if (!r.ok) return;
    save(new Blob([(await r.json()).text], { type: "text/markdown" }), `${name}.md`);
  } catch { /* the offline banner already says the server is gone */ }
}

/** Download a whole competition as a shareable zip (summary, writeups, briefs). */
async function exportCompetition(name, setBusy) {
  setBusy(true);
  try {
    const r = await fetch(`/api/competitions/${encodeURIComponent(name)}/export`);
    if (r.ok) save(await r.blob(), `${name.replace(/[^a-z0-9]+/gi, "-").replace(/^-|-$/g, "")}.zip`);
  } catch { /* offline banner covers it */ }
  setBusy(false);
}

const Writeup = ({ wu }) => wu
  ? el.span({ class: "wu" },
      el.a({ class: "btn tiny", href: url("writeups", wu), title: "Read the writeup" }, h(Icon, { name: "writeups", size: 13 }), "Writeup"),
      el.button({ class: "btn tiny", type: "button", onClick: () => downloadWriteup(wu), title: "Download the writeup" }, h(Icon, { name: "download", size: 13 })))
  : null;

/** One challenge line inside a category. Solved ones carry the writeup buttons. */
const Row = ({ c, wu, now }) => el.div({ class: "crow", "data-s": c.state },
  el.a({ class: "crow-main", href: url("challenges", c.name) },
    h(StateIcon, { state: c.state, size: 15 }), el.span({ class: "clip nm" }, c.name),
    c.value > 0 && el.span({ class: "pts" }, count(c.value))),
  el.span({ class: "crow-end" },
    c.state === "accepted" ? h(Writeup, { wu })
      : c.active > 0 ? el.span({ class: "mini" }, plural(c.active, "agent")) : null));

/** A category subfolder: an accordion of its challenges. */
const CategoryFolder = ({ cat, items, wuOf, now }) => {
  const solved = items.filter((c) => c.state === "accepted").length;
  return el.details({ class: "subfolder", open: solved < items.length },
    el.summary(null, h(Icon, { name: "chevron", size: 13 }), h(Kind, { category: cat, size: 15 }),
      el.span({ class: "nm" }, cat || "other"), el.span({ class: "tally" }, `${solved}/${items.length}`)),
    el.div({ class: "crows" }, [...items].sort(byState).map((c) => h(Row, { key: c.name, c, wu: wuOf(c.name), now }))));
};

/** A competition folder: its categories, with a solved/total and points tally. */
const Competition = ({ name, cats, wuOf, now }) => {
  const [busy, setBusy] = useState(false);
  const all = Object.values(cats).flat();
  const solved = all.filter((c) => c.state === "accepted");
  const pts = solved.reduce((n, c) => n + c.value, 0), total = all.reduce((n, c) => n + c.value, 0);
  const active = all.some((c) => c.active > 0);
  return el.details({ class: "folder", open: active || solved.length < all.length },
    el.summary(null, h(Icon, { name: "chevron", size: 14, stroke: 2.4 }), h(Icon, { name: "folder", size: 17 }),
      el.span({ class: "nm" }, name),
      el.span({ class: "tally" }, `${solved.length}/${all.length} solved`),
      pts > 0 && el.span({ class: "pts won" }, `${count(pts)}${total ? `/${count(total)}` : ""} pts`),
      active && el.span({ class: "live" }, "live"),
      el.button({ class: "btn tiny export", type: "button", title: "Download this competition as a zip to share",
        disabled: busy, onClick: (e) => { e.preventDefault(); e.stopPropagation(); exportCompetition(name, setBusy); } },
        h(Icon, { name: "download", size: 13 }), busy ? "..." : "Export")),
    el.div({ class: "cats" }, Object.keys(cats).sort().map((cat) => h(CategoryFolder, { key: cat, cat, items: cats[cat], wuOf, now }))));
};

/** Everything ever solved, newest first, across all competitions. */
const History = ({ solved, wuOf, now }) => solved.length
  ? el.div({ class: "card history" }, el.ul({ class: "list" }, solved.map((c) => el.li({ class: "hrow", key: c.name },
      h(StateIcon, { state: "accepted", size: 15 }),
      el.div({ class: "hmain" },
        el.a({ class: "clip nm", href: url("challenges", c.name) }, c.name),
        el.div({ class: "sub" }, el.span({ class: "comp" }, c.competition), h(Kind, { category: c.category, size: 13 }),
          el.span({ class: "cat" }, c.category || "misc"), c.value > 0 && el.span({ class: "pts" }, `${count(c.value)} pts`))),
      c.flag && el.code({ class: "flagtext", "data-v": "accepted" }, c.flag),
      c.solver && h(Who, { a: c.solver, size: 15 }),
      c.solver?.found && el.time({ class: "ago", datetime: new Date(c.solver.found * 1000).toISOString() }, when(c.solver.found, now)),
      h(Writeup, { wu: wuOf(c.name) })))))
  : h(Empty, { title: "Nothing solved yet" }, el.p(null, "Solved challenges show up here, newest first, with their writeups."));

export function Competitions({ s }) {
  const [view, setView] = useState("folders");
  const { data } = useJson("/api/writeups", s.writeups);
  // newest writeup per challenge title
  const wu = new Map();
  for (const w of data?.writeups || []) if (!wu.has(w.title)) wu.set(w.title, w.name);
  const wuOf = (name) => wu.get(name) || null;

  const byComp = {};
  for (const c of s.challenges) ((byComp[c.competition || "Local"] ??= {})[c.category || "other"] ??= []).push(c);
  const comps = Object.keys(byComp).sort((a, b) => {
    const la = Object.values(byComp[a]).flat().some((c) => c.active > 0);
    const lb = Object.values(byComp[b]).flat().some((c) => c.active > 0);
    return (lb - la) || a.localeCompare(b);
  });
  const solved = s.challenges.filter((c) => c.state === "accepted")
    .sort((a, b) => (b.solver?.found || b.last || 0) - (a.solver?.found || a.last || 0));

  return el.div({ class: "page competitions" },
    el.header({ class: "head" }, el.h1(null, "Competitions"),
      el.div({ class: "tabs", role: "group", "aria-label": "View" },
        [["folders", "Folders", comps.length], ["history", "Solved history", solved.length]].map(([k, w, n]) =>
          el.button({ key: k, type: "button", "aria-pressed": String(view === k), onClick: () => setView(k) }, w, el.span({ class: "n" }, n))))),
    !s.challenges.length
      ? h(Empty, { title: "No challenges yet" }, el.p(null, "Add a CTF on the Sites page, or run a local challenge. Each one lands in its competition folder here."), el.a({ class: "btn", href: "/sites" }, "Add a CTF"))
      : view === "folders"
        ? el.div({ class: "folders" }, comps.map((name) => h(Competition, { key: name, name, cats: byComp[name], wuOf, now: s.now })))
        : h(History, { solved, wuOf, now: s.now }));
}
