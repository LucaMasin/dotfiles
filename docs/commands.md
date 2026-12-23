# Command reference

`dot` works from any directory after `dot init` or `./dot link`. Before installation, use `./dot` from the repo. The global symlink resolves back to its owning checkout.

## Help

`dot`, `dot help`, and `dot --help` print command help. Each command accepts `--help`.

## Init

`dot init` installs platform tools, applies configs and machine settings, and creates `~/.local/bin/dot`.

| Option | Meaning |
| --- | --- |
| `--platform ubuntu\|omarchy\|raspberrypi` | Override platform detection. |
| `--dry-run` | Preview without writes, installs, or network changes. |
| `--skip-packages` | Skip tool installation, but still apply configs and machine settings. |
| `--desktop i3` | Add Ubuntu's optional i3 packages and configs. |
| `--configs nvim,tmux` | Select comma-separated configs. |
| `--configs all` | Select all enabled configs. |

Config selections and managed source blocks are validated before package installation. An existing foreign `~/.local/bin/dot` prevents setup from starting.

## Apply

```bash
dot apply
dot apply nvim tmux
dot apply all --dry-run
dot apply i3 --force-disabled
```

No names selects the default configs. `all` selects every enabled config and cannot be combined with names. `--force-disabled` permits explicitly selected disabled configs; it does not add disabled configs to `all`.

`apply` does not pull Git changes, install system packages, or change platform desktop settings. Selecting tmux installs TPM and its plugins, which can require network access. Applying configs does not reload running applications.

## Upgrade

```bash
dot upgrade
dot upgrade opencode herdr
dot upgrade --with neovim
dot upgrade --dry-run
```

Upgrade refreshes tools this repo installs outside the system package manager: `npm` and `pnpm` themselves (first, so later installs use them; corepack-managed pnpm is updated via corepack), `opencode`, `pi`, `claude`, `codex` (npm `@latest`), `herdr`, `starship`, `zoxide`, `uv`, `tokei`, `browser-control` (pull, install, build, link), and `heimdall` (pull, build, reinstall the agent with sudo, skipped when already current). Naming tools upgrades only those. Missing tools are skipped; `dot init` installs them. Tools resolving outside `$HOME` (apt, snap, pacman) are skipped and left to the system package manager. The npm-based tools (`npm`, `pnpm`, `opencode`, `pi`, `claude`, `codex`) are checked against npm's global prefix instead: if it is outside `$HOME`, they are skipped until `dot init` configures `~/.npm-global`. This also lets `npm` upgrade when the apt/NodeSource copy lives in `/usr`.

Neovim is opt-in because it is a source build that needs `sudo`. Use `--with neovim` or `dot upgrade neovim`. `--with apt` (or `dot upgrade apt`) runs `sudo apt update && sudo apt upgrade` on Ubuntu and Raspberry Pi OS, always first so later tools build on the updated system packages; it is skipped on Omarchy. Running `dot update` never upgrades tools.

## Update

```bash
dot update
dot update nvim
dot update --configs nvim,tmux
dot update --dry-run
```

Update runs `git pull --ff-only` in the owning checkout, then applies configs. It does not upgrade tools or reapply machine settings. `--skip-pull` skips Git and applies the local checkout.

A dry-run does not fetch incoming commits. Its config preview describes the current checkout. Config selections are validated before pulling and again before applying.

`--configs` cannot be repeated or combined with positional names. Disabled configs require a separate explicit `dot apply --force-disabled`.

## List and doctor

`dot list` lists manifest entries, their enabled state, sources, and targets. `dot list --names` prints names for completion scripts.

`dot doctor` checks default managed configs, required commands on PATH, command ownership, and TPM installation. It prints repair commands and returns a nonzero exit status when checks fail. It does not run shell configs, install plugins, or change files.

Doctor checks defaults, not every optional config. It checks tool availability, not tool versions or package-manager ownership.

## Cleanup

```bash
dot cleanup --dry-run
dot cleanup
```

`dot cleanup` prunes regenerable caches: `uv cache prune`, `go clean -cache`, `npm cache clean --force`, `pnpm store prune`, `pip cache purge`, and `apt-get clean`. It never removes project files or installed tools; caches are rebuilt or re-downloaded on demand. The apt step runs only when passwordless sudo is available and is skipped otherwise. A failed cache command is reported, the remaining steps still run, and the command exits nonzero.

On Raspberry Pi OS, `dot init` links the `dotfiles-cleanup.service` and `dotfiles-cleanup.timer` user units, enables the timer, and enables systemd lingering so it runs while logged out. The timer runs Sundays at 04:00 with up to one hour of randomized delay and catches up after downtime. On other machines, opt in with:

```bash
dot apply cleanup-service cleanup-timer
systemctl --user enable --now dotfiles-cleanup.timer
loginctl enable-linger "$USER"
```

Inspect the schedule with `systemctl --user list-timers dotfiles-cleanup.timer` and past runs with `journalctl --user-unit dotfiles-cleanup.service`.

## Edit

`dot edit` opens the repo in `$EDITOR`, defaulting to `nvim`. Whitespace-separated editor arguments are supported, such as `EDITOR='code --wait'`. Shell expressions and quoted executable paths are not evaluated.

## Link and unlink

`dot link` creates `~/.local/bin/dot` without sudo. It refuses to replace another file or another checkout's symlink.

`dot unlink` removes only the symlink owned by this checkout. Configs and backups remain unchanged. Both commands accept `--dry-run`.

The shared shell config puts `~/.npm-global/bin`, `~/.local/bin`, and `~/.bun/bin` first on PATH, in that order. In shells that load it, commands there win over system commands with the same name. Elsewhere, or if PATH changes later, another `dot` such as Graphviz can take precedence. Doctor reports this conflict. Use `/usr/bin/dot` to run a system-installed Graphviz.

## Completions

```bash
eval "$(dot completions zsh)"
eval "$(dot completions bash)"
```

Run only the command for your current shell. Zsh requires `compinit`, which the repo's zsh config already runs. The shared shell config loads these completions automatically when `~/.local/bin/dot` exists.

## Existing script entrypoints

`setup_scripts/setup.sh` remains the machine setup implementation. `scripts/dotfiles.sh` remains the manifest installer, with `install`, `validate`, `check`, and `list` commands. The installer owns the default selection.

`setup_scripts/update.sh` delegates to `dot update`. Its old platform and desktop options no longer apply; use `dot init` for machine settings.

## Project sessions

`tsesh` opens a tmux session for a project folder. `hs` and `hsesh` open a Herdr workspace instead. They are shell aliases for `scripts/tsesh.py`, not `dot` commands.

- A tmux session is reused when it has the folder's name and started in that folder. Otherwise a second session is created.
- A Herdr workspace is reused when it has the folder's name and a pane inside that folder. If every pane has left the folder, a second workspace is created.

The Herdr part has only been tested against a fake `herdr` command, not a running Herdr server. To check it, open two folders with the same name using `hs`, then open the first one again. It should return to the first workspace.
