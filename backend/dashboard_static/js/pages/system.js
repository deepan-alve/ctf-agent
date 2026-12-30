import { el, h, useState } from "../dom.js";
import { ACTIVE, ago, count, money, plural, short, size, span, when } from "../format.js";
import { Badge, Command, Empty, Gauge, Icon, Kind, Mark, StateIcon, Who } from "../parts.js";
import { send, url, useNow, usePoll } from "../store.js";

export const PLAN = { claude: { brand: "claude", label: "Claude", plan: "Claude plan" }, openai: { brand: "openai", label: "ChatGPT", plan: "ChatGPT plan" } };
/** How close a limit is: colour and word change together. */
export const pressure = (w) => w.status === "rejected" || w.used >= 1 ? ["red", "Used up"] : w.used >= 0.9 ? ["red", "Nearly out"] : w.used >= 0.75 || w.status === "allowed_warning" ? ["amber", "Running low"] : [undefined, ""];
const left = (w) => `${Math.max(0, Math.round((1 - w.used) * 100))}% left`;
/** The window that runs out first. */
export const tightest = (plan) => plan.windows.filter((w) => w.used !== null).sort((a, b) => b.used - a.used)[0];

function Plan({ p, now, onAsk }) {
  const who = PLAN[p.maker], [busy, setBusy] = useState(false), [error, fail] = useState("");
  const ask = async () => { setBusy(true); fail(""); try { await onAsk(p.maker); } catch (e) { fail(e.message); } setBusy(false); };
  const trouble = error || p.error, asking = busy || p.asking;
  return el.section({ class: "card plan" },
    el.header(null, h(Mark, { a: who, size: 20 }), el.h3(null, who.label, p.plan && el.span({ class: "effort" }, ` ${p.plan[0].toUpperCase()}${p.plan.slice(1)}`)),
      el.span({ class: "quiet" }, p.at && ago(now - p.at)),
      el.button({ class: "btn icon", type: "button", disabled: asking, onClick: ask, "aria-label": `Ask ${who.label} now`, title: p.maker === "claude" ? "Ask now. Sends Haiku a two word prompt." : "Ask now" }, h(Icon, { name: asking ? "spin" : "again", size: 15 }))),
    p.windows.length ? el.ul(null, p.windows.map((w) => { const [tone, word] = pressure(w); return el.li({ key: w.key },
      el.span(null, w.name), el.b(null, w.used === null ? (tone ? "Used up" : "Within the limit") : left(w)),
      w.used !== null && h(Gauge, { value: w.used, tone, label: `${who.label}, ${w.name}: share used` }),
      el.span({ class: "quiet" }, w.resets ? `Resets ${w.resets - now < 86400 ? `in ${span(w.resets - now)}` : when(w.resets, now)}` : "Not started"), tone && w.used !== null && h(Badge, { tone, icon: "alert" }, word)); }))
      : el.p({ class: "none" }, asking ? "Asking." : p.maker === "claude" ? "Claude says how much is left only along with a reply. Start a run, or ask now: it costs one tiny prompt." : "No answer yet."),
    trouble && el.p({ class: "problem", role: "status" }, h(Icon, { name: "alert", size: 16 }), trouble));
}

/** Who pays for a model: a plan, or an API key that is billed per token. */
export const payer = (m) => m.provider === "claude-sdk" || (!m.provider && m.brand === "claude") ? "Claude plan" : m.provider === "codex" || (!m.provider && m.brand === "openai") ? "ChatGPT plan" : "API key";

function Models({ s }) {
  const t = s.totals, billed = s.models.filter((m) => payer(m) === "API key").reduce((n, m) => n + m.cost, 0);
  const rows = [...s.models].sort((a, b) => b.cost - a.cost);
  return el.section({ class: "card table" },
    el.div({ class: "title" }, el.h2(null, "Used so far"), el.span({ class: "quiet" }, `${money(t.cost)} at API prices, ${billed ? `${money(billed)} of it billed` : "none of it billed"}`)),
    rows.length ? el.table({ class: "grid cards usage" }, el.caption({ class: "sr" }, "Tokens and cost of each model"),
      el.thead(null, el.tr(null, el.th({ scope: "col" }, "Model"), el.th({ scope: "col" }, "Paid by"), ["Runs", "Tokens", "From cache", "Written", "Cost"].map((x) => el.th({ scope: "col", class: x === "Runs" || x === "Written" ? "r spare" : "r" }, x)))),
      el.tbody(null, rows.map((m) => el.tr({ key: m.spec }, el.td({ class: "fluid" }, h(Who, { a: m })), el.td({ class: "wide end" }, payer(m)), el.td({ class: "r spare wide-only" }, count(m.runs)),
        el.td({ class: "r", "data-label": "Tokens" }, short(m.tokens)), el.td({ class: "r wide-only" }, m.tokens ? `${Math.round((m.tokens_cached / m.tokens) * 100)}%` : ""), el.td({ class: "r spare wide-only" }, short(m.tokens_out)), el.td({ class: "r end" }, money(m.cost))))))
      : h(Empty, { title: "Nothing used yet" }, el.p(null, "Every model shows up here after its first run.")));
}

