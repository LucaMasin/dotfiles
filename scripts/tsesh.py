from pathlib import Path
import subprocess
import os
import sys
import argparse
import hashlib
import json
import re

CONFIG_PATH = os.path.expanduser("~/scripts/.tsesh.folders")


def _fail(message: str):
    print(message, file=sys.stderr)
    sys.exit(1)


def _same_folder(a: str, b: str) -> bool:
    return os.path.realpath(os.path.expanduser(a)) == os.path.realpath(
        os.path.expanduser(b)
    )


def _inside_folder(path: str, folder: str) -> bool:
    return Path(os.path.realpath(path)).is_relative_to(os.path.realpath(folder))


def get_folders() -> list[str]:
    with open(CONFIG_PATH, "r") as f:
        lines = f.read().splitlines()
    return [line for line in lines if line and not line.startswith("#")]


def get_subfolders(folders: list[str]) -> list[str]:
    subfolders_set = set()
    for folder in folders:
        folder_path = os.path.expanduser(folder)
        try:
            with os.scandir(folder_path) as it:
                for entry in it:
                    if entry.name.startswith("."):
                        continue
                    if entry.is_dir(follow_symlinks=True):
                        subfolders_set.add(entry.path)
        except OSError:
            continue
    return list(subfolders_set)


def _tmux_list_sessions() -> list[tuple[str, str]]:
    """Return (name, start folder) pairs. The start folder does not change on `cd`."""
    try:
        result = subprocess.run(
            ["tmux", "list-sessions", "-F", "#{session_name}\t#{session_path}"],
            capture_output=True,
            text=True,
        )
    except FileNotFoundError:
        _fail("tmux not found")
    if result.returncode != 0:
        detail = result.stderr.strip()
        if "no server running" in detail or "error connecting" in detail:
            return []
        _fail(f"tmux list-sessions failed: {detail}")
    return [tuple(line.split("\t", 1)) for line in result.stdout.splitlines() if line]


def _ensure_tmux_session(folder: str) -> str:
    base_name = re.sub(r"[ .:-]", "_", Path(folder).name or "root")
    sessions = _tmux_list_sessions()
    names = {name for name, _ in sessions}
    for name, path in sessions:
        ours = name == base_name or name.startswith(f"{base_name}-")
        if ours and _same_folder(path, folder):
            return name

    session_name = base_name
    if session_name in names:
        # Another folder owns the readable name.
        session_name = f"{base_name}-{hashlib.sha256(folder.encode()).hexdigest()[:8]}"
    _run_tmux_client(
        ["tmux", "new-session", "-d", "-s", session_name, "-c", folder],
        capture_output=True,
    )
    return session_name


def _run_tmux_client(command: list[str], capture_output: bool):
    try:
        if capture_output:
            result = subprocess.run(command, capture_output=True, text=True)
        else:
            # attach-session needs the terminal on stdout/stdin; only capture
            # stderr so its failure message is still reported.
            result = subprocess.run(command, stderr=subprocess.PIPE, text=True)
    except FileNotFoundError:
        _fail("tmux not found")
    if result.returncode != 0:
        detail = ((result.stderr or "") + (result.stdout or "")).strip()
        _fail(
            f"tmux {command[1]} failed: {detail}"
            if detail
            else f"tmux {command[1]} failed"
        )


def run_tmux_session(folder: str):
    folder = os.path.abspath(os.path.expanduser(folder))
    session_name = _ensure_tmux_session(folder)
    target = f"={session_name}"
    if os.environ.get("TMUX"):
        # Inside tmux: switch the current client. Outside clients are
        # untouched; the session was created detached so switch has a target.
        _run_tmux_client(["tmux", "switch-client", "-t", target], capture_output=True)
    else:
        # Outside tmux: switch-client would silently act on the most
        # recently active client (rc 0) and never attach this terminal,
        # so attach to the exact session instead.
        _run_tmux_client(["tmux", "attach-session", "-t", target], capture_output=False)


def _herdr_label(folder: str) -> str:
    # basename with ' ', '.', '-' -> '_' for the workspace label
    name = Path(folder).name
    return name.replace(" ", "_").replace(".", "_").replace("-", "_")


def _herdr_entries(data, key: str):
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        if key in data:
            return data[key]
        result = data.get("result")
        if isinstance(result, dict) and key in result:
            return result[key]
    return None


def _herdr_workspace_matches_folder(ws: dict, workspace_id: str, folder: str) -> bool:
    paths = []
    for key in ("cwd", "path"):
        value = ws.get(key)
        if isinstance(value, str) and value:
            paths.append(value)
    worktree = ws.get("worktree")
    if isinstance(worktree, dict):
        value = worktree.get("checkout_path")
        if isinstance(value, str) and value:
            paths.append(value)
    if paths:
        return any(_same_folder(path, folder) for path in paths)

    # Real workspace_list records have no cwd field; the workspace's panes do.
    try:
        result = subprocess.run(
            ["herdr", "pane", "list", "--workspace", workspace_id],
            capture_output=True,
            text=True,
            timeout=3,
        )
        if result.returncode != 0 or not result.stdout.strip():
            return False
        panes = _herdr_entries(json.loads(result.stdout), "panes") or []
    except Exception:
        return False
    for pane in panes:
        if not isinstance(pane, dict):
            continue
        cwd = pane.get("cwd")
        if isinstance(cwd, str) and cwd and _inside_folder(cwd, folder):
            return True
    return False


