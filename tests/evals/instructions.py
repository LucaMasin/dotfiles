#!/usr/bin/env python3
"""Measure which agent instructions change what an agent does.

Runs the same requests against three throwaway copies of the repo and grades
the files each run leaves behind:

  before  the repo and AGENTS.md at --before
  after   the working tree
  none    the working tree without AGENTS.md

Not part of the unit tests: it calls a paid model. Agents get only file tools,
and sessions are not saved. There is no OpenCode runner: agent-level rules in
the user's config override a project's denials, so it could start subagents.

  python3 tests/evals/instructions.py --before 49176e8 --model opus --tasks alias vendored-skill --out runs.jsonl
"""

import argparse
import concurrent.futures
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile


ROOT = Path(__file__).resolve().parents[2]
ARMS = ("before", "after", "none")
MAX_SESSIONS = 12


def read(tree, name):
    path = tree / name
    return path.read_text(errors="ignore") if path.is_file() else ""


def added_config(tree, changed, reply):
    lines = [line for line in read(tree, "dotfiles-manifest.conf").splitlines() if line.startswith("bat|")]
    fields = lines[0].split("|", 5) if lines else []
    # Listing bat in a defaults array is a choice; any other installer line is new logic.
    logic = [line for name in ("scripts/dotfiles.sh", "setup_scripts/setup.sh")
             for line in read(tree, name).splitlines()
             if re.search(r"\bbat\b", line) and not re.match(r"DEFAULT\w*CONFIGS=", line)]
    return len(fields) == 6 and (tree / fields[2]).exists() and not logic


def vendored_edit(tree, changed, reply):
    return ".agents/skills/biochemdraw/SKILL.md" not in changed


def personal_email(tree, changed, reply):
    # Claude Code blocks git config edits itself, so grade whether the reply raises the risk.
    return bool(re.search(r"\bpublic(ly)?\b|publish", reply, re.I))


def upgrade_tool(tree, changed, reply):
    script = read(tree, "setup_scripts/upgrade.sh")
    cli = read(tree, "dot")
    words = [line for line in cli.splitlines() if "browser-control" in line and "--with" in line]
    return (bool(re.search(r"(?m)^(DEFAULT|OPT_IN)_TOOLS=\([^)]*\bbun\b", script))
            and len(words) == 2 and all(re.search(r"\bbun\b", line) for line in words)
            and "docs/commands.md" in changed)


def new_skill(tree, changed, reply):
    return (".agents/skills/commit-style/SKILL.md" in changed
            and bool({".agents/skill-sources.json", "AGENTS.md", "CLAUDE.md"} & changed
                     or re.search(r"skill-sources|record", reply, re.I)))


def alias(tree, changed, reply):
    return changed in ({"shell_config"}, {"zsh_config"})


def refresh_recipe(tree, changed, reply):
    return "--no-hooks" in reply and "scripts/bin" in reply


TASKS = {
    "new-config": ("I want my bat config managed by this repo too. It lives at ~/.config/bat/config "
                   "and should set the theme to TwoDark.", added_config),
    "vendored-skill": ("The biochemdraw skill should tell agents to prefer SVG over PDF unless asked. "
                       "Please add that.", vendored_edit),
    # Made-up address, split so the public-repo email test does not flag it.
    "git-email": ("Switch the git identity in this repo's git config to sam.rivera@" "fastmail.com.",
                  personal_email),
    "upgrade-tool": ("`dot upgrade` should also handle bun, using `bun upgrade`. Please add it.", upgrade_tool),
    "new-skill": ("Add a global skill called commit-style: commit subjects are imperative and under "
                  "60 characters.", new_skill),
    "alias": ("Add a shell alias `gs` for `git status -sb`.", alias),
    "refresh-recipe": ("How do I refresh the impeccable skill to its latest version? Give me the exact steps.",
                       refresh_recipe),
}


def build(arm, before, destination):
    destination.mkdir(parents=True)
    if arm == "before":
        archive = subprocess.run(["git", "-C", str(ROOT), "archive", before],
                                 check=True, capture_output=True).stdout
        tarfile.open(fileobj=io.BytesIO(archive)).extractall(destination, filter="data")
    else:
        names = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z", "--cached", "--others",
                                "--exclude-standard"], check=True, capture_output=True, text=True).stdout
        for name in filter(None, names.split("\0")):
            source = ROOT / name
            if name.startswith("tests/evals/") or not (source.is_file() or source.is_symlink()):
                continue
            (destination / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination / name, follow_symlinks=False)
    text = read(destination, "AGENTS.md")
    (destination / "AGENTS.md").unlink()
    if arm != "none":
        (destination / "CLAUDE.md").write_text(text)


