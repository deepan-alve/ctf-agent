import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from backend.dashboard import create_app
from backend.fleet import Fleet
from backend.tracing import SolverTracer


class Server(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "writeups").mkdir()
        (root / "writeups" / "web.md").write_text("# web\n\n- Category: web\n\n## Approach\n\nRead the cookie.\n")
        (root / "secret.md").write_text("not a writeup")
        self.tracer = SolverTracer("web", "codex/gpt-5.4", str(root / "logs"))
        self.addCleanup(self.tracer.close)
        self.id = Path(self.tracer.path).stem
        self.http = TestClient(create_app(Fleet(root / "logs", root / "challenges", root / "writeups")))

    def test_state_is_304_until_something_happens(self):
        self.tracer.event("finish", status="gave_up")
        self.tracer.event("stop", step_count=0)
        first = self.http.get("/api/state")

        def poll():
            return self.http.get("/api/state", headers={"If-None-Match": first.headers["etag"]}).status_code

        self.assertEqual(poll(), 304)
        self.tracer.event("finding", text="The key is reused.")
        self.assertEqual(poll(), 200)

    def test_trace_sends_only_what_is_new(self):
        self.tracer.tool_call("Bash", {"command": "id"}, 1)
        self.assertEqual(self.http.get(f"/api/trace/{self.id}").json()["total"], 2)
        self.assertEqual([e["type"] for e in self.http.get(f"/api/trace/{self.id}?after=1").json()["events"]], ["tool_call"])
        self.assertEqual(self.http.get("/api/trace/nope").status_code, 404)

    def test_writeups_stay_in_their_folder(self):
        self.assertEqual(self.http.get("/api/writeups").json()["writeups"][0]["approach"], "Read the cookie.")
        self.assertIn("# web", self.http.get("/api/writeups/web").json()["text"])
        for name in ("..%2Fsecret", "%2E%2E%2Fsecret", "nope"):
            with self.subTest(name):
                self.assertEqual(self.http.get(f"/api/writeups/{name}").status_code, 404)

    def test_every_address_serves_the_page_with_its_policy(self):
        for path in ("/", "/agents/x", "/challenges/a%20b"):
            with self.subTest(path):
                r = self.http.get(path)
                self.assertIn('id="app"', r.text)
                self.assertIn("default-src 'none'", r.headers["content-security-policy"])
        self.assertEqual(self.http.get("/api/nope").status_code, 404)

    def test_every_file_the_page_loads_exists(self):
        import re

        page = self.http.get("/").text
        for path in re.findall(r'(?:src|href)="(/static/[^"]+)"', page):
            with self.subTest(path):
                self.assertEqual(self.http.get(path).status_code, 200)

    def test_the_previous_page_still_works(self):
        self.assertEqual(self.http.get("/v1").status_code, 200)
        runs = self.http.get("/api/runs").json()
        self.assertEqual((runs["running"], runs["runs"][0]["challenge"], runs["runs"][0]["tokens"]), (1, "web", 0))
        self.assertEqual(self.http.get(f"/api/run/{self.id}.jsonl").json()["summary"]["model"], "codex/gpt-5.4")


class Demo(unittest.TestCase):
    def test_it_fills_every_page(self):
        from backend.demo import start_demo

        fleet = start_demo()
        s = fleet.state()
        t = s["totals"]
        self.assertEqual((t["challenges"], t["solved"]), (14, 6))
        self.assertGreater(t["working"], 5)
        self.assertGreater(t["waiting"], 0)
        self.assertEqual({f["verdict"] for f in s["flags"]}, {"accepted", "rejected"})
        written = {fleet.writeup(w["name"]).split("Flag: `")[1].split("`")[0] for w in fleet.writeup_list()}
        self.assertEqual(written, {f["flag"] for f in s["flags"] if f["verdict"] == "accepted"})


if __name__ == "__main__":
    unittest.main()
