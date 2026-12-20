# Set up a machine

## Bootstrap

```bash
curl -fsSL https://raw.githubusercontent.com/LucaMasin/dotfiles/main/auto_install.sh | bash
```

Bootstrap installs Git if missing, clones or fast-forwards `~/dotfiles`, then runs `dot init`.

To pass options through bootstrap:

```bash
curl -fsSL https://raw.githubusercontent.com/LucaMasin/dotfiles/main/auto_install.sh | bash -s -- --platform ubuntu --dry-run
```

A bootstrap dry-run prints the clone and setup actions without fetching the repo or installing Git. Use `./dot init --dry-run` inside an existing clone for a detailed setup preview.

Third-party tool installers run as isolated best-effort steps. A failed one is listed in the final summary and `setup.sh` exits with status 3, after applying configs, attempting the zsh login shell change, and (through `dot init`) linking `~/.local/bin/dot`. Fix the reported step and rerun `dot init`. Platform package installation and config application stay fatal, so a failure there stops setup before the summary. The summary also points out manual follow-ups, such as `gh auth login` for heimdall and `sudo tailscale up --ssh` when Tailscale is not logged in.

## Use an existing clone

```bash
cd ~/dotfiles
./dot init --dry-run
./dot init
```

Restart your shell after setup. `dot init` creates `~/.local/bin/dot`; the shared shell config adds that directory to PATH and loads completions. `dot init` also sets zsh as your login shell with `sudo chsh` (sudo prompts on the terminal, so this also works under `curl | bash`); log out and back in for it to take effect.

Use `--platform ubuntu`, `--platform omarchy`, or `--platform raspberrypi` only when detection needs an override.

## Select configs or skip packages

```bash
./dot init --skip-packages
./dot init --configs nvim,tmux
dot apply nvim tmux
```

`init --configs` selects configs, not system packages. It still installs the platform's full tool set unless you pass `--skip-packages`.

`init --skip-packages` still applies platform-specific machine settings. `apply` does not change those settings.

## Ubuntu

Setup uses apt, the GitHub CLI and NodeSource repositories, Snap for Yazi and Obsidian, and user installers. Node.js 24 includes npm. Neovim is built from the latest stable release in `~/repos/neovim`.

The apt package list is in `setup_scripts/setup.sh`. It includes `libnspr4` and `libnss3` for Playwright Chromium. OpenCode, Pi, Claude Code, and Codex use npm, Herdr and Tailscale use their official installers, and browser-control is built from source. Tailscale also enables `tailscaled` via systemd.

Go is installed from the platform package repository (`golang-go` on Ubuntu and Raspberry Pi OS, `go` on Omarchy). The available version depends on that repository; `--skip-packages` skips it. On Windows, setup installs Go through Scoop; see [Windows setup](windows.md).

To install the optional i3 desktop and its configs:

```bash
dot init --platform ubuntu --desktop i3
```

The i3 option is Ubuntu-only. It applies `i3 polybar alacritty rofi picom` in addition to your selected configs.

## Omarchy

Setup installs native packages with `omarchy pkg add` (including `tailscale`), builds Neovim, and installs the shared user tools. It enables `tailscaled` via systemd.

Setup also changes these machine settings:

- Sets zsh in `~/.config/uwsm/env` when that file exists.
- Selects Ghostty in `~/.config/xdg-terminals.list`, with Alacritty as fallback.
- Sets Ghostty font size to 10.
- Sets Hyprland monitor scale to 1 and enables the scrolling layout.
- Reloads Hyprland when `hyprctl` is available.

Use `dot apply` for config-only changes. Legacy i3 and Alacritty configs remain disabled by default.

## Raspberry Pi OS

Support requires a Pi 4 or Pi 5, architecture `aarch64`, and OS codename `trixie`.

Setup uses apt and the GitHub CLI and NodeSource repositories. It builds Neovim and installs Yazi using the upstream ARM64 `.deb` through apt. It installs uv, OpenCode, Pi, Claude Code, Codex, Herdr, and browser-control through their shared user installation paths. It installs Tailscale with the official installer and enables `tailscaled` via systemd.

