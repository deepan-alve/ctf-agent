import { useEffect, useLayoutEffect, useRef, useState } from "./dom.js";

const EVERY_MS = 2000;
const listeners = new Set();
export const store = { state: null, etag: "", offline: false, skew: 0 };
const emit = () => listeners.forEach((fn) => fn({}));

async function poll() {
  try {
    const res = await fetch("/api/state", { cache: "no-store", headers: store.etag ? { "If-None-Match": store.etag } : {} });
    const was = store.offline;
    store.offline = false;
    if (res.status === 200) {
      store.etag = res.headers.get("ETag") || "";
      store.state = await res.json();
      store.skew = store.state.now - Date.now() / 1000;
      emit();
    } else if (was) emit();
  } catch {
    if (!store.offline) { store.offline = true; emit(); }
  }
}

// Poll only while someone is looking: a hidden tab costs battery for nothing.
let timer = 0;
async function loop() {
  await poll();
  if (!document.hidden) timer = setTimeout(loop, EVERY_MS);
}
export function startPolling() {
  loop();
  document.addEventListener("visibilitychange", () => { clearTimeout(timer); if (!document.hidden) loop(); });
}

export function useStore() {
  const [, bump] = useState(null);
  useEffect(() => {
    listeners.add(bump);
    if (store.state || store.offline) bump({}); // the first answer can beat this subscription
    return () => listeners.delete(bump);
  }, []);
  return store;
}

/** The server's clock, ticking once a second. */
export function useNow() {
  const read = () => Date.now() / 1000 + store.skew;
  const [now, set] = useState(read);
  useEffect(() => { const t = setInterval(() => { if (!document.hidden) set(read()); }, 1000); return () => clearInterval(t); }, []);
  return now;
}

/** Fetch JSON again whenever `key` changes. Keeps the last answer meanwhile. */
export function useJson(url, key) {
  const [answer, set] = useState({ url: "", data: null, missing: false });
  useEffect(() => {
    let live = true;
    fetch(url).then(async (r) => live && set({ url, data: r.ok ? await r.json() : null, missing: r.status === 404 })).catch(() => {});
    return () => { live = false; };
  }, [url, key]);
  return answer.url === url ? answer : { data: null, missing: false };
}

/** Fetch JSON every `every` ms while the page is on screen. Returns [answer, ask again now]. */
export function usePoll(url, every = EVERY_MS) {
  const [data, set] = useState(null), again = useRef(() => {});
  useEffect(() => {
    let live = true, timer = 0, etag = "";
    const ask = async () => {
      clearTimeout(timer);
      try {
        const r = await fetch(url, { cache: "no-store", headers: etag ? { "If-None-Match": etag } : {} });
        if (live && r.status === 200) { etag = r.headers.get("ETag") || ""; const body = await r.json(); if (live) set(body); }
      } catch { /* the banner already says the server is gone */ }
      clearTimeout(timer);
      if (live && !document.hidden) timer = setTimeout(ask, every);
    };
    const back = () => { if (!document.hidden) ask(); };
    again.current = ask;
    ask();
    document.addEventListener("visibilitychange", back);
    return () => { live = false; clearTimeout(timer); document.removeEventListener("visibilitychange", back); };
  }, [url, every]);
  return [data, () => again.current()];
}

/** Change something on the server. Always sends JSON, which other websites cannot do. */
export async function send(method, url, body = {}) {
  let r;
  try { r = await fetch(url, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }); } catch { throw new Error("The dashboard server did not answer."); }
  if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || `The dashboard server failed (${r.status}).`);
  return r.json();
}

// ---- addresses: every view and filter has its own URL
export function go(href, replace = false) {
  history[replace ? "replaceState" : "pushState"](null, "", href);
  dispatchEvent(new Event("popstate"));
}
export function useRoute() {
  const read = () => ({ path: location.pathname, query: new URLSearchParams(location.search) });
  const [route, set] = useState(read);
  useEffect(() => {
    const changed = () => set(read());
    const click = (e) => {
      const a = e.target.closest?.("a[href]");
      if (!a || a.origin !== location.origin || a.target || a.hash || a.pathname === "/v1") return;
      if (e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      e.preventDefault();
      if (a.href !== location.href) go(a.href);
    };
    addEventListener("popstate", changed);
    addEventListener("click", click);
    return () => { removeEventListener("popstate", changed); removeEventListener("click", click); };
  }, []);
  return route;
}
export const url = (...parts) => `/${parts.map(encodeURIComponent).join("/")}`;

/** The size of an element, kept up to date. */
export function useSize(ref) {
  const [size, set] = useState({ w: 0, h: 0 });
  useLayoutEffect(() => {
    const seen = new ResizeObserver(([e]) => set({ w: e.contentRect.width, h: e.contentRect.height }));
    seen.observe(ref.current);
    return () => seen.disconnect();
  }, []);
  return size;
}
