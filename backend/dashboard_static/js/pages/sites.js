import { el, h, useEffect, useRef, useState } from "../dom.js";
import { ago, count, plural } from "../format.js";
import { Badge, Command, Empty, Facts, Icon, Kind, StateIcon } from "../parts.js";
import { go, send, url, useNow, usePoll } from "../store.js";

const STALE_S = 120;
const host = (address) => address.replace(/^https?:\/\//, "");
const Button = ({ icon, busy, children, ...props }) => el.button({ class: "btn", type: "button", disabled: busy, ...props }, icon && h(Icon, { name: busy ? "spin" : icon, size: 15 }), children);

/** Add a site, or change one. The server tries it before it saves. */
function SiteForm({ site, onDone, onCancel }) {
  const form = useRef(null), [by, setBy] = useState(site?.signs_in || "token"), [busy, setBusy] = useState(false), [error, fail] = useState(""), [where, setWhere] = useState(site?.url || "");
  const save = async (anyway) => {
    if (!form.current.reportValidity()) return;
    setBusy(true); fail("");
    const data = Object.fromEntries(new FormData(form.current));
    try {
      const said = await send(site ? "PATCH" : "POST", site ? `/api/sites/${site.id}` : "/api/sites", { ...data, anyway });
      if (said.saved) { form.current.reset(); onDone(said.site); return; }
      fail(said.error);
    } catch (e) { fail(e.message); }
    setBusy(false);
  };
  const keep = site ? "Leave empty to keep the saved one" : undefined;
  const settings = /^(https?:\/\/)?[^\s/]+\.[^\s/]+/.exec(where.trim())?.[0];
  return el.form({ class: "form", ref: form, "aria-label": site ? `Edit ${site.name}` : "Add a CTF site", onSubmit: (e) => { e.preventDefault(); if (!busy) save(false); } },
    el.div({ class: "field" }, el.label({ for: "site-url" }, "Address"),
      el.input({ id: "site-url", name: "url", type: "text", inputmode: "url", required: true, value: where, onInput: (e) => setWhere(e.currentTarget.value), placeholder: "ctf.example.com", autocomplete: "off", autocapitalize: "none", spellcheck: false, "aria-describedby": "site-url-help" }),
      el.p({ class: "help", id: "site-url-help" }, "Any site that runs CTFd. Most CTFs do.")),
    el.div({ class: "field" }, el.label({ for: "site-name" }, "Name ", el.span({ class: "quiet" }, "(optional)")),
      el.input({ id: "site-name", name: "name", type: "text", maxlength: 60, defaultValue: site?.name, placeholder: settings ? host(settings) : "Spring Qualifiers", autocomplete: "off" })),
    el.fieldset(null, el.legend(null, "Sign in with"), el.div({ class: "choice" }, [["token", "Access token"], ["password", "Username and password"]].map(([k, word]) =>
      el.label({ key: k }, el.input({ type: "radio", name: "by", value: k, checked: by === k, onChange: () => setBy(k) }), el.span(null, word))))),
    by === "token" ? el.div({ class: "field", key: "token" }, el.label({ for: "site-token" }, "Token"),
      el.input({ id: "site-token", name: "token", type: "password", required: !site || site.signs_in !== "token", autocomplete: "off", spellcheck: false, placeholder: keep, "aria-describedby": "site-token-help" }),
      el.p({ class: "help", id: "site-token-help" }, "Make one on the site, under Settings, Access Tokens. ", settings && el.a({ class: "link", href: `${settings.includes("://") ? "" : "https://"}${settings}/settings`, target: "_blank", rel: "noreferrer" }, "Open its settings")))
      : [el.div({ class: "field", key: "user" }, el.label({ for: "site-user" }, "Username"), el.input({ id: "site-user", name: "username", type: "text", required: true, defaultValue: site?.username, autocomplete: "off", autocapitalize: "none", spellcheck: false })),
        el.div({ class: "field", key: "pass" }, el.label({ for: "site-pass" }, "Password"), el.input({ id: "site-pass", name: "password", type: "password", required: !site || site.signs_in !== "password", autocomplete: "off", placeholder: keep }))],
    el.div({ role: "alert" }, error && el.div({ class: "problem" }, h(Icon, { name: "alert", size: 16 }), el.p(null, error))),
    el.div({ class: "actions" }, el.button({ class: "btn main", type: "submit", disabled: busy }, busy ? "Trying it" : site ? "Save changes" : "Add site"),
      error && where && h(Button, { onClick: () => save(true), busy }, "Save anyway"), onCancel && h(Button, { onClick: onCancel }, "Cancel")),
    el.p({ class: "help" }, "Saved on this computer in ~/.config/ctf-agent, readable only by you. This page can store a sign-in but never show it again."));
}

/** A modal that closes on Escape, on its backdrop and after `close()`. */
function Sheet({ title, onClose, children }) {
  const box = useRef(null);
  useEffect(() => { box.current.showModal(); }, []);
  return el.dialog({ class: "sheet", ref: box, "aria-labelledby": "sheet-title", onClose, onMouseDown: (e) => { if (e.target === box.current) box.current.close(); } },
    el.div(null, el.h2({ id: "sheet-title" }, title), children));
}

const State = ({ site, here }) => {
  if (site.check.error) return h(Badge, { tone: "red", icon: "alert" }, "Problem");
  return here ? h(Badge, { tone: "blue", icon: "spin" }, "Agents on it") : h(Badge, { tone: "grey", icon: "check" }, "Connected");
};
const solvedOf = (site) => { const all = site.check.challenges; return [all.filter((c) => c.solved).length, all.length]; };

function Pull({ pull }) {
  if (!pull) return null;
  if (pull.error) return el.p({ class: "problem", role: "status" }, h(Icon, { name: "alert", size: 16 }), pull.error);
  if (pull.running) return el.p({ class: "busy", role: "status" }, h(Icon, { name: "spin", size: 14 }), pull.total ? `Downloading ${pull.done} of ${pull.total}` : "Getting the list");
  return pull.failed.length > 0 && el.p({ class: "problem", role: "status" }, h(Icon, { name: "alert", size: 16 }), `Could not get every file of ${pull.failed.join(", ")}.`);
}

function Detail({ site, s, again }) {
  const [busy, setBusy] = useState(""), [error, fail] = useState(""), [open, setOpen] = useState("");
  const now = useNow(), here = s.site === site.url && s.totals.working + s.totals.waiting > 0;
  const [solved, total] = solvedOf(site), missing = site.check.challenges.filter((c) => !c.here).length;
  const act = async (name, method, path) => {
    setBusy(name); fail("");
    try { await send(method, `/api/sites/${site.id}${path}`); await again(); } catch (e) { fail(e.message); }
    setBusy("");
  };
  useEffect(() => { if (now - site.check.at > STALE_S) act("check", "POST", "/check"); }, []);
  const known = new Set(s.challenges.map((c) => c.name));
  const rows = [...site.check.challenges].sort((a, b) => a.solved - b.solved || a.category.localeCompare(b.category) || a.value - b.value);
  return el.div({ class: "stack site" },
    el.section({ class: "card" },
      el.div({ class: "site-head" }, el.div(null, el.h2(null, site.name), el.a({ class: "link", href: site.url, target: "_blank", rel: "noreferrer" }, host(site.url), h(Icon, { name: "out", size: 13 }))),
        el.div({ class: "actions" }, h(Button, { icon: "again", busy: busy === "check", onClick: () => act("check", "POST", "/check") }, "Check again"), h(Button, { icon: "edit", onClick: () => setOpen("edit") }, "Edit"), h(Button, { icon: "x", onClick: () => setOpen("remove") }, "Remove"))),
      (site.check.error || error) && el.p({ class: "problem", role: "status" }, h(Icon, { name: "alert", size: 16 }), site.check.error || error),
      h(Facts, { rows: [["Signed in as", site.check.me || site.username || "Not signed in yet"], site.check.score !== undefined && site.check.score !== null && ["Score", `${count(site.check.score)}${site.check.place ? `, ${site.check.place} place` : ""}`], total > 0 && ["Solved", `${solved} of ${total}`], ["Checked", ago(now - site.check.at)]] }),
      here ? el.div({ class: "start" }, el.p(null, `${plural(s.totals.working, "agent")} working, ${s.totals.waiting} waiting`), el.a({ class: "btn", href: "/agents" }, "Watch them"))
        : el.div({ class: "start" }, el.div(null, el.h3(null, "Send the agents"), el.p({ class: "soft" }, "Run this in the project folder. It goes through every challenge until you press Ctrl+C, and uses your Claude and ChatGPT plans.")), h(Command, { text: `${s.solve} --site ${site.id}` }))),
    total > 0 && el.section({ class: "card table" },
      el.div({ class: "title" }, el.h2(null, plural(total, "challenge")), h(Pull, { pull: site.pull }),
        missing > 0 && !site.pull?.running && h(Button, { icon: "download", busy: busy === "pull", title: "Puts them on the Challenges page too", onClick: () => act("pull", "POST", "/pull") }, missing === total ? "Download all" : `Download ${missing} more`)),
      el.table({ class: "grid cards sitelist" }, el.caption({ class: "sr" }, `Challenges on ${site.name}`),
        el.thead(null, el.tr(null, el.th({ scope: "col" }, "Challenge"), el.th({ scope: "col" }, "Category"), el.th({ scope: "col", class: "r" }, "Points"), el.th({ scope: "col", class: "r spare" }, "Solves"), el.th({ scope: "col" }, "Yours"), el.th({ scope: "col" }, "Files"))),
        el.tbody(null, rows.map((c) => el.tr({ key: c.name, class: c.solved ? "over" : "" },
          el.td({ class: "fluid" }, c.here && known.has(c.name) ? el.a({ class: "rowlink name clip", href: url("challenges", c.name) }, c.name) : el.span({ class: "name clip" }, c.name)),
          el.td({ class: "wide" }, el.span({ class: "where" }, h(Kind, { category: c.category, size: 15 }), c.category)), el.td({ class: "r end" }, count(c.value)), el.td({ class: "r spare wide-only" }, count(c.solves)),
          el.td({ class: "wide" }, el.span({ class: "where" }, h(StateIcon, { state: c.solved ? "accepted" : "idle", size: 15 }), c.solved ? "Solved" : "Open")), el.td({ class: "wide end" }, c.here ? "Downloaded" : el.span({ class: "quiet" }, "Not yet"))))))),
    open === "edit" && h(Sheet, { title: `Edit ${site.name}`, onClose: () => setOpen("") }, h(SiteForm, { site, onDone: () => { setOpen(""); again(); }, onCancel: () => setOpen("") })),
    open === "remove" && h(Sheet, { title: `Remove ${site.name}?`, onClose: () => setOpen("") },
      el.p({ class: "soft" }, "This forgets its address and sign-in. Downloaded challenges, runs and writeups stay."),
      el.div({ class: "actions" }, el.button({ class: "btn danger", type: "button", onClick: async () => { await act("remove", "DELETE", ""); go("/sites", true); } }, "Remove site"), h(Button, { onClick: () => setOpen("") }, "Cancel"))));
}

export function Sites({ s, name }) {
  const [data, again] = usePoll("/api/sites"), [adding, setAdding] = useState(false);
  const head = (more) => el.header({ class: "head" }, el.nav({ class: "crumbs", "aria-label": "You are here" }, name ? el.a({ class: "link only-small", href: "/sites" }, "Sites") : null, el.h1(name ? { class: "only-wide" } : null, "Sites")), more);
  if (!data) return el.div({ class: "page" }, head());
  const added = async (site) => { setAdding(false); await again(); go(url("sites", site.id)); };
  if (!data.sites.length) return el.div({ class: "page" }, head(), el.div({ class: "first" }, el.section({ class: "card" }, el.h2(null, "Add the CTF you are playing"), el.p({ class: "soft" }, "The agents read its challenges, download the files and submit the flags."), h(SiteForm, { onDone: added }))));
  const site = data.sites.find((x) => x.id === name) || (name ? null : data.sites[0]);
  return el.div({ class: "page sites", "data-open": name ? "" : undefined },
    head(h(Button, { icon: "plus", class: "btn main", onClick: () => setAdding(true) }, "Add site")),
    el.div({ class: "pick" },
      el.nav({ class: "card index", "aria-label": "Sites" }, data.sites.map((x) => { const [done, all] = solvedOf(x); return el.a({ key: x.id, href: url("sites", x.id), "aria-current": x.id === site?.id ? "page" : undefined },
        h(Icon, { name: "sites", size: 16, stroke: 1.8 }), el.span({ class: "name clip" }, x.name), h(State, { site: x, here: s.site === x.url && s.totals.working + s.totals.waiting > 0 }),
        el.span({ class: "sub" }, x.check.error && !all ? x.check.error : `${done} of ${all} solved`)); })),
      site ? h(Detail, { key: site.id, site, s, again }) : h(Empty, { title: "No such site" }, el.a({ class: "btn", href: "/sites" }, "All sites"))),
    adding && h(Sheet, { title: "Add a CTF site", onClose: () => setAdding(false) }, h(SiteForm, { onDone: added, onCancel: () => setAdding(false) })));
}
