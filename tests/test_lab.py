import csv
import errno
from dataclasses import asdict
import io
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen
import zipfile

from tools.lab import Configuration, build_plan, summarize
from tools.experiment import read_trace
from tools.server import create_server, Manager


class PlanTests(unittest.TestCase):
    def test_live_reader_tolerates_transient_wsl_reads_but_final_evidence_is_strict(self):
        path = Mock()
        path.read_text.side_effect = OSError(errno.ENODATA, "No data available")
        self.assertIsNone(read_trace(path, live=True))
        path.read_text.side_effect = [OSError(errno.ENODATA, "No data available"), '{"event":"created"}\n']
        self.assertEqual(read_trace(path), [{"event":"created"}])
        path.read_text.side_effect = None
        path.read_text.return_value = '{"event":"created"}\n{"event":'
        self.assertEqual(read_trace(path, live=True), [{"event":"created"}])
        with self.assertRaises(RuntimeError):
            read_trace(path)
        path.read_text.side_effect = PermissionError(errno.EACCES, "Denied")
        with self.assertRaises(PermissionError):
            read_trace(path, live=True)

    def test_validation_rejects_shell_fields_and_ambiguous_types(self):
        for value in ({"command": "anything"}, {"jobs": True}, {"jobs": "12"},
                      {"jobs": 1, "slots": 2}, {"victims": -1}, {"monitor": "other"}):
            with self.subTest(value=value), self.assertRaises(ValueError):
                Configuration.validate(value)
        self.assertEqual(Configuration.validate({"fault": "none", "victims": 5}).victims, 0)

    def test_suite_repeats_all_conditions_in_alternating_order(self):
        plan = build_plan("suite", Configuration(), 3)
        self.assertEqual(len(plan), 63)
        first = [(c.group, c.label) for c, _ in plan[:21]]
        second = [(c.group, c.label) for c, _ in plan[21:42]]
        self.assertEqual(first, list(reversed(second)))
        self.assertEqual(len(set(first)), 21)
        self.assertEqual(len({c.group for c, _ in plan}), 5)

    def test_summary_uses_observed_medians_and_ranges(self):
        records = []
        for value in (2, 100, 4):
            records.append(dict(group="Demand", condition="6 jobs", configuration=asdict(Configuration()),
                                matches_expectation=True, expected_failure=False, policy="recover", passed=True,
                                wall_ms=value, supervisor_cpu_ms=1, mean_recovery_ms=1, reaper_checks=1,
                                leaked=0, reclaimed=2, completed=4, jobs_per_second=4))
        summary = summarize(records)
        self.assertEqual(summary["conditions"][0]["metrics"]["wall_ms"], {"median": 4, "min": 2, "max": 100})
        self.assertEqual(summary["unexpected_outcomes"], 0)


class DashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workspace = tempfile.TemporaryDirectory(prefix="crashprobe-http-")
        cls.server = create_server(0, root=Path(cls.workspace.name), figures=False)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.base = f"http://127.0.0.1:{cls.server.server_port}"
        cls.bootstrap = json.load(urlopen(cls.base + "/api/bootstrap", timeout=15))

    @classmethod
    def tearDownClass(cls):
        cls.server.manager.shutdown()
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=5)
        cls.workspace.cleanup()

    def request(self, path, value=None, headers=None):
        prepared = {"Content-Type": "application/json", "X-CrashProbe-Token": self.bootstrap["token"]}
        prepared.update(headers or {})
        request = Request(self.base + path, data=None if value is None else json.dumps(value).encode(), headers=prepared)
        return urlopen(request, timeout=15)

    def wait_task(self, identifier):
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            task = json.load(self.request("/api/tasks/" + identifier))
            if task["state"] in ("completed", "failed", "cancelled"):
                return task
            time.sleep(0.02)
        self.fail("Task did not terminate")

    def test_http_comparison_runs_native_engine_and_exports_evidence(self):
        response = json.load(self.request("/api/tasks", {"kind":"compare", "configuration":{"jobs":6,"slots":2,"victims":2}}))
        task = self.wait_task(response["id"])
        self.assertEqual(task["state"], "completed", task.get("error"))
        self.assertEqual(task["summary"]["expected_outcomes"], 2)
        self.assertEqual(task["summary"]["baseline_failures"], 1)
        self.assertEqual(task["cases"][0]["leaked"], 2)
        self.assertEqual(task["cases"][1]["available_final"], 2)
        self.assertEqual(task["cases"][1]["completed"], 4)
        trace = task["current"]["trace"]
        self.assertEqual(sum(e["event"] == "reclaimed" for e in trace), 2)
        self.assertIn("results.csv", task["files"])
        data = self.request(f"/api/tasks/{task['id']}/files/results.csv").read().decode()
        rows = list(csv.DictReader(io.StringIO(data)))
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(r["matches_expectation"] == "True" for r in rows))
        archive_bytes = self.request(f"/api/tasks/{task['id']}/files/evidence.zip").read()
        with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
            self.assertIn("analysis.html", archive.namelist())
            self.assertFalse(any(name.endswith(".bin") for name in archive.namelist()))
            self.assertEqual(json.loads(archive.read("task.json"))["state"], "completed")
        restored = Manager(Path(self.workspace.name), figures=False).snapshot(task["id"])
        self.assertEqual(restored["state"], "completed")
        self.assertEqual(restored["summary"]["runs"], 2)

    def test_rejects_foreign_origins_missing_tokens_and_invalid_configurations(self):
        requests = [({"kind":"single"}, {"X-CrashProbe-Token":"wrong"}, 403),
                    ({"kind":"single"}, {"Origin":"https://example.invalid"}, 403),
                    ({"configuration":{"jobs":0}}, {}, 400),
                    ({"configuration":{"command":"echo test"}}, {}, 400),
                    ({"kind":"suite","repeats":21}, {}, 400)]
        for body, headers, expected in requests:
            with self.subTest(body=body), self.assertRaises(HTTPError) as error:
                self.request("/api/tasks", body, headers)
            self.assertEqual(error.exception.code, expected)
            error.exception.close()
        with self.assertRaises(HTTPError) as error:
            self.request("/", headers={"Host":"example.invalid"})
        self.assertEqual(error.exception.code, 403)
        error.exception.close()

    def test_cancellation_stops_its_workers_and_overlapping_runs_are_rejected(self):
        response = json.load(self.request("/api/tasks", {"configuration":{"jobs":32,"slots":1,"victims":2,"monitor":"poll","poll_ms":1000}}))
        identifier = response["id"]
        try:
            with self.assertRaises(HTTPError) as error:
                self.request("/api/tasks", {"kind":"single"})
            self.assertEqual(error.exception.code, 409)
            error.exception.close()
            deadline = time.monotonic() + 5
            current = None
            while time.monotonic() < deadline:
                current = json.load(self.request("/api/tasks/" + identifier))["current"]
                if current and current["trace"]:
                    break
                time.sleep(0.02)
            self.assertIsNotNone(current)
            self.request(f"/api/tasks/{identifier}/cancel", {}).close()
            task = self.wait_task(identifier)
            self.assertEqual(task["state"], "cancelled")
            for event in current["trace"]:
                if event["event"] == "created":
                    status_file = Path(f"/proc/{event['pid']}/stat")
                    if status_file.exists():
                        self.assertEqual(status_file.read_text().split(") ", 1)[1].split()[0], "Z")
        finally:
            self.server.manager.stop(identifier)
            self.wait_task(identifier)

    def test_static_assets_and_unknown_paths(self):
        for path in ("/", "/app.js", "/style.css"):
            response = self.request(path)
            self.assertEqual(response.status, 200)
            self.assertIn("nosniff", response.headers["X-Content-Type-Options"])
            response.close()
        for path in ("/../README.md", "/api/tasks/" + "f"*32, "/.git/config"):
            with self.subTest(path=path), self.assertRaises(HTTPError) as error:
                self.request(path)
            self.assertEqual(error.exception.code, 404)
            error.exception.close()
