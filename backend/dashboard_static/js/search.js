import { el, h, useEffect, useRef, useState } from "./dom.js";
import { STATE, STATUS, VERDICT } from "./format.js";
import { Icon, Kind, Mark, nameOf } from "./parts.js";
import { go, url } from "./store.js";

const PAGES = [["Overview", "/"], ["Challenges", "/challenges"], ["Agents", "/agents"], ["Flags", "/flags"], ["Writeups", "/writeups"], ["Sites", "/sites", "add a ctf site ctfd token"], ["System", "/system", "docker containers usage limits plan tokens cost"], ["Runs", "/agents?show=all", "all agents table models"]];

function matches(s, q) {
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  const hit = (text) => words.every((w) => text.toLowerCase().includes(w));
  const all = [
    ...s.challenges.map((c) => ({ key: `c${c.name}`, href: url("challenges", c.name), icon: h(Kind, { category: c.category }), title: c.name, sub: STATE[c.state], text: `${c.name} ${c.category} ${STATE[c.state]}` })),
    ...PAGES.map(([word, href, also = ""]) => ({ key: href, href, icon: h(Icon, { name: word === "Runs" ? "agents" : word.toLowerCase(), stroke: 1.8 }), title: word, sub: "Page", text: `${word} ${also}` })),
    ...s.agents.map((a) => ({ key: a.id, href: url("agents", a.id), icon: h(Mark, { a, size: 16 }), title: `${nameOf(a)} on ${a.challenge}`, sub: STATUS[a.status][0], text: `${nameOf(a)} ${a.challenge} ${STATUS[a.status][0]}` })),
    ...s.flags.map((f) => ({ key: f.challenge + f.flag, href: url("challenges", f.challenge), icon: h(Icon, { name: "flags", stroke: 1.8 }), title: f.flag, sub: VERDICT[f.verdict][0], text: `${f.flag} ${f.challenge}` })),
  ];
  return all.filter((x) => hit(x.text)).slice(0, 9);
}

/** Ctrl+K: jump to any challenge, agent, flag or page. */
export function Search({ s }) {
  const box = useRef(null), field = useRef(null);
  const [q, setQ] = useState(""), [at, setAt] = useState(0);
  const open = () => { if (!box.current.open) { setQ(""); setAt(0); box.current.showModal(); field.current.focus(); } };
  useEffect(() => {
    const key = (e) => {
      const typing = /^(INPUT|TEXTAREA)$/.test(e.target.tagName);
      if ((e.key.toLowerCase() === "k" && (e.ctrlKey || e.metaKey)) || (e.key === "/" && !typing)) { e.preventDefault(); open(); }
    };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  }, []);
  const found = s ? matches(s, q) : [], pick = Math.min(at, found.length - 1);
  const leave = (href) => { box.current.close(); go(href); };
  const steer = (e) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); setAt((pick + (e.key === "ArrowDown" ? 1 : found.length - 1)) % Math.max(1, found.length)); }
    else if (e.key === "Enter" && found[pick]) { e.preventDefault(); leave(found[pick].href); }
  };
  return [
    el.button({ class: "search", type: "button", onClick: open, "aria-label": "Search" }, h(Icon, { name: "search", size: 15 }), el.span(null, "Search"), el.kbd(null, "Ctrl K")),
    el.dialog({ class: "palette", ref: box, "aria-label": "Search", onClick: (e) => { if (e.target === box.current) box.current.close(); } },
      el.div(null,
        el.input({ ref: field, type: "text", value: q, placeholder: "Find a challenge, agent or flag", "aria-label": "Find a challenge, agent or flag", autocomplete: "off", spellcheck: false, role: "combobox", "aria-expanded": "true", "aria-controls": "hits", "aria-activedescendant": found.length ? `hit${pick}` : undefined,
          onInput: (e) => { setQ(e.currentTarget.value); setAt(0); }, onKeyDown: steer }),
        el.ul({ id: "hits", role: "listbox" }, found.length ? found.map((x, i) => el.li({ key: x.key, id: `hit${i}`, role: "option", "aria-selected": String(i === pick), onMouseMove: () => i !== pick && setAt(i), onClick: () => leave(x.href) },
          x.icon, el.span({ class: "clip" }, x.title), el.span({ class: "quiet" }, x.sub))) : el.li({ class: "none" }, "Nothing matches that.")))),
  ];
}
