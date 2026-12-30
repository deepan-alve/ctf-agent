import json
import tempfile
import unittest
from pathlib import Path

from backend.fleet import Fleet, Tail
from backend.tracing import SCHEMA, log_coordinator, process_stamp, write_board

NOW = 1_000_000.0
DEAD = "999999999:1"


class Floor(unittest.TestCase):
    """Builds a logs folder by hand, so each case shows the exact events it needs."""

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.logs = self.root / "logs"
        self.logs.mkdir()
        self.fleet = Fleet(self.logs, self.root / "challenges", self.root / "writeups")

    def trace(self, name, *events, spec="codex/gpt-5.4", challenge="web", proc=None, v=SCHEMA, swarm="s1"):
        head = [{"type": "open", "v": v, "challenge": challenge, "spec": spec, "proc": proc or process_stamp()},
                {"type": "swarm", "id": swarm}, {"type": "start", "challenge": challenge, "model": spec, "category": "web", "value": 100}]
        rows = (head if v else [{"type": "start", "challenge": challenge, "model": spec}]) + list(events)
        with (self.logs / f"trace-{name}.jsonl").open("a") as fh:
            for i, e in enumerate(rows):
                fh.write(json.dumps({"ts": NOW - 100 + i, **e}) + "\n")

    def agent(self, name="a"):
        return next(a for a in self.fleet.state(NOW)["agents"] if a["id"] == f"trace-{name}")


class Status(Floor):
    def check(self, want, *events, **kw):
        self.trace("a", *events, **kw)
        self.assertEqual(self.agent()["status"], want)

    def test_working(self):
        self.check("working", {"type": "tool_call", "tool": "Bash", "args": "{}", "step": 1})

    def test_waiting_after_giving_up(self):
        self.check("waiting", {"type": "finish", "status": "gave_up"}, {"type": "wait", "until": NOW + 30})
        self.assertEqual(self.agent()["wait_until"], NOW + 30)

    def test_working_again_after_a_bump(self):
        self.check("working", {"type": "finish", "status": "gave_up"}, {"type": "bump"})

    def test_found(self):
        self.check("found", {"type": "finish", "status": "flag_found"}, {"type": "stop"})

    def test_handed_over(self):
        self.check("handed_over", {"type": "finish", "status": "refusal"}, {"type": "handoff", "to": "deepseek/deepseek-chat", "reason": "refusal"}, {"type": "stop"})

    def test_cancelled(self):
        self.check("stopped", {"type": "finish", "status": "cancelled"}, {"type": "stop"})

    def test_failed(self):
        self.check("failed", {"type": "finish", "status": "error"}, {"type": "stop"})

    def test_a_dead_process_is_lost_not_working(self):
        self.check("lost", {"type": "tool_call", "tool": "Bash", "args": "{}", "step": 1}, proc=DEAD)


class Numbers(Floor):
    def usage(self, i, o, cost, cached=0):
        return {"type": "usage", "input_tokens": i, "output_tokens": o, "cache_read_tokens": cached, "cost_usd": cost}

    def test_codex_reports_running_totals(self):
        self.trace("a", self.usage(10, 1, 0.1), self.usage(30, 4, 0.3))
        a = self.agent()
        self.assertEqual((a["tokens_in"], a["tokens_out"], a["cost"]), (30, 4, 0.3))

    def test_claude_reports_each_turn_and_leaves_cache_out(self):
        self.trace("a", self.usage(10, 1, 0.1, 100), self.usage(20, 2, 0.4, 200), spec="claude-sdk/claude-opus-4-6/max")
        a = self.agent()
        self.assertEqual((a["tokens_in"], a["tokens_out"], a["cost"]), (330, 3, 0.4))
        self.assertEqual(a["effort"], "max")

    def test_old_claude_traces_added_the_total_every_turn(self):
        # The SDK said 1, then 3, then 6 in total. Schema 1 recorded 1, 4, 10.
        self.trace("a", *({"type": "turn_complete", "cost": c} for c in (1.0, 4.0, 10.0)), {"type": "finish", "status": "gave_up", "cost_usd": 10.0},
                   spec="claude-opus-4-6", v=0)
        self.assertEqual(self.agent()["cost"], 6.0)

    def test_old_traces_with_usage_already_hold_the_real_total(self):
        for name, recorded in (("before", (1.0, 4.0, 10.0)), ("after", (1.0, 3.0, 6.0))):
            events = [e for c, told in zip(recorded, (1.0, 3.0, 6.0), strict=True)
                      for e in ({"type": "usage", "cost_usd": told}, {"type": "turn_complete", "cost": c})]
            self.trace(name, *events, {"type": "finish", "status": "gave_up", "cost_usd": recorded[-1]}, spec="claude-opus-4-6", v=0)
            with self.subTest(name):
                self.assertEqual(self.agent(name)["cost"], 6.0)


