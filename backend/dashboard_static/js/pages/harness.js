import { el, h, useEffect, useLayoutEffect, useRef, useState } from "../dom.js";
import { ACTIVE, count, money, plural, short, span, when } from "../format.js";
import { Copy, Empty, Facts, Icon, Kind, Mark, Status, Verdict, Who, nameOf } from "../parts.js";
import { send, store, url, useJson, usePoll } from "../store.js";
import { RUNS_ON, Step, readSteps, useTrace } from "./run.js";

/** One line per agent on this challenge, grouped running / needs you / done. */
function Sessions({ s, a, onNew }) {
  const mates = s.agents.filter((x) => x.challenge === a.challenge);
  const groups = [
    ["Running", mates.filter((x) => ["working", "starting", "waiting"].includes(x.status))],
    ["Needs you", mates.filter((x) => x.status === "paused")],
    ["Done", mates.filter((x) => !ACTIVE.has(x.status))],
  ];
  return el.nav({ class: "card sessions", "aria-label": "Agents on this challenge" },
    !s.team && el.button({ class: "btn wide", type: "button", onClick: onNew }, h(Icon, { name: "plus", size: 15 }), "New agent"),
    groups.filter(([, list]) => list.length).map(([title, list]) => el.div({ class: "group", key: title },
      el.h2(null, title, el.span({ class: "n" }, list.length)),
      list.map((x) => el.a({ key: x.id, class: "row", href: url("agents", x.id), "aria-current": x.id === a.id ? "page" : undefined },
        h(Mark, { a: x, size: 16 }), el.span({ class: "clip" }, nameOf(x)), h(Status, { a: x }))))));
}

/** Start another agent on this challenge. */
function NewAgent({ a, models, onClose }) {
  const [picked, setPicked] = useState(() => new Set(models.filter((m) => !m.specialist && !m.needs_key).map((m) => m.spec)));
  const [noSubmit, setNoSubmit] = useState(false);
  const [say, setSay] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const toggle = (spec) => setPicked((old) => { const n = new Set(old); n.has(spec) ? n.delete(spec) : n.add(spec); return n; });
  async function go() {
    setBusy(true); setError("");
    try {
      const r = await send("POST", "/api/start", { folder: a.folder, site: a.site || "", models: [...picked], no_submit: noSubmit, say });
      if (r.started) onClose();
      else setError(r.error || "It did not start.");
    } catch (e) { setError(e.message); }
    setBusy(false);
  }
  return el.div({ class: "na-back", onClick: (e) => e.target === e.currentTarget && onClose() },
    el.div({ class: "na", role: "dialog", "aria-label": "New agent" },
      el.div({ class: "na-title" }, el.h2(null, "New agent on ", el.b(null, a.challenge)), el.button({ class: "btn icon", type: "button", onClick: onClose, "aria-label": "Close" }, h(Icon, { name: "x", size: 16 }))),
      el.label({ class: "lbl" }, "Models"),
      el.div({ class: "models" }, models.map((m) => el.label({ key: m.spec, class: "mpick", "data-off": m.needs_key ? "" : undefined, title: m.needs_key ? "Add a DeepSeek key in .env to use this" : undefined },
        el.input({ type: "checkbox", checked: picked.has(m.spec), disabled: m.needs_key, onChange: () => toggle(m.spec) }),
        h(Mark, { a: m, size: 15 }), el.span({ class: "clip" }, m.label + (m.effort ? ` ${m.effort}` : "")), m.specialist && el.span({ class: "tag" }, "specialist")))),
      el.label({ class: "lbl" }, "First message (optional)"),
      el.textarea({ class: "box", rows: 2, value: say, placeholder: "e.g. the flag format is BYPASS_CTF{...}", onInput: (e) => setSay(e.currentTarget.value) }),
      el.label({ class: "row-check" }, el.input({ type: "checkbox", checked: noSubmit, onChange: (e) => setNoSubmit(e.currentTarget.checked) }), "Dry run (do not submit flags)"),
      error && el.p({ class: "warn" }, error),
      el.div({ class: "actions end" },
        el.button({ class: "btn", type: "button", onClick: onClose }, "Cancel"),
        el.button({ class: "btn main", type: "button", disabled: busy || !picked.size, onClick: go }, busy ? "Starting..." : `Start ${plural(picked.size, "model")}`))));
}