/** Which challenges the money went to, dearest first. */
function Spent({ s }) {
  const rows = s.challenges.filter((c) => c.cost > 0).sort((a, b) => b.cost - a.cost), top = rows[0]?.cost;
  return rows.length > 0 && el.section({ class: "card spent" }, el.div({ class: "title" }, el.h2(null, "By challenge")),
    el.ul({ class: "list" }, rows.map((c) => el.li({ key: c.name }, el.a({ href: url("challenges", c.name) }, h(StateIcon, { state: c.state }), el.span({ class: "clip" }, c.name),
      h(Gauge, { value: c.cost / top, label: `${c.name}, next to the dearest challenge` }), el.span({ class: "quiet" }, plural(c.steps, "step")), el.b(null, money(c.cost)))))));
}

const Load = ({ label, used, all, say, tone }) => el.div({ class: "load" }, el.span(null, label), el.b(null, say), h(Gauge, { value: all ? used / all : 0, tone, label: `${label} in use` }));
const Use = ({ used, all, say, label, busy }) => used === null || used === undefined ? el.span({ class: "quiet" }, "\u2013") : el.div({ class: "use" }, h(Gauge, { value: all ? used / all : 0, tone: !busy && all && used / all > 0.9 ? "amber" : undefined, label }), el.span(null, say));

function Containers({ d, s, now }) {
  // After a handover two runs share one container. The newer run is in it now.
  const owner = new Map([...s.agents].reverse().filter((a) => a.container).map((a) => [a.container, a]));
  return el.table({ class: "grid cards boxes" }, el.caption({ class: "sr" }, "Containers and the agents in them"),
    el.thead(null, el.tr(null, el.th({ scope: "col" }, "Agent"), el.th({ scope: "col" }, "Status"), el.th({ scope: "col" }, "CPU"), el.th({ scope: "col" }, "Memory"), el.th({ scope: "col", class: "r" }, "Up for"), el.th({ scope: "col", class: "spare" }, "Container"))),
    el.tbody(null, d.containers.map((c) => { const a = owner.get(c.id), mine = a && ACTIVE.has(a.status); return el.tr({ key: c.id },
      el.td({ class: "fluid" }, a ? el.a({ class: "rowlink", href: url("agents", a.id) }, h(Who, { a }), el.span({ class: "where on" }, h(Kind, { category: a.category, size: 14 }), el.span({ class: "clip" }, a.challenge))) : el.span({ class: "quiet" }, "No run knows it")),
      el.td({ class: "end" }, c.oom ? h(Badge, { tone: "red", icon: "alert", title: "The kernel stopped something in it" }, "Out of memory") : c.state !== "running" ? h(Badge, { tone: "red", icon: "x" }, c.state === "exited" ? "Ended" : c.state) : mine ? h(Badge, { tone: "blue", icon: "spin" }, "Running") : a && now - a.last < 30 ? h(Badge, { tone: "grey", icon: "x" }, "Closing") : h(Badge, { tone: "amber", icon: "pause", title: "Its agent is gone. The next run removes it." }, "Left over")),
      el.td({ "data-label": "CPU" }, h(Use, { used: c.cpu, all: c.cpus, label: "CPU in use", busy: true, say: `${(c.cpu ?? 0).toFixed(1)}${c.cpus ? ` of ${c.cpus} cores` : " cores"}` })),
      el.td({ "data-label": "Memory" }, h(Use, { used: c.mem, all: c.mem_limit, label: "Memory in use", say: `${size(c.mem || 0)}${c.mem_limit ? ` of ${size(c.mem_limit)}` : ""}` })),
      el.td({ class: "r wide-only" }, c.started && span(now - c.started)), el.td({ class: "spare wide-only" }, el.code(null, c.id))); })));
}

/** Nobody is running: the places the next agents will take. */
const Slots = ({ d }) => el.div({ class: "slots" },
  el.p({ class: "soft" }, `Nobody is in a container now. There is room for ${plural(d.room, "agent")} at once.`),
  el.ul(null, Array.from({ length: Math.min(d.room, 12) }, (_, i) => el.li({ key: i }, h(Icon, { name: "docker", size: 20, stroke: 1.6 }), el.b(null, "Free"), el.span({ class: "quiet" }, `Up to ${d.each_cpus} cores, ${d.each_mem.replace("g", " GB")}`)))));

