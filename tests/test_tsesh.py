import contextlib
import fcntl
import importlib.util
import io
import json
import os
from pathlib import Path
import pty
import select
import struct
import subprocess
import sys
import tempfile
import termios
import time
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("tsesh", ROOT / "scripts" / "tsesh.py")
tsesh = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tsesh)

TEST_ROOT = "/tmp/opencode"


class SessionFolderTests(unittest.TestCase):
    def test_language_projects_are_discovered(self):
        with tempfile.TemporaryDirectory() as temp:
            home = Path(temp)
            projects = [
                home / "rust" / "rust-project",
                home / "go" / "go-project",
                home / "typescript" / "ts-project",
            ]
            for project in projects:
                project.mkdir(parents=True)
            with patch.dict(os.environ, {"HOME": temp}), patch.object(
                tsesh, "CONFIG_PATH", str(ROOT / "scripts" / ".tsesh.folders")
            ):
                folders = tsesh.get_folders()
                discovered = tsesh.get_subfolders(folders)
            for project in projects:
                self.assertIn(str(project), discovered)


class TmuxTests(unittest.TestCase):
    def setUp(self):
        os.makedirs(TEST_ROOT, exist_ok=True)
        self._tmp = tempfile.TemporaryDirectory(dir=TEST_ROOT)
        self.root = Path(self._tmp.name)
        self.tmux_dir = self.root / "tmux-tmp"
        self.tmux_dir.mkdir()
        home = self.root / "home"
        home.mkdir()
        self.env = os.environ.copy()
        self.env.pop("TMUX", None)
        self.env.pop("TMUX_PANE", None)
        self.env["TMUX_TMPDIR"] = str(self.tmux_dir)
        self.env["HOME"] = str(home)
        self.env["TERM"] = "xterm-256color"

    def tearDown(self):
        subprocess.run(
            ["tmux", "kill-server"], env=self.env, capture_output=True, text=True
        )
        self._tmp.cleanup()

    def tmux(self, *args):
        return subprocess.run(
            ["tmux", *args], env=self.env, capture_output=True, text=True
        )

    def sessions(self):
        result = self.tmux(
            "list-sessions", "-F", "#{session_id}\t#{session_name}\t#{pane_current_path}"
        )
        if result.returncode != 0:
            return []
        return [
            tuple(line.split("\t", 2))
            for line in result.stdout.splitlines()
            if line
        ]

    def run_script_attached(self, folder):
        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 24, 80, 0, 0))
        proc = subprocess.Popen(
            [sys.executable, str(ROOT / "scripts" / "tsesh.py"), str(folder)],
            env=self.env,
            stdin=slave,
            stdout=slave,
            stderr=slave,
            close_fds=True,
        )
        os.close(slave)
        output = bytearray()
        attached = False
        try:
            deadline = time.time() + 5
            while time.time() < deadline:
                ready, _, _ = select.select([master], [], [], 0)
                if ready:
                    try:
                        chunk = os.read(master, 4096)
                        if chunk:
                            output.extend(chunk)
                    except OSError:
                        pass
                clients = self.tmux("list-clients", "-F", "#{client_session}")
                if clients.returncode == 0 and clients.stdout.strip():
                    attached = True
                    session_name = clients.stdout.strip().splitlines()[0]
                    self.tmux("detach-client", "-s", f"={session_name}")
                    break
                if proc.poll() is not None:
                    break
                time.sleep(0.05)
            end = time.time() + 5
            while time.time() < end:
                ready, _, _ = select.select([master], [], [], 0.05)
                if ready:
                    try:
                        chunk = os.read(master, 4096)
                        if chunk:
                            output.extend(chunk)
                    except OSError:
                        break
                if proc.poll() is not None:
                    break
            returncode = proc.wait(timeout=5)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            os.close(master)
        return returncode, output.decode(errors="replace"), attached

    def test_exact_target_does_not_switch_to_prefix_session(self):
        work = self.root / "work"
        app = work / "app"
        app2 = work / "app2"
        app.mkdir(parents=True)
        app2.mkdir()
        self.assertEqual(self.tmux("new-session", "-d", "-s", "app2", "-c", str(app2)).returncode, 0)

        returncode, output, attached = self.run_script_attached(app)

        self.assertEqual(returncode, 0, output)
        self.assertTrue(attached, output)
        by_path = {path: name for _, name, path in self.sessions()}
        self.assertEqual(by_path.get(str(app)), "app")
        self.assertEqual(by_path.get(str(app2)), "app2")

    def test_dot_and_colon_in_folder_name_can_be_reopened(self):
        folder = self.root / "my.project:dev"
        folder.mkdir()

        first_rc, first_out, first_attached = self.run_script_attached(folder)
        self.assertEqual(first_rc, 0, first_out)
        self.assertTrue(first_attached, first_out)
        first_sessions = self.sessions()
        self.assertEqual(len(first_sessions), 1)
        self.assertEqual(first_sessions[0][1], "my_project_dev")
        self.assertEqual(first_sessions[0][2], str(folder))

        second_rc, second_out, second_attached = self.run_script_attached(folder)
        self.assertEqual(second_rc, 0, second_out)
        self.assertTrue(second_attached, second_out)
        self.assertEqual(self.sessions(), first_sessions)

    def test_same_session_name_different_folders_stay_separate(self):
        folders = [
            self.root / "work" / "app",
            self.root / "play" / "app",
            self.root / "a-b",
            self.root / "a_b",
        ]
        for folder in folders:
            folder.mkdir(parents=True)

        for folder in folders:
            returncode, output, attached = self.run_script_attached(folder)
            self.assertEqual(returncode, 0, output)
            self.assertTrue(attached, output)

        sessions = self.sessions()
        self.assertEqual(len(sessions), len(folders))
        self.assertEqual(sorted(path for _, _, path in sessions), sorted(str(f) for f in folders))

        after_first_pass = {path: session_id for session_id, _, path in sessions}
        for folder in folders:
            returncode, output, attached = self.run_script_attached(folder)
            self.assertEqual(returncode, 0, output)
            self.assertTrue(attached, output)

        sessions = self.sessions()
        self.assertEqual(len(sessions), len(folders))
        self.assertEqual(
            {path: session_id for session_id, _, path in sessions},
            after_first_pass,
        )

    def test_session_is_reused_after_cd_and_keeps_its_old_name(self):
        folder = self.root / "my-app one"
        folder.mkdir()
        self.assertEqual(
            self.tmux("new-session", "-d", "-s", "my_app_one", "-c", str(folder)).returncode, 0
        )
        self.tmux("send-keys", "-t", "my_app_one", "cd /", "Enter")
        time.sleep(0.5)

        returncode, output, attached = self.run_script_attached(folder)

        self.assertEqual(returncode, 0, output)
        self.assertTrue(attached, output)
        self.assertEqual([name for _, name, _ in self.sessions()], ["my_app_one"])

    def test_tmux_failure_exits_nonzero_with_message(self):
        folder = self.root / "app"
        folder.mkdir()
        bindir = self.root / "bin"
        bindir.mkdir()
        fake_tmux = bindir / "tmux"
        fake_tmux.write_text(
            "#!/bin/sh\n"
            "case \"$1\" in\n"
            "  list-sessions)\n"
            "    echo 'error connecting to /tmp/fake/tmux.sock (No such file or directory)' >&2\n"
            "    exit 1\n"
            "    ;;\n"
            "  *)\n"
            "    echo \"tmux failure: $*\" >&2\n"
            "    exit 1\n"
            "    ;;\n"
            "esac\n"
        )
        fake_tmux.chmod(0o755)
        env = self.env.copy()
        env["PATH"] = f"{bindir}:{env.get('PATH', '')}"

        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "tsesh.py"), str(folder)],
            env=env,
            capture_output=True,
            text=True,
        )

        self.assertNotEqual(result.returncode, 0)
        self.assertIn("tmux failure", result.stderr)


