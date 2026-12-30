import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from backend.agents.swarm import ChallengeSwarm
from backend.prompts import ChallengeMeta
from backend.solver_base import QUOTA_ERROR, SolverResult
from backend.tracing import SolverTracer

SPEC = "codex/gpt-5.4"


class FakeSolver:
    def __init__(self, spec, logs, result=None):
        self.tracer, self.result = SolverTracer("web", spec, logs), result
        self.model_spec = spec
        self.control = None
        self.sandbox, self.stops, self.running = object(), 0, asyncio.Event()

    async def start(self):
        pass

    def hand_task(self, text):
        self.task = text

    async def run_until_done_or_gave_up(self):
        self.running.set()
        if self.result is None:
            await asyncio.Event().wait()
        return self.result

    async def stop(self):
        self.stops += 1


class Handoff(unittest.IsolatedAsyncioTestCase):
    async def test_cancel_after_a_handoff_stops_the_replacement(self):
        with tempfile.TemporaryDirectory() as logs:
            out_of_quota = SolverResult(flag=None, status=QUOTA_ERROR, findings_summary="", step_count=1, cost_usd=0.0, log_path="")
            first, second = FakeSolver(SPEC, logs, out_of_quota), FakeSolver("azure/gpt-5.4", logs)
            swarm = ChallengeSwarm(challenge_dir="", meta=ChallengeMeta(name="web"), ctfd=None, cost_tracker=None, settings=SimpleNamespace())
            made = iter([first, second])
            swarm._create_solver = lambda spec, sandbox=None: next(made)

            task = asyncio.create_task(swarm._run_solver(SPEC))
            await asyncio.wait_for(second.running.wait(), 5)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

            self.assertGreaterEqual(second.stops, 1, "the replacement kept its container")
            events = [json.loads(x) for x in Path(second.tracer.path).read_text().splitlines()]
            self.assertEqual([e.get("takes_over") for e in events if e["type"] == "swarm"], [SPEC])
            handed = [json.loads(x) for x in Path(first.tracer.path).read_text().splitlines()]
            self.assertEqual([(e["to"], e["reason"]) for e in handed if e["type"] == "handoff"], [("azure/gpt-5.4", "quota")])


if __name__ == "__main__":
    unittest.main()
