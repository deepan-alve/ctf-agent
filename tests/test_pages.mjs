// Run: node --test tests/test_pages.mjs
import assert from "node:assert/strict";
import test from "node:test";

const js = "../backend/dashboard_static/js/";
const { span, money, short } = await import(`${js}format.js`);
const { output, readSteps } = await import(`${js}pages/run.js`);
const { markdown } = await import(`${js}pages/writeups.js`);

test("times read the way people say them", () => {
  assert.deepEqual([0, 59.6, 252, 7500].map(span), ["0s", "1m 00s", "4m 12s", "2h 05m"]);
  assert.deepEqual([0, 0.004, 1.5].map(money), ["$0.00", "<$0.01", "$1.50"]);
  assert.deepEqual([9999, 1234567].map(short), ["9,999", "1.2M"]);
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