/** The box at the bottom: talk to the agent, pause, stop, or switch its model. */
function Composer({ a, models, act, busy }) {
  const [text, setText] = useState("");
  const [to, setTo] = useState("");
  const paused = a.status === "paused";
  const send_ = () => { const t = text.trim(); if (t) { act("say", { text: t }); setText(""); } };
  const key = (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send_(); } };
  const others = models.filter((m) => m.spec !== a.spec && !m.needs_key);
  return el.div({ class: "composer" },
    el.div({ class: "say-row" },
      el.textarea({ class: "box", rows: 1, value: text, placeholder: paused ? "Message it, or set it going again" : "Tell the agent what to try", onInput: (e) => setText(e.currentTarget.value), onKeyDown: key }),
      el.button({ class: "btn main", type: "button", disabled: busy || !text.trim(), onClick: send_ }, "Send")),
    el.div({ class: "controls" },
      paused
        ? el.button({ class: "btn", type: "button", disabled: busy, onClick: () => act("resume") }, h(Icon, { name: "play", size: 15 }), "Resume")
        : el.button({ class: "btn", type: "button", disabled: busy, onClick: () => act("pause") }, h(Icon, { name: "pause", size: 15 }), "Pause"),
      el.button({ class: "btn danger", type: "button", disabled: busy, onClick: () => act("end") }, h(Icon, { name: "x", size: 15 }), "Stop"),
      others.length > 0 && el.div({ class: "switch" },
        el.select({ "aria-label": "Switch model", value: to, onChange: (e) => setTo(e.currentTarget.value) },
          el.option({ value: "" }, "Switch model to..."),
          others.map((m) => el.option({ key: m.spec, value: m.spec }, m.label + (m.effort ? ` ${m.effort}` : "") + (m.specialist ? " (specialist)" : "")))),
        el.button({ class: "btn", type: "button", disabled: busy || !to, onClick: () => { act("model", { model: to }); setTo(""); } }, "Switch"))));
}

function Details({ s, a }) {
  const flags = s.flags.filter((f) => f.agents.includes(a.id));
  const team = s.agents.filter((x) => x.swarm === a.swarm && x.id !== a.id);
  const [sys] = usePoll("/api/system", 4000);
  const box = (sys?.docker?.containers || []).find((c) => a.container && c.id.startsWith(a.container));
  return el.div({ class: "stack details" },
    el.section({ class: "card" }, el.div({ class: "title" }, el.h2(null, "This agent")), h(Facts, { rows: [
      ["Status", h(Status, { a, timed: true })],
      a.machine && ["Machine", a.machine],
      ["Started", when(a.started, s.now)], a.ended && ["Ran for", span(a.elapsed)],
      ["Steps", count(a.steps)], ["Tries", count(a.tries)],
      ["Tokens", a.has_tokens ? `${short(a.tokens_in)} in, ${short(a.tokens_out)} out` : "not recorded"],
      ["Cost", money(a.cost), "At API prices. Subscription agents are not billed per token."],
      a.provider && ["Runs on", RUNS_ON[a.provider] || `${a.provider} API`],
      a.container && ["Container", el.code(null, a.container)],
      box && box.cpu != null && ["Container CPU", `${box.cpu.toFixed(1)} of ${box.cpus}`],
      box && box.mem != null && ["Container memory", `${(box.mem / 1024 ** 3).toFixed(1)} GB`],
      a.takes_over && ["Took over from", a.takes_over.split("/").slice(1).join(" ")],
      a.handed_to && ["Handed to", a.handed_to],
    ] })),
    flags.length > 0 && el.section({ class: "card" }, el.div({ class: "title" }, el.h2(null, flags.length === 1 ? "Flag" : "Flags")),
      el.ul({ class: "list" }, flags.map((f) => el.li({ class: "tried", key: f.flag },
        el.div({ class: "where" }, el.span({ class: "flagtext", "data-v": f.verdict }, f.flag), h(Copy, { text: f.flag })), h(Verdict, { v: f.verdict }))))),
    team.length > 0 && el.section({ class: "card" }, el.div({ class: "title" }, el.h2(null, "Earlier on this run")),
      el.ul({ class: "list" }, team.map((x) => el.li({ key: x.id }, el.a({ class: "mate", href: url("agents", x.id) }, h(Who, { a: x }), h(Status, { a: x })))))));
}