class Flags(Floor):
    def sub(self, flag, verdict, ts=NOW - 50):
        return {"type": "submission", "flag": flag, "verdict": verdict, "display": "", "step": 1, "ts": ts}

    def test_one_flag_found_by_two_runs_is_one_row(self):
        self.trace("a", self.sub("flag{x}", "late", NOW - 60))
        self.trace("b", self.sub("flag{x}", "accepted", NOW - 40))
        s = self.fleet.state(NOW)
        self.assertEqual(len(s["flags"]), 1)
        self.assertEqual(s["flags"][0]["agent"], "trace-b")
        self.assertCountEqual(s["flags"][0]["agents"], ["trace-a", "trace-b"])
        self.assertEqual((s["totals"]["flags_found"], s["totals"]["flags_accepted"], s["totals"]["solved"]), (1, 1, 1))

    def test_a_dry_run_is_found_but_the_challenge_is_still_left(self):
        self.trace("a", self.sub("flag{x}", "dry_run"))
        s = self.fleet.state(NOW)
        self.assertEqual(s["challenges"][0]["state"], "found")
        self.assertEqual((s["totals"]["solved"], s["totals"]["left"], s["totals"]["flags_sent"]), (0, 1, 0))

    def test_a_rejected_flag_does_not_count_as_found(self):
        self.trace("a", self.sub("flag{x}", "rejected"), {"type": "tool_call", "tool": "Bash", "args": "{}", "step": 2})
        self.assertEqual(self.fleet.state(NOW)["challenges"][0]["state"], "working")

    def test_old_traces_pair_the_submit_call_with_its_reply(self):
        self.trace("a", {"type": "tool_call", "tool": "Bash", "args": json.dumps({"command": "submit_flag 'flag{old}'"}), "step": 1},
                   {"type": "tool_result", "tool": "Bash", "result": "INCORRECT: rejected", "step": 1}, spec="claude-opus-4-6", v=0)
        flags = self.fleet.state(NOW)["flags"]
        self.assertEqual([(f["flag"], f["verdict"]) for f in flags], [("flag{old}", "rejected")])


class Board(Floor):
    def test_untouched_challenges_are_listed(self):
        write_board([{"name": "web", "category": "web", "value": 100}, {"name": "pwn", "category": "pwn", "value": 300}], {"web"}, str(self.logs))
        s = self.fleet.state(NOW)
        self.assertEqual({c["name"]: c["state"] for c in s["challenges"]}, {"web": "accepted", "pwn": "idle"})
        self.assertEqual((s["totals"]["points"], s["totals"]["points_total"], s["totals"]["left"]), (100, 400, 1))

    def test_an_empty_folder_is_fine(self):
        s = Fleet(self.root / "none", self.root / "none", self.root / "none").state(NOW)
        self.assertEqual((s["agents"], s["flags"], s["challenges"], s["pace"]), ([], [], [], None))

    def test_notes_and_coordinator_reach_the_log(self):
        self.trace("a", {"type": "finding", "text": "The key is reused."})
        log_coordinator("spawn", str(self.logs), ts=NOW - 101, challenge="web", agents=3)
        s = self.fleet.state(NOW)
        self.assertEqual([e["kind"] for e in s["feed"]], ["finding", "start", "spawn"])
        self.assertEqual(s["challenges"][0]["lead"], "The key is reused.")

    def test_lanes_share_one_clock_and_show_the_last_commands(self):
        calls = [{"type": "tool_call", "tool": "Bash", "args": json.dumps({"command": f"run {i}"}), "step": i} for i in range(12)]
        self.trace("a", *calls)
        self.trace("b", *calls[:2])
        self.trace("old", *calls[:1], swarm="s0")
        rounds = self.fleet.lanes("web", NOW)["rounds"]
        self.assertEqual(sorted(len(r["lanes"]) for r in rounds), [1, 2])
        lane = next(x for r in rounds for x in r["lanes"] if x["agent"] == "trace-a")
        self.assertEqual([t["text"] for t in lane["tail"]], [f"run {i}" for i in range(11, 3, -1)])
        self.assertEqual(sum(lane["bins"]), 12)

    def test_pace_counts_every_step_once(self):
        call = {"type": "tool_call", "tool": "Bash", "args": "{}"}
        self.trace("a", *[call] * 5)
        self.trace("b", *[call] * 3, {"type": "finding", "text": "not a step"}, challenge="pwn")
        pace = self.fleet.state(NOW)["pace"]
        self.assertEqual(sum(pace["bins"]), 8)
        self.assertLess(pace["start"], pace["end"])


class Tailing(Floor):
    def test_half_a_line_waits_for_the_rest(self):
        path = self.logs / "x.jsonl"
        path.write_text('{"type": "a"}\n{"type": ')
        tail = Tail(path)
        tail.refresh()
        self.assertEqual(len(tail.events), 1)
        with path.open("a") as fh:
            fh.write('"b"}\nnot json\n{"type": "c"}\n')
        self.assertTrue(tail.refresh())
        self.assertEqual([e["type"] for e in tail.events], ["a", "b", "c"])
        self.assertFalse(tail.refresh())

    def test_a_shorter_file_is_read_again(self):
        path = self.logs / "x.jsonl"
        path.write_text('{"type": "a"}\n{"type": "b"}\n')
        tail = Tail(path)
        tail.refresh()
        path.write_text('{"type": "c"}\n')
        tail.refresh()
        self.assertEqual([e["type"] for e in tail.events], ["c"])


if __name__ == "__main__":
    unittest.main()