def _herdr_find_workspace_id(label: str, folder: str | None = None) -> str | None:
    # `herdr workspace list` prints JSON even without a --json flag:
    # {"id": ..., "result": {"type": "workspace_list", "workspaces": [...]}}
    try:
        result = subprocess.run(
            ["herdr", "workspace", "list"], capture_output=True, text=True, timeout=3
        )
        if result.returncode != 0 or not result.stdout.strip():
            return None
        candidates = _herdr_entries(json.loads(result.stdout), "workspaces") or []

        for entry in candidates:
            if not isinstance(entry, dict):
                continue
            # entry may be {label, workspace_id} or {workspace: {label, workspace_id}}
            ws = entry.get("workspace", entry)
            if ws.get("label") != label:
                continue
            workspace_id = (
                ws.get("workspace_id")
                or entry.get("workspace_id")
                or ws.get("id")
                or entry.get("id")
            )
            if not workspace_id:
                continue
            if folder is not None and not _herdr_workspace_matches_folder(
                ws, workspace_id, folder
            ):
                continue
            return workspace_id
    except Exception:
        return None
    return None


def _herdr_ensure_server():
    # tmux `new-session` auto-starts the server; herdr `workspace create`
    # requires it. Ensure it's up before any workspace call.
    import time

    result = subprocess.run(["herdr", "status"], capture_output=True, text=True)
    combined = (result.stdout or "") + (result.stderr or "")
    if "not running" not in combined:
        return

    # start headless server detached
    try:
        subprocess.Popen(
            ["herdr", "server"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except Exception:
        return

    for _ in range(20):
        time.sleep(0.25)
        r = subprocess.run(["herdr", "status"], capture_output=True, text=True)
        c = (r.stdout or "") + (r.stderr or "")
        if "not running" not in c:
            return


def run_herdr_workspace(folder: str):
    folder = os.path.abspath(os.path.expanduser(folder))
    label = _herdr_label(folder)
    if subprocess.run(["which", "herdr"], capture_output=True).returncode != 0:
        print("herdr not found — install with: curl -fsSL https://herdr.dev/install.sh | sh", file=sys.stderr)
        sys.exit(1)

    _herdr_ensure_server()

    existing_id = _herdr_find_workspace_id(label, folder)

    if existing_id:
        focused = subprocess.run(["herdr", "workspace", "focus", existing_id], capture_output=True, text=True)
        if focused.returncode == 0:
            if not os.environ.get("HERDR_PANE_ID") and not os.environ.get("HERDR_ENV") and sys.stdin.isatty() and sys.stdout.isatty():
                os.execvp("herdr", ["herdr"])
            return
        # focus failed (maybe stale id) — fall through to create

    # create (focus makes UI jump inside herdr; outside it just creates)
    create_command = ["herdr", "workspace", "create", "--cwd", folder, "--label", label, "--focus"]
    create = subprocess.run(create_command, capture_output=True, text=True)
    # if server raced and wasn't ready, ensure and retry once
    combined = (create.stdout or "") + (create.stderr or "")
    if create.returncode != 0 and "server_not_running" in combined:
        _herdr_ensure_server()
        create = subprocess.run(create_command, capture_output=True, text=True)
    if create.returncode != 0:
        detail = ((create.stderr or "") + (create.stdout or "")).strip()
        _fail(
            f"herdr workspace create failed: {detail}"
            if detail
            else "herdr workspace create failed"
        )

    if not os.environ.get("HERDR_PANE_ID") and not os.environ.get("HERDR_ENV") and sys.stdin.isatty() and sys.stdout.isatty():
        os.execvp("herdr", ["herdr"])


def parse_args():
    parser = argparse.ArgumentParser(
        description="Select a folder and open a tmux session (or Herdr workspace with --herdr)."
    )
    parser.add_argument(
        "query", nargs="?", default=None, help="Initial fzf search term"
    )
    parser.add_argument(
        "-q",
        "--query",
        dest="explicit_query",
        default=None,
        help="Explicit fzf query flag",
    )
    parser.add_argument(
        "-1",
        "--select-1",
        action="store_true",
        help="Auto-select if only one match",
    )
    parser.add_argument(
        "--herdr",
        action="store_true",
        help="Open a Herdr workspace instead of a tmux session",
    )
    args = parser.parse_args()
    query = args.explicit_query if args.explicit_query is not None else args.query
    return query, args.select_1, args.herdr


def main():
    query, select_1, use_herdr = parse_args()

    # Direct-path shortcut: if the query itself is an existing directory,
    # skip fzf and open it directly.
    if query and os.path.isdir(os.path.expanduser(query)):
        folder = os.path.expanduser(query)
        if use_herdr:
            run_herdr_workspace(folder)
        else:
            run_tmux_session(folder)
        return

    folders = get_folders()
    subfolders = get_subfolders(folders)
    folders_str = "\n".join(subfolders)

    try:
        base_command = ["fzf"]
        if query:
            base_command.append(f"--query={query}")
        if select_1:
            base_command.extend(["--bind=change:first,enter:first", "--exit-0"])
        process = subprocess.Popen(
            base_command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True
        )

        selected, _ = process.communicate(input=folders_str)

        if process.returncode == 0:
            selected = selected.strip()
            if use_herdr:
                run_herdr_workspace(selected)
            else:
                run_tmux_session(selected)
        else:
            print("No selection made")

    except FileNotFoundError:
        print("Error: fzf is not installed")


if __name__ == "__main__":
    main()
