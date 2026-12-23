import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest


ROOT = Path(__file__).resolve().parents[1]


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        temp_root = "/tmp/opencode" if Path("/tmp/opencode").is_dir() else None
        self.temp = tempfile.TemporaryDirectory(prefix="runtime-tests-", dir=temp_root)
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.home = self.base / "home"
        self.bin = self.base / "bin"
        self.tmp = self.base / "tmp"
        for directory in (self.home, self.bin, self.tmp):
            directory.mkdir()
        self.env = dict(
            os.environ,
            HOME=str(self.home),
            TMPDIR=str(self.tmp),
            XDG_DATA_HOME=str(self.home / ".local/share"),
            XDG_CONFIG_HOME=str(self.home / ".config"),
            XDG_STATE_HOME=str(self.home / ".local/state"),
            XDG_CACHE_HOME=str(self.home / ".cache"),
            XDG_RUNTIME_DIR=str(self.base / "run"),
            PATH=f"{self.bin}:/usr/local/bin:/usr/bin:/bin",
        )
        for name in ("BASH_ENV", "ENV", "ZDOTDIR", "WAYLAND_DISPLAY", "DISPLAY"):
            self.env.pop(name, None)
        (self.base / "run").mkdir(mode=0o700)

    def mock(self, name, body):
        path = self.bin / name
        path.write_text("#!/usr/bin/env bash\nset -euo pipefail\n" + body + "\n")
        path.chmod(0o755)
        return path

    def browser_env(self, profile):
        extension = self.base / "extension"
        extension.mkdir(exist_ok=True)
        (extension / "manifest.json").write_text("{}\n")
        env = dict(self.env, DISPLAY=":99")
        env["BROWSER_CONTROL_PROFILE"] = str(profile)
        env["BROWSER_CONTROL_EXTENSION"] = str(extension)
        env["BROWSER_CONTROL_LOG"] = str(self.base / "chrome.log")
        env["BROWSER_CONTROL_CHROME"] = str(self.bin / "fake-chrome")
        return env

    def fake_chrome(self, body):
        return self.mock("fake-chrome", body)

    def wait_for(self, marker, timeout=2.0):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if marker.exists():
                return True
            time.sleep(0.02)
        return marker.exists()

    def spawn_sleeper(self, arg):
        proc = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(30)", arg]
        )

        def stop():
            proc.kill()
            proc.wait()

        self.addCleanup(stop)
        return proc

    def test_browser_script_fails_when_chrome_exits_immediately(self):
        started = self.base / "started"
        self.fake_chrome(f'touch "{started}"\necho boom >&2\nexit 1')
        profile = self.base / "profile"
        env = self.browser_env(profile)
        result = subprocess.run(
            ["bash", str(ROOT / "scripts/browser-control-chromium.sh")],
            env=env,
            text=True,
            capture_output=True,
        )
        output = result.stdout + result.stderr
        self.assertTrue(self.wait_for(started), output)
        self.assertNotEqual(result.returncode, 0, output)
        self.assertNotIn("automation Chromium started", output)
        self.assertIn(env["BROWSER_CONTROL_LOG"], output)
        self.assertIn("exited", output.lower())

    def test_browser_script_matches_exact_profile_argument(self):
        launched = self.base / "launched"
        self.fake_chrome(f'touch "{launched}"\nexit 0')
        profile = self.base / "chromium"
        profile.mkdir()
        # A different profile whose path starts with ours, plus regex metacharacters.
        other_profile = self.base / "chromium-other+[x]"
        other_profile.mkdir()
        self.spawn_sleeper(f"--user-data-dir={other_profile}")
        env = self.browser_env(profile)
        result = subprocess.run(
            ["bash", str(ROOT / "scripts/browser-control-chromium.sh")],
            env=env,
            text=True,
            capture_output=True,
        )
        output = result.stdout + result.stderr
        self.assertTrue(self.wait_for(launched), output)
        self.assertNotIn("already running", output)

        # The exact argument still counts as running.
        if launched.exists():
            launched.unlink()
        self.spawn_sleeper(f"--user-data-dir={profile}")
        result = subprocess.run(
            ["bash", str(ROOT / "scripts/browser-control-chromium.sh")],
            env=env,
            text=True,
            capture_output=True,
        )
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        self.assertIn("already running", output)
        self.assertFalse(launched.exists(), output)

    def git_stub(self, clone_body):
        return self.mock(
            "git",
            'printf "%s\\n" "$*" >> "$GIT_LOG"\n'
            'if [[ ${1:-} == clone ]]; then\n'
            '  dest="${@: -1}"\n'
            + clone_body
            + '\nelse\n  exit 1\nfi',
        )

    def test_zsh_backs_up_incomplete_zinit_and_reclones(self):
        zinit_dir = self.home / ".local/share/zinit/zinit.git"
        zinit_dir.mkdir(parents=True)
        (zinit_dir / "old-marker").write_text("old\n")
        log = self.base / "git.log"
        zinit_log = self.base / "zinit.log"
        self.git_stub(
            'mkdir -p "$dest"\n'
            'cat > "$dest/zinit.zsh" <<\'EOF\'\n'
            'zinit() { printf "zinit %s\\n" "$*" >> "$ZINIT_LOG"; }\n'
            'EOF'
        )
        env = dict(self.env, GIT_LOG=str(log), ZINIT_LOG=str(zinit_log))
        result = subprocess.run(
            ["zsh", "-f", "-c", f'source "{ROOT / "zsh_config"}"'],
            env=env, text=True, capture_output=True,
        )
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        self.assertTrue((zinit_dir / "zinit.zsh").is_file(), output)
        backups = [p for p in zinit_dir.parent.iterdir() if p != zinit_dir]
        self.assertTrue(any((p / "old-marker").is_file() for p in backups), output)
        self.assertTrue(log.exists() and "clone" in log.read_text(), output)
        self.assertTrue(zinit_log.is_file(), output)

    def test_zsh_skips_plugins_when_clone_fails(self):
        zinit_dir = self.home / ".local/share/zinit/zinit.git"
        zinit_dir.mkdir(parents=True)
        (zinit_dir / "old-marker").write_text("old\n")
        log = self.base / "git.log"
        zinit_log = self.base / "zinit.log"
        self.git_stub('echo "fatal: network down" >&2; exit 1')
        env = dict(self.env, GIT_LOG=str(log), ZINIT_LOG=str(zinit_log))
        result = subprocess.run(
            ["zsh", "-f", "-c", f'source "{ROOT / "zsh_config"}"'],
            env=env, text=True, capture_output=True,
        )
        output = result.stdout + result.stderr
        self.assertTrue(log.exists() and "clone" in log.read_text(), output)
        self.assertIn("failed", output.lower(), output)
        self.assertNotIn("command not found: zinit", output)
        self.assertFalse(zinit_log.exists(), output)
        backups = [p for p in zinit_dir.parent.iterdir() if p != zinit_dir]
        self.assertTrue(any((p / "old-marker").is_file() for p in backups), output)

    def nvim_env(self):
        config_home = Path(self.env["XDG_CONFIG_HOME"])
        shutil.copytree(ROOT / ".config/nvim", config_home / "nvim")
        env = dict(self.env)
        env["NVIM_APPNAME"] = "nvim"
        return env

    def test_nvim_backs_up_incomplete_lazy_and_reclones(self):
        lazy_dir = self.home / ".local/share/nvim/lazy/lazy.nvim"
        lazy_dir.mkdir(parents=True)
        (lazy_dir / "old-marker").write_text("old\n")
        log = self.base / "git.log"
        self.git_stub(
            'mkdir -p "$dest/lua/lazy"\n'
            'printf "return { setup = function() end }\\n" > "$dest/lua/lazy/init.lua"'
        )
        env = self.nvim_env()
        env["GIT_LOG"] = str(log)
        result = subprocess.run(
            ["nvim", "--headless", "+qa"],
            env=env, text=True, capture_output=True,
        )
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        self.assertTrue((lazy_dir / "lua/lazy/init.lua").is_file(), output)
        backups = [p for p in lazy_dir.parent.iterdir() if p != lazy_dir]
        self.assertTrue(any((p / "old-marker").is_file() for p in backups), output)
        self.assertTrue(log.exists() and "clone" in log.read_text(), output)

    def test_nvim_reports_clone_failure_and_skips_lazy(self):
        lazy_dir = self.home / ".local/share/nvim/lazy/lazy.nvim"
        lazy_dir.mkdir(parents=True)
        (lazy_dir / "old-marker").write_text("old\n")
        log = self.base / "git.log"
        self.git_stub('echo "fatal: network down" >&2; exit 1')
        env = self.nvim_env()
        env["GIT_LOG"] = str(log)
        result = subprocess.run(
            ["nvim", "--headless", "+qa"],
            env=env, text=True, capture_output=True,
        )
        output = result.stdout + result.stderr
        self.assertTrue(log.exists() and "clone" in log.read_text(), output)
        self.assertEqual(result.returncode, 0, output)
        self.assertIn("lazy.nvim", output.lower(), output)
        self.assertIn("failed", output.lower(), output)
        backups = [p for p in lazy_dir.parent.iterdir() if p != lazy_dir]
        self.assertTrue(any((p / "old-marker").is_file() for p in backups), output)


if __name__ == "__main__":
    unittest.main()
