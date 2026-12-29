const nf = new Intl.NumberFormat("en");
const compact = new Intl.NumberFormat("en", { notation: "compact", maximumFractionDigits: 1 });
const clock = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit" });
const clockSec = new Intl.DateTimeFormat("en-GB", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
const day = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short" });

export const count = (n) => nf.format(n);
export const short = (n) => (n < 10000 ? nf.format(n) : compact.format(n));
export const money = (n) => (n > 0 && n < 0.01 ? "<$0.01" : `$${n.toFixed(2)}`);
export const plural = (n, one, many = `${one}s`) => `${nf.format(n)} ${n === 1 ? one : many}`;
export const iso = (ts) => new Date(ts * 1000).toISOString();
export const time = (ts) => clock.format(ts * 1000);
export const timeSec = (ts) => clockSec.format(ts * 1000);

/** "14:02" today, "28 Dec 14:02" otherwise. */
export function when(ts, now) {
  const a = new Date(ts * 1000), b = new Date(now * 1000);
  return a.toDateString() === b.toDateString() ? clock.format(a) : `${day.format(a)} ${clock.format(a)}`;
}

/** 640 MB, 2.4 GB. The unit Docker and `free -h` count in. */
export const size = (bytes) => (bytes >= 1024 ** 3 ? `${(bytes / 1024 ** 3).toFixed(1)} GB` : `${Math.round(bytes / 1024 ** 2)} MB`);

/** 42s, 4m 12s, 2h 05m. */
export function span(seconds) {
  const s = Math.max(0, Math.round(seconds));
  if (s < 60) return `${s}s`;
  const m = Math.floor(s / 60);
  if (m < 60) return `${m}m ${String(s % 60).padStart(2, "0")}s`;
  return `${Math.floor(m / 60)}h ${String(m % 60).padStart(2, "0")}m`;
}

export function ago(seconds) {
  const s = Math.max(0, seconds);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return `${Math.floor(s / 86400)}d ago`;
}

export const STATUS = {
  starting: ["Starting", "Waiting for a container."],
  working: ["Working", "Running a command or thinking."],
  waiting: ["Waiting", "Had no luck. Tries again after a pause, with notes from the other agents."],
  paused: ["Paused", "You paused it. Message it or resume it to carry on."],
  found: ["Found flag", ""],
  handed_over: ["Handed over", "Another model took over in the same container."],
  gave_up: ["Gave up", "Ended without a flag."],
  failed: ["Failed", "Ended with an error."],
  stopped: ["Stopped", "Called off before it found a flag."],
  lost: ["Lost", "The process is gone, and it never closed this run."],
};
export const ACTIVE = new Set(["starting", "working", "waiting", "paused"]);

export const VERDICT = {
  accepted: ["Accepted", "check"],
  rejected: ["Rejected", "x"],
  unverified: ["Not verified", "question"],
  dry_run: ["Not submitted", "pause"],
  held: ["On hold", "pause"],
  duplicate: ["Already tried", "copy"],
  late: ["Too late", "clock"],
  error: ["Submit failed", "alert"],
};
export const SAID = {
  dry_run: "Found in a run with --no-submit, so it was never sent.",
  unverified: "The platform could not check this flag.",
  held: "Too many wrong flags. This agent must wait before it can submit.",
  duplicate: "Another agent already sent this exact flag, and it was wrong.",
  late: "The challenge was already solved.",
};
export const SENT = new Set(["accepted", "rejected", "unverified"]);

export const STATE = { accepted: "Solved", found: "Flag found", working: "Working", stopped: "Stopped", idle: "Not started" };

/** Work first, then what is left, then what is done. */
const ORDER = { working: 0, found: 1, stopped: 2, idle: 3, accepted: 4 };
export const byState = (a, b) => ORDER[a.state] - ORDER[b.state] || b.active - a.active || a.value - b.value || a.name.localeCompare(b.name);
