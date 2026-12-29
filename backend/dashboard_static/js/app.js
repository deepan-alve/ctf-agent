import { Component, el, h, render, useEffect, useRef, useState } from "./dom.js";
import { byState, count } from "./format.js";
import { Empty, Icon, Logo, Mark, StateIcon, nameOf } from "./parts.js";
import { Search } from "./search.js";
import { startPolling, url, useRoute, useStore } from "./store.js";
import { Agents } from "./pages/agents.js";
import { Challenges } from "./pages/challenges.js";
import { Flags } from "./pages/flags.js";
import { Overview } from "./pages/overview.js";
import { Run } from "./pages/run.js";
import { Writeups } from "./pages/writeups.js";

const NAV = [["", "Overview"], ["challenges", "Challenges", (s) => s.totals.challenges], ["agents", "Agents", (s) => s.totals.agents],
  ["flags", "Flags", (s) => s.flags.length], ["writeups", "Writeups", (s) => s.writeups]];

function page(s, section, name, query) {
  switch (section) {
    case "": return h(Overview, { s });
    case "challenges": return h(Challenges, { s, name });
    case "agents": return name ? h(Run, { key: name, s, id: name }) : h(Agents, { s, query });
    case "flags": return h(Flags, { s, query });
    case "writeups": return h(Writeups, { s, name });
    default: return h(Empty, { title: "Nothing at this address" }, el.a({ class: "btn", href: "/" }, "Back to the overview"));
  }
}

/** A page that throws says so. A blank page looks like "nothing is running". */
class Guard extends Component {
  componentDidCatch(error) { console.error(error); this.setState({ error }); }
  componentDidUpdate(was) { if (was.path !== this.props.path && this.state.error) this.setState({ error: null }); }
  render({ children }, { error }) {
    return error ? h(Empty, { title: "This page broke" }, el.p(null, "The agents are not affected. Reload to try again, or open another page."), el.code(null, String(error.message || error))) : children;
  }
}

/** A flag the platform just accepted, while you are looking at another page. */
function Toasts({ s }) {
  const seen = useRef(null);
  const [shown, show] = useState([]);
  useEffect(() => {
    const won = s.flags.filter((f) => f.verdict === "accepted"), fresh = seen.current ? won.filter((f) => !seen.current.has(f.flag)) : [];
    seen.current = new Set(won.map((f) => f.flag));
    if (!fresh.length) return;
    show((old) => [...old, ...fresh].slice(-3));
    setTimeout(() => show((old) => old.filter((f) => !fresh.includes(f))), 8000);
  }, [s]);
  return el.div({ class: "toasts", role: "status" }, shown.map((f) => el.a({ class: "toast", key: f.flag, href: url("challenges", f.challenge) },
    h(Mark, { a: f, size: 20 }), el.span(null, el.b(null, `${f.challenge} solved`), el.span({ class: "quiet" }, `by ${nameOf(f)}`)), f.value > 0 && el.span({ class: "gain" }, `+${count(f.value)}`))));
}

const plain = (part) => { try { return decodeURIComponent(part); } catch { return part; } };

/** Names from the address, turned back into what the reader calls them. */
function titleOf(s, section, name) {
  if (!name) return NAV.find(([k]) => k === section)?.[1] || "Not found";
  const a = section === "agents" && s?.agents.find((x) => x.id === name);
  return a ? `${nameOf(a)} on ${a.challenge}` : section === "writeups" ? "Writeup" : name;
}

function App() {
  const { state: s, offline } = useStore();
  const { path, query } = useRoute();
  const [section = "", name] = path.split("/").slice(1).map(plain);
  const title = titleOf(s, section, name);
  const working = s?.totals.working;
  useEffect(() => { document.title = `${working ? `(${working}) ` : ""}${title} - CTF Agent`; }, [title, working]);
  return el.div({ class: "app" },
    el.a({ class: "skip", href: "#main" }, "Skip to content"),
    el.aside({ class: "side" },
      el.a({ class: "brand", href: "/", "aria-label": "CTF Agent" }, h(Logo), el.span(null, "CTF Agent")),
      h(Search, { s }),
      el.nav({ class: "nav", "aria-label": "Pages" }, NAV.map(([key, word, n]) => el.a({ key, href: `/${key}`, title: word, "aria-current": key === section ? "page" : undefined },
        h(Icon, { name: word.toLowerCase(), size: 17, stroke: 1.8 }), el.span(null, word), s && n && el.span({ class: "n" }, n(s))))),
      s && el.nav({ class: "jump", "aria-label": "Challenges" }, el.h2(null, "Challenges"),
        el.div({ class: "jump-list" }, [...s.challenges].sort(byState).map((c) => el.a({ key: c.name, href: url("challenges", c.name), "aria-current": section === "challenges" && name === c.name ? "page" : undefined, "data-s": c.state },
          h(StateIcon, { state: c.state }), el.span({ class: "clip" }, c.name), c.active > 0 && el.span({ class: "n", title: "Agents on it" }, c.active))))),
      s?.demo && el.p({ class: "demo", title: "None of these runs are real." }, "Simulated CTF")),
    el.main({ id: "main", tabindex: -1 },
      el.div({ role: "status" }, offline && el.p({ class: "offline" }, h(Icon, { name: "alert", size: 15 }), "Lost the server. Trying again.")),
      s ? h(Guard, { path }, page(s, section, name, query)) : offline ? h(Empty, { title: "Cannot reach the dashboard server" }, el.p(null, "Start it again:"), el.code(null, "ctf-dash")) : null),
    s && h(Toasts, { s }));
}

render(h(App), document.getElementById("app"));
startPolling();
