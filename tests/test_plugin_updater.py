"""Tests for startup update checks and transactional plugin installation."""
from __future__ import annotations

import copy
import hashlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import zipfile
from pathlib import Path
from unittest import mock

sys.dont_write_bytecode = True
PLUGIN = Path(os.environ.get("LA_PLUGIN", str(Path(__file__).resolve().parent.parent)))
sys.path.insert(0, str(PLUGIN / "watcher"))
import plugin_updater as u

REPO = "N0MP/legacyachievements-millennium"
API = f"https://api.github.com/repos/{REPO}/releases/latest"


class UpdaterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="la-updater-test-")
        self.base = Path(self.tmp.name)
        self.root = self.base / "plugins" / "legacyachievements"
        self.data = self.base / "userdata"
        self.root.mkdir(parents=True)
        self.data.mkdir()
        self.env = mock.patch.dict(os.environ, {"LEGACYACHIEVEMENTS_DATA_DIR": str(self.data)})
        self.env.start()
        self.sleep = mock.patch.object(u.time, "sleep", wraps=time.sleep)
        self.logs = []
        self.processes = []
        self.put("plugin.json", json.dumps({"name": "legacyachievements", "version": "0.24.0", "github_repository": REPO}))
        for name in ("backend/main.lua", "watcher/legacyachievements_watcher.py", "frontend/index.tsx",
                     ".millennium/Dist/index.js", "data/21000.json", "data/icons/21000/a.png",
                     "icons/a.png", "watcher/games/game.py"):
            self.put(name, "old")
        self.make_release()

    def tearDown(self):
        for p in self.processes:
            if p.poll() is None:
                p.terminate()
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()
        self.env.stop()
        self.tmp.cleanup()

    def put(self, name, value, root=None):
        p = (root or self.root) / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(value if isinstance(value, bytes) else value.encode("utf-8"))
        return p

    def make_release(self, version="0.25.0", extra=None, sidecar=True, digest=False, manifest_version=None):
        files = {
            "plugin.json": json.dumps({"name": "legacyachievements", "version": manifest_version or version,
                                       "github_repository": REPO}),
            "backend/main.lua": "new",
            "watcher/legacyachievements_watcher.py": "new",
            "frontend/index.tsx": "new",
            ".millennium/Dist/index.js": "new",
            "data/21000.json": "new",
            "data/icons/21000/a.png": "new",
            "icons/a.png": "new",
            "watcher/games/game.py": "new",
            "watcher/games/new_game.py": "new",
        }
        files.update(extra or {})
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for name, value in files.items():
                z.writestr(name if name.startswith("/") or name.startswith("legacyachievements/") else "legacyachievements/" + name, value)
        self.archive = buf.getvalue()
        self.name = f"legacyachievements-all-in-one-v{version}.zip"
        self.url = f"https://github.com/{REPO}/releases/download/v{version}/{self.name}"
        sha = hashlib.sha256(self.archive).hexdigest()
        asset = {"name": self.name, "browser_download_url": self.url}
        if digest:
            asset["digest"] = "sha256:" + sha
        assets = [
            {"name": "source.zip", "browser_download_url": "https://example.com/source.zip"},
            {"name": "legacyachievements-all-in-one-v0.1.0.zip", "browser_download_url": "https://example.com/old.zip"},
            asset,
        ]
        if sidecar:
            assets.append({"name": self.name + ".sha256", "browser_download_url": self.url + ".sha256"})
        self.release = {"tag_name": "v" + version, "draft": False, "prerelease": False, "assets": assets}
        self.responses = {
            self.url: self.archive,
            self.url + ".sha256": f"{sha}  {self.name}\n".encode(),
        }
        self.calls = []

    def getter(self, url, limit):
        self.calls.append(url)
        if url == API:
            return json.dumps(self.release).encode()
        return self.responses[url]

    def run_update(self, cfg=None, **kwargs):
        return u.check_for_update({} if cfg is None else cfg, log=self.logs.append,
                                  root=self.root, getter=kwargs.pop("getter", self.getter), **kwargs)

    def snapshot(self):
        return {p.relative_to(self.root).as_posix(): p.read_bytes()
                for p in self.root.rglob("*") if p.is_file()}

    def state(self):
        return json.loads((self.data / "updater_state.json").read_text())

    def test_version_comparison(self):
        self.assertTrue(u.is_newer("v0.25.0", "0.24.0"))
        self.assertTrue(u.is_newer("0.24.1", "v0.24.0"))
        self.assertTrue(u.is_newer("1.0.0", "0.99.99"))
        self.assertTrue(u.is_newer("0.24.10", "0.24.9"))
        self.assertFalse(u.is_newer("v0.24.0", "0.24.0"))
        self.assertFalse(u.is_newer("0.24.0", "v0.24.0"))
        self.assertFalse(u.is_newer("v0.23.0", "0.24.0"))
        self.assertEqual(u.parse_version("v0.24.0"), u.parse_version("0.24.0+build.1"))
        self.assertTrue(u.is_newer("0.25.0", "0.25.0-rc.1"))
        self.assertTrue(u.is_newer("0.25.0-rc.2", "0.25.0-rc.1"))
        self.assertTrue(u.is_newer("0.25.0-rc.10", "0.25.0-rc.2"))
        for bad in ("", None, "latest", "1.2", "1.2.3.4", "vv1.2.3", "1.02.3", 24):
            with self.subTest(bad=bad):
                self.assertIsNone(u.parse_version(bad))

    def test_same_and_older_releases_do_not_download(self):
        before = self.snapshot()
        for version in ("0.24.0", "0.23.9"):
            self.make_release(version)
            self.assertEqual(self.run_update()["status"], "up_to_date")
            self.assertEqual(self.calls, [API])
        self.assertEqual(before, self.snapshot())

    def test_drafts_and_prereleases_are_ignored(self):
        for key in ("draft", "prerelease"):
            self.make_release()
            self.release[key] = True
            self.assertEqual(self.run_update()["status"], "no_release")
            self.assertEqual(self.calls, [API])

    def test_select_matching_assets(self):
        asset, checksum = u.select_assets(self.release, REPO)
        self.assertEqual(asset["name"], self.name)
        self.assertEqual(checksum["name"], self.name + ".sha256")
        self.make_release(sidecar=False)
        self.assertIsNone(u.select_assets(self.release, REPO)[1])

    def test_reject_missing_duplicate_or_foreign_assets(self):
        release = copy.deepcopy(self.release)
        release["assets"] = []
        with self.assertRaises(ValueError):
            u.select_assets(release, REPO)
        release = copy.deepcopy(self.release)
        release["assets"].append(dict(release["assets"][2]))
        with self.assertRaises(ValueError):
            u.select_assets(release, REPO)
        for index in (2, 3):
            release = copy.deepcopy(self.release)
            release["assets"][index]["browser_download_url"] = "https://example.com/file.zip"
            with self.assertRaises(ValueError):
                u.select_assets(release, REPO)

    def test_checksum_formats_and_verification(self):
        data = b"release"
        sha = hashlib.sha256(data).hexdigest()
        for text in (sha, f"{sha}  {self.name}\n", f"{sha.upper()} *{self.name}",
                     f"SHA256 ({self.name}) = {sha}", "\ufeff" + sha):
            self.assertEqual(u.parse_checksum(text.encode("utf-8"), self.name), sha)
        u.verify_checksum(data, sha)
        p = self.base / "download.zip"
        p.write_bytes(data)
        u.verify_checksum(p, sha)
        with self.assertRaisesRegex(ValueError, "mismatch"):
            u.verify_checksum(b"changed", sha)
        for bad in ("", "xyz", f"{sha}  other.zip"):
            with self.assertRaises(ValueError):
                u.parse_checksum(bad.encode(), self.name)

    def test_checksum_mismatch_aborts_before_stopping_watcher(self):
        before = self.snapshot()
        self.responses[self.url + ".sha256"] = ("0" * 64 + "  " + self.name).encode()
        controller = mock.Mock()
        result = self.run_update(controller=controller)
        self.assertEqual(result["status"], "error")
        self.assertIn("mismatch", result["error"])
        controller.stop.assert_not_called()
        self.assertEqual(before, self.snapshot())
        self.assertEqual(self.state()["status"], "error")

    def test_missing_checksum_aborts(self):
        self.make_release(sidecar=False)
        self.assertEqual(self.run_update()["status"], "error")
        self.assertNotIn(self.url, self.calls)

    def test_github_digest_fallback_and_conflict(self):
        self.make_release(sidecar=False, digest=True)
        self.assertEqual(self.run_update()["status"], "updated")
        self.put("plugin.json", json.dumps({"name": "legacyachievements", "version": "0.24.0", "github_repository": REPO}))
        self.make_release(digest=True)
        self.release["assets"][2]["digest"] = "sha256:" + "1" * 64
        self.assertIn("mismatch", self.run_update()["error"])

    def test_successful_update_preserves_user_files(self):
        protected = [
            "config.json", "watcher/config.json", "watcher_config.json", "watcher/watcher_config.json",
            ".env", ".env.local", "watcher/.env", "auth.json", "watcher/credentials.json",
            "watcher/api_token.json", "watcher/bypass_secret.txt", "watcher/watcher_state.json",
            "watcher/fear_state.json", "data/21000.watcher-state.json", "watcher/unlocks.json",
            "watcher/watcher.log", "watcher/watcher.pid", "data/cache/catalog.json",
            "watcher/calibration/a.json", "updater_state.json", "watcher/custom_sound.wav",
        ]
        for name in protected:
            self.put(name, "user:" + name)
        external = self.put("config.json", '{"username":"private-user"}', root=self.data)
        self.put("library/21000.watcher-state.json", "progress", root=self.data)
        incoming = {name: "release overwrite" for name in protected if name != "watcher/custom_sound.wav"}
        self.make_release(extra=incoming)

        result = self.run_update()
        self.assertEqual(result["status"], "updated", result)
        for name in ("backend/main.lua", "watcher/legacyachievements_watcher.py", "frontend/index.tsx",
                     ".millennium/Dist/index.js", "data/21000.json", "data/icons/21000/a.png",
                     "icons/a.png", "watcher/games/game.py", "watcher/games/new_game.py"):
            self.assertEqual((self.root / name).read_text(), "new", name)
        for name in protected:
            self.assertEqual((self.root / name).read_text(), "user:" + name, name)
        self.assertEqual(external.read_text(), '{"username":"private-user"}')
        self.assertEqual((self.data / "library/21000.watcher-state.json").read_text(), "progress")
        self.assertEqual(json.loads((self.root / "plugin.json").read_text())["version"], "0.25.0")
        state = self.state()
        self.assertEqual(state["status"], "updated")
        self.assertEqual(state["last_updated_version"], "0.25.0")
        self.assertTrue(state["last_update_check"])
        self.assertTrue(state["restart_required"])
        self.assertFalse((u.transaction_dir(self.root) / "journal.json").exists())

        self.calls.clear()
        self.assertEqual(self.run_update()["status"], "up_to_date")
        self.assertEqual(self.calls, [API])
        self.assertEqual(self.state()["last_updated_version"], "0.25.0")

    def test_preserve_user_data_directory_inside_plugin(self):
        nested = self.root / "data" / "personal"
        self.put("custom.json", "mine", root=nested)
        self.make_release(extra={"data/personal/custom.json": "overwrite"})
        with mock.patch.dict(os.environ, {"LEGACYACHIEVEMENTS_DATA_DIR": str(nested)}):
            self.assertEqual(self.run_update()["status"], "updated")
        self.assertEqual((nested / "custom.json").read_text(), "mine")

    def test_all_distributed_files_remain_updatable(self):
        if not (PLUGIN / ".git").exists():
            self.skipTest("requires source checkout")
        tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=PLUGIN).decode().split("\0")
        for name in filter(None, tracked):
            # Repository-only files are not installed or updated in Steam.
            if name in ("package-lock.json", "CLAUDE.md", "HANDOFF.md") or name.startswith("tests/"):
                continue
            with self.subTest(name=name):
                self.assertTrue(u.is_plugin_file(name))
                self.assertFalse(u.is_protected(name))

    def test_extracts_to_staging(self):
        archive = self.base / "a.zip"
        archive.write_bytes(self.archive)
        staging = self.base / "staging"
        files = u.extract_to_staging(archive, staging, "v0.25.0")
        self.assertEqual(files["backend/main.lua"], staging / "backend/main.lua")
        self.assertEqual((self.root / "backend/main.lua").read_text(), "old")

    def test_unsafe_archives_are_rejected(self):
        for name in ("legacyachievements/../../escape", "/absolute", "legacyachievements/..\\escape",
                     "legacyachievements/C:/escape", "other/plugin.json",
                     "legacyachievements/backend/MAIN.lua", "legacyachievements/backend/nul.txt"):
            with self.subTest(name=name):
                self.make_release(extra={name: "bad"})
                if name == "other/plugin.json":
                    buf = io.BytesIO(self.archive)
                    with zipfile.ZipFile(buf, "a") as z:
                        z.writestr(name, "bad")
                    self.archive = buf.getvalue()
                    self.responses[self.url] = self.archive
                    self.responses[self.url + ".sha256"] = hashlib.sha256(self.archive).hexdigest().encode()
                before = self.snapshot()
                self.assertEqual(self.run_update()["status"], "error")
                self.assertEqual(before, self.snapshot())
        self.assertFalse((self.base / "escape").exists())

    def test_symlink_archive_and_destination_are_rejected(self):
        buf = io.BytesIO(self.archive)
        with zipfile.ZipFile(buf, "a") as z:
            info = zipfile.ZipInfo("legacyachievements/backend/link")
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            z.writestr(info, "/tmp/outside")
        with self.assertRaisesRegex(ValueError, "symlink"):
            u.unpack(buf.getvalue(), "0.25.0")

        outside = self.base / "outside"
        outside.mkdir()
        (outside / "main.lua").write_text("outside")
        shutil.rmtree(self.root / "backend")
        try:
            (self.root / "backend").symlink_to(outside, target_is_directory=True)
        except OSError:
            self.skipTest("symlinks unavailable")
        self.assertEqual(self.run_update()["status"], "error")
        self.assertEqual((outside / "main.lua").read_text(), "outside")

    def test_manifest_mismatch_and_corrupt_zip(self):
        self.make_release(manifest_version="0.26.0")
        self.assertEqual(self.run_update()["status"], "error")
        self.make_release()
        self.responses[self.url] = b"not a zip"
        sha = hashlib.sha256(b"not a zip").hexdigest()
        self.responses[self.url + ".sha256"] = sha.encode()
        self.assertEqual(self.run_update()["status"], "error")
        self.assertEqual((self.root / "backend/main.lua").read_text(), "old")

    def test_locked_file_rolls_back_entire_update(self):
        before = self.snapshot()
        original = os.replace
        failed = []

        def replace(src, dst):
            if Path(dst) == self.root / "watcher/games/new_game.py":
                failed.append(dst)
                raise PermissionError(13, "locked", str(dst))
            return original(src, dst)

        with mock.patch.object(u.os, "replace", side_effect=replace), mock.patch.object(u.time, "sleep"):
            result = self.run_update()
        self.assertTrue(failed)
        self.assertEqual(result["status"], "deferred", result)
        self.assertEqual(before, self.snapshot())
        self.assertFalse((u.transaction_dir(self.root) / "journal.json").exists())

    def test_transient_lock_is_retried(self):
        original = os.replace
        count = {"n": 0}

        def replace(src, dst):
            if Path(dst) == self.root / "backend/main.lua" and count["n"] == 0:
                count["n"] += 1
                raise PermissionError(13, "temporarily locked", str(dst))
            return original(src, dst)

        with mock.patch.object(u.os, "replace", side_effect=replace), mock.patch.object(u.time, "sleep"):
            self.assertEqual(self.run_update()["status"], "updated")
        self.assertEqual(count["n"], 1)

    def test_recover_interrupted_update(self):
        tx = u.transaction_dir(self.root)
        (tx / "backup").mkdir(parents=True)
        (tx / "backup/0").write_text("old")
        self.put("backend/main.lua", "partially updated")
        self.put("watcher/interrupted.py", "new")
        u.write_json(tx / "journal.json", {"root": str(self.root.resolve()), "entries": [
            {"path": "backend/main.lua", "existed": True, "index": 0},
            {"path": "watcher/interrupted.py", "existed": False, "index": 1},
        ]})
        u.recover(self.root, log=self.logs.append)
        self.assertEqual((self.root / "backend/main.lua").read_text(), "old")
        self.assertFalse((self.root / "watcher/interrupted.py").exists())

    def test_offline_and_http_errors_are_nonfatal(self):
        before = self.snapshot()
        errors = [
            urllib.error.URLError("offline"),
            TimeoutError("timed out"),
            urllib.error.HTTPError(API, 403, "rate limited", {}, None),
            urllib.error.HTTPError(API, 429, "rate limited", {}, None),
            urllib.error.HTTPError(API, 500, "server error", {}, None),
        ]
        for error in errors:
            with self.subTest(error=str(error)):
                getter = mock.Mock(side_effect=error)
                result = self.run_update(getter=getter)
                self.assertEqual(result["status"], "error")
                self.assertEqual(getter.call_count, 1)
                self.assertEqual(self.state()["status"], "error")
        self.assertEqual(before, self.snapshot())
        self.assertEqual(self.run_update(getter=lambda url, limit: b"<html>bad</html>")["status"], "error")
        missing = mock.Mock(side_effect=urllib.error.HTTPError(API, 404, "missing", {}, None))
        self.assertEqual(self.run_update(getter=missing)["status"], "no_release")

    def test_opt_out(self):
        for cfg in ({"auto_update": False}, {"auto_update": "false"}, {"auto_update": 0},
                    {"auto_update_plugin": False}):
            with self.subTest(cfg=cfg):
                self.assertEqual(self.run_update(cfg=cfg)["status"], "disabled")
                self.assertEqual(self.calls, [])
                self.assertEqual(self.state()["status"], "disabled")

    def test_startup_reads_saved_opt_out(self):
        self.put("config.json", '{"auto_update":false,"auto_update_plugin":true}', root=self.data)
        with mock.patch.object(u, "fetch") as fetch:
            self.assertEqual(u.run_startup(self.root)["status"], "disabled")
            fetch.assert_not_called()
        (self.data / "config.json").write_text("{broken")
        with mock.patch.object(u, "fetch") as fetch:
            self.assertEqual(u.run_startup(self.root)["status"], "error")
            fetch.assert_not_called()
        self.assertEqual((self.data / "config.json").read_text(), "{broken")

    def test_opt_out_during_download(self):
        result = self.run_update(refresh_config=lambda: {"auto_update": False})
        self.assertEqual(result["status"], "disabled")
        self.assertEqual((self.root / "backend/main.lua").read_text(), "old")

    def test_every_startup_checks_again(self):
        self.make_release("0.24.0")
        with mock.patch.object(u, "fetch", side_effect=self.getter):
            self.assertEqual(u.run_startup(self.root)["status"], "up_to_date")
            self.assertEqual(u.run_startup(self.root)["status"], "up_to_date")
        self.assertEqual(self.calls, [API, API])
        self.assertTrue((self.data / "updater.log").is_file())

    def test_concurrent_update_is_skipped(self):
        with u.update_lock() as first:
            self.assertTrue(first)
            with u.update_lock() as second:
                self.assertFalse(second)
        with u.update_lock() as again:
            self.assertTrue(again)

    def test_development_and_store_installs_are_unchanged(self):
        (self.root / ".git").mkdir()
        self.assertEqual(self.run_update()["status"], "development_checkout")
        (self.root / ".git").rmdir()
        self.put("metadata.json", "{}")
        self.assertEqual(self.run_update()["status"], "millennium_managed")
        self.assertEqual(self.calls, [])

    def test_http_request_headers_timeout_and_redirects(self):
        response = mock.MagicMock()
        response.__enter__.return_value = response
        response.geturl.return_value = API
        response.read.side_effect = [b"abc", b""]
        opener = mock.Mock()
        opener.open.return_value = response
        with mock.patch.object(u.urllib.request, "build_opener", return_value=opener):
            dest = u.download(API, self.base / "download", 100)
        self.assertEqual(dest.read_bytes(), b"abc")
        req = opener.open.call_args[0][0]
        self.assertTrue(req.get_header("User-agent").startswith("LegacyAchievementsUpdater/"))
        self.assertEqual(opener.open.call_args[1]["timeout"], 15)
        self.assertFalse(u.allowed_host("http://github.com/file"))
        self.assertFalse(u.allowed_host("https://github.com.example.com/file"))
        self.assertTrue(u.allowed_host("https://release-assets.githubusercontent.com/file"))
        with self.assertRaises(ValueError):
            u.SafeRedirects().redirect_request(req, None, 302, "", {}, "https://example.com/file")

    def fake_controller(self, fail_stop=False):
        events = []
        root = self.root

        class Controller:
            restarted = False

            def check_cancelled(self):
                pass

            def stop(self):
                events.append(("stop", (root / "backend/main.lua").read_text()))
                if fail_stop:
                    raise RuntimeError("watcher did not stop")

            def end(self):
                events.append(("end", ""))

            def restart(self):
                self.restarted = True
                events.append(("restart", (root / "backend/main.lua").read_text()))

        return Controller(), events

    def test_watcher_stopped_before_install_and_restarted_after(self):
        controller, events = self.fake_controller()
        result = self.run_update(controller=controller)
        self.assertEqual(result["status"], "updated")
        self.assertEqual(events, [("stop", "old"), ("end", ""), ("restart", "new")])
        self.assertTrue(result["watcher_restarted"])
        self.assertIn("Restart Steam", result["message"])

    def test_stop_failure_does_not_install(self):
        controller, events = self.fake_controller(fail_stop=True)
        before = self.snapshot()
        self.assertEqual(self.run_update(controller=controller)["status"], "error")
        self.assertEqual(before, self.snapshot())

    def test_cancelled_session_does_not_install(self):
        controller = u.WatcherController(self.root, session="old-session", log=self.logs.append)
        (self.data / "updater.session").write_text("new-session")
        self.assertEqual(self.run_update(controller=controller)["status"], "cancelled")
        self.assertEqual((self.root / "backend/main.lua").read_text(), "old")

    @unittest.skipUnless(sys.platform.startswith("linux"), "uses Linux process inspection")
    def test_real_watcher_process_is_stopped_and_restarted(self):
        script = r"""
import os, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import plugin_updater as u
root = Path(__file__).resolve().parent.parent
u.register_watcher(root, sys.argv[1:])
d = u.user_data_dir()
(d / "watcher.pid").write_text(str(os.getpid()))
try:
    while True:
        stop = d / "watcher.stop"
        if stop.exists() and stop.read_text().strip() == str(os.getpid()):
            stop.unlink()
            break
        time.sleep(0.05)
finally:
    p = d / "watcher.pid"
    if p.exists() and p.read_text().strip() == str(os.getpid()):
        p.unlink()
"""
        shutil.copy2(PLUGIN / "watcher/plugin_updater.py", self.root / "watcher/plugin_updater.py")
        self.put("watcher/legacyachievements_watcher.py", script)
        self.make_release(extra={
            "watcher/legacyachievements_watcher.py": script + "\n# updated\n",
            "watcher/plugin_updater.py": (PLUGIN / "watcher/plugin_updater.py").read_bytes(),
        })
        old = subprocess.Popen([sys.executable, "-B", str(self.root / "watcher/legacyachievements_watcher.py"), "--no-toast"])
        self.processes.append(old)
        unrelated = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        self.processes.append(unrelated)
        deadline = time.monotonic() + 10
        while not (self.data / "watcher.pid").exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertTrue((self.data / "watcher.pid").exists())

        controller = u.WatcherController(self.root, log=self.logs.append, stop_timeout=10)
        spawned = []
        original_spawn = u.spawn_hidden

        def spawn(*args, **kwargs):
            p = original_spawn(*args, **kwargs)
            spawned.append(p)
            self.processes.append(p)
            return p

        with mock.patch.object(u, "spawn_hidden", side_effect=spawn):
            result = self.run_update(controller=controller)
        self.assertEqual(result["status"], "updated", (result, self.logs))
        self.assertIsNotNone(old.poll())
        self.assertEqual(len(spawned), 1)
        self.assertIsNone(spawned[0].poll())
        self.assertTrue(result["watcher_restarted"])
        self.assertIsNone(unrelated.poll())
        self.assertIn("--no-toast", Path(f"/proc/{spawned[0].pid}/cmdline").read_bytes().decode())


