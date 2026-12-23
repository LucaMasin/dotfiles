import json
import os
from pathlib import Path
import pwd
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]


def id_user():
    return pwd.getpwuid(os.getuid()).pw_name


class DotTests(unittest.TestCase):
    def setUp(self):
        temp_root = "/tmp/opencode" if Path("/tmp/opencode").is_dir() else None
        self.temp = tempfile.TemporaryDirectory(prefix="dot-tests-", dir=temp_root)
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.repo = self.base / "repo with spaces"
        self.home = self.base / "home"
        self.bin = self.base / "bin"
        self.tmp = self.base / "tmp"
        for directory in (self.repo, self.home, self.bin, self.tmp):
            directory.mkdir()
        for name in ("dot", "auto_install.sh", "dotfiles-manifest.conf", "shell_config"):
            shutil.copy2(ROOT / name, self.repo / name)
        for name in ("scripts/dotfiles.sh", "scripts/cleanup.sh", "setup_scripts/setup.sh", "setup_scripts/update.sh", "setup_scripts/upgrade.sh", "setup_scripts/opencode_web.sh"):
            target = self.repo / name
            target.parent.mkdir(exist_ok=True)
            shutil.copy2(ROOT / name, target)
        for line in (self.repo / "dotfiles-manifest.conf").read_text().splitlines():
            if not line or line.startswith("#"):
                continue
            for source in line.split("|")[2].split(","):
                target = self.repo / source
                if not target.exists():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text("fixture\n")
        self.env = dict(os.environ, HOME=str(self.home), TMPDIR=str(self.tmp),
                        XDG_STATE_HOME=str(self.home / ".local/state"),
                        PATH=f"{self.bin}:/usr/bin:/bin")
        for name in ("BASH_ENV", "ENV", "EDITOR"):
            self.env.pop(name, None)
        self.mock("npm", 'if [[ "$*" == "config get prefix" ]]; then printf "/usr\\n"; else printf "%s\\n" "$*" >> "$HOME/.npmrc"; fi')
        self.mock("git", 'printf "%s\\n" "$*" >> "$HOME/git-calls"')
        self.mock("sudo", 'printf "%s\\n" "$*" >> "$HOME/sudo-calls"; exit 97')
        self.mock("omarchy", 'printf "%s\\n" "$*" >> "$HOME/omarchy-calls"; exit 97')
        self.mock("chsh", 'printf "%s\\n" "$*" >> "$HOME/chsh-calls"')
        self.mock("getent", 'printf "testuser:x:1000:1000::/home/testuser:/bin/bash\\n"')

    def mock(self, name, body):
        path = self.bin / name
        path.write_text("#!/usr/bin/env bash\nset -euo pipefail\n" + body + "\n")
        path.chmod(0o755)
        return path

    def run_dot_result(self, *args, executable=None):
        return subprocess.run([str(executable or self.repo / "dot"), *args],
                              env=self.env, cwd=self.base, text=True, capture_output=True)

    def run_dot(self, *args, success=True, executable=None):
        result = self.run_dot_result(*args, executable=executable)
        if success:
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def snapshot(self, directory):
        result = {}
        for path in sorted(directory.rglob("*")):
            if path.is_symlink():
                result[str(path.relative_to(directory))] = ("link", os.readlink(path))
            elif path.is_file():
                info = path.stat()
                result[str(path.relative_to(directory))] = (path.read_bytes(), info.st_mode, info.st_mtime_ns, info.st_ino)
            else:
                result[str(path.relative_to(directory))] = "directory"
        return result

    def source_block(self):
        return ("# >>> dotfiles managed: zsh\n"
                f'[[ -f "{self.repo}/zsh_config" ]] && source "{self.repo}/zsh_config"\n'
                f'[[ -f "{self.repo}/shell_config" ]] && source "{self.repo}/shell_config"\n'
                "# <<< dotfiles managed: zsh\n")

    def test_help_and_unknown_command(self):
        self.assertIn("Usage: dot <command>", self.run_dot())
        self.assertIn("unknown command: stow", self.run_dot("stow", success=False))

    def test_shell_config_keeps_local_bins_first_without_duplicates(self):
        expected = [f"{self.home}/{name}" for name in (".npm-global/bin", ".local/bin", ".bun/bin")]
        npm, local, bun = expected
        inherited = f"/usr/bin:{local}/:{local}/:{bun}:{bun}:/bin:{npm}/:{local}"
        script = 'PATH=$1; for _ in 1 2 3; do . "$2"; printf "%s\\n" "$PATH"; done'
        for shell in (["bash", "--norc", "--noprofile"], ["zsh", "-f"]):
            if not shutil.which(shell[0]):
                continue
            with self.subTest(shell=shell[0]):
                result = subprocess.run(
                    [shutil.which(shell[0]), *shell[1:], "-c", script, shell[0],
                     inherited, str(self.repo / "shell_config")],
                    env=self.env, text=True, capture_output=True)
                self.assertEqual(result.stdout.splitlines(),
                                 [":".join([*expected, "/usr/bin", "/bin"])] * 3, result.stderr)

    def test_apply_creates_link_and_no_git_pull(self):
        self.run_dot("apply", "nvim")
        self.assertEqual(os.readlink(self.home / ".config/nvim"), str(self.repo / ".config/nvim"))
        self.assertFalse((self.home / "git-calls").exists())
        before = self.snapshot(self.home)
        self.assertIn("already linked", self.run_dot("apply", "nvim"))
        self.assertEqual(self.snapshot(self.home), before)

    def test_source_block_preserves_content_mode_and_is_idempotent(self):
        rc = self.home / ".zshrc"
        rc.write_text("export CUSTOM=yes\n")
        rc.chmod(0o640)
        self.run_dot("apply", "zsh")
        self.assertEqual(rc.read_text(), "export CUSTOM=yes\n\n" + self.source_block())
        self.assertEqual(rc.stat().st_mode & 0o777, 0o640)
        backups = list((self.home / ".local/state/dotfiles-backup").glob("*/.zshrc"))
        self.assertEqual([p.read_text() for p in backups], ["export CUSTOM=yes\n"])
        before = self.snapshot(self.home)
        self.assertIn("already configured", self.run_dot("apply", "zsh"))
        self.assertEqual(self.snapshot(self.home), before)

    def test_source_block_updates_in_place(self):
        rc = self.home / ".zshrc"
        rc.write_text("before\n# >>> dotfiles managed: zsh\nold\n# <<< dotfiles managed: zsh\nafter\n")
        self.run_dot("apply", "zsh")
        self.assertEqual(rc.read_text(), "before\n" + self.source_block() + "after\n")

    def test_malformed_blocks_are_rejected_before_any_changes(self):
        for content in ("before\n# >>> dotfiles managed: zsh\nkeep me\n",
                        "# <<< dotfiles managed: zsh\nkeep me\n",
                        self.source_block() + self.source_block()):
            with self.subTest(content=content):
                (self.home / ".zshrc").write_text(content)
                before = self.snapshot(self.home)
                self.run_dot("apply", "nvim", "zsh", success=False)
                self.assertEqual(self.snapshot(self.home), before)

    def test_rc_symlink_is_not_replaced(self):
        original = self.home / "personal-rc"
        original.write_text("personal\n")
        (self.home / ".zshrc").symlink_to(original)
        before = self.snapshot(self.home)
        self.assertIn("is a symlink", self.run_dot("apply", "zsh", success=False))
        self.assertEqual(self.snapshot(self.home), before)

    def test_invalid_selection_is_rejected_before_changes(self):
        for args in (("apply", "nvim", "nonexistent"), ("apply", "all", "nvim"),
                     ("apply", "--unknown"), ("apply", "i3"),
                     ("list", "unexpected"), ("list", "--dry-run"),
                     ("update", "--configs", "nvim", "tmux"),
                     ("update", "nvim", "--configs", "tmux"),
                     ("update", "--configs", "nvim", "--configs", "tmux")):
            with self.subTest(args=args):
                before = self.snapshot(self.home)
                self.run_dot(*args, success=False)
                self.assertEqual(self.snapshot(self.home), before)

    def test_disabled_config_requires_explicit_opt_in(self):
        self.run_dot("apply", "i3", "--force-disabled")
        self.assertEqual(os.readlink(self.home / ".config/i3"), str(self.repo / ".config/i3"))

    def test_backups_do_not_collide_when_timestamp_is_identical(self):
        self.mock("date", "printf '20261010-120000\\n'")
        target = self.home / ".config/nvim"
        target.parent.mkdir()
        target.write_text("first\n")
        self.run_dot("apply", "nvim")
        target.unlink()
        target.write_text("second\n")
        self.run_dot("apply", "nvim")
        backups = list((self.home / ".local/state/dotfiles-backup").glob("*/.config/nvim"))
        self.assertEqual(sorted(p.read_text() for p in backups), ["first\n", "second\n"])

    def test_directory_and_broken_symlink_backups_share_one_run(self):
        target = self.home / ".config/nvim"
        target.mkdir(parents=True)
        (target / "personal.lua").write_text("personal settings\n")
        (self.home / ".config/herdr").symlink_to("/missing/personal-herdr")
        self.run_dot("apply", "nvim", "herdr")
        runs = list((self.home / ".local/state/dotfiles-backup").iterdir())
        self.assertEqual(len(runs), 1)
        self.assertEqual((runs[0] / ".config/nvim/personal.lua").read_text(), "personal settings\n")
        self.assertEqual(os.readlink(runs[0] / ".config/herdr"), "/missing/personal-herdr")
        self.assertEqual(os.readlink(target), str(self.repo / ".config/nvim"))

    def test_duplicate_selection_is_applied_once(self):
        output = self.run_dot("apply", "zsh", "zsh")
        self.assertEqual(output.count("Updated "), 1)
        self.assertEqual((self.home / ".zshrc").read_text(), self.source_block())

    def test_apply_and_update_dry_runs_have_no_writes(self):
        before = self.snapshot(self.home)
        for command in ("apply", "update"):
            output = self.run_dot(command, "--dry-run")
            self.assertIn("write managed source block", output)
            self.assertNotIn("Linking wezterm", output)
            self.assertEqual(self.snapshot(self.home), before)
            self.assertEqual(self.snapshot(self.tmp), {})
        self.assertIn("Linking wezterm", self.run_dot("apply", "all", "--dry-run"))

    def test_init_dry_runs_all_platforms_without_writes(self):
        before = self.snapshot(self.home)
        for platform in ("ubuntu", "omarchy", "raspberrypi"):
            with self.subTest(platform=platform):
                output = self.run_dot("init", "--platform", platform, "--dry-run")
                self.assertIn("configure a user-owned npm prefix", output)
                self.assertIn("npm install -g @opencode/cli", output)
                self.assertIn("npm install -g @earendil-works/pi-coding-agent --ignore-scripts", output)
                self.assertIn("npm install -g @anthropic-ai/claude-code", output)
                self.assertIn("npm install -g @openai/codex", output)
                self.assertIn("Linking nvim", output)
                self.assertIn("dry-run: link", output)
                self.assertEqual(self.snapshot(self.home), before)
                self.assertEqual(self.snapshot(self.tmp), {})

    def test_init_installs_go_with_platform_package_manager(self):
        for platform, prefix, package in (
            ("ubuntu", "dry-run: sudo apt install -y ", "golang-go"),
            ("raspberrypi", "dry-run: sudo apt install -y ", "golang-go"),
            ("omarchy", "dry-run: omarchy pkg add ", "go"),
        ):
            with self.subTest(platform=platform):
                output = self.run_dot("init", "--platform", platform, "--dry-run")
                package_line = next(line for line in output.splitlines() if line.startswith(prefix) and package in line.split())
                self.assertIn(package, package_line.split())
                skipped = self.run_dot("init", "--platform", platform, "--skip-packages", "--dry-run")
                self.assertNotIn(prefix, skipped)

    def test_raspberrypi_init_configures_systemd_resolved_only_there(self):
        # Force the "stub not linked yet" branch so the preview is deterministic
        # on machines that already ran setup.
        self.mock("readlink", '''
if [[ ${*: -1} == /etc/resolv.conf ]]; then
  printf '/run/systemd/resolve/resolv.conf\\n'
else
  exec /usr/bin/readlink "$@"
fi
''')
        for platform in ("ubuntu", "omarchy", "raspberrypi"):
            with self.subTest(platform=platform):
                output = self.run_dot("init", "--platform", platform, "--dry-run")
                if platform == "raspberrypi":
                    self.assertIn("systemd-resolved", output)
                    self.assertIn("enable --now systemd-resolved", output)
                    self.assertIn("ln -sf /run/systemd/resolve/stub-resolv.conf /etc/resolv.conf", output)
                else:
                    self.assertNotIn("systemd-resolved", output)

    def test_raspberrypi_default_init_previews_obsidian_configs_and_appimage(self):
        output = self.run_dot("init", "--platform", "raspberrypi", "--dry-run")
        for config in ("obsidian-bin", "obsidian-desktop", "obsidian-icon"):
            self.assertIn(f"Linking {config}", output)
        self.assertIn("Obsidian-1.14.4-arm64.AppImage", output)
        self.assertIn("github.com/obsidianmd/obsidian-releases", output)
        narrow = self.run_dot("init", "--platform", "raspberrypi", "--dry-run", "--configs", "zsh")
        self.assertNotIn("Linking obsidian", narrow)
        for platform in ("ubuntu", "omarchy"):
            self.assertNotIn("Linking obsidian", self.run_dot("init", "--platform", platform, "--dry-run"))

    def test_raspberrypi_init_links_and_enables_cleanup_timer(self):
        output = self.run_dot("init", "--platform", "raspberrypi", "--dry-run")
        for config in ("cleanup-service", "cleanup-timer"):
            self.assertIn(f"Linking {config}", output)
        self.assertIn("systemctl --user enable --now dotfiles-cleanup.timer", output)

        narrow = self.run_dot("init", "--platform", "raspberrypi", "--dry-run", "--configs", "zsh")
        self.assertIn("Linking cleanup-timer", narrow)
        self.assertNotIn("Linking obsidian", narrow)

        for platform in ("ubuntu", "omarchy"):
            other = self.run_dot("init", "--platform", platform, "--dry-run")
            self.assertNotIn("cleanup-timer", other)
            self.assertNotIn("dotfiles-cleanup", other)

    def test_cleanup_units_are_weekly_and_persistent(self):
        units = ROOT / ".config/systemd/user"
        timer = (units / "dotfiles-cleanup.timer").read_text()
        service = (units / "dotfiles-cleanup.service").read_text()
        self.assertIn("OnCalendar=Sun *-*-* 04:00:00", timer)
        self.assertIn("Persistent=true", timer)
        self.assertIn("RandomizedDelaySec=1h", timer)
        self.assertIn("ExecStart=%h/.local/bin/dot cleanup", service)

    def test_obsidian_appimage_installer_downloads_pinned_arm64_asset(self):
        self.mock("curl", '''
out=""
while (($#)); do
  if [[ $1 == -o ]]; then
    out=$2
    shift 2
    continue
  fi
  shift
done
printf '#!/bin/sh\\necho obsidian\\n' > "$out"
printf '%s\\n' "$out" >> "$HOME/curl-calls"
''')
        script = (f"source '{self.repo}/setup_scripts/setup.sh'\n"
                  "install_obsidian_appimage\n"
                  "install_obsidian_appimage\n")
        result = subprocess.run(["bash", "-c", script], env=self.env, cwd=self.base,
                                text=True, capture_output=True)
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        target = self.home / "Applications/Obsidian-1.14.4-arm64.AppImage"
        self.assertTrue(target.is_file())
        self.assertTrue(os.access(target, os.X_OK))
        self.assertTrue(target.read_text().startswith("#!/bin/sh"))
        # The second call is a no-op, so curl only ran once.
        self.assertEqual((self.home / "curl-calls").read_text().splitlines(), [str(target)])
        self.assertEqual(output.count("already installed"), 1)

    def test_obsidian_pinned_version_matches_launcher_wrapper(self):
        setup_lines = (ROOT / "setup_scripts/setup.sh").read_text().splitlines()
        version = [line.split('"')[1] for line in setup_lines if line.startswith('OBSIDIAN_VERSION=')][0]
        self.assertIn(f'Obsidian-{version}-arm64.AppImage', (ROOT / ".local/bin/obsidian").read_text())

    def test_setup_default_configs_mirror_dotfiles_defaults(self):
        dotfiles_line = [line for line in (ROOT / "scripts/dotfiles.sh").read_text().splitlines()
                         if line.startswith("DEFAULT_CONFIGS=")][0]
        setup_line = [line for line in (ROOT / "setup_scripts/setup.sh").read_text().splitlines()
                      if line.startswith("DEFAULT_SETUP_CONFIGS=")][0]
        self.assertEqual(dotfiles_line.split("=", 1)[1], setup_line.split("=", 1)[1])

    def test_omarchy_machine_settings_are_unchanged_by_preview_and_update(self):
        settings = {
            ".config/uwsm/env": "export CUSTOM=yes\n",
            ".config/ghostty/config": "font-size = 14\n",
            ".config/hypr/monitors.lua": "local omarchy_monitor_scale = 2\n",
            ".config/hypr/looknfeel.lua": 'layout = "dwindle"\n',
        }
        for name, content in settings.items():
            target = self.home / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content)
        self.mock("hyprctl", 'printf "reload\\n" > "$HOME/hypr-reload"')
        before = self.snapshot(self.home)
        self.run_dot("init", "--platform", "omarchy", "--skip-packages", "--dry-run")
        self.assertEqual(self.snapshot(self.home), before)
        self.run_dot("update", "nvim")
        for name, content in settings.items():
            self.assertEqual((self.home / name).read_text(), content)
        self.assertFalse((self.home / "hypr-reload").exists())
        self.assertFalse((self.home / ".config/xdg-terminals.list").exists())

    def test_i3_retains_defaults_and_all_works(self):
        for selection in ((), ("--configs", "all")):
            output = self.run_dot("init", "--platform", "ubuntu", "--desktop", "i3",
                                  "--skip-packages", "--dry-run", *selection)
            self.assertIn("Linking nvim", output)
            self.assertIn("Linking i3", output)
            self.assertEqual(self.snapshot(self.home), {})

    def test_init_preflight_rejects_bad_configs_and_desktop(self):
        for args in (("--configs", "nvim,unknown"), ("--configs", "nvim,"),
                     ("--configs", ""), ("--desktop", "invalid")):
            with self.subTest(args=args):
                self.run_dot("init", "--platform", "ubuntu", *args, success=False)
                self.assertEqual(self.snapshot(self.home), {})
        self.run_dot("init", "--platform", "omarchy", "--desktop", "i3", success=False)
        self.assertEqual(self.snapshot(self.home), {})

    def test_update_pulls_then_applies_without_desktop_changes(self):
        self.run_dot("update", "--configs", "nvim")
        self.assertEqual((self.home / "git-calls").read_text(), f"-C {self.repo} pull --ff-only\n")
        self.assertEqual(os.readlink(self.home / ".config/nvim"), str(self.repo / ".config/nvim"))
        self.assertFalse((self.home / ".config/xdg-terminals.list").exists())

    def test_failed_pull_does_not_apply_configs(self):
        self.mock("git", "printf 'diverged\\n' >&2; exit 1")
        self.assertIn("diverged", self.run_dot("update", "nvim", success=False))
        self.assertEqual(self.snapshot(self.home), {})

    def test_legacy_update_delegates_and_skip_pull_works(self):
        self.run_dot("nvim", "--skip-pull", executable=self.repo / "setup_scripts/update.sh")
        self.assertEqual(os.readlink(self.home / ".config/nvim"), str(self.repo / ".config/nvim"))
        self.assertFalse((self.home / "git-calls").exists())

    def test_upgrade_defaults_skip_neovim_and_missing_tools(self):
        for name in ("bash", "dirname", "readlink"):
            (self.bin / name).symlink_to(shutil.which(name))
        self.env["PATH"] = str(self.bin)
        output = self.run_dot("upgrade", "--dry-run")
        self.assertIn("opencode: not installed, skipping", output)
        self.assertNotIn("Neovim", output)
        output = self.run_dot("upgrade", "--dry-run", "--with", "neovim")
        self.assertIn("neovim: not installed, skipping", output)
        self.assertIn("unknown tool", self.run_dot("upgrade", "bogus", success=False))

    def test_upgrade_user_installed_tool_only(self):
        local = self.home / ".local/bin"
        local.mkdir(parents=True)
        for name in ("opencode", "nvim", "codex"):
            (local / name).write_text("#!/usr/bin/env bash\n")
            (local / name).chmod(0o755)
        self.env["PATH"] = f"{local}:{self.env['PATH']}"
        self.mock("npm", 'printf "%s/.npm-global\\n" "$HOME"')
        output = self.run_dot("upgrade", "--dry-run")
        self.assertIn("npm install -g @opencode/cli@latest --allow-scripts=@opencode/cli", output)
        self.assertIn("npm install -g @openai/codex@latest", output)
        self.assertIn("npm install -g npm@latest", output)
        self.assertNotIn("Neovim", output)
        self.assertIn("Building the latest stable Neovim", self.run_dot("upgrade", "--dry-run", "neovim"))
        self.assertFalse((self.home / "sudo-calls").exists())

    def test_upgrade_apt_is_opt_in_and_dry_run_safe(self):
        self.assertNotIn("apt", self.run_dot("upgrade", "--dry-run", "uv"))
        output = self.run_dot("upgrade", "--dry-run", "apt")
        self.assertTrue("sudo apt upgrade" in output or "not an apt platform" in output or "skipping" in output)
        self.assertFalse((self.home / "sudo-calls").exists())
        output = self.run_dot("upgrade", "--dry-run", "uv", "--with", "apt")
        self.assertLess(output.index("apt"), output.index("uv"))

    def test_upgrade_npm_tools_skip_system_prefix(self):
        local = self.home / ".local/bin"
        local.mkdir(parents=True)
        for name in ("opencode", "pnpm", "codex"):
            (local / name).write_text("#!/usr/bin/env bash\n")
            (local / name).chmod(0o755)
        self.env["PATH"] = f"{local}:{self.env['PATH']}"
        self.mock("npm", 'printf "/usr\\n"')
        output = self.run_dot("upgrade", "--dry-run", "npm", "pnpm", "opencode", "codex")
        self.assertEqual(output.count("npm global prefix is outside $HOME, skipping"), 4)
        self.assertNotIn("npm install -g", output)

    def test_upgrade_pnpm_uses_npm_or_corepack(self):
        local = self.home / ".npm-global/bin"
        local.mkdir(parents=True)
        (local / "pnpm").write_text("#!/usr/bin/env bash\n")
        (local / "pnpm").chmod(0o755)
        self.env["PATH"] = f"{local}:{self.env['PATH']}"
        self.mock("npm", 'printf "%s/.npm-global\\n" "$HOME"')
        self.assertIn("npm install -g pnpm@latest", self.run_dot("upgrade", "--dry-run", "pnpm"))
        cp = self.home / "corepack/dist"
        cp.mkdir(parents=True)
        (cp / "pnpm.js").write_text("")
        (local / "pnpm").unlink()
        (local / "pnpm").symlink_to(cp / "pnpm.js")
        (cp / "pnpm.js").chmod(0o755)
        self.assertIn("corepack install -g pnpm@latest", self.run_dot("upgrade", "--dry-run", "pnpm"))

    def test_browser_control_upgrade_finds_pnpm_in_custom_npm_prefix(self):
        for name in ("bash", "dirname", "readlink", "mkdir"):
            (self.bin / name).symlink_to(shutil.which(name))
        self.env["PATH"] = str(self.bin)
        (self.home / "repos/browser-control/.git").mkdir(parents=True)
        tools = self.home / "tools"
        tools.mkdir()
        shutil.move(self.mock("browser-control", "exit 0"), tools / "browser-control")
        self.env["PATH"] = f"{tools}:{self.env['PATH']}"
        self.mock("bun", "exit 0")
        self.mock("npm", '''
if [[ "$*" == "config get prefix" ]]; then
  printf '%s/.local\\n' "$HOME"
elif [[ "$*" == "install -g pnpm" ]]; then
  mkdir -p "$HOME/.local/bin"
  printf '#!/usr/bin/env bash\\nprintf "pnpm %%s\\\\n" "$*" >> "$HOME/build-calls"\\n' > "$HOME/.local/bin/pnpm"
  chmod +x "$HOME/.local/bin/pnpm"
else
  exit 1
fi''')
        (self.bin / "chmod").symlink_to(shutil.which("chmod"))
        self.run_dot("upgrade", "browser-control")
        self.assertEqual((self.home / "build-calls").read_text().splitlines(), [
            "pnpm install", "pnpm build",
        ])

    def test_link_symlink_resolution_and_unlink(self):
        self.run_dot("link")
        link = self.home / ".local/bin/dot"
        self.assertEqual(os.readlink(link), str(self.repo / "dot"))
        self.run_dot("apply", "nvim", executable=link)
        self.assertEqual(os.readlink(self.home / ".config/nvim"), str(self.repo / ".config/nvim"))
        self.run_dot("unlink", "--dry-run")
        self.assertTrue(link.is_symlink())
        self.run_dot("unlink")
        self.assertFalse(link.is_symlink())
        self.assertTrue((self.home / ".config/nvim").is_symlink())

    def test_foreign_command_is_never_overwritten(self):
        link = self.home / ".local/bin/dot"
        link.parent.mkdir(parents=True)
        link.write_text("foreign command\n")
        before = self.snapshot(self.home)
        for args in (("link",), ("unlink",), ("init", "--platform", "ubuntu")):
            self.run_dot(*args, success=False)
            self.assertEqual(self.snapshot(self.home), before)

    def test_doctor_reports_healthy_and_broken_configuration(self):
        (self.home / ".config/tmux/plugins/tpm/.git").mkdir(parents=True)
        tpm = self.home / ".config/tmux/plugins/tpm/bin/install_plugins"
        tpm.parent.mkdir(parents=True)
        tpm.write_text("#!/bin/bash\nexit 0\n")
        tpm.chmod(0o755)
        for tool in ("zsh", "nvim", "tmux", "herdr", "node", "gh", "fzf", "rg", "btop",
                     "zoxide", "starship", "yazi", "tokei", "uv", "opencode", "pi", "claude", "codex", "tailscale", "browser-control"):
            self.mock(tool, "exit 0")
        self.run_dot("apply")
        self.run_dot("link")
        self.env["PATH"] = f"{self.home}/.local/bin:{self.env['PATH']}"
        before = self.snapshot(self.home)
        self.assertIn("ok: dot resolves to this repo", self.run_dot("doctor"))
        self.assertEqual(self.snapshot(self.home), before)
        (self.home / ".config/nvim").unlink()
        self.assertIn("Repair: dot apply nvim", self.run_dot("doctor", success=False))

    def test_edit_passes_editor_arguments_and_repo_path(self):
        self.mock("editor", 'printf "%s\\n" "$@" > "$HOME/editor-args"')
        self.env["EDITOR"] = "editor --wait"
        self.run_dot("edit")
        self.assertEqual((self.home / "editor-args").read_text(), f"--wait\n{self.repo}\n")

    def test_cleanup_dry_run_prints_commands_without_running_them(self):
        for tool in ("uv", "go", "npm", "pnpm", "pip"):
            self.mock(tool, 'printf "%s\\n" "$*" >> "$HOME/cleanup-calls"')
        output = self.run_dot("cleanup", "--dry-run")
        for command in ("uv cache prune", "go clean -cache", "npm cache clean --force",
                        "pnpm store prune", "pip cache purge", "sudo -n apt-get clean"):
            self.assertIn(f"dry-run: {command}", output)
        self.assertFalse((self.home / "cleanup-calls").exists())
        self.assertEqual(self.snapshot(self.home), {})

    def test_cleanup_prunes_caches_and_apt_when_sudo_is_passwordless(self):
        for tool in ("uv", "go", "npm", "pnpm", "pip"):
            self.mock(tool, 'printf "%s\\n" "$*" >> "$HOME/cleanup-calls"')
        self.mock("sudo", 'printf "%s\\n" "$*" >> "$HOME/cleanup-calls"')
        output = self.run_dot("cleanup")
        self.assertIn("Cleanup complete", output)
        self.assertEqual((self.home / "cleanup-calls").read_text().splitlines(), [
            "cache prune",
            "clean -cache",
            "cache clean --force",
            "store prune",
            "cache purge",
            "-n true",
            "-n apt-get clean",
        ])

    def test_cleanup_skips_apt_without_passwordless_sudo(self):
        for tool in ("uv", "go", "npm", "pnpm", "pip"):
            self.mock(tool, 'printf "%s\\n" "$*" >> "$HOME/cleanup-calls"')
        self.mock("sudo", "exit 1")
        output = self.run_dot("cleanup")
        self.assertIn("passwordless sudo unavailable; skipping", output)
        self.assertNotIn("-n apt-get clean", (self.home / "cleanup-calls").read_text())

    def test_bash_completion_returns_config_names(self):
        self.run_dot("link")
        self.env["PATH"] = f"{self.home}/.local/bin:{self.env['PATH']}"
        script = ('source <(dot completions bash)\n'
                  'COMP_WORDS=(dot apply nv); COMP_CWORD=2\n'
                  '_dot_complete\nprintf "%s\\n" "${COMPREPLY[@]}"\n')
        result = subprocess.run(["bash", "-c", script], env=self.env, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "nvim\n")

    def test_bootstrap_dry_run_and_invalid_flags(self):
        output = self.run_dot("--platform", "ubuntu", "--configs", "nvim", "--dry-run",
                              executable=self.repo / "auto_install.sh")
        self.assertIn("--configs nvim --dry-run", output)
        self.assertEqual(self.snapshot(self.home), {})
        self.run_dot("--unknown", executable=self.repo / "auto_install.sh", success=False)
        self.assertEqual(self.snapshot(self.home), {})

    @unittest.skipUnless(shutil.which("zsh"), "zsh is not installed")
    def test_zsh_completion_returns_config_names(self):
        self.run_dot("link")
        self.env["PATH"] = f"{self.home}/.local/bin:{self.env['PATH']}"
        script = ('autoload -Uz compinit; compinit -D\n'
                  'eval "$(dot completions zsh)"\n'
                  'compadd() { printf "%s\\n" "$@"; }\n'
                  'words=(dot apply nv); CURRENT=3\n'
                  '_dot_complete\n')
        result = subprocess.run(["zsh", "-f", "-c", script], env=self.env, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("nvim", result.stdout.splitlines())

    def test_init_config_only_installs_global_command(self):
        self.mock("zsh", "exit 0")
        self.mock("sudo", 'printf "%s\\n" "$*" >> "$HOME/sudo-calls"')
        self.run_dot("init", "--platform", "ubuntu", "--configs", "nvim", "--skip-packages")
        self.assertEqual(os.readlink(self.home / ".local/bin/dot"), str(self.repo / "dot"))
        self.assertEqual(os.readlink(self.home / ".config/nvim"), str(self.repo / ".config/nvim"))
        self.assertEqual((self.home / "sudo-calls").read_text().splitlines(),
                         [f"chsh -s {self.bin}/zsh {id_user()}"])

    def test_login_shell_change_uses_sudo_chsh(self):
        self.mock("zsh", "exit 0")
        self.mock("sudo", 'printf "%s\\n" "$*" >> "$HOME/sudo-calls"')
        self.run_dot("init", "--platform", "ubuntu", "--configs", "nvim", "--skip-packages")
        self.assertEqual((self.home / "sudo-calls").read_text().splitlines(),
                         [f"chsh -s {self.bin}/zsh {id_user()}"])
        self.assertFalse((self.home / "chsh-calls").exists())

    def test_failed_login_shell_change_is_reported_but_dot_is_linked(self):
        self.mock("zsh", "exit 0")
        self.mock("sudo", 'printf "%s\\n" "$*" >> "$HOME/sudo-calls"; exit 1')
        result = self.run_dot_result("init", "--platform", "ubuntu", "--configs", "nvim", "--skip-packages")
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 3, output)
        self.assertIn(f"warning: could not change login shell automatically; "
                      f"run: sudo chsh -s {self.bin}/zsh {id_user()}", output)
        self.assertIn("- set login shell to zsh", output)
        self.assertIn("rerun: dot init", output)
        self.assertEqual(os.readlink(self.home / ".local/bin/dot"), str(self.repo / "dot"))

    def test_browser_control_clone_failure_still_configures_and_links(self):
        self.mock_setup_tools(clone_exit=1)
        result = self.run_dot_result("init", "--platform", "ubuntu", "--configs", "nvim")
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 3, output)
        self.assertEqual(os.readlink(self.home / ".local/bin/dot"), str(self.repo / "dot"))
        self.assertEqual(os.readlink(self.home / ".config/nvim"), str(self.repo / ".config/nvim"))
        self.assertIn("install browser-control failed", output)
        self.assertIn("- install browser-control", output)
        self.assertIn("rerun: dot init", output)
        self.assertIn(f"chsh -s {self.bin}/zsh {id_user()}", (self.home / "sudo-calls").read_text())
        self.assertIn("https://github.com/anomalyco/browser-control.git",
                      (self.home / "git-calls").read_text())
        self.assertNotIn("repo clone anomalyco/browser-control", (self.home / "gh-calls").read_text())
        self.assertFalse((self.home / "pnpm-calls").exists())
        self.assertIn("gh auth login", output)
        self.assertIn("sudo tailscale up --ssh", output)

    def test_optional_step_stops_at_first_failed_subcommand(self):
        self.mock_setup_tools(pnpm_install_exit=1)
        result = self.run_dot_result("init", "--platform", "ubuntu", "--configs", "nvim")
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 3, output)
        self.assertEqual((self.home / "pnpm-calls").read_text().splitlines(), ["install"])
        self.assertIn("- install browser-control", output)
        self.assertEqual(os.readlink(self.home / ".config/nvim"), str(self.repo / ".config/nvim"))

    def test_browser_control_clone_does_not_use_gh(self):
        self.mock("gh", 'printf "%s\\n" "$*" >> "$HOME/gh-calls"; exit 4')
        self.mock("pnpm", 'printf "%s\\n" "$*" >> "$HOME/pnpm-calls"')
        self.mock("bun", '''
printf "%s\\n" "$*" >> "$HOME/bun-calls"
if [[ "$1" == link ]]; then
  mkdir -p "$HOME/.bun/bin"
  printf '#!/bin/sh\\n' > "$HOME/.bun/bin/browser-control"
  chmod +x "$HOME/.bun/bin/browser-control"
fi''')
        self.mock("git", '''
printf "%s\\n" "$*" >> "$HOME/git-calls"
if [[ "$1" == clone ]]; then mkdir -p "${@: -1}"; fi''')
        script = f"source '{self.repo}/setup_scripts/setup.sh'\ninstall_browser_control\n"
        result = subprocess.run(["bash", "-c", script], env=self.env, cwd=self.base,
                                text=True, capture_output=True)
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        self.assertEqual((self.home / "git-calls").read_text().splitlines(),
                         [f"clone https://github.com/anomalyco/browser-control.git "
                          f"{self.home}/repos/browser-control"])
        self.assertFalse((self.home / "gh-calls").exists())
        self.assertEqual((self.home / "pnpm-calls").read_text().splitlines(), ["install", "build"])
        self.assertEqual((self.home / "bun-calls").read_text().splitlines(), ["link"])

    def test_other_setup_failures_do_not_link_dot(self):
        (self.home / ".zshrc").write_text("before\n# >>> dotfiles managed: zsh\nold\n")
        result = self.run_dot_result("init", "--platform", "ubuntu", "--configs", "zsh", "--skip-packages")
        output = result.stdout + result.stderr
        self.assertNotIn(result.returncode, (0, 3), output)
        self.assertFalse((self.home / ".local/bin/dot").exists())

    def test_run_shell_reports_failed_pipeline(self):
        script = f"source '{self.repo}/setup_scripts/setup.sh'\nrun_shell 'pipeline' 'false | true'\n"
        result = subprocess.run(["bash", "-c", script], env=self.env, cwd=self.base,
                                text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_source_block_temp_is_removed_after_failed_write(self):
        self.mock("mv", "exit 1")
        self.run_dot("apply", "zsh", success=False)
        self.assertEqual(self.snapshot(self.home), {})

    def test_setup_dry_run_does_not_invoke_npm(self):
        self.mock("npm", 'printf "invoked\\n" > "$HOME/npm-query"; printf "/usr\\n"')
        self.run_dot("init", "--platform", "ubuntu", "--dry-run")
        self.assertEqual(self.snapshot(self.home), {})

    def mock_platform_install_tools(self):
        """Mock everything `dot init --platform <any>` calls, except npm and heimdall."""
        for tool in ("starship", "zoxide", "uv", "yazi", "cargo", "tokei", "poetry",
                     "browser-control", "herdr", "make", "cmake", "curl", "wget", "gpg"):
            self.mock(tool, "exit 0")
        self.mock("curl", '''
out=""
while (($#)); do
  if [[ $1 == -o ]]; then
    out=$2
    shift 2
    continue
  fi
  shift
done
printf '#!/bin/sh\\n' > "$out" 2>/dev/null || true
exit 0
''')
        self.mock("sudo", 'if [[ "$1" == tee ]]; then cat >/dev/null; fi')
        self.mock("omarchy", "exit 0")
        self.mock("systemctl", "exit 0")
        self.mock("loginctl", "exit 0")
        self.mock("git", 'if [[ "$1" == ls-remote ]]; then printf "abc\\trefs/tags/v0.11.0\\n"; fi')

    def mock_setup_tools(self, clone_exit=0, pnpm_install_exit=0):
        """Mock every Ubuntu tool install for a non-dry-run `dot init`."""
        for tool in ("zsh", "starship", "zoxide", "uv", "yazi", "cargo", "tokei",
                     "poetry", "herdr", "make", "cmake", "pipx", "pnpm", "bun", "go"):
            self.mock(tool, "exit 0")
        # Logged-in Tailscale is not assumed; the summary must point this out.
        self.mock("tailscale", 'printf "%s\\n" "$*" >> "$HOME/tailscale-calls"; exit 1')
        self.mock("curl", '''
out=""
while (($#)); do
  if [[ $1 == -o ]]; then
    out=$2
    shift 2
    continue
  fi
  shift
done
[[ -z $out ]] || printf '#!/bin/sh\\n' > "$out"
''')
        self.mock("wget", "exit 0")
        self.mock("gpg", "cat")
        self.mock("dpkg", "printf 'amd64\\n'")
        self.mock("sudo", 'printf "%s\\n" "$*" >> "$HOME/sudo-calls"; if [[ "$1" == tee ]]; then cat >/dev/null; fi')
        self.mock("gh", 'printf "%s\\n" "$*" >> "$HOME/gh-calls"; if [[ "$1 $2" == "auth status" ]]; then exit 1; fi')
        self.mock("git", f'''
if [[ "$1" == ls-remote ]]; then printf "abc\\trefs/tags/v0.11.0\\n"; exit 0; fi
printf "%s\\n" "$*" >> "$HOME/git-calls"
if [[ "$1" == clone ]]; then
  mkdir -p "${{@: -1}}"
  if [[ $2 == "https://github.com/anomalyco/browser-control.git" ]]; then exit {clone_exit}; fi
fi''')
        self.mock("pnpm", f'''
printf "%s\\n" "$*" >> "$HOME/pnpm-calls"
if [[ "$1" == install ]]; then exit {pnpm_install_exit}; fi''')
        self.env["DOTFILES_SYSTEMD_DIR"] = str(self.base)

    def test_ai_tools_install_on_all_platforms_with_user_owned_prefix(self):
        self.mock_platform_install_tools()
        self.mock("heimdall", "exit 0")
        self.mock("npm", '''
if [[ "$*" == "config get prefix" ]]; then
  if [[ -f "$HOME/npm-prefix" ]]; then cat "$HOME/npm-prefix"; else printf "/usr\\n"; fi
else
  printf "%s\\n" "$*" >> "$HOME/npm-calls"
  if [[ "$1" == config && "$2" == set ]]; then printf "%s\\n" "$4" > "$HOME/npm-prefix"; fi
fi''')
        for platform in ("ubuntu", "omarchy", "raspberrypi"):
            with self.subTest(platform=platform):
                for name in ("npm-calls", "npm-prefix"):
                    (self.home / name).unlink(missing_ok=True)
                self.run_dot("init", "--platform", platform, "--configs", "nvim")
                self.assertEqual((self.home / "npm-calls").read_text().splitlines(), [
                    f"config set prefix {self.home}/.npm-global",
                    "install -g @opencode/cli --allow-scripts=@opencode/cli",
                    "install -g @earendil-works/pi-coding-agent --ignore-scripts",
                    "install -g @anthropic-ai/claude-code --allow-scripts=@anthropic-ai/claude-code",
                    "install -g @openai/codex",
                ])

    def heimdall_fixture(self, server_unit=False):
        """Mock heimdall's build prerequisites; `gh repo clone` copies a fake repo."""
        template = self.base / "heimdall-template"
        (template / ".git").mkdir(parents=True, exist_ok=True)
        (template / "scripts").mkdir(exist_ok=True)
        script = template / "scripts/install-local.sh"
        script.write_text('#!/usr/bin/env bash\nprintf "install-local %s\\n" "$*" >> "$HOME/heimdall-calls"\n')
        script.chmod(0o755)
        self.env["DOTFILES_SYSTEMD_DIR"] = str(self.base)
        self.mock("go", "exit 0")
        # Neovim's build also calls make; only record heimdall's.
        self.mock("make", 'if [[ "$*" == build-all ]]; then printf "make %s\\n" "$*" >> "$HOME/heimdall-calls"; fi')
        self.mock("systemctl", "exit 0" if server_unit else
                  'if [[ "$1 $2" == "cat heimdall-server.service" ]]; then exit 1; fi\nexit 0')
        self.mock("gh", f'''
if [[ "$1 $2" == "auth status" ]]; then exit 0; fi
if [[ "$1 $2" == "repo clone" ]]; then
  printf "gh repo clone %s\\n" "$3" >> "$HOME/heimdall-calls"
  mkdir -p "$4" && cp -a "{template}/." "$4/"
fi''')

    def heimdall_calls(self):
        return (self.home / "heimdall-calls").read_text().splitlines()

    def test_init_clones_builds_and_installs_heimdall_agent(self):
        self.mock_platform_install_tools()
        self.heimdall_fixture()
        self.run_dot("init", "--platform", "ubuntu", "--configs", "nvim", "--dry-run")
        self.assertFalse((self.home / "heimdall-calls").exists())
        for platform in ("ubuntu", "omarchy", "raspberrypi"):
            with self.subTest(platform=platform):
                shutil.rmtree(self.home / "repos", ignore_errors=True)
                (self.home / "heimdall-calls").unlink(missing_ok=True)
                self.run_dot("init", "--platform", platform, "--configs", "nvim")
                self.assertEqual(self.heimdall_calls(), [
                    "gh repo clone LucaMasin/heimdall", "make build-all", "install-local agent"])

    def test_heimdall_install_adds_server_when_its_unit_exists(self):
        self.mock_platform_install_tools()
        self.heimdall_fixture(server_unit=True)
        self.run_dot("init", "--platform", "ubuntu", "--configs", "nvim")
        self.assertEqual(self.heimdall_calls()[-1], "install-local server agent")

    def test_heimdall_install_skips_without_gh_auth_or_systemd_and_when_installed(self):
        self.mock_platform_install_tools()
        self.heimdall_fixture()
        self.mock("gh", "exit 1")
        output = self.run_dot("init", "--platform", "ubuntu", "--configs", "nvim")
        self.assertIn("gh is not authenticated", output)
        self.assertFalse((self.home / "repos/heimdall").exists())
        self.heimdall_fixture()
        self.env["DOTFILES_SYSTEMD_DIR"] = str(self.base / "missing")
        self.assertIn("systemd is not running, skipping",
                      self.run_dot("init", "--platform", "ubuntu", "--configs", "nvim"))
        self.mock("heimdall", "exit 0")
        self.env["DOTFILES_SYSTEMD_DIR"] = str(self.base)
        self.assertIn("heimdall already installed", self.run_dot("init", "--platform", "ubuntu", "--configs", "nvim"))
        self.assertFalse((self.home / "heimdall-calls").exists())

    def heimdall_upgrade_fixture(self, installed, expected):
        self.heimdall_fixture()
        shutil.copytree(self.base / "heimdall-template", self.home / "repos/heimdall", dirs_exist_ok=True)
        self.mock("heimdall", f'[[ "$1" == version ]] && printf "{installed}\\n"')
        self.mock("git", f'''
[[ "$1" == -C ]] && shift 2
case "$1" in
  pull) printf "git pull\\n" >> "$HOME/heimdall-calls" ;;
  describe) printf "{expected}\\n" ;;
esac''')

    def test_upgrade_heimdall_rebuilds_only_when_version_changed(self):
        self.heimdall_upgrade_fixture("v1", "v2")
        self.run_dot("upgrade", "heimdall")
        self.assertEqual(self.heimdall_calls(), ["git pull", "make build-all", "install-local agent"])
        (self.home / "heimdall-calls").unlink()
        self.heimdall_upgrade_fixture("v2", "v2")
        self.assertIn("already up to date (v2)", self.run_dot("upgrade", "heimdall"))
        self.assertEqual(self.heimdall_calls(), ["git pull"])

    def test_upgrade_heimdall_dry_run_and_missing_install(self):
        self.heimdall_upgrade_fixture("v1", "v2")
        self.assertIn("dry-run: build heimdall", self.run_dot("upgrade", "--dry-run", "heimdall"))
        self.assertFalse((self.home / "heimdall-calls").exists())
        shutil.rmtree(self.home / "repos/heimdall")
        self.assertIn("heimdall: repo not found", self.run_dot("upgrade", "heimdall"))
        (self.bin / "heimdall").unlink()
        self.assertIn("heimdall: not installed, skipping", self.run_dot("upgrade", "heimdall"))

    def test_existing_ai_tools_are_not_reinstalled(self):
        for tool in ("opencode", "pi", "claude", "codex"):
            self.mock(tool, "exit 0")
        output = self.run_dot("init", "--platform", "ubuntu", "--dry-run")
        for tool in ("opencode", "pi", "claude", "codex"):
            self.assertIn(f"{tool} already installed", output)
        self.assertNotIn("npm install -g", output)

    def test_skip_packages_skips_ai_tool_installation(self):
        output = self.run_dot("init", "--platform", "ubuntu", "--skip-packages", "--dry-run")
        self.assertNotIn("npm install", output)
        self.assertFalse((self.home / ".npmrc").exists())

    def test_opencode_config_uses_builtin_claude_agent_provider(self):
        config = json.loads((ROOT / ".config/opencode/opencode.jsonc").read_text())
        self.assertNotIn("plugins", config)
        models = {name: agent["model"] for name, agent in config["agents"].items()
                  if "claude" in agent["model"]}
        self.assertEqual(models, {
            "poteto": "claude-agent/sonnet#medium",
            "plan": "claude-agent/opus#medium",
            "ui": "claude-agent/sonnet#medium",
        })
        windows_config = json.loads("\n".join(
            line for line in (ROOT / "windows/opencode.jsonc").read_text().splitlines()
            if not line.lstrip().startswith("//")
        ))
        for platform_config in (config, windows_config):
            self.assertEqual(platform_config["providers"]["claude-agent"]["models"], {
                "sonnet": {"limit": {"context": 200000}},
            })
        target = self.repo / ".config/opencode/opencode.jsonc"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / ".config/opencode/opencode.jsonc", target)
        self.run_dot("apply", "opencode")
        installed = self.home / ".config/opencode/opencode.jsonc"
        self.assertNotIn("plugins", json.loads(installed.read_text()))


    def mock_opencode_web(self, serve_status):
        (self.home / "serve-status").write_text(serve_status)
        self.mock("opencode", "exit 0")
        self.mock("tailscale", '''
if [[ "$1 $2" == "status --json" ]]; then
  printf '{"DNSName":"host.tailnet.ts.net."}\\n'
  exit 0
fi
if [[ "$1 $2" == "serve status" ]]; then
  cat "$HOME/serve-status"
  exit 0
fi
printf "%s\\n" "$*" >> "$HOME/tailscale-calls"
exit 0
''')
        self.mock("systemctl", 'printf "%s\\n" "$*" >> "$HOME/systemctl-calls"; exit 0')
        self.mock("loginctl", 'printf "%s\\n" "$*" >> "$HOME/loginctl-calls"; exit 0')

    def test_opencode_web_enable_refuses_foreign_serve_before_writes(self):
        self.mock_opencode_web(
            "https://host.tailnet.ts.net (tailnet only)\n"
            "|-- / proxy http://127.0.0.1:9000\n")
        script = self.repo / "setup_scripts/opencode_web.sh"
        result = self.run_dot_result("enable", executable=script)
        output = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, output)
        self.assertIn("refusing", output)
        self.assertFalse((self.home / ".config/opencode/server.env").exists())
        self.assertFalse((self.home / ".config/systemd/user/opencode-web.service").exists())
        self.assertFalse((self.home / "systemctl-calls").exists())
        self.assertFalse((self.home / "loginctl-calls").exists())
        self.assertFalse((self.home / "tailscale-calls").exists())

    def test_opencode_web_disable_stops_service_and_keeps_foreign_handler(self):
        self.mock_opencode_web(
            "https://host.tailnet.ts.net (tailnet only)\n"
            "|-- / proxy http://127.0.0.1:9000\n")
        script = self.repo / "setup_scripts/opencode_web.sh"
        output = self.run_dot("disable", executable=script)
        self.assertIn("Keeping unrelated Tailscale Serve root handler on HTTPS 443", output)
        self.assertIn("--user disable --now opencode-web.service",
                      (self.home / "systemctl-calls").read_text())
        self.assertFalse((self.home / "tailscale-calls").exists())

    def test_opencode_web_env_write_is_atomic_when_rename_fails(self):
        self.mock_opencode_web("")
        self.mock("mv", "exit 1")
        script = self.repo / "setup_scripts/opencode_web.sh"
        result = self.run_dot_result("enable", executable=script)
        output = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, output)
        env_dir = self.home / ".config/opencode"
        self.assertFalse((env_dir / "server.env").exists())
        self.assertEqual(list(env_dir.glob(".server.env.*")) if env_dir.exists() else [], [])

    def test_opencode_web_creates_env_file_mode_600(self):
        self.mock_opencode_web("")
        script = self.repo / "setup_scripts/opencode_web.sh"
        self.run_dot("enable", executable=script)
        env = self.home / ".config/opencode/server.env"
        self.assertTrue(env.is_file())
        self.assertEqual(env.stat().st_mode & 0o777, 0o600)
        text = env.read_text()
        self.assertIn("OPENCODE_SERVER_USERNAME=opencode\n", text)
        self.assertRegex(text, r"OPENCODE_SERVER_PASSWORD=[A-Za-z0-9]{64}\n")
        self.assertEqual(list(env.parent.glob(".server.env.*")), [])

    def test_opencode_web_preserves_existing_password_and_env_mode(self):
        self.mock_opencode_web("")
        env = self.home / ".config/opencode/server.env"
        env.parent.mkdir(parents=True)
        env.write_text("OPENCODE_SERVER_USERNAME=opencode\nOPENCODE_SERVER_PASSWORD=custom-secret\n")
        env.chmod(0o644)
        script = self.repo / "setup_scripts/opencode_web.sh"
        output = self.run_dot("enable", executable=script)
        self.assertIn("Keeping existing", output)
        self.assertEqual(env.read_text(),
                         "OPENCODE_SERVER_USERNAME=opencode\nOPENCODE_SERVER_PASSWORD=custom-secret\n")
        self.assertEqual(env.stat().st_mode & 0o777, 0o600)

    def mock_systemd_resolved(self):
        self.mock("readlink", '''
if [[ ${*: -1} == /etc/resolv.conf ]]; then
  printf '/run/systemd/resolve/stub-resolv.conf\\n'
else
  exec /usr/bin/readlink "$@"
fi
''')
        self.mock("sudo", '''
printf "%s\\n" "$*" >> "$HOME/sudo-calls"
if [[ "$1" == tee ]]; then
  cat > "$2"
elif [[ "$1" == mkdir ]]; then
  mkdir -p "${@: -1}"
else
  exec "$@"
fi
''')

    def test_systemd_resolved_dropin_compares_content_and_restarts(self):
        dropin = self.base / "resolved.conf.d/99-dotfiles.conf"
        dropin.parent.mkdir(parents=True)
        dropin.write_text("[Resolve]\nLLMNR=yes\n")
        self.env["DOTFILES_RESOLVED_DROPIN"] = str(dropin)
        self.mock_systemd_resolved()
        self.mock("systemctl", 'printf "%s\\n" "$*" >> "$HOME/systemctl-calls"; exit 0')
        script = (f"source '{self.repo}/setup_scripts/setup.sh'\n"
                  "DRY_RUN=false\nconfigure_systemd_resolved\n")
        result = subprocess.run(["bash", "-c", script], env=self.env, cwd=self.base,
                                text=True, capture_output=True)
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        self.assertEqual(dropin.read_text(), "[Resolve]\nMulticastDNS=no\nLLMNR=no\n")
        calls = (self.home / "systemctl-calls").read_text().splitlines()
        self.assertEqual(calls.count("restart systemd-resolved"), 1)
        (self.home / "systemctl-calls").unlink()
        result = subprocess.run(["bash", "-c", script], env=self.env, cwd=self.base,
                                text=True, capture_output=True)
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        self.assertNotIn("restart systemd-resolved",
                         (self.home / "systemctl-calls").read_text().splitlines())

    def test_systemd_resolved_dropin_restarts_pending_after_failed_restart(self):
        dropin = self.base / "resolved.conf.d/99-dotfiles.conf"
        self.env["DOTFILES_RESOLVED_DROPIN"] = str(dropin)
        self.mock_systemd_resolved()
        (self.home / "fail-resolved-restart").write_text("1")
        self.mock("systemctl", '''
printf "%s\\n" "$*" >> "$HOME/systemctl-calls"
if [[ "$*" == *"restart systemd-resolved"* && -f "$HOME/fail-resolved-restart" ]]; then
  exit 1
fi
exit 0
''')
        script = (f"source '{self.repo}/setup_scripts/setup.sh'\n"
                  "DRY_RUN=false\nconfigure_systemd_resolved\n")
        result = subprocess.run(["bash", "-c", script], env=self.env, cwd=self.base,
                                text=True, capture_output=True)
        output = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, output)
        self.assertEqual(dropin.read_text(), "[Resolve]\nMulticastDNS=no\nLLMNR=no\n")
        self.assertFalse((self.home / ".local/state/dotfiles/"
                          "resolved-config-applied").exists())
        (self.home / "fail-resolved-restart").unlink()
        (self.home / "systemctl-calls").unlink()
        result = subprocess.run(["bash", "-c", script], env=self.env, cwd=self.base,
                                text=True, capture_output=True)
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        self.assertIn("restart systemd-resolved",
                      (self.home / "systemctl-calls").read_text().splitlines())
        self.assertTrue((self.home / ".local/state/dotfiles/"
                         "resolved-config-applied").exists())

    def test_cleanup_timer_enable_failure_is_reported_and_exits_3(self):
        target = self.home / ".config/systemd/user/dotfiles-cleanup.timer"
        target.parent.mkdir(parents=True)
        target.write_text("timer\n")
        self.mock("loginctl", "exit 0")
        self.mock("sudo", "exit 0")
        self.mock("systemctl", '''
printf "%s\\n" "$*" >> "$HOME/systemctl-calls"
if [[ "$*" == *"enable --now dotfiles-cleanup.timer"* ]]; then exit 1; fi
exit 0
''')
        script = (f"source '{self.repo}/setup_scripts/setup.sh'\n"
                  "PLATFORM=raspberrypi\nDRY_RUN=false\n"
                  "configure_cleanup_timer\nprint_summary\n")
        result = subprocess.run(["bash", "-c", script], env=self.env, cwd=self.base,
                                text=True, capture_output=True)
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 3, output)
        self.assertIn("enable dotfiles-cleanup.timer", output)

    def test_cleanup_timer_linger_failure_is_reported_and_exits_3(self):
        target = self.home / ".config/systemd/user/dotfiles-cleanup.timer"
        target.parent.mkdir(parents=True)
        target.write_text("timer\n")
        self.mock("systemctl", 'printf "%s\\n" "$*" >> "$HOME/systemctl-calls"; exit 0')
        self.mock("loginctl", 'if [[ "$1" == show-user ]]; then printf "Linger=no\\n"; fi; exit 0')
        self.mock("sudo", 'if [[ "$1" == loginctl ]]; then exit 1; fi; exit 0')
        script = (f"source '{self.repo}/setup_scripts/setup.sh'\n"
                  "PLATFORM=raspberrypi\nDRY_RUN=false\n"
                  "configure_cleanup_timer\nprint_summary\n")
        result = subprocess.run(["bash", "-c", script], env=self.env, cwd=self.base,
                                text=True, capture_output=True)
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 3, output)
        self.assertIn("enable systemd lingering", output)

    def test_tpm_broken_clone_is_moved_aside_and_recloned(self):
        tpm = self.home / ".config/tmux/plugins/tpm"
        (tpm / ".git").mkdir(parents=True)
        (tpm / "user-marker").write_text("keep\n")
        self.mock("git", '''
printf "%s\\n" "$*" >> "$HOME/git-calls"
if [[ "$1" == -C && "$3" == rev-parse ]]; then exit 1; fi
if [[ "$1" == clone ]]; then
  dest="${@: -1}"
  mkdir -p "$dest/bin"
  printf '#!/usr/bin/env bash\\nprintf "plugins-installed\\\\n" >> "$HOME/tpm-calls"\\n' > "$dest/bin/install_plugins"
  chmod +x "$dest/bin/install_plugins"
fi
''')
        self.run_dot("apply", "tmux")
        backups = list((self.home / ".config/tmux/plugins").glob("tpm.broken-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual((backups[0] / "user-marker").read_text(), "keep\n")
        self.assertIn("clone https://github.com/tmux-plugins/tpm",
                      (self.home / "git-calls").read_text())
        self.assertEqual((self.home / "tpm-calls").read_text(), "plugins-installed\n")

    def test_tpm_non_git_directory_is_refused_not_moved(self):
        tpm = self.home / ".config/tmux/plugins/tpm"
        tpm.mkdir(parents=True)
        (tpm / "user.txt").write_text("keep\n")
        result = self.run_dot_result("apply", "tmux")
        output = result.stdout + result.stderr
        self.assertNotEqual(result.returncode, 0, output)
        self.assertIn("not a git clone", output)
        self.assertEqual((tpm / "user.txt").read_text(), "keep\n")
        self.assertEqual(list((tpm.parent).glob("tpm.broken-*")), [])
        self.assertNotIn("clone", (self.home / "git-calls").read_text()
                         if (self.home / "git-calls").exists() else "")

    def test_auto_install_broken_clone_is_moved_aside_and_recloned(self):
        target = self.home / "dotfiles"
        (target / ".git").mkdir(parents=True)
        (target / "user-marker").write_text("keep\n")
        self.mock("git", '''
printf "%s\\n" "$*" >> "$HOME/git-calls"
if [[ "$1" == -C && "$3" == rev-parse ]]; then exit 1; fi
if [[ "$1" == clone ]]; then
  dest="${@: -1}"
  mkdir -p "$dest"
  printf '#!/usr/bin/env bash\\nprintf "init %%s\\\\n" "$*" >> "$HOME/dot-calls"\\n' > "$dest/dot"
  chmod +x "$dest/dot"
fi
''')
        script = self.repo / "auto_install.sh"
        self.run_dot("--platform", "ubuntu", executable=script)
        backups = list(self.home.glob("dotfiles.broken-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual((backups[0] / "user-marker").read_text(), "keep\n")
        self.assertIn("clone https://github.com/LucaMasin/dotfiles.git",
                      (self.home / "git-calls").read_text())
        self.assertIn("init --platform ubuntu", (self.home / "dot-calls").read_text())

    def test_nvim_browser_control_and_heimdall_broken_clones_are_recloned(self):
        marker = "keep\n"
        for name in ("neovim", "browser-control", "heimdall"):
            repo = self.home / "repos" / name
            (repo / ".git").mkdir(parents=True)
            (repo / "user-marker").write_text(marker)
        # Neovim: tag lookup succeeds, broken clone moves aside, clone creates repo.
        self.mock("git", '''
printf "%s\\n" "$*" >> "$HOME/git-calls"
if [[ "$1" == ls-remote ]]; then printf "abc\\trefs/tags/v0.11.0\\n"; exit 0; fi
if [[ "$1" == -C && "$3" == rev-parse ]]; then exit 1; fi
if [[ "$1" == clone ]]; then mkdir -p "${@: -1}"; fi
exit 0
''')
        self.mock("sudo", 'printf "%s\\n" "$*" >> "$HOME/sudo-calls"; exit 0')
        self.mock("make", "exit 0")
        self.mock("cmake", "exit 0")
        script = (f"source '{self.repo}/setup_scripts/setup.sh'\n"
                  "DRY_RUN=false\ninstall_neovim_from_source\n")
        result = subprocess.run(["bash", "-c", script], env=self.env, cwd=self.base,
                                text=True, capture_output=True)
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        backups = list((self.home / "repos").glob("neovim.broken-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual((backups[0] / "user-marker").read_text(), marker)
        self.assertIn("clone --branch v0.11.0 --depth 1",
                      (self.home / "git-calls").read_text())
        self.assertTrue((self.home / "repos/neovim").is_dir())

        # Browser-control clone: broken repo moves aside and reclones.
        self.mock("pnpm", "exit 0")
        self.mock("bun", '''
if [[ "$1" == link ]]; then
  mkdir -p "$HOME/.bun/bin"
  printf '#!/usr/bin/env bash\\nexit 0\\n' > "$HOME/.bun/bin/browser-control"
  chmod +x "$HOME/.bun/bin/browser-control"
fi
''')
        script = (f"source '{self.repo}/setup_scripts/setup.sh'\n"
                  "DRY_RUN=false\ninstall_browser_control\n")
        result = subprocess.run(["bash", "-c", script], env=self.env, cwd=self.base,
                                text=True, capture_output=True)
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        backups = list((self.home / "repos").glob("browser-control.broken-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual((backups[0] / "user-marker").read_text(), marker)
        self.assertIn("clone https://github.com/anomalyco/browser-control.git",
                      (self.home / "git-calls").read_text())

        # Heimdall clone: broken repo moves aside and reclones through gh.
        self.heimdall_fixture()
        self.mock("git", '''
printf "%s\\n" "$*" >> "$HOME/git-calls"
if [[ "$1" == -C && "$3" == rev-parse ]]; then exit 1; fi
exit 0
''')
        script = (f"source '{self.repo}/setup_scripts/setup.sh'\n"
                  "DRY_RUN=false\ninstall_heimdall\n")
        result = subprocess.run(["bash", "-c", script], env=self.env, cwd=self.base,
                                text=True, capture_output=True)
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 0, output)
        backups = list((self.home / "repos").glob("heimdall.broken-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual((backups[0] / "user-marker").read_text(), marker)
        self.assertIn("gh repo clone LucaMasin/heimdall",
                      (self.home / "heimdall-calls").read_text())

    def test_setup_non_git_clone_directories_are_refused_not_moved(self):
        for name in ("neovim", "browser-control", "heimdall"):
            repo = self.home / "repos" / name
            repo.mkdir(parents=True)
            (repo / "user-marker").write_text("keep\n")
        self.mock("git", '''
printf "%s\\n" "$*" >> "$HOME/git-calls"
if [[ "$1" == ls-remote ]]; then printf "abc\\trefs/tags/v0.11.0\\n"; exit 0; fi
if [[ "$1" == clone ]]; then mkdir -p "${@: -1}"; fi
exit 0
''')
        self.mock("sudo", "exit 0")
        for name, function in (("neovim", "install_neovim_from_source"),
                               ("browser-control", "install_browser_control"),
                               ("heimdall", "install_heimdall")):
            with self.subTest(name=name):
                if name == "heimdall":
                    self.heimdall_fixture()
                    self.mock("git", '''
printf "%s\\n" "$*" >> "$HOME/git-calls"
if [[ "$1" == clone ]]; then mkdir -p "${@: -1}"; fi
exit 0
''')
                script = (f"source '{self.repo}/setup_scripts/setup.sh'\n"
                          "DRY_RUN=false\n"
                          f"if {function}; then exit 99; fi\n")
                result = subprocess.run(["bash", "-c", script], env=self.env, cwd=self.base,
                                        text=True, capture_output=True)
                output = result.stdout + result.stderr
                self.assertNotEqual(result.returncode, 99, output)
                self.assertNotEqual(result.returncode, 0, output)
                repo = self.home / "repos" / name
                self.assertEqual((repo / "user-marker").read_text(), "keep\n")
                self.assertEqual(list((self.home / "repos").glob(f"{name}.broken-*")), [])


if __name__ == "__main__":
    unittest.main()
