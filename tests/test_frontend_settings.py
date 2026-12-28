import os
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class FrontendSettingsTests(unittest.TestCase):
    def test_settings_button_browser_regressions(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("Node.js is required for frontend tests")
        chrome = [os.environ.get("CHROME_BIN"), "google-chrome", "google-chrome-stable", "chromium", "chromium-browser"]
        if not any(c and shutil.which(c) for c in chrome):
            self.skipTest("Chrome or Chromium is required for real layout tests")
        result = subprocess.run(
            [node, "--test", str(ROOT / "tests" / "test_frontend_settings.cjs")],
            cwd=ROOT, capture_output=True, text=True, timeout=90,
        )
        self.assertEqual(result.returncode, 0, result.stdout + "\n" + result.stderr)


if __name__ == "__main__":
    unittest.main()
