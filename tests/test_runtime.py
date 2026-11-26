import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "server"), str(ROOT / "tools")]
from example import DispatchClient, example
from main import Service, frame_policy
from store import Problem, Store


def event(n, step="run", state="running", **fields):
    data = {"eventId": "evt-%s-%d" % (step, n), "stepId": step, "sourceSequence": n,
            "occurredAt": "2026-01-05T11:15:00+08:00", "label": "private-feedback",
            "state": state, "actorKind": "tool"}
    return dict(data, **fields)


class RuntimeTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.store = Store(self.temp.name)
        self.key = self.store.create_project("team-a")["token"]
        self.other = self.store.create_project("team-b")["token"]
        self.body = {"externalId": "business-123", "title": "Private task", "publicTitle": "Public task"}
        self.rid = self.store.create_run(self.key, self.body)["id"]

    def assert_problem(self, code, func, *args):
        with self.assertRaises(Problem) as error:
            func(*args)
        self.assertEqual(error.exception.status, code)

    def test_retry_conflict_and_project_isolation(self):
        self.assertEqual(self.store.create_run(self.key, self.body)["id"], self.rid)
        self.assert_problem(409, self.store.create_run, self.key, dict(self.body, title="Changed"))
        other_run = self.store.create_run(self.other, self.body)["id"]
        self.assertNotEqual(self.rid, other_run)
        self.assert_problem(404, self.store.append, self.rid, self.other, event(1))
        self.assertFalse(self.store.append(self.rid, self.key, event(1))["duplicate"])
        self.assertTrue(self.store.append(self.rid, self.key, event(1))["duplicate"])
        self.assert_problem(409, self.store.append, self.rid, self.key, event(1, label="changed"))
        self.assert_problem(409, self.store.append, self.rid, self.key, event(1, eventId="other-id"))
        reopened = Store(self.temp.name)
        self.assertEqual(reopened.snapshot(self.rid, self.key)["cursor"], 1)
        self.assertEqual(reopened.list_runs(token=self.key)["count"], 1)
        self.assertEqual(reopened.list_runs()["count"], 0)

    def test_concurrent_writes_have_durable_unique_cursors(self):
        def append(n):
            return self.store.append(self.rid, self.key, event(n))["cursor"]
        with ThreadPoolExecutor(max_workers=12) as pool:
            acknowledgements = list(pool.map(append, [*range(1, 51), *range(1, 51)]))
        self.assertEqual(sorted(set(acknowledgements)), list(range(1, 51)))
        snap = self.store.snapshot(self.rid, self.key, 40)
        self.assertEqual([v["cursor"] for v in snap["events"]], list(range(41, 51)))
        self.assertFalse(snap["hasMore"])
        self.assert_problem(409, self.store.snapshot, self.rid, self.key, 51)

    def test_snapshot_pagination(self):
        for n in range(1, 206):
            self.store.append(self.rid, self.key, event(n))
        first = self.store.snapshot(self.rid, self.key)
        self.assertEqual(first["cursor"], 200)
        self.assertTrue(first["hasMore"])
        last = self.store.snapshot(self.rid, self.key, first["cursor"])
        self.assertEqual(len(last["events"]), 5)
        self.assertFalse(last["hasMore"])

    def test_state_parentage_and_out_of_order_receipts(self):
        put = lambda value: self.store.append(self.rid, self.key, value)
        put(event(3, state="succeeded"))
        put(event(2))
        self.assertEqual(self.store.snapshot(self.rid, self.key)["run"]["status"], "succeeded")
        put(event(1, attempt=2, eventId="retry-1"))
        self.assertEqual(self.store.snapshot(self.rid, self.key)["run"]["status"], "running")
        put(event(1, "subtask", parentStepId="parent"))
        self.assert_problem(422, put, event(1, "parent", parentStepId="subtask"))
        put(event(1, "parent", parentStepId="run"))
        self.assert_problem(409, put, event(2, "subtask", parentStepId="other"))
        self.assert_problem(422, put, event(3, "subtask", occurredAt="2026-01-05T10:00:00"))
        self.assert_problem(422, put, event(3, "subtask", sourceSequence=True))

    def test_short_ticket_private_access_public_projection_and_withdrawal(self):
        self.assert_problem(404, self.store.snapshot, self.rid, "")
        self.store.append(self.rid, self.key, event(1,"private-worker",parentStepId="run", publicLabel="Public receipt"))
        self.store.append(self.rid, self.key, event(2,"part",parentStepId="private-worker"))
        ticket = self.store.ticket(self.rid, self.key, {})["token"]
        private = self.store.snapshot(self.rid, ticket)
        self.assertEqual(private["run"]["title"], "Private task")
        other = self.store.create_run(self.other, self.body)["id"]
        self.assert_problem(404, self.store.snapshot, other, ticket)
        self.assert_problem(401, self.store.append, self.rid, ticket, event(4))
        self.store.visibility(self.rid, self.key, {"public":True})
        public = self.store.snapshot(self.rid, "")
        for sensitive in ("Private task", "private-worker", "private-feedback", self.body["externalId"], self.key):
            self.assertNotIn(sensitive, json.dumps(public))
        self.assertEqual(public["events"][0]["label"], "Public receipt")
        self.assertEqual(public["events"][0]["stepId"], public["events"][1]["parentStepId"])
        self.assertEqual(self.store.list_runs()["items"][0]["title"], "Public task")
        self.assert_problem(404, self.store.snapshot, self.rid, self.other)
        with patch("store.time.time", return_value=9999999999):
            self.assert_problem(404, self.store.snapshot, self.rid, ticket)
        self.store.visibility(self.rid, self.key, {"public":False})
        self.assert_problem(404, self.store.snapshot, self.rid, "")

    def test_trial_enforces_quota_private_only_and_expiry(self):
        trial = self.store.create_project(source="127.0.0.1")
        key = trial["token"]
        rid = self.store.create_run(key, self.body)["id"]
        self.assert_problem(403, self.store.visibility, rid, key, {"public":True})
        for n in range(1, 61):
            self.store.append(rid, key, event(n))
        self.assert_problem(429, self.store.append, rid, key, event(61))
        for n in range(4):
            self.store.create_run(key, dict(self.body, externalId="test-%d"%n))
        self.assert_problem(429, self.store.create_run, key, dict(self.body,externalId="too-many"))
        for _ in range(5):
            self.store.create_project(source="127.0.0.1")
        self.assert_problem(429, self.store.create_project, None, "127.0.0.1")
        with self.store.connection() as db:
            hashes = " ".join(row[0] for row in db.execute("SELECT key_hash FROM projects"))
            self.assertNotIn(key, hashes)
        with patch("store.time.time", return_value=9999999999):
            self.assert_problem(401, self.store.list_runs, 0, 20, key)
            self.assert_problem(404, self.store.snapshot, rid, key)
            self.store.purge()
        with self.store.connection() as db:
            self.assertIsNone(db.execute("SELECT id FROM runs WHERE id=?", (rid,)).fetchone())

    def test_offline_provision_does_not_overwrite_existing_token(self):
        token_path = Path(self.temp.name) / "key"
        command = [sys.executable, str(ROOT/"tools/manage.py"), "create-project", "local-team", "--token-file", str(token_path)]
        env = dict(os.environ, DISPATCH_DATA_DIR=self.temp.name)
        result = subprocess.run(command, env=env, capture_output=True, check=True)
        key = token_path.read_text().strip()
        self.assertNotIn(key.encode(), result.stdout)
        self.assertEqual(token_path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.store.list_runs(token=key)["count"],0)
        self.assertNotEqual(subprocess.run(command, env=env, capture_output=True).returncode,0)
        self.assertEqual(token_path.read_text().strip(), key)


class HttpIntegrationTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.service = Service(("127.0.0.1", 0), Store(self.temp.name), ["https://console.test"])
        thread = threading.Thread(target=self.service.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.service.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(self.service.shutdown)
        self.site = "http://127.0.0.1:%d" % self.service.server_port

    def test_origin_gated_trial_and_downloadable_client(self):
        url = self.site + "/api/v1/trials"
        for origin in ("", "https://other.test"):
            headers = {"Content-Type":"application/json"}
            if origin:
                headers["Origin"] = origin
            with self.assertRaises(HTTPError) as error:
                urlopen(Request(url,b"{}",headers)).close()
            self.assertEqual(error.exception.code,403)
            error.exception.close()
        headers = {"Origin":"https://console.test", "Content-Type":"application/json"}
        with urlopen(Request(url,b"{}",headers)) as response:
            self.assertEqual(response.status, 201)
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            self.assertEqual(response.headers["Content-Security-Policy"], "frame-ancestors 'self'")
            self.assertIsNone(response.headers.get("Access-Control-Allow-Origin"))
            key = json.load(response)["token"]
        client = DispatchClient(self.site, key)
        with contextlib.redirect_stdout(io.StringIO()) as output:
            example(client, False, False)
        result = json.loads(output.getvalue())
        self.assertEqual(result["eventCount"],4)
        self.assertNotIn(key, output.getvalue())
        with urlopen(self.site+"/api/v1/public/runs") as response:
            self.assertEqual(json.load(response)["count"],0)
        for resource in ("/downloads/example.py", "/downloads/openapi.json", "/api/v1/health"):
            with urlopen(self.site+resource) as response:
                self.assertEqual(response.status,200)
                if resource.endswith("json"):
                    self.assertEqual(json.load(response)["openapi"],"3.1.0")

    def test_embedding_policy_never_allows_an_unconfigured_site(self):
        self.assertEqual(frame_policy("https://design.example:9443,https://tools.example/"),
                         "frame-ancestors 'self' https://design.example:9443 https://tools.example")
        for invalid in ("*", "http://example.org", "https://*.example.org", "https://a.example;risky"):
            with self.assertRaises(ValueError):
                frame_policy(invalid)
        for resource in ("/", "/tc68-demo.html"):
            with urlopen(self.site + resource) as response:
                self.assertEqual(response.headers["Content-Security-Policy"], "frame-ancestors 'self'")

    def test_independent_entry_module_and_order_handoff(self):
        with urlopen(self.site + "/") as response:
            html = response.read().decode()
        self.assertIn('src="./console.js"', html)
        self.assertIn('href="https://opc.wensli.cn/dispatch/orders/"', html)
        version = json.loads((ROOT / "package.json").read_text())["version"]
        self.assertIn('href="./downloads/agent-dispatch-console-%s.zip"' % version, html)
        with urlopen(self.site + "/app.js") as response:
            self.assertIn("import './console.js'", response.read().decode())
        with urlopen(self.site + "/console.js") as response:
            self.assertIn("'./graph.js'", response.read().decode())
