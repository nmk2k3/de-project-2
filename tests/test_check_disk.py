"""Disk check reports the threshold result even without outbound monitoring."""
import io
import os
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

from scripts import check_disk


class DiskCheckTests(unittest.TestCase):
    def test_threshold_controls_ping_and_exit_code(self):
        url = "https://example.invalid/disk"
        for minimum, suffix, code in [(1023, "", 0), (1024, "", 0), (1025, "/fail", 2)]:
            with self.subTest(minimum=minimum):
                result, message, send = self.run_check(url, ["--min-free-mib", str(minimum)])
                self.assertEqual(result, code)
                self.assertIn("1024 MiB free", message)
                send.assert_called_once_with(url, suffix, message)

    def test_blank_url_reports_locally_and_uses_default_threshold(self):
        result, message, send = self.run_check("", [])
        self.assertEqual(result, 0)
        self.assertIn("minimum 1024 MiB", message)
        send.assert_not_called()

        result, message, send = self.run_check("", ["--min-free-mib", "2048"])
        self.assertEqual(result, 2)
        self.assertIn("LOW DISK SPACE", message)
        send.assert_not_called()

    def run_check(self, url, argv):
        output = io.StringIO()
        usage = SimpleNamespace(free=1024 * check_disk.BYTES_PER_MIB)
        with patch.dict(os.environ, {"DISK_HEARTBEAT_URL": url}, clear=True), \
                patch("scripts.check_disk.load_dotenv"), \
                patch("scripts.check_disk.shutil.disk_usage", return_value=usage) as disk_usage, \
                patch("scripts.check_disk.ping") as send, redirect_stdout(output):
            result = check_disk.main(argv)
        disk_usage.assert_called_once_with(check_disk.PROJECT_DIR)
        return result, output.getvalue().strip(), send
