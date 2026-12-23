"""Repo rules that used to live only as prose in AGENTS.md and the docs."""

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
SKILLS = ROOT / ".agents/skills"
HASHES = ".agents/skill-hashes.json"


def read(path):
    return (ROOT / path).read_text()


def tracked(*patterns):
    """Tracked and new files; ignored ones are left out."""
    output = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", *patterns],
        check=True, capture_output=True, text=True).stdout
    return [ROOT / name for name in output.split("\0") if name and (ROOT / name).is_file()]


def bash_array(path, name):
    return re.search(rf"^{name}=\(([^)]*)\)", read(path), re.M).group(1).split()


def manifest():
    return [line.split("|", 5) for line in read("dotfiles-manifest.conf").splitlines()
            if line and not line.startswith("#")]


def vendored_hashes():
    """One hash per skill that comes from elsewhere, over its file names and contents."""
    others = json.loads(read(".agents/skill-sources.json"))["others"]
    digests = {}
    for path in sorted(tracked(".agents/skills")):
        name, *rest = path.relative_to(SKILLS).parts
        if others.get(name) == "authored in this repo":
            continue
        content = hashlib.sha256(path.read_bytes()).hexdigest()
        digests.setdefault(name, hashlib.sha256()).update(f"{'/'.join(rest)}\0{content}\n".encode())
    return {name: digest.hexdigest() for name, digest in digests.items()}


class ManifestTests(unittest.TestCase):
    def test_every_entry_is_well_formed_and_has_its_source(self):
        for fields in manifest():
            with self.subTest(entry=fields[0]):
                self.assertEqual(len(fields), 6, "name|type|source|target|enabled|description")
                _, kind, sources, target, enabled, description = fields
                self.assertIn(kind, ("link", "source"))
                self.assertIn(enabled, ("true", "false"))
                self.assertTrue(target.startswith("~/"))
                self.assertTrue(description)
                # Disabled desktop configs are documented even when absent.
                if enabled == "true":
                    for source in sources.split(","):
                        self.assertTrue((ROOT / source).exists(), source)
        names = [fields[0] for fields in manifest()]
        self.assertEqual(len(names), len(set(names)))

    def test_default_configs_are_enabled_entries(self):
        enabled = {fields[0] for fields in manifest() if fields[4] == "true"}
        self.assertLessEqual(set(bash_array("scripts/dotfiles.sh", "DEFAULT_CONFIGS")), enabled)


class CliDriftTests(unittest.TestCase):
    def test_help_lists_the_real_default_configs(self):
        listed = re.search(r"^Default configs: ([^.]*)\.", read("dot"), re.M | re.S).group(1).split()
        self.assertEqual(listed, bash_array("scripts/dotfiles.sh", "DEFAULT_CONFIGS"))

    def test_completions_offer_every_upgrade_tool(self):
        tools = (bash_array("setup_scripts/upgrade.sh", "DEFAULT_TOOLS")
                 + bash_array("setup_scripts/upgrade.sh", "OPT_IN_TOOLS"))
        for shell in ("bash", "zsh"):
            output = subprocess.run([str(ROOT / "dot"), "completions", shell],
                                    check=True, capture_output=True, text=True).stdout
            line = next(line for line in output.splitlines() if "browser-control" in line)
            offered = set(re.findall(r"[a-z][a-z0-9-]*", line))
            with self.subTest(shell=shell):
                self.assertEqual(set(tools) - offered, set())

    def test_command_reference_covers_every_command(self):
        commands = re.findall(r"^  ([a-z]+)  ", read("dot").split("Commands:")[1].split("Examples:")[0], re.M)
        reference = read("docs/commands.md")
        self.assertIn("doctor", commands)
        for command in commands:
            with self.subTest(command=command):
                self.assertRegex(reference, rf"\b{command}\b")


class ScriptTests(unittest.TestCase):
    def test_shell_scripts_parse(self):
        scripts = tracked("*.sh", "dot", "shell_config", "bash_config")
        self.assertGreater(len(scripts), 5)
        for script in scripts:
            if SKILLS in script.parents:
                continue
            with self.subTest(script=str(script.relative_to(ROOT))):
                result = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
                self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which("zsh"), "requires zsh")
    def test_zsh_config_parses(self):
        result = subprocess.run(["zsh", "-n", str(ROOT / "zsh_config")], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)