@unittest.skipUnless(shutil.which("lua5.1") or shutil.which("lua"), "Lua is not installed")
class LuaLifecycleTests(unittest.TestCase):
    def test_every_load_starts_independent_updater(self):
        with tempfile.TemporaryDirectory(prefix="la-lua-updater-") as tmp:
            base = Path(tmp)
            data = base / "data"
            data.mkdir()
            script = base / "test.lua"
            script.write_text(r"""
local root = arg[1]
package.preload["logger"] = function()
 return { info=function() end, warn=function() end }
end
local ready = 0
package.preload["millennium"] = function()
 return { version=function() return "test" end, ready=function() ready=ready+1 end }
end
package.preload["json"] = function() return require("cjson") end
package.preload["utils"] = function() return {} end
package.preload["fs"] = function()
 return { exists=function(p) local f=io.open(p,"rb"); if f then f:close(); return true end; return false end }
end
_G.MILLENNIUM_PLUGIN_SECRET_BACKEND_ABSOLUTE = root .. "/backend"
local commands = {}
local real_execute = os.execute
os.execute = function(cmd)
 if cmd:find("plugin_updater.py",1,true) or cmd:find("legacyachievements_watcher.py",1,true) then
   commands[#commands+1] = cmd
   return 0
 end
 return real_execute(cmd)
end
local mod = assert(loadfile(root .. "/backend/main.lua"))()
local dir = os.getenv("LEGACYACHIEVEMENTS_DATA_DIR")
local f = assert(io.open(dir .. "/config.json","wb"))
f:write('{"auto_start":false,"username":"tester","steam_id":"76561198000000000"}')
f:close()

local function count()
 local n=0
 for _,c in ipairs(commands) do if c:find("plugin_updater.py",1,true) then n=n+1 end end
 return n
end
mod.on_load()
assert(count()==1, "first load must check for updates even when watcher auto-start is disabled")
mod.on_load()
assert(count()==1, "duplicate load callback must not start another check")
mod.on_unload()
assert(io.open(dir .. "/updater.session","rb")==nil, "unload must cancel the session")
mod.on_load()
assert(count()==2, "next load must check again")

local json=require("cjson")
local saved=json.decode(save_settings(json.encode({auto_update=false})))
assert(saved.auto_update==false, "settings must save opt-out")
f=assert(io.open(dir .. "/config.json","rb"))
local cfg=json.decode(f:read("*a")); f:close()
assert(cfg.auto_update==false and cfg.auto_update_plugin==false)

f=assert(io.open(dir .. "/updater.applying","wb"))
f:write(json.encode({pid=1,time=os.time()})); f:close()
local blocked=json.decode(restart_watcher())
assert(blocked.ok==false and blocked.watcher_action=="update_in_progress")
os.remove(dir .. "/updater.applying")

f=assert(io.open(dir .. "/updater_state.json","wb"))
f:write(json.encode({status="updated",message="Restart Steam",restart_required=true})); f:close()
local settings=json.decode(get_settings())
assert(settings.update_restart_required==true and settings.update_message=="Restart Steam")
mod.on_unload()
print("lua lifecycle ok")
""")
            env = dict(os.environ, LEGACYACHIEVEMENTS_DATA_DIR=str(data), OS="Linux")
            env.pop("LEGACYACHIEVEMENTS_NO_AUTOSTART", None)
            lua = shutil.which("lua5.1") or shutil.which("lua")
            result = subprocess.run([lua, str(script), str(PLUGIN)], env=env, text=True,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=30)
            self.assertEqual(result.returncode, 0, result.stdout)
            self.assertIn("lua lifecycle ok", result.stdout)


if __name__ == "__main__":
    unittest.main()
