import { el, h } from "../dom.js";
import { count, money, span, when } from "../format.js";
import { Empty, Facts, Kind, Who } from "../parts.js";
import { url, useJson } from "../store.js";

const inline = (text) => text.split(/(`[^`]+`)/).map((t) => (t.startsWith("`") && t.length > 2 ? el.code(null, t.slice(1, -1)) : t));

/** A timeline entry is a tool name, then the command it ran. */
const item = (text) => {
  const ran = /^`(\w+)` (.+)$/.exec(text);
  return ran ? el.li({ class: "ran" }, el.span(null, ran[1]), el.code(null, ran[2])) : el.li(null, inline(text));
};

/** The small part of Markdown that backend/writeup.py writes. */
export function markdown(text) {
  const out = [], lines = text.split("\n");
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    if (line.startsWith("```")) {
      const code = [];
      while (++i < lines.length && !lines[i].startsWith("```")) code.push(lines[i]);
      out.push(el.pre(null, el.code(null, code.join("\n"))));
    } else if (line.startsWith("# ")) out.push(el.h1(null, inline(line.slice(2))));
    else if (line.startsWith("## ")) out.push(el.h2(null, inline(line.slice(3))));
    else if (line.startsWith("- ")) {
      const items = [line.slice(2)];
      while (lines[i + 1]?.startsWith("- ")) items.push(lines[++i].slice(2));
      out.push(el.ul(null, items.map(item)));
    } else if (line.trim()) out.push(el.p(null, inline(line)));
  }
  return out;
}

/** What the solve took. The writeup itself says how. */
const Effort = ({ c }) => el.section({ class: "card effort-card" },
  c.solver && el.div({ class: "title" }, el.a({ href: c.solver.agent ? url("agents", c.solver.agent) : url("challenges", c.name) }, h(Who, { a: c.solver, size: 18 }))),
  h(Facts, { rows: [c.solver && c.solver.took !== null && ["Took", span(c.solver.took)], c.value > 0 && ["Worth", `${count(c.value)} points`], ["Agents", count(c.agents)], ["Steps", count(c.steps)], ["Cost", money(c.cost), "At API prices. Agents on a subscription are not billed per token."]] }),
  el.a({ class: "btn", href: url("challenges", c.name) }, "See the race"));

export function Writeups({ s, name }) {
  const { data } = useJson("/api/writeups", s.writeups);
  const all = data?.writeups || [], open = name || all[0]?.name;
  const about = s.challenges.find((c) => c.name === all.find((w) => w.name === open)?.title);
  const page = useJson(open ? `/api/writeups/${encodeURIComponent(open)}` : "/api/writeups", open);
  const head = el.header({ class: "head" }, el.nav({ class: "crumbs", "aria-label": "You are here" }, name ? el.a({ class: "link only-small", href: "/writeups" }, "Writeups") : null, el.h1(name ? { class: "only-wide" } : null, "Writeups")));
  if (data && !all.length) return el.div({ class: "page" }, head, h(Empty, { title: "No writeups yet" }, el.p(null, "Each solve writes one: how it was done, and the commands that did it.")));
  return el.div({ class: "page reader", "data-open": name ? "" : undefined }, head,
    el.div({ class: "reading" },
      el.nav({ class: "card index", "aria-label": "Writeups" }, all.map((w) => el.a({ key: w.name, href: url("writeups", w.name), "aria-current": w.name === open ? "page" : undefined },
        h(Kind, { category: w.category }), el.span({ class: "name clip" }, w.title), el.time(null, when(w.ts, s.now)), el.span({ class: "sub" }, w.approach)))),
      el.article({ class: "card paper" }, page.missing ? h(Empty, { title: "No such writeup" }) : page.data?.text && markdown(page.data.text)),
      about ? h(Effort, { c: about }) : el.div(null)));
}
