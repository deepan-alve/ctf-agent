import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from backend.tracing import SolverTracer, process_alive, process_stamp, verdict_of


def read(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines()]


class Verdicts(unittest.TestCase):
    def test_incorrect_is_not_correct(self):
        self.assertEqual(verdict_of('INCORRECT: "flag{x}" rejected.'), "rejected")
        self.assertEqual(verdict_of('CORRECT: "flag{x}" accepted.'), "accepted")

    def test_every_other_reply(self):
        for text, want in {
            "DRY RUN: would submit": "dry_run", "ALREADY SOLVED: ok": "accepted",
            "INCORRECT, already tried": "duplicate", "COOLDOWN: wait 30s": "held",
            "UNVERIFIED: no checker": "unverified", "Traceback ...": "error", "": "error",
        }.items():
            with self.subTest(text):
                self.assertEqual(verdict_of(text), want)


class Traces(unittest.TestCase):
    def setUp(self):
        self.dir = self.enterContext(tempfile.TemporaryDirectory())

    def test_same_model_same_second_gets_two_files(self):
        tracers = [SolverTracer("web 1", "claude-sdk/m/max", self.dir) for _ in range(5)]
        for i, t in enumerate(tracers):
            t.tool_call("Bash", {"command": str(i)}, 1)
            t.close()
        self.assertEqual(len({t.path for t in tracers}), 5)
        for t in tracers:
            self.assertEqual([e["type"] for e in read(t.path)], ["open", "tool_call"])

    def test_open_says_who_and_start_says_what(self):
        t = SolverTracer("web", "codex/gpt-5.4", self.dir)
        t.start(SimpleNamespace(name="web", category="web", value=100), "gpt-5.4")
        t.submission(" flag{a} ", "INCORRECT: no", 3)
        t.close()
        opened, start, sub = read(t.path)
        self.assertEqual((opened["v"], opened["spec"]), (2, "codex/gpt-5.4"))
        self.assertEqual((start["category"], start["value"]), ("web", 100))
        self.assertEqual((sub["flag"], sub["verdict"]), ("flag{a}", "rejected"))


class Liveness(unittest.TestCase):
    def test_this_process_is_alive(self):
        self.assertTrue(process_alive(process_stamp()))

    def test_a_finished_process_is_not(self):
        child = subprocess.Popen([sys.executable, "-c", ""])
        child.wait()
        self.assertFalse(process_alive(f"{child.pid}:123"))

    def test_a_reused_pid_is_not(self):
        self.assertFalse(process_alive(f"{os.getpid()}:1"))
        self.assertFalse(process_alive("nonsense"))


if __name__ == "__main__":
    unittest.main()