function Docker({ d, s, now }) {
  const run = d.containers.filter((c) => c.state === "running").length, box = d.host;
  return el.section({ class: "card docker" },
    el.div({ class: "title" }, h(Icon, { name: "docker", size: 18, stroke: 1.8 }), el.h2(null, "Docker"), d.up ? h(Badge, { tone: d.image ? "green" : "amber", icon: d.image ? "check" : "alert" }, d.image ? "Ready" : "No image") : h(Badge, { tone: "red", icon: "x" }, "Off"),
      d.up && el.span({ class: "quiet" }, `Version ${d.version}`)),
    !d.up ? h(Empty, { title: d.error }, el.p(null, "The agents work inside containers, so nothing can run without it. Start it with:"), h(Command, { text: "sudo systemctl start docker" }))
      : !d.image ? h(Empty, { title: `The image ${d.image_name} is not built` }, el.p(null, "Every agent gets its tools from it. Build it once, in the project folder:"), h(Command, { text: `docker build -f sandbox/Dockerfile.sandbox -t ${d.image_name} .` })) : null,
    d.up && el.div({ class: "loads" },
      h(Load, { label: "Agents at once", used: run, all: d.room, say: `${run} of ${d.room}` }),
      h(Load, { label: "Computer, CPU", used: box.load, all: box.cores, say: `${box.load.toFixed(1)} of ${box.cores} cores`, tone: box.load > box.cores ? "amber" : undefined }),
      h(Load, { label: "Computer, memory", used: box.mem_used, all: box.mem_total, say: `${size(box.mem_used)} of ${size(box.mem_total)}`, tone: box.mem_used / box.mem_total > 0.9 ? "amber" : undefined }),
      d.image && el.div({ class: "load" }, el.span(null, "Image"), el.b(null, size(d.image.size)), el.span({ class: "quiet" }, `${d.image_name}, ${d.image.built ? `built ${when(d.image.built, now)}` : "built"}`))),
    d.up && (d.containers.length ? h(Containers, { d, s, now }) : d.image && h(Slots, { d })));
}

/** DeepSeek is the one model billed per token, so this is the real balance to watch. */
function Credit({ c }) {
  const tone = c.remaining_usd < 1 ? "red" : c.remaining_usd < 2 ? "amber" : undefined;
  const used = c.balance_usd > 0 ? 1 - c.remaining_usd / c.balance_usd : 0;
  return el.section({ class: "card plan credit" },
    el.header(null, h(Mark, { a: { brand: "deepseek", label: "DeepSeek" }, size: 20 }),
      el.h3(null, "DeepSeek credit", el.span({ class: "effort" }, " pay per token")),
      c.top_up_url && el.a({ class: "btn icon", href: c.top_up_url, target: "_blank", rel: "noopener noreferrer", title: "Top up", "aria-label": "Top up DeepSeek credit" }, h(Icon, { name: "out", size: 15 }))),
    el.ul(null, el.li(null,
      el.span(null, "Remaining"), el.b(null, money(c.remaining_usd)),
      h(Gauge, { value: used, tone, label: "DeepSeek credit used" }),
      el.span({ class: "quiet" }, `of ${money(c.balance_usd)}${c.pending_usd > 0 ? `, ${money(c.pending_usd)} pending` : ""}`),
      tone && h(Badge, { tone, icon: "alert" }, c.remaining_usd < 1 ? "Almost out" : "Running low"))));
}

export function System({ s }) {
  const [data, again] = usePoll("/api/system?stats=1", 3000), now = useNow();
  const ask = async (maker) => { await send("POST", `/api/limits/${maker}`); await again(); };
  return el.div({ class: "page system" }, el.header({ class: "head" }, el.h1(null, "System")),
    data ? el.div({ class: "halves" }, h(Docker, { d: data.docker, s, now }),
      el.div({ class: "stack" }, el.div({ class: "title" }, el.h2(null, "What is left on your plans")),
        el.div({ class: "plans" }, data.limits.map((p) => h(Plan, { key: p.maker, p, now, onAsk: ask }))),
        data.credit && h(Credit, { c: data.credit }), h(Models, { s }), h(Spent, { s })))
      : el.p({ class: "none", role: "status" }, "Asking Docker."));
}

/** The short version, always in view at the foot of the sidebar. */
export function Health() {
  const [data] = usePoll("/api/system", 15000);
  if (!data) return null;
  const d = data.docker, run = d.containers.filter((c) => c.state === "running").length;
  const docker = !d.up ? ["red", "Off"] : !d.image ? ["amber", "No image"] : [undefined, run ? plural(run, "container") : "Ready"];
  const c = data.credit;
  return el.a({ class: "health", href: "/system", "aria-label": "Docker, plan limits and DeepSeek credit" },
    el.span({ "data-tone": docker[0] }, h(Icon, { name: "docker", size: 15, stroke: 1.8 }), "Docker", el.b(null, docker[1])),
    data.limits.map((p) => { const w = tightest(p); return w && el.span({ key: p.maker, "data-tone": pressure(w)[0], title: `${w.name}: ${left(w)}` }, h(Mark, { a: PLAN[p.maker], size: 15 }), PLAN[p.maker].label, el.b(null, left(w))); }),
    c && el.span({ key: "deepseek", "data-tone": c.remaining_usd < 1 ? "red" : c.remaining_usd < 2 ? "amber" : undefined, title: `DeepSeek credit: ${money(c.remaining_usd)} of ${money(c.balance_usd)} left` },
      h(Mark, { a: { brand: "deepseek", label: "DeepSeek" }, size: 15 }), "DeepSeek", el.b(null, money(c.remaining_usd))));
}