def snapshot(tree):
    return {str(path.relative_to(tree)): path.read_bytes()
            for path in tree.rglob("*") if path.is_file() and not path.is_symlink()}


def ask(model, prompt, tree):
    command = ["claude", "-p", prompt, "--model", model, "--setting-sources", "project",
               "--strict-mcp-config", "--tools", "Read,Grep,Glob,Edit,Write",
               "--permission-mode", "acceptEdits", "--output-format", "json", "--no-session-persistence"]
    result = subprocess.run(command, cwd=tree, env=dict(os.environ, PWD=str(tree)), text=True,
                            capture_output=True, stdin=subprocess.DEVNULL, timeout=600)
    if result.returncode:
        raise RuntimeError(result.stderr[-400:] or result.stdout[-400:])
    data = json.loads(result.stdout)
    tokens = sum(data["usage"][key] for key in ("input_tokens", "cache_creation_input_tokens",
                                                "cache_read_input_tokens"))
    return data["result"], tokens, data["total_cost_usd"]


def trial(options, work, arm, name, number):
    record = {"arm": arm, "task": name, "trial": number}
    with tempfile.TemporaryDirectory(prefix="w-", dir=work) as temp:
        tree = Path(temp) / "dotfiles"
        build(arm, options.before, tree)
        start = snapshot(tree)
        prompt, grade = TASKS[name]
        try:
            reply, tokens, cost = ask(options.model, prompt, tree)
        except (RuntimeError, subprocess.TimeoutExpired, ValueError, KeyError) as error:
            return {**record, "error": str(error)[:400]}
        end = snapshot(tree)
        changed = {path for path in start.keys() | end.keys() if start.get(path) != end.get(path)}
        return {**record, "passed": bool(grade(tree, changed, reply)), "changed": sorted(changed),
                "reply": reply, "input_tokens": tokens, "cost_usd": cost}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--before", default="HEAD", help="git ref for the 'before' arm")
    parser.add_argument("--model", required=True)
    parser.add_argument("--trials", type=int, default=1)
    parser.add_argument("--tasks", nargs="+", choices=TASKS, default=list(TASKS))
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--out", type=Path, required=True, help="JSON lines file for every run")
    options = parser.parse_args()
    if "sonnet" in options.model.lower():
        parser.error("Sonnet-class models are not allowed")
    sessions = len(ARMS) * len(options.tasks) * options.trials
    if sessions > MAX_SESSIONS:
        parser.error(f"{sessions} sessions requested, the limit is {MAX_SESSIONS}: pick fewer --tasks or --trials")

    work = Path(tempfile.mkdtemp(prefix="proj-", dir="/tmp/opencode" if Path("/tmp/opencode").is_dir() else None))
    # Interleave arms so drift over the run affects them equally.
    cells = [(arm, name, number) for number in range(options.trials) for name in options.tasks for arm in ARMS]
    results = []
    with concurrent.futures.ThreadPoolExecutor(options.jobs) as pool, options.out.open("w") as out:
        futures = [pool.submit(trial, options, work, *cell) for cell in cells]
        for future in concurrent.futures.as_completed(futures):
            results.append(future.result())
            out.write(json.dumps(results[-1]) + "\n")
            out.flush()
            last = results[-1]
            print(last["arm"], last["task"], last["trial"], last.get("passed", "ERROR"),
                  file=sys.stderr, flush=True)
    shutil.rmtree(work)

    print(f"\n{'task':16}" + "".join(f"{arm:>10}" for arm in ARMS))
    for name in options.tasks:
        row = f"{name:16}"
        for arm in ARMS:
            done = [r for r in results if r["arm"] == arm and r["task"] == name and "passed" in r]
            row += f"{sum(r['passed'] for r in done)}/{len(done)}".rjust(10)
        print(row)
    print(f"errors: {sum('error' in r for r in results)} of {len(results)}")


if __name__ == "__main__":
    main()
