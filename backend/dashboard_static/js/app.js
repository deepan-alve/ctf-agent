import { Component, el, h, render, useEffect } from "./dom.js";
import { Empty, Logo } from "./parts.js";
import { startPolling, useRoute, useStore } from "./store.js";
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
    default: return h(Empty, { title: "Nothing at this address" }, el.a({ class: "link", href: "/" }, "Back to the overview"));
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

const plain = (part) => { try { return decodeURIComponent(part); } catch { return part; } };

/** Names from the address, turned back into what the reader calls them. */
function titleOf(s, section, name) {
  if (!name) return NAV.find(([k]) => k === section)?.[1] || "Not found";
  const a = section === "agents" && s?.agents.find((x) => x.id === name);
  return a ? `${a.label}${a.effort ? ` ${a.effort}` : ""} on ${a.challenge}` : section === "writeups" ? "Writeup" : name;
}

function App() {
  const { state: s, offline } = useStore();
  const { path, query } = useRoute();
  const [section = "", name] = path.split("/").slice(1).map(plain);
  const title = titleOf(s, section, name);
  const working = s?.totals.working;
  useEffect(() => { document.title = `${working ? `(${working}) ` : ""}${title} - CTF Agent`; }, [title, working]);
  return el.div({ class: "frame" },
    el.header({ class: "bar" },
      el.a({ class: "skip", href: "#main" }, "Skip to content"),
      el.a({ class: "brand", href: "/" }, h(Logo), "CTF Agent"),
      el.nav({ class: "nav", "aria-label": "Pages" }, el.ul(null, NAV.map(([key, word, n]) => el.li({ key }, el.a({ href: `/${key}`, "aria-current": key === section ? "page" : undefined },
        word, s && n && el.span({ class: "n" }, n(s))))))),
      el.div({ class: "bar-end" }, el.span({ role: "status" }, offline && el.span({ class: "offline" }, "Lost the server. Trying again.")),
        s?.demo && el.span({ class: "demo", title: "A simulated CTF. None of these runs are real." }, "Demo data"))),
    el.main({ id: "main", tabindex: -1 }, s ? h(Guard, { path }, page(s, section, name, query)) : offline ? h(Empty, { title: "Cannot reach the dashboard server" }, el.p(null, "Start it again:"), el.code(null, "ctf-dash")) : null));
}

render(h(App), document.getElementById("app"));
startPolling();
