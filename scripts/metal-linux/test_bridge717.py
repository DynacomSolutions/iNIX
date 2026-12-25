#!/usr/bin/env python3
"""Focused tests for the FIFO probe."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, call, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bridge717


class Bridge717Tests(unittest.TestCase):
    def test_fifo_startup_timeout_reaps_host(self):
        with tempfile.TemporaryDirectory() as output:
            path = Path(output)
            child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
            self.addCleanup(child.wait)
            self.addCleanup(child.kill)
            with (
                patch.object(bridge717.subprocess, "Popen", return_value=child),
                patch.object(bridge717.time, "monotonic", side_effect=[0, 10]),
                self.assertRaisesRegex(TimeoutError, "mtlhost did not create its FIFOs"),
            ):
                bridge717.start_host(path, path, "mtlhost")
            with self.assertRaises(ChildProcessError):
                os.waitpid(child.pid, os.WNOHANG)

    def test_icon_mode_rejects_non_lavapipe_device_before_draws(self):
        client = Mock(spec=bridge717.Client)
        client.call.return_value = b"iNIX Metal on Vulkan (AMD Radeon RX 7900 XTX)"
        with self.assertRaisesRegex(RuntimeError, r"requires Lavapipe .*AMD Radeon RX 7900 XTX"):
            bridge717.check_icon_shaders(client, None, None)
        self.assertEqual(client.mock_calls, [call.call(bridge717.MW_HELLO, b"")])


if __name__ == "__main__":
    unittest.main()