Obsidian has no ARM64 `.deb` or Flatpak, so setup downloads the pinned ARM64 AppImage (`Obsidian-<version>-arm64.AppImage` from the [official GitHub releases](https://github.com/obsidianmd/obsidian-releases)) into `~/Applications`. The version matches the pin in the repo launcher `.local/bin/obsidian`, which the `obsidian-bin` config links together with the `obsidian-desktop` menu entry and the `obsidian-icon` picture. These three configs join the default selection on Raspberry Pi only; `dot apply` selects them explicitly otherwise.

Setup also links the `cleanup-service` and `cleanup-timer` user units (even for an explicit `--configs` selection), enables `dotfiles-cleanup.timer`, and enables systemd lingering. The timer prunes regenerable caches every Sunday at 04:00 with up to one hour of randomized delay, catches up after downtime, and keeps running while you are logged out. Run the same cleanup on demand with `dot cleanup`; see [Cleanup](commands.md#cleanup).

Setup also installs and enables `systemd-resolved` and links `/etc/resolv.conf` to its stub. Without a resolver daemon, Tailscale and NetworkManager fight over `/etc/resolv.conf` and DNS eventually breaks (see [Fix DNS failing on Raspberry Pi OS](troubleshooting.md#fix-dns-failing-on-raspberry-pi-os)). A drop-in turns off resolved's mDNS and LLMNR so avahi keeps mDNS. On a machine that still has the old layout, the first `dot init` restarts NetworkManager and `tailscaled`, which drops Tailscale SSH sessions; run it from the local console, or over SSH to the LAN IP inside `tmux`.

## AI coding tools

All supported Linux platforms install OpenCode, the [Pi coding agent](https://github.com/earendil-works/pi), Claude Code, and [Codex CLI](https://github.com/openai/codex) by default. Missing commands are installed with npm without sudo. A prefix outside your home is changed to `~/.npm-global`, which the shared shell config adds to PATH. Pi uses `--ignore-scripts`, as recommended upstream; OpenCode and Claude Code pass `--allow-scripts` for their own postinstall steps, and Codex CLI uses the `@openai/codex` package. Existing commands are left alone, so Omarchy's default Codex wrapper is kept; `--skip-packages` skips these installs. On Windows, setup installs Codex CLI with Scoop and Claude Code with its official installer; see [Windows setup](windows.md).

The default `opencode` config uses OpenCode's built-in **Claude Agent** provider (OpenCode 2.2.3 or later; it replaces the archived `@openchamber/opencode-claude` plugin). Requests go through the local `claude` CLI using your Claude subscription. The `poteto`, `ui`, and `plan` agents use the `claude-agent/sonnet` and `claude-agent/opus` aliases, which follow the latest Sonnet and Opus that your `claude` CLI offers. Your existing OpenCode default and agent models do not change.

The `claude-agent/sonnet` alias has a 200,000-token context limit for OpenCode's automatic compaction, including when used by `poteto` and `ui`. With the default 15% buffer, compaction starts around 170,000 tokens, not at exactly 200,000. This is a model-wide setting, so it also applies to other agents using that alias; Opus and other model IDs retain their own limits.

To roll this out after these changes have been pushed, run on each machine:

```bash
cd ~/dotfiles
git pull --ff-only
./dot init --dry-run
./dot init
```

`dot init` runs the full platform setup, including machine settings on Omarchy. `dot update` only pulls and applies configs; it does not install missing tools. If Pi and Claude Code are already installed, `dot update` is enough to deploy the OpenCode config.

### Authenticate after init

Restart your shell, then sign in on each machine:

```bash
pi --version
claude --version
claude auth login --claudeai
claude auth status
codex --version
```

In OpenCode, run `/connect` and choose **Claude Agent** once per machine. The connection loads the model list from your local Claude CLI and account. The configured Sonnet alias may appear before connection, but still requires it to work. In Pi, use `/login` to connect a provider. For Codex, run `codex` and choose **Sign in with ChatGPT**, or configure an API key.

Claude, Pi, and Codex credentials stay local. Do not copy them into this repo. OpenCode never reads Claude Code's saved login; it only runs your `claude`. Requests count toward your plan's limits. The built-in Anthropic provider is API-key only and has no plan sign-in, so use Claude Agent for the plan. `OPENCODE_CLAUDE_PATH` overrides which `claude` runs.

## Tailscale

`dot init` installs Tailscale on all platforms (official installer on Ubuntu/Raspberry Pi OS, `omarchy pkg add tailscale` on Omarchy) and enables `tailscaled`. Login stays manual per machine:

```bash
sudo systemctl enable --now tailscaled
sudo tailscale up --ssh
tailscale status
tailscale ip -4
```

Approve the printed login URL in the browser. If it expires, run `sudo tailscale up --ssh` again. The final setup summary reminds you when Tailscale is installed but still logged out. `dot doctor` checks for `tailscale`; upgrade it with the system package manager, not `dot upgrade`.

The `--ssh` flag advertises Tailscale SSH on the node. Access itself is granted in the admin console under Access controls (tailnet policy); then connect from another tailnet node with `tailscale ssh <user>@<host>`.

## GitHub CLI

`dot init` installs `gh` on all platforms (apt repo on Ubuntu/Raspberry Pi OS, `github-cli` package on Omarchy). Authentication stays manual per machine:

```bash
gh auth login
gh auth status
```

Use the interactive prompts (GitHub.com, HTTPS, browser login). Credentials stay local, never in this repo. If scopes expire, run `gh auth refresh` or `gh auth login` again.

## Heimdall agent

`dot init` installs the agent of [Heimdall](https://github.com/LucaMasin/heimdall), a private fleet monitor that reports CPU, memory, disk, network and temperature stats to a server on the tailnet (`http://heimdall`). It runs on Ubuntu, Omarchy and Raspberry Pi OS with systemd, after Tailscale, and is skipped with a message otherwise (including `--skip-packages`).

Setup clones `LucaMasin/heimdall` into `~/repos/heimdall` with `gh`, builds it with `make build-all`, and runs the repo's `scripts/install-local.sh agent`, which installs `/usr/local/bin/heimdall` and the `heimdall-agent` systemd unit with sudo. Requirements:

- `gh auth login` must have been done first, because the repo is private. Without it, setup prints a warning and skips heimdall, and the final summary repeats the follow-up; rerun `dot init` after authenticating.
- `go` and `make` come from the platform packages. The repo's `go.mod` may need a newer Go than the package provides; Go downloads the required toolchain on first build, which needs network access.
- On Windows, `dot init --heimdall` installs the agent as a service instead; see [windows.md](windows.md#heimdall-agent).
- The agent only reports once the machine is logged into Tailscale (`sudo tailscale up --ssh`) and can reach `http://heimdall`. Until then the unit retries and logs failures at most once a minute.

If the machine also runs `heimdall-server` (the server host), setup and upgrade install `server agent` together, because both share one binary and the server must not lag the agent's protocol. First-time server setup (Tailscale auth key in `/etc/heimdall/server.env`) is manual; see `docs/deployment.md` in the heimdall repo.

`dot upgrade heimdall` pulls the repo, rebuilds, and reinstalls and restarts the units, unless `heimdall version` already matches the checkout (a rebuild restarts the server and clears its graph history). It skips when heimdall is not installed or `~/repos/heimdall` is missing. Check with:

```bash
systemctl is-active heimdall-agent
heimdall version
journalctl -u heimdall-agent -n 20
```

## Browser automation

Use the dedicated automation Chromium profile, not a personal browser. The launcher picks a Playwright Chromium when present and otherwise falls back to a system Chromium-family browser (`chromium`, `google-chrome-stable`, `brave-browser`), loads the unpacked extension, and keeps an isolated profile in `~/.browser-control/chromium`:

```bash
~/scripts/browser-control-chromium.sh
browser-control doctor
browser-control execute 'return page.url()'
```

The launcher unsets `DBUS_SESSION_BUS_ADDRESS`: on some hosts Chromium's network stack stalls on every request, loopback included, when it inherits the desktop session bus, and the automation profile needs no portals. It also auto-detects `WAYLAND_DISPLAY` so it can start from a plain login shell. If a Playwright browser build is preferred, install it in an environment with Playwright (`python -m playwright install chromium`).

Setup builds browser-control in `~/repos/browser-control` and exposes it through `bun link`. The repo is public and is cloned over HTTPS, so `gh` authentication is not required. `dot upgrade browser-control` updates it, or do it manually:

```bash
git -C ~/repos/browser-control pull --ff-only
cd ~/repos/browser-control
pnpm install
pnpm build
```

Restart the automation browser afterward to load the rebuilt extension.
