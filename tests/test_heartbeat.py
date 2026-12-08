"""Monitoring behavior with offline HTTP and pipeline fixtures."""
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr
from dataclasses import replace
from pathlib import Path
from urllib.error import URLError
from unittest.mock import patch

import main as entrypoint
from app.client import SecurityChallengeError
from app.config import Settings
from app.heartbeat import Heartbeat, ping
from app.pipeline import PipelineResult, run_pipeline
from app.runtime import pipeline_lock

URL = "https://example.invalid/check"


class HeartbeatTests(unittest.TestCase):
    def test_post_sends_bounded_utf8_and_appends_fail_to_path(self):
        with patch("app.heartbeat.urlopen") as open_url:
            ping(URL + "?key=test", "/fail", "€" * 400)

        request = open_url.call_args.args[0]
        self.assertEqual(request.full_url, URL + "/fail?key=test")
        self.assertEqual(request.get_method(), "POST")
        self.assertLessEqual(len(request.data), 1024)
        self.assertEqual(request.data.decode("utf-8"), "€" * 341)
        self.assertEqual(open_url.call_args.kwargs, {"timeout": 5})

    def test_progress_attempts_are_throttled(self):
        heartbeat = Heartbeat(URL)
        with patch("app.heartbeat.monotonic", side_effect=[0, 25, 59, 60]), \
                patch.object(heartbeat, "_start", side_effect=lambda target, *args: target(*args)), \
                patch("app.heartbeat.urlopen") as open_url:
            for cursor in range(1, 5):
                heartbeat.progress(cursor, 5)

        self.assertEqual([call.args[0].data for call in open_url.call_args_list],
                         [b"next_index=1/5", b"next_index=4/5"])


class PipelineHeartbeatTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        csv_file = root / "ids.csv"
        csv_file.write_text("id\n101\n102\n", encoding="utf-8")
        self.settings = Settings(root, "http://example.invalid/products", csv_file, 2,
                                 0, 15, 1, 0, 0, heartbeat_url=URL)

    @staticmethod
    def product(pid):
        return {"id": int(pid), "name": f"Product {pid}", "description": ""}

    def test_progress_observes_committed_checkpoint_and_batch(self):
        observations = []

        def observe(next_index, total):
            checkpoint = json.loads(self.settings.checkpoint_file.read_text())
            finished = (self.settings.output_dir / "products_001.json").exists()
            observations.append((next_index, total, checkpoint["next_index"], finished))

        heartbeat = Heartbeat(URL)
        with patch("app.pipeline.ProductClient") as client, \
                patch.object(heartbeat, "progress", side_effect=observe):
            client.return_value.fetch.side_effect = self.product
            self.assertEqual(run_pipeline(self.settings, heartbeat), PipelineResult.COMPLETED)

        self.assertEqual(observations, [(1, 2, 1, False), (2, 2, 2, True)])

    def test_disabled_and_failing_requests_keep_pipeline_successful(self):
        for url, error in [("", None), (URL, URLError("secret URL")), (URL, TimeoutError())]:
            with self.subTest(url=url, error=error):
                self.settings.checkpoint_file.unlink(missing_ok=True)
                settings = replace(self.settings, heartbeat_url=url)
                stderr = io.StringIO()
                with patch("main.load_settings", return_value=settings), \
                        patch("app.pipeline.ProductClient") as client, \
                        patch("app.heartbeat.urlopen", side_effect=error) as open_url, \
                        redirect_stderr(stderr):
                    client.return_value.fetch.side_effect = self.product
                    self.assertEqual(entrypoint.main(), 0)

                if error is None:
                    open_url.assert_not_called()
                    self.assertEqual(stderr.getvalue(), "")
                else:
                    self.assertEqual([call.args[0].data for call in open_url.call_args_list],
                                     [b"next_index=1/2", b"completed"])
                    self.assertIn("Heartbeat warning:", stderr.getvalue())
                    self.assertNotIn("secret URL", stderr.getvalue())

    def test_security_pause_sends_fail_at_saved_cursor(self):
        with patch("main.load_settings", return_value=self.settings), \
                patch("app.pipeline.ProductClient") as client, \
                patch("app.heartbeat.urlopen") as open_url:
            client.return_value.fetch.side_effect = SecurityChallengeError("BytePlus")
            self.assertEqual(entrypoint.main(), 69)

        open_url.assert_called_once()
        self.assertEqual(open_url.call_args.args[0].full_url, URL + "/fail")
        self.assertEqual(open_url.call_args.args[0].data, b"security pause at next_index=0")

    def test_configuration_failure_sends_fail_but_duplicate_instance_does_not(self):
        with patch.dict(os.environ, {"HEARTBEAT_URL": URL}, clear=True), \
                patch("main.load_settings", side_effect=ValueError("bad configuration")), \
                patch("app.heartbeat.urlopen") as open_url:
            self.assertEqual(entrypoint.main(), 78)
        open_url.assert_called_once()
        self.assertEqual(open_url.call_args.args[0].full_url, URL + "/fail")
        self.assertIn(b"bad configuration", open_url.call_args.args[0].data)

        with pipeline_lock(self.settings.root), \
                patch("main.load_settings", return_value=self.settings), \
                patch("app.heartbeat.urlopen") as open_url:
            self.assertEqual(entrypoint.main(), 78)
        open_url.assert_not_called()

    def test_non_alerting_outcomes_do_not_send_terminal_requests(self):
        with patch("main.load_settings", return_value=self.settings), \
                patch("app.heartbeat.urlopen") as open_url:
            for outcome, exit_code, sigterm in [
                (PipelineResult.TRANSIENT_EXHAUSTED, 75, False),
                (PipelineResult.INTERRUPTED, 0, False),
                (PipelineResult.INTERRUPTED, 143, True),
            ]:
                with self.subTest(exit_code=exit_code), \
                        patch("main.run_pipeline", return_value=outcome), \
                        patch("main._sigterm_requested", sigterm):
                    self.assertEqual(entrypoint.main(), exit_code)
        open_url.assert_not_called()