export function Harness({ s, id }) {
  const a = s.agents.find((x) => x.id === id);
  const active = a && ACTIVE.has(a.status);
  const { events, missing } = useTrace(id, active ? store.etag : a?.status);
  const { data: modelData } = useJson("/api/models", "models");
  const models = modelData?.models || [], controllable = modelData?.controllable;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [newOpen, setNewOpen] = useState(false);
  const box = useRef(null), follow = useRef(true);
  const [atEnd, setAtEnd] = useState(true);
  const n = events?.length || 0;
  useLayoutEffect(() => { const b = box.current; if (b && follow.current) b.scrollTop = b.scrollHeight; }, [n]);
  useEffect(() => { setError(""); }, [id]);

  if (!a) return h(Empty, { title: "No such agent" }, el.p(null, missing ? "Its trace is not in the logs folder." : "Looking for its trace."));
  const challenge = s.challenges.find((c) => c.name === a.challenge);
  const canControl = controllable && a.can_control;

  async function act(doWhat, extra = {}) {
    setBusy(true); setError("");
    try {
      const r = await send("POST", `/api/agents/${encodeURIComponent(id)}/control`, { do: doWhat, ...extra });
      if (!r.ok) setError(r.error || "That did not work.");
    } catch (e) { setError(e.message); }
    setBusy(false);
  }

  return el.div({ class: "page harness" },
    el.header({ class: "head" },
      el.nav({ class: "crumbs", "aria-label": "You are here" },
        el.a({ class: "link", href: url("challenges", a.challenge) }, h(Kind, { category: a.category, size: 15 }), a.challenge),
        el.span({ "aria-hidden": "true" }, "/"), el.h1(null, h(Who, { a, size: 20 }))),
      h(Status, { a, timed: true })),
    el.div({ class: "bench" },
      h(Sessions, { s, a, onNew: () => setNewOpen(true) }),
      el.section({ class: "talk" },
        el.div({ class: "card convo", ref: box, tabindex: 0, "aria-label": "Conversation",
          onScroll: (e) => { const b = e.currentTarget; follow.current = b.scrollHeight - b.scrollTop - b.clientHeight < 80; setAtEnd(follow.current); } },
          el.div({ class: "task" }, el.div({ class: "task-head" }, h(Kind, { category: a.category, size: 16 }), el.strong(null, a.challenge), a.value > 0 && el.span({ class: "pts" }, `${a.value} pts`)),
            challenge?.about && el.p(null, challenge.about)),
          events === null ? el.p({ class: "quiet pad" }, "Loading the conversation...")
            : el.ol({ class: "convo-list" }, readSteps(events).map((x, i) => h(Step, { key: i, x }))),
          active && el.p({ class: "running" }, h(Icon, { name: "spin", size: 13 }), `Running for ${span(a.elapsed)}`)),
        !atEnd && el.button({ class: "btn to-latest", type: "button", onClick: () => { follow.current = true; box.current.scrollTop = box.current.scrollHeight; setAtEnd(true); } }, "Jump to latest"),
        error && el.p({ class: "warn composer-warn" }, error),
        canControl ? h(Composer, { a, models, act, busy })
          : el.p({ class: "composer off" }, s.team ? `This agent runs on ${a.machine || "a teammate's machine"}; steer it from there.`
            : a.can_control === false && ACTIVE.has(a.status) ? "This agent was started outside the dashboard, so it cannot be controlled here."
            : ACTIVE.has(a.status) ? "Controls are off in the demo." : "This agent has finished.")),
      h(Details, { s, a })),
    newOpen && h(NewAgent, { a, models, onClose: () => setNewOpen(false) }));
}