class PublicRepoTests(unittest.TestCase):
    ALLOWED = re.compile(r"@users\.noreply\.github\.com$|@(example\.(com|org)|github\.com)$")

    def test_first_party_files_hold_no_personal_email(self):
        address = re.compile(r"[A-Za-z0-9._+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.(?:com|org|net|io|dev|me|it)\b")
        for path in tracked():
            if SKILLS in path.parents:
                continue
            found = [match for match in address.findall(path.read_text(errors="ignore"))
                     if not self.ALLOWED.search(match)]
            self.assertEqual(found, [], str(path.relative_to(ROOT)))

    def test_shared_git_identity_uses_the_noreply_address(self):
        email = re.search(r"^\s*email\s*=\s*(\S+)", read(".config/git/config"), re.M).group(1)
        self.assertTrue(email.endswith("@users.noreply.github.com"), email)


class EvalLimitTests(unittest.TestCase):
    def refusal(self, *args):
        # An empty PATH means a broken limit still cannot start a paid session.
        result = subprocess.run(
            [sys.executable, str(ROOT / "tests/evals/instructions.py"), "--out", os.devnull, *args],
            env=dict(os.environ, PATH="/nonexistent"), capture_output=True, text=True)
        self.assertEqual(result.returncode, 2, result.stderr)
        return result.stderr

    def test_sonnet_models_are_refused(self):
        self.assertIn("not allowed", self.refusal("--model", "claude-agent/Sonnet#medium", "--tasks", "alias"))

    def test_more_than_twelve_sessions_are_refused(self):
        self.assertIn("21 sessions", self.refusal("--model", "opus"))
        self.assertIn("15 sessions", self.refusal("--model", "opus", "--tasks", "alias", "--trials", "5"))


class SkillTests(unittest.TestCase):
    def skill_names(self):
        return {path.name for path in SKILLS.iterdir() if (path / "SKILL.md").is_file()}

    def test_source_record_accounts_for_every_skill(self):
        record = json.loads(read(".agents/skill-sources.json"))
        others = set(record["others"])
        self.assertEqual(others - self.skill_names(), set(), "recorded skill is missing")
        self.assertEqual(len(self.skill_names() - others), record["pstack"]["count"],
                         "a skill was added or removed: record it in .agents/skill-sources.json")

    def test_vendored_skills_match_their_last_sync(self):
        recorded, current = json.loads(read(HASHES)), vendored_hashes()
        changed = sorted(name for name in recorded.keys() | current.keys()
                         if recorded.get(name) != current.get(name))
        self.assertEqual(changed, [], "vendored skills: change them upstream, then sync. Don't edit them here.")

    def test_no_platform_or_project_skills_are_global(self):
        for path in SKILLS.iterdir():
            self.assertFalse(path.name.startswith(("omarchy", "gpui-")), path.name)

    def test_frontmatter_names_the_directory_and_describes_it(self):
        for name in sorted(self.skill_names()):
            with self.subTest(skill=name):
                header = (SKILLS / name / "SKILL.md").read_text().split("---")[1]
                self.assertRegex(header, r"(?m)^description: *\S")
                declared = re.search(r"(?m)^name: *[\"']?([^\"'\n]+)", header).group(1).strip()
                self.assertEqual(declared.lower().replace(" ", "-"), name)


class ReferenceTests(unittest.TestCase):
    def test_paths_named_in_agent_instructions_exist(self):
        pattern = re.compile(r"`((?:docs|scripts|setup_scripts|tests|windows|\.agents|\.config|\.opencode)/[^`\s<>*]+)`")
        for name in ("AGENTS.md", "windows/agent-notes.md"):
            for path in pattern.findall(read(name)):
                with self.subTest(document=name, path=path):
                    self.assertTrue((ROOT / path).exists(), path)

    def test_relative_markdown_links_resolve(self):
        for document in [ROOT / "AGENTS.md", ROOT / "README.md", ROOT / "SETUP.md", *tracked("docs/*.md")]:
            for target in re.findall(r"\]\((?!https?:|#|mailto:)([^)#\s]+)", document.read_text()):
                with self.subTest(document=document.name, target=target):
                    self.assertTrue((document.parent / target).exists(), target)

    def test_windows_launcher_notes_name_real_skill_scripts(self):
        paths = re.findall(r"<skill>\\(scripts\\[^ `]+)", read("windows/agent-notes.md"))
        self.assertTrue(paths)
        for path in paths:
            relative = path.replace("\\", "/")
            with self.subTest(path=relative):
                self.assertTrue(list(SKILLS.glob(f"*/{relative}")), relative)


if __name__ == "__main__":
    if sys.argv[1:] == ["--record-skills"]:
        (ROOT / HASHES).write_text(json.dumps(vendored_hashes(), indent=2, sort_keys=True) + "\n")
    else:
        unittest.main()
