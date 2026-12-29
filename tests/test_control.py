"""The operator control line, the handoff notes, and the paused status."""

import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from backend import control as control_mod
from backend.control import Control
from backend.fleet import read_agent
from backend.handoff import brief, notes, read_events
from backend.tracing import SolverTracer, plain_result


class FakeSolver:
    """Just enough for a Control to attach and write to a real trace."""

    can_steer = False

    def __init__(self, logs, spec="claude-sdk/claude-opus-5-6/medium"):
        self.model_spec = spec
        self.tracer = SolverTracer("web", spec, logs)
        self.control = None
        self.interrupts = 0

    async def interrupt(self):
        self.interrupts += 1


def events_of(path):
    return [json.loads(x) for x in Path(path).read_text().splitlines()]


class ControlBasics(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.solver = FakeSolver(self.dir)
        self.control = Control()
        self.control.attach(self.solver)

    def test_say_queues_and_hear_delivers_once_with_the_mark(self):
        self.control.obey({"do": "say", "text": "look at the png"})
        heard = self.control.hear()
        self.assertIn("look at the png", heard)
        self.assertTrue(heard.startswith(control_mod.MARK))
        self.assertEqual(self.control.hear(), "")  # delivered only once
        kinds = [e["type"] for e in events_of(self.solver.tracer.path)]
        self.assertIn("said", kinds)
        self.assertIn("heard", kinds)

    def test_empty_message_is_refused(self):
        self.assertFalse(self.control.obey({"do": "say", "text": "   "})["ok"])

    def test_pause_then_resume_changes_stop_reason(self):
        self.control.obey({"do": "pause"})
        self.assertEqual(self.control.stop_reason(), "paused")
        self.control.obey({"do": "resume"})
        self.assertEqual(self.control.stop_reason(), "")

    def test_a_message_to_a_paused_agent_wakes_it(self):
        self.control.obey({"do": "pause"})
        self.control.obey({"do": "say", "text": "go"})
        self.assertFalse(self.control.paused)

    def test_end_blocks_further_control(self):
        self.assertTrue(self.control.obey({"do": "end"})["ok"])
        self.assertEqual(self.control.stop_reason(), "ended")
        self.assertFalse(self.control.obey({"do": "say", "text": "hi"})["ok"])

    def test_model_switch_validates_and_sets_target(self):
        self.control.can_run = lambda spec: "" if spec.startswith("deepseek/") else "no"
        self.assertFalse(self.control.obey({"do": "model", "model": "bad/x"})["ok"])
        self.assertTrue(self.control.obey({"do": "model", "model": "deepseek/v4"})["ok"])
        self.assertEqual(self.control.stop_reason(), "switch")
        self.assertEqual(self.control.switch_to, "deepseek/v4")

    def test_switching_to_the_same_model_is_refused(self):
        self.assertFalse(self.control.obey({"do": "model", "model": self.solver.model_spec})["ok"])

    def test_lead_in_prepends_only_when_there_is_a_message(self):
        self.assertEqual(self.control.lead_in("base"), "base")
        self.control.obey({"do": "say", "text": "hi"})
        self.assertIn("hi", self.control.lead_in("base"))


class Handoff(unittest.TestCase):
    def test_notes_carry_commands_flags_and_operator_words(self):
        d = tempfile.mkdtemp()
        t = SolverTracer("web", "codex/gpt-6.3-astra", d)
        t.tool_call("bash", json.dumps({"command": "strings file | grep flag"}), 1)
        t.tool_result("bash", "nothing useful here", 1)
        t.submission("BYPASS_CTF{x}", "INCORRECT", 2)
        t.event("said", id=1, text="[operator abc123] try steghide")
        text = notes(read_events(t.path))
        self.assertIn("strings file", text)
        self.assertIn("BYPASS_CTF{x}", text)
        self.assertIn("try steghide", text)
        self.assertIn("same container", brief(t.path, same_container=True))
        self.assertIn("new", brief(t.path, same_container=False).lower())

    def test_plain_result_unwraps_the_old_claude_dict(self):
        wrapped = "{'stdout': 'hello\\nworld', 'stderr': '', 'interrupted': False}"
        self.assertIn("hello", plain_result(wrapped))
        self.assertEqual(plain_result("plain text"), "plain text")


class PausedStatus(unittest.TestCase):
    def test_a_paused_event_without_later_work_reads_as_paused(self):
        d = tempfile.mkdtemp()
        t = SolverTracer("web", "claude-sdk/claude-opus-5-6/medium", d)
        t.start(type("M", (), {"name": "web", "category": "pwn", "value": 100})(), "claude-opus-5-6")
        t.tool_call("bash", "{}", 1)
        t.event("paused")
        events = events_of(t.path)
        # proc is alive (this process wrote it), so it is not "lost"
        agent = read_agent(Path(t.path).stem, events, now=events[-1]["ts"] + 1)
        self.assertEqual(agent["status"], "paused")

    def test_a_message_after_a_pause_reads_as_working(self):
        d = tempfile.mkdtemp()
        t = SolverTracer("web", "claude-sdk/claude-opus-5-6/medium", d)
        t.start(type("M", (), {"name": "web", "category": "pwn", "value": 100})(), "claude-opus-5-6")
        t.event("paused")
        t.event("heard", ids=[1])
        t.tool_call("bash", "{}", 2)
        agent = read_agent(Path(t.path).stem, events_of(t.path), now=9e18)
        self.assertEqual(agent["status"], "working")


class Socket(unittest.IsolatedAsyncioTestCase):
    async def test_ask_reaches_the_attached_control_over_the_socket(self):
        import os
        logs = tempfile.mkdtemp()
        solver = FakeSolver(logs)
        control = Control()
        control.attach(solver)
        await control_mod.open_line()
        stamp = f"{os.getpid()}:"  # ask() only needs the pid part
        agent_id = Path(solver.tracer.path).stem
        r = await control_mod.ask(stamp, agent_id, "say", text="hello over the wire")
        self.assertTrue(r["ok"], r)
        self.assertIn("hello over the wire", control.hear())
        control.detach()

    async def test_ask_to_a_dead_process_fails_cleanly(self):
        r = await control_mod.ask("999999:", "nobody", "pause")
        self.assertFalse(r["ok"])


if __name__ == "__main__":
    unittest.main()