class HerdrTests(unittest.TestCase):
    def setUp(self):
        os.makedirs(TEST_ROOT, exist_ok=True)
        self._tmp = tempfile.TemporaryDirectory(dir=TEST_ROOT)
        self.root = Path(self._tmp.name)
        self.bindir = self.root / "bin"
        self.bindir.mkdir()
        self.state_path = self.root / "state.json"
        self.log_path = self.root / "calls.log"
        self.fake = self.bindir / "herdr"
        self.fake.write_text(self.fake_herdr_script())
        self.fake.chmod(0o755)
        self.env = os.environ.copy()
        self.env["PATH"] = f"{self.bindir}:{self.env.get('PATH', '')}"
        self.env["FAKE_HERDR_STATE"] = str(self.state_path)
        self.env["FAKE_HERDR_LOG"] = str(self.log_path)
        self.env["HERDR_PANE_ID"] = "fake:p1"
        self.env.pop("HERDR_ENV", None)

    def tearDown(self):
        self._tmp.cleanup()

    def fake_herdr_script(self):
        return (
            f"#!{sys.executable}\n"
            "import json, os, sys\n"
            "args = sys.argv[1:]\n"
            "with open(os.environ['FAKE_HERDR_LOG'], 'a') as f:\n"
            "    f.write(json.dumps(args) + '\\n')\n"
            "state = json.load(open(os.environ['FAKE_HERDR_STATE']))\n"
            "if args[:1] == ['status']:\n"
            "    print('server:\\n  status: running')\n"
            "    sys.exit(0)\n"
            "if args[:2] == ['workspace', 'list']:\n"
            "    print(json.dumps({'id': 'cli:workspace:list', 'result': {'type': 'workspace_list', 'workspaces': state['workspaces']}}))\n"
            "    sys.exit(0)\n"
            "if args[:2] == ['pane', 'list']:\n"
            "    ws = args[args.index('--workspace') + 1] if '--workspace' in args else None\n"
            "    panes = state.get('panes', {}).get(ws, [])\n"
            "    print(json.dumps({'id': 'cli:pane:list', 'result': {'type': 'pane_list', 'panes': panes}}))\n"
            "    sys.exit(0)\n"
            "if args[:2] == ['workspace', 'focus']:\n"
            "    print(json.dumps({'id': 'cli:workspace:focus', 'result': {'type': 'ok'}}))\n"
            "    sys.exit(0)\n"
            "if args[:2] == ['workspace', 'create']:\n"
            "    if state.get('create_fail'):\n"
            "        print(json.dumps({'id': 'cli:workspace:create', 'error': {'code': 'boom', 'message': 'create failed deliberately'}}), file=sys.stderr)\n"
            "        sys.exit(1)\n"
            "    print(json.dumps({'id': 'cli:workspace:create', 'result': {'type': 'workspace_created'}}))\n"
            "    sys.exit(0)\n"
            "print(json.dumps({'id': 'cli:other', 'result': {'type': 'ok'}}))\n"
        )

    def write_state(self, state):
        self.state_path.write_text(json.dumps(state))

    def calls(self):
        if not self.log_path.exists():
            return []
        return [json.loads(line) for line in self.log_path.read_text().splitlines()]

    def make_workspace(self, workspace_id, label, number):
        return {
            "workspace_id": workspace_id,
            "number": number,
            "label": label,
            "focused": False,
            "pane_count": 1,
            "tab_count": 1,
            "active_tab_id": f"{workspace_id}:t1",
            "agent_status": "idle",
        }

    def make_pane(self, workspace_id, cwd):
        return {
            "pane_id": f"{workspace_id}:p1",
            "terminal_id": f"{workspace_id}:term1",
            "workspace_id": workspace_id,
            "tab_id": f"{workspace_id}:t1",
            "focused": False,
            "agent_status": "idle",
            "revision": 1,
            "cwd": str(cwd),
        }

    def test_workspace_matches_label_and_full_path(self):
        folders = {
            "work_app": self.root / "work" / "app",
            "play_app": self.root / "play" / "app",
            "dash": self.root / "app-one",
            "underscore": self.root / "app_one",
        }
        for folder in folders.values():
            folder.mkdir(parents=True)
        workspaces = [
            self.make_workspace("w1", "app", 1),
            self.make_workspace("w2", "app", 2),
            self.make_workspace("w3", "app_one", 3),
            self.make_workspace("w4", "app_one", 4),
        ]
        panes = {
            "w1": [self.make_pane("w1", folders["work_app"])],
            "w2": [self.make_pane("w2", folders["play_app"])],
            "w3": [self.make_pane("w3", folders["dash"])],
            "w4": [self.make_pane("w4", folders["underscore"])],
        }
        self.write_state({"workspaces": workspaces, "panes": panes})

        expected = [
            (folders["work_app"], "w1"),
            (folders["play_app"], "w2"),
            (folders["dash"], "w3"),
            (folders["underscore"], "w4"),
        ]
        for folder, workspace_id in expected:
            self.log_path.unlink(missing_ok=True)
            with patch.dict(os.environ, self.env, clear=True):
                tsesh.run_herdr_workspace(str(folder))
            calls = self.calls()
            self.assertIn(["workspace", "focus", workspace_id], calls)
            self.assertFalse(
                any(call[:2] == ["workspace", "create"] for call in calls)
            )

    def test_failed_workspace_create_exits_nonzero_with_message(self):
        folder = self.root / "app"
        folder.mkdir()
        self.write_state({"workspaces": [], "panes": {}, "create_fail": True})
        stderr = io.StringIO()
        with patch.dict(os.environ, self.env, clear=True), contextlib.redirect_stderr(stderr):
            with self.assertRaises(SystemExit) as raised:
                tsesh.run_herdr_workspace(str(folder))
        self.assertNotEqual(raised.exception.code, 0)
        self.assertIn("create failed deliberately", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
