import { useEffect, useLayoutEffect, useState } from "./dom.js";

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
