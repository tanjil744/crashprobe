"""Integration checks execute real child processes; Linux is required."""
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BINARY = ROOT / "build" / "crashprobe"


class EngineTests(unittest.TestCase):
    def run_engine(self, *extra):
        workspace = tempfile.TemporaryDirectory(prefix="crashprobe-test-")
        self.addCleanup(workspace.cleanup)
        folder = Path(workspace.name)
        result = subprocess.run([str(BINARY), "--output-dir", str(folder),
                                 "--report", str(folder / "result.json"),
                                 "--timeout-ms", "4000", *extra], capture_output=True,
                                text=True, timeout=10)
        self.assertIn(result.returncode, (0, 2), result.stderr)
        data = json.loads((folder / "result.json").read_text())
        trace = [json.loads(line) for line in (folder / "trace.jsonl").read_text().splitlines()]
        return result, data, trace, folder

    def assert_files(self, data, trace, folder):
        successful = [e["job"] for e in trace if e["event"] == "completed"]
        self.assertEqual(len(successful), data["completed"])
        for job in successful:
            payload = (folder / f"job-{job:02d}.bin").read_bytes()
            self.assertEqual(payload, bytes(ord("A") + (job * 7 + i) % 26 for i in range(32768)))

    def test_healthy_both_policies(self):
        for policy in ("naive", "recover"):
            with self.subTest(policy=policy):
                result, data, trace, folder = self.run_engine("--policy", policy, "--fault", "none")
                self.assertEqual(result.returncode, 0)
                self.assertTrue(data["passed"])
                self.assertEqual(data["completed"], 6)
                self.assertEqual(data["reclaimed"], 0)
                self.assert_files(data, trace, folder)

    def test_recovery_at_both_checkpoints_and_monitors(self):
        for phase in ("after-acquire", "before-release"):
            for monitor in ("event", "poll"):
                with self.subTest(phase=phase, monitor=monitor):
                    result, data, trace, folder = self.run_engine("--fault", phase, "--monitor", monitor)
                    self.assertEqual(result.returncode, 0)
                    self.assertTrue(data["passed"])
                    self.assertEqual(data["faults_injected"], 2)
                    self.assertEqual(data["reclaimed"], 2)
                    self.assertEqual(data["completed"], 4)
                    self.assertEqual(data["available_final"], 2)
                    self.assert_files(data, trace, folder)
                    for job in (0, 1):
                        self.assertEqual((folder / f"job-{job:02d}.bin").exists(), phase == "before-release")

    def test_naive_pool_exhaustion(self):
        result, data, trace, _ = self.run_engine("--policy", "naive", "--timeout-ms", "250")
        self.assertEqual(result.returncode, 2)
        self.assertFalse(data["passed"])
        self.assertFalse(data["timed_out"])
        self.assertTrue(data["resource_stalled"])
        self.assertEqual(data["leaked"], 2)
        self.assertEqual(data["cancelled"], 4)
        self.assertTrue(data["capacity_accounting_ok"])
        self.assertEqual(sum(e["event"] == "permit-lost" for e in trace), 2)

    def test_deadline_does_not_claim_resource_exhaustion(self):
        result, data, _, _ = self.run_engine("--monitor", "poll", "--poll-ms", "1000",
                                            "--timeout-ms", "50", "--victims", "1")
        self.assertEqual(result.returncode, 2)
        self.assertTrue(data["timed_out"])
        self.assertFalse(data["resource_stalled"])
        self.assertFalse(data["passed"])

    def test_one_leak_is_failure_even_if_other_jobs_finish(self):
        result, data, trace, folder = self.run_engine("--policy", "naive", "--victims", "1")
        self.assertEqual(result.returncode, 2)
        self.assertTrue(data["progress_ok"])
        self.assertFalse(data["resources_restored"])
        self.assertEqual(data["completed"], 5)
        self.assertEqual(data["leaked"], 1)
        self.assert_files(data, trace, folder)

    def test_capacity_limits_and_repeated_reclamation(self):
        for slots in (1, 3, 6):
            with self.subTest(slots=slots):
                result, data, trace, folder = self.run_engine("--jobs", "12", "--slots", str(slots), "--victims", "5", "--timeout-ms", "4000")
                self.assertEqual(result.returncode, 0)
                self.assertLessEqual(data["max_active"], slots)
                self.assertEqual(data["available_final"], slots)
                self.assertEqual(data["reclaimed"], 5)
                self.assert_files(data, trace, folder)

    def test_all_workers_can_fail_without_leaking(self):
        result, data, _, _ = self.run_engine("--jobs", "4", "--slots", "2", "--victims", "4")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(data["completed"], 0)
        self.assertEqual(data["reclaimed"], 4)
        self.assertTrue(data["resources_restored"])

    def test_invalid_arguments_are_rejected(self):
        for args in (("--jobs", "65"), ("--slots", "0"), ("--jobs", "oops"),
                     ("--fault", "arbitrary"), ("--policy", "unknown"), ("--jobs",)):
            with self.subTest(args=args):
                result = subprocess.run([str(BINARY), *args], capture_output=True, timeout=5)
                self.assertEqual(result.returncode, 1)


if __name__ == "__main__":
    unittest.main()
