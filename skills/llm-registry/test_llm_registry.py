import base64
import contextlib
from datetime import datetime, timedelta, timezone
import io
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

import llm_registry as registry


NIM = json.loads("""{"data": [
  {"id": "nvidia/fast-chat"},
  {"id": "nvidia/other-chat"},
  {"id": "vendor/text-model"},
  {"id": "nvidia/embedding-1b"},
  {"id": "nvidia/content-safety"},
  {"id": "vendor/vision-instruct"},
  {"id": "vendor/rerank"},
  {"id": "vendor/ocr-chat"},
  {"id": "vendor/a-multimodal-model", "model_type": "vlm"}
]}""")
OPENROUTER = json.loads("""{"data": [
  {"id": "vendor/text-model:free", "pricing": {"prompt": "0", "completion": "0.0"},
   "expiration_date": "2027-02-01",
   "architecture": {"input_modalities": ["text"], "output_modalities": ["text"]},
   "benchmarks": {"artificial_analysis": {"intelligence_index": 42}}},
  {"id": "vendor/text-model", "pricing": {"prompt": "0", "completion": "0.1"},
   "benchmarks": {"artificial_analysis": {"coding_index": 38}}},
  {"id": "other/also-free", "pricing": {"prompt": "0.000", "completion": "0e0"}},
  {"id": "other/paid", "pricing": {"prompt": "0", "completion": "0.1"}},
  {"id": "other/additional-cost:free", "pricing": {"prompt": "0", "completion": "0", "request": "0.1"}},
  {"id": "other/missing-price:free"},
  {"id": "openrouter/free", "pricing": {"prompt": "0", "completion": "0"}},
  {"id": "other/spoken:free", "pricing": {"prompt": "0", "completion": "0"},
   "architecture": {"input_modalities": ["text"], "output_modalities": ["audio"]}},
  {"id": "other/spoken-input", "pricing": {"prompt": "0", "completion": "0"},
   "architecture": {"input_modalities": ["audio"], "output_modalities": ["text"]}},
  {"id": "other/no-chat", "pricing": {"prompt": "0", "completion": "0"},
   "endpoints": ["/api/v1/embeddings"]}
]}""")


class RegistryTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.home = Path(temporary.name)
        self.path = self.home / ".tz-skills" / "llm-registry.json"
        self.stdout = io.StringIO()
        self.stderr = io.StringIO()
        env = patch.dict(os.environ, {"HOME": str(self.home)}, clear=True)
        env.start()
        self.addCleanup(env.stop)

    def run_scan(self, *args):
        with contextlib.redirect_stdout(self.stdout), contextlib.redirect_stderr(self.stderr):
            return registry.main(args)

    def test_fixture_filters(self):
        self.assertEqual([row["id"] for row in NIM["data"] if registry.is_chat(row)],
                         ["nvidia/fast-chat", "nvidia/other-chat", "vendor/text-model"])
        self.assertEqual([row["id"] for row in OPENROUTER["data"]
                          if registry.is_free(row) and registry.is_chat(row)],
                         ["vendor/text-model:free", "other/also-free"])

    def test_benchmarks_then_latency_and_distinct_vendors(self):
        now = datetime.now(timezone.utc)

        def record(model, latency, intelligence=None, coding=None, age=0):
            return {"id": model, "provider": "nim", "status": "ok", "latency_ms": latency,
                    "aa_intelligence": intelligence, "aa_coding": coding,
                    "last_ok": (now - timedelta(days=age)).isoformat()}

        rows = [
            record("vendor/stale", 1, 100, age=3),
            record("vendor/top", 500, 50, 10),
            record("vendor/second", 200, 48, 90),
            record("other/slow", 400, 20, 30),
            record("other/fast", 10, 20, 31),
            record("third/no-score", 1),
        ]
        self.assertEqual(registry.nim_pair({"models": rows}, now), ("vendor/top", "other/fast"))
        self.assertEqual(registry.rank(rows, "aa_coding")[0]["id"], "vendor/second")
        self.assertEqual(registry.nim_pair({"models": rows[:3]}, now), ())

    def test_dry_run_has_no_probes_or_files(self):
        with patch.object(registry, "fetch_catalog", side_effect=[NIM["data"], OPENROUTER["data"]]), \
             patch.object(registry, "probe") as probe:
            self.assertEqual(self.run_scan("--dry-run", "--limit", "1"), 0)
        probe.assert_not_called()
        self.assertFalse(self.path.parent.exists())
        self.assertIn("nim: 3", self.stdout.getvalue())
        self.assertIn("openrouter: 2", self.stdout.getvalue())

    def test_both_catalogs_down_is_an_error(self):
        with patch.object(registry, "fetch_catalog", side_effect=OSError):
            self.assertEqual(self.run_scan(), 1)
        self.assertFalse(self.path.exists())
        self.assertIn("nim:", self.stderr.getvalue())
        self.assertIn("openrouter:", self.stderr.getvalue())

    def test_scan_tracks_lifecycle_and_keeps_unreachable_provider_history(self):
        (self.home / ".tz-skills.env").write_text(
            "export NVIDIA_API_KEY='fixture-nim' # comment\nOPENROUTER_API_KEY=fixture-or\n",
            encoding="utf-8",
        )

        def respond(provider, row, key, pacer, ua=False):
            self.assertEqual(key, "fixture-nim" if provider == "nim" else "fixture-or")
            return (200, "Це відповідь українською.") if ua else (
                (16000, "OK") if row["id"] == "nvidia/other-chat" else (200, "OK")
            )

        with patch.object(registry, "fetch_catalog", side_effect=[NIM["data"], OPENROUTER["data"]]), \
             patch.object(registry, "probe", side_effect=respond):
            self.assertEqual(self.run_scan("--ua"), 0)
        before = {(row["provider"], row["id"]): row
                  for row in json.loads(self.path.read_text(encoding="utf-8"))["models"]}
        self.assertEqual(before["nim", "vendor/text-model"]["aa_intelligence"], 42)
        self.assertEqual(before["openrouter", "vendor/text-model:free"]["aa_coding"], 38)
        self.assertTrue(before["nim", "vendor/text-model"]["ua_ok"])
        self.assertEqual(before["nim", "nvidia/other-chat"]["status"], "slow")
        self.assertEqual(before["openrouter", "vendor/text-model:free"]["expiration_date"], "2027-02-01")
        self.assertIn("new nim/vendor/text-model", self.stdout.getvalue())
        self.assertIn("Для української", self.path.with_suffix(".md").read_text(encoding="utf-8"))

        surviving = [row for row in NIM["data"] if row["id"] != "vendor/text-model"]
        with patch.object(registry, "fetch_catalog", side_effect=[surviving, OSError()]), \
             patch.object(registry, "probe", side_effect=respond):
            self.assertEqual(self.run_scan("--limit", "1"), 0)
        after = {(row["provider"], row["id"]): row
                 for row in json.loads(self.path.read_text(encoding="utf-8"))["models"]}
        self.assertEqual(after["openrouter", "vendor/text-model:free"],
                         before["openrouter", "vendor/text-model:free"])
        expired = after["nim", "vendor/text-model"]
        self.assertEqual(expired["status"], "dead")
        self.assertEqual(expired["last_ok"], before["nim", "vendor/text-model"]["last_ok"])
        self.assertEqual(expired["first_seen"], before["nim", "vendor/text-model"]["first_seen"])
        self.assertIn("died nim/vendor/text-model", self.stdout.getvalue())

        with patch.object(registry, "fetch_catalog", side_effect=[NIM["data"], OPENROUTER["data"]]), \
             patch.object(registry, "probe", side_effect=respond):
            self.assertEqual(self.run_scan(), 0)
        self.assertIn("revived nim/vendor/text-model", self.stdout.getvalue())

    def test_quota_does_not_mark_a_model_dead(self):
        row = NIM["data"][0]
        old = {"provider": "nim", "id": row["id"], "status": "ok"}
        models = {("nim", row["id"]): old}
        with patch.object(registry, "probe", side_effect=registry.ProbeUnavailable("HTTP 429")):
            with self.assertRaisesRegex(registry.ProbeUnavailable, "HTTP 429"):
                registry.scan_provider("nim", [row], "fixture", models, {},
                                       datetime.now(timezone.utc), 1, False)
        self.assertEqual(models[("nim", row["id"])], old)

    def test_probe_retries_and_paces_each_request(self):
        response = {"choices": [{"message": {"content": "OK"}}]}
        error = HTTPError("", 400, "", {}, None)
        pacer = unittest.mock.Mock()
        bodies = []

        def send(url, body, key, timeout):
            bodies.append(dict(body))
            if len(bodies) == 1:
                raise error
            return response

        with patch.object(registry, "http_json", side_effect=send):
            self.assertEqual(registry.probe("nim", NIM["data"][0], "fixture", pacer)[1], "OK")
        self.assertEqual(pacer.wait.call_count, 2)
        self.assertEqual(bodies[0]["chat_template_kwargs"], {"enable_thinking": False})
        self.assertNotIn("chat_template_kwargs", bodies[1])

    def test_cron_install_is_idempotent_and_uninstall_keeps_other_jobs(self):
        other_job = "17 3 * * * existing-command\n"
        installed = other_job

        def crontab(command, **kwargs):
            nonlocal installed
            if command[-1] == "-l":
                return subprocess.CompletedProcess(command, 0, installed, "")
            installed = kwargs["input"]

        with patch.object(registry.subprocess, "run", side_effect=crontab) as run:
            registry.cron_schedule(True)
            self.assertIn(registry.CRON_MARKER, installed)
            registry.cron_schedule(True)
            self.assertEqual(run.call_count, 3)
            registry.cron_schedule(False)
            self.assertEqual(installed, other_job)
            registry.cron_schedule(False)
            self.assertEqual(run.call_count, 6)

    def test_windows_schedule_replaces_and_removes_only_its_task(self):
        with patch.object(registry.subprocess, "run") as run:
            registry.windows_schedule(True)
            command = run.call_args.args[0]
            install = base64.b64decode(command[-1]).decode("utf-16-le")
            self.assertIn("New-ScheduledTaskTrigger -Daily", install)
            self.assertIn("-Force", install)
            self.assertEqual(run.call_args.kwargs["env"]["TZ_REGISTRY_TASK"], registry.TASK_NAME)
            registry.windows_schedule(False)
            command = run.call_args.args[0]
            uninstall = base64.b64decode(command[-1]).decode("utf-16-le")
            self.assertIn("Get-ScheduledTask -TaskName $env:TZ_REGISTRY_TASK", uninstall)
            self.assertIn("if ($task)", uninstall)


if __name__ == "__main__":
    unittest.main()
