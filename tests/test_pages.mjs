// Run: node --test tests/test_pages.mjs
import assert from "node:assert/strict";
import test from "node:test";

const js = "../backend/dashboard_static/js/";
const { span, money, short, size } = await import(`${js}format.js`);
const { output, readSteps } = await import(`${js}pages/run.js`);
const { markdown } = await import(`${js}pages/writeups.js`);
const { score, ticks } = await import(`${js}chart.js`);
const { columns } = await import(`${js}pages/overview.js`);
const { across, tail } = await import(`${js}pages/agents.js`);
const { payer, pressure, tightest } = await import(`${js}pages/system.js`);

test("times read the way people say them", () => {
  assert.deepEqual([0, 59.6, 252, 7500].map(span), ["0s", "1m 00s", "4m 12s", "2h 05m"]);
  assert.deepEqual([0, 0.004, 1.5].map(money), ["$0.00", "<$0.01", "$1.50"]);
  assert.deepEqual([9999, 1234567].map(short), ["9,999", "1.2M"]);
  assert.deepEqual([5 * 1024 ** 2, 2.35 * 1024 ** 3].map(size), ["5 MB", "2.4 GB"]);
});

test("shell results lose their Python wrapping", () => {
  assert.equal(output("{'stdout': 'a\\nb', 'stderr': '', 'interrupted': False}"), "a\nb");
  assert.equal(output("{'stdout': '', 'stderr': \"can't\", 'interrupted': False}"), "can't");
  assert.equal(output("{'stdout': 'cut off he"), "cut off he");
  assert.equal(output("plain"), "plain");
});

test("a call joins its own result, and broken arguments survive", () => {
  const steps = readSteps([
    { type: "open", ts: 0 }, { type: "tool_call", step: 1, ts: 1, tool: "Bash", args: '{"command":"id"}' },
    { type: "usage", ts: 2 }, { type: "tool_result", step: 1, ts: 3, result: "root" },
    { type: "tool_call", step: 2, ts: 4, tool: "Bash", args: '{"command":"cut' },
    { type: "submission", ts: 5, flag: "flag{x}", verdict: "rejected" }, { type: "finish", ts: 6, status: "gave_up" },
  ]);
  assert.deepEqual(steps.map((s) => s.kind), ["step", "step", "flag", "note"]);
  assert.deepEqual([steps[0].result, steps[0].took], ["root", 2]);
  assert.equal(steps[1].args.text, '{"command":"cut');
});

test("writeup text never becomes markup", () => {
  const [p] = markdown('<img src=x onerror="alert(1)">');
  assert.equal(p.type, "p");
  assert.ok(JSON.stringify(p.props.children).includes("<img src=x"));
});

test("the score line ends on the real total", () => {
  const solve = (name, value, found) => ({ name, value, state: "accepted", solver: found ? { found } : null });
  const { from, steps } = score([solve("b", 200, 30), solve("a", 100, 20), solve("before the logs", 50, null), { name: "open", value: 400, state: "working" }], 10);
  assert.equal(from, 50);
  assert.deepEqual(steps.map((p) => [p.c.name, p.sum]), [["a", 150], ["b", 350]]);
  assert.deepEqual([ticks(950), ticks(4)], [[0, 500, 1000], [0, 2, 4]]);
});

test("no challenge card is left alone on a row when a tighter grid avoids it", () => {
  assert.deepEqual([[4, 1636], [4, 1004], [5, 1636], [3, 700], [1, 1636], [6, 340]].map(([n, w]) => columns(n, w)), [4, 2, 3, 2, 1, 1]);
});

test("a live tile keeps the end of long output, and what the model said", () => {
  assert.equal(tail("a\nb\nc\n\n", 2), "\u2026\nb\nc");
  assert.equal(tail("a\nb\n", 2), "a\nb");
  assert.deepEqual(readSteps([{ type: "model_response", step: 1, ts: 1, text: "Trying ROP." }]).map((x) => [x.kind, x.text]), [["say", "Trying ROP."]]);
  assert.deepEqual([1, 5, 9, 13, 14].map((n) => across(n, 1680)), [1, 3, 3, 4, 4]);
  assert.deepEqual([340, 900, 1300].map((w) => across(14, w)), [1, 2, 3]);
});

test("a plan warns by its fullest window, and only API keys are billed", () => {
  assert.deepEqual([0.5, 0.8, 0.93, 1].map((used) => pressure({ used, status: "allowed" })[1]), ["", "Running low", "Nearly out", "Used up"]);
  assert.equal(pressure({ used: null, status: "rejected" })[1], "Used up");
  assert.equal(tightest({ windows: [{ key: "5h", used: 0.2 }, { key: "week", used: 0.6 }, { key: "x", used: null }] }).key, "week");
  assert.equal(tightest({ windows: [] }), undefined);
  assert.deepEqual([{ provider: "claude-sdk" }, { provider: "codex" }, { provider: "", brand: "claude" }, { provider: "deepseek", brand: "deepseek" }].map(payer), ["Claude plan", "ChatGPT plan", "Claude plan", "API key"]);
});
