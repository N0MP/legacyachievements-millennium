import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

PLUGIN = Path(os.environ.get("LA_PLUGIN", str(Path(__file__).resolve().parent.parent)))


@unittest.skipUnless(shutil.which("lua"), "Lua is required")
class FrontendDiagnosticsTests(unittest.TestCase):
    def test_writes_local_diagnostic_snapshot(self):
        source = (PLUGIN / "backend/main.lua").read_text()
        start = source.index("function record_frontend_diag(arg)")
        end = source.index("-- ---------------------------------------------------------------- lifecycle", start)
        function = source[start:end]
        with tempfile.TemporaryDirectory(prefix="la-diag-") as tmp:
            root = Path(tmp)
            snapshot = {
                "version": "0.28.0", "appid": 22320, "supported": True,
                "eligibility": "eligible", "hasData": True, "dataCount": 50,
                "nativeFound": False, "nativeClass": "", "settingsBtnAttached": False,
                "fallbackMounted": True, "rightColumnFound": True,
                "headingsFound": ["CONTROLLER", "NOTES"], "docsCount": 1,
                "updatedAt": "2026-12-27T11:40:00Z",
            }
            payload = json.dumps(snapshot)
            script = root / "test.lua"
            script.write_text(
                """
local ok, json = pcall(require, 'cjson')
if not ok then os.exit(77) end
local function decode_json(s) return json.decode(s) end
local function encode_json(v) return json.encode(v) end
local dir = os.getenv("LA_TEST_DIR")
local function data_dir() return dir, "/" end
local function ensure_dir() return true end
local function write_file_atomic(path, content)
  local f = assert(io.open(path, "wb"))
  f:write(content)
  f:close()
  return true
end
"""
                + function
                + chr(10) + "local payload = [==[" + payload + "]==]" + chr(10)
                + """
assert(json.decode(record_frontend_diag({payload=payload})).ok)
assert(not json.decode(record_frontend_diag({payload="bad"})).ok)
"""
            )
            # The generated script must contain real line breaks.
            env = dict(os.environ, LA_TEST_DIR=tmp)
            result = subprocess.run(["lua", str(script)], env=env, capture_output=True, text=True)
            if result.returncode == 77:
                self.skipTest("Lua cjson is unavailable")
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads((root / "frontend_diag.json").read_text()), snapshot)


if __name__ == "__main__":
    unittest.main()
