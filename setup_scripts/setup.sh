#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
DOTFILES_DIR="$(cd -- "$SCRIPT_DIR/.." && pwd)"
PLATFORM=""
DRY_RUN=false
SKIP_PACKAGES=false
DESKTOP="none"
CONFIGS=()
NODE_MAJOR=24
NEOVIM_REPOSITORY="https://github.com/neovim/neovim.git"
HEIMDALL_REPOSITORY="LucaMasin/heimdall"
HEIMDALL_DIR="$HOME/repos/heimdall"
# Mirrors scripts/dotfiles.sh DEFAULT_CONFIGS so platform mixins below can
# append machine-specific configs; tests assert both lists stay in sync.
DEFAULT_SETUP_CONFIGS=(zsh nvim tmux herdr scripts agents opencode opencode-commands opencode-rules starship git)
# Obsidian ships Linux ARM64 only as an AppImage; the repo launcher
# executes this exact filename, so bump it together with .local/bin/obsidian.
OBSIDIAN_VERSION="1.14.4"
OBSIDIAN_CONFIGS=(obsidian-bin obsidian-desktop obsidian-icon)
# Weekly cache cleanup units; added on Raspberry Pi regardless of the rest of
# the selection because a full SD card breaks the whole machine.
CLEANUP_CONFIGS=(cleanup-service cleanup-timer)
# Third-party tool installs are best effort: failures are reported at the end
# and make setup exit with this status so `dot init` still links the command.
FAILED_STEPS=()
PARTIAL_SETUP_STATUS=3

UBUNTU_PACKAGES=(
  zsh
  tmux
  git
  golang-go
  fzf
  ripgrep
  btop
  net-tools
  snapd
  pipx
  curl
  wget
  unzip
  ninja-build
  gettext
  cmake
  build-essential
  python3-venv
  libnspr4
  libnss3
)

UBUNTU_I3_PACKAGES=(
  i3
  polybar
  alacritty
  rofi
  picom
)

OMARCHY_PACKAGES=(
  zsh
  tmux
  git
  go
  fzf
  ripgrep
  btop
  zoxide
  starship
  yazi
  tokei
  uv
  python-pipx
  github-cli
  ghostty
  nodejs
  npm
  pnpm
  bun
  base-devel
  cmake
  ninja
  gettext
  unzip
  nspr
  nss
  tailscale
)

RASPBERRYPI_PACKAGES=(
  zsh
  tmux
  git
  golang-go
  fzf
  ripgrep
  btop
  net-tools
  pipx
  curl
  wget
  unzip
  ninja-build
  gettext
  cmake
  build-essential
  python3-venv
  fd-find
  starship
  zoxide
  tokei
  libnspr4
  libnss3
  systemd-resolved
)

usage() {
  cat <<EOF
Usage:
  ${0##*/} [--platform ubuntu|omarchy|raspberrypi] [--dry-run] [--skip-packages] [--desktop i3] [--configs list|all]

Options:
  --platform       Target platform. Auto-detected when omitted.
  --dry-run        Print actions without changing the system.
  --skip-packages  Apply configs without installing packages.
  --desktop i3     Install Ubuntu i3 desktop packages and configs.
  --configs        Comma-separated config packages, or all enabled packages.
  -h, --help       Show this help.
EOF
}

die() {
  printf 'error: %s\n' "$*" >&2
  exit 1
}

run() {
  if [[ $DRY_RUN == true ]]; then
    printf 'dry-run:'
    printf ' %q' "$@"
    printf '\n'
  else
    "$@"
  fi
}

run_shell() {
  local description="$1"
  local command="$2"

  if [[ $DRY_RUN == true ]]; then
    printf 'dry-run: %s\n' "$description"
  else
    # A fresh bash does not inherit pipefail, and the installers routinely
    # pipe downloads into sh: without it a failed download exits 0.
    bash -o pipefail -c "$command"
  fi
}

# Runs one best-effort tool step in a subshell with errexit, so a failure
# stops that step (even mid-pipeline) without stopping setup. Errexit is
# explicitly disabled around the call because bash ignores it inside
# functions invoked from an `if`, `||`, or `&&` list.
optional_step() {
  local name="$1" status
  shift

  set +e
  (
    set -e
    "$@"
  )
  status=$?
  set -e

  if ((status != 0)); then
    FAILED_STEPS+=("$name")
    printf 'warning: %s failed; continuing setup\n' "$name" >&2
  fi
}

path_is_foreign_for_clone() {
  local dir="$1"
  [[ -e $dir || -L $dir ]] || return 1
  [[ -d $dir ]] || return 0
  [[ -e $dir/.git || -L $dir/.git ]] && return 1
  [[ -n $(ls -A -- "$dir" 2>/dev/null) ]]
}

git_clone_healthy() {
  local dir="$1"
  [[ -e $dir/.git || -L $dir/.git ]] || return 1
  git -C "$dir" rev-parse --verify HEAD >/dev/null 2>&1
}

move_broken_clone() {
  local dir="$1" base backup suffix=0
  base="${dir}.broken-$(date +%Y%m%d-%H%M%S)"
  backup="$base"
  while [[ -e $backup || -L $backup ]]; do
    suffix=$((suffix + 1))
    backup="$base-$suffix"
  done
  printf 'Moving broken clone %s to %s\n' "$dir" "$backup"
  run mv -- "$dir" "$backup"
}

detect_platform() {
  if command -v omarchy >/dev/null 2>&1; then
    printf 'omarchy\n'
    return 0
  fi

  if [[ -r /etc/os-release ]]; then
    # shellcheck disable=SC1091
    source /etc/os-release
    case "${ID:-}" in
      ubuntu) printf 'ubuntu\n'; return 0 ;;
    esac
  fi

  if is_supported_raspberrypi; then
    printf 'raspberrypi\n'
    return 0
  fi

  return 1
}

is_supported_raspberrypi() {
  local model codename
  local VERSION_CODENAME=""
  local DEBIAN_CODENAME=""

  [[ "$(uname -m)" == "aarch64" ]] || return 1
  [[ -r /proc/device-tree/model ]] || return 1

  model="$(tr -d '\0' </proc/device-tree/model 2>/dev/null || true)"
  case "$model" in
    "Raspberry Pi 4"*|"Raspberry Pi 5"*) ;;
    *) return 1 ;;
  esac

  [[ -r /etc/os-release ]] || return 1
  # shellcheck disable=SC1091
  source /etc/os-release
  codename="${VERSION_CODENAME:-$DEBIAN_CODENAME}"
  [[ $codename == trixie ]]
}

parse_configs() {
  local raw="$1"

  [[ -n $raw && $raw != ,* && $raw != *, && $raw != *,,* ]] || die '--configs requires nonempty comma-separated config names'
  if [[ $raw == all ]]; then
    CONFIGS=(all)
    return 0
  fi

  IFS=',' read -r -a CONFIGS <<<"$raw"
}

configure_github_cli_apt_repo() {
  local keyring="/etc/apt/keyrings/githubcli-archive-keyring.gpg"
  local source_list="/etc/apt/sources.list.d/github-cli.list"

  if [[ -e $keyring && -e $source_list ]]; then
    printf 'GitHub CLI apt repository already configured\n'
    return 0
  fi

  printf 'Configuring GitHub CLI apt repository\n'
  if ! command -v wget >/dev/null 2>&1; then
    run sudo apt update
    run sudo apt install -y wget
  fi

  run sudo mkdir -p -m 755 /etc/apt/keyrings
  run_shell \
    'install GitHub CLI apt keyring' \
    'out="$(mktemp)" && wget -nv -O"$out" https://cli.github.com/packages/githubcli-archive-keyring.gpg && cat "$out" | sudo tee /etc/apt/keyrings/githubcli-archive-keyring.gpg >/dev/null && rm -f "$out"'
  run sudo chmod go+r /etc/apt/keyrings/githubcli-archive-keyring.gpg
  run sudo mkdir -p -m 755 /etc/apt/sources.list.d
  run_shell \
    'write GitHub CLI apt source list' \
    'printf "deb [arch=%s signed-by=/etc/apt/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main\n" "$(dpkg --print-architecture)" | sudo tee /etc/apt/sources.list.d/github-cli.list >/dev/null'
}

configure_nodesource_apt_repo() {
  local keyring="/etc/apt/keyrings/nodesource.gpg"
  local source_list="/etc/apt/sources.list.d/nodesource.list"
  local repo_line="deb [signed-by=$keyring] https://deb.nodesource.com/node_${NODE_MAJOR}.x nodistro main"

  if [[ -e $keyring && -e $source_list ]] && grep -Fxq "$repo_line" "$source_list"; then
    printf 'NodeSource apt repository already configured\n'
    return 0
  fi

  printf 'Configuring NodeSource apt repository for Node.js %s\n' "$NODE_MAJOR"
  run sudo apt update
  run sudo apt install -y ca-certificates curl gnupg

  run sudo mkdir -p -m 755 /etc/apt/keyrings
  run_shell \
    'install NodeSource apt keyring' \
    'out="$(mktemp)" && curl -fsSL https://deb.nodesource.com/gpgkey/nodesource-repo.gpg.key -o"$out" && gpg --dearmor <"$out" | sudo tee /etc/apt/keyrings/nodesource.gpg >/dev/null && rm -f "$out"'
  run sudo chmod go+r /etc/apt/keyrings/nodesource.gpg
  run sudo mkdir -p -m 755 /etc/apt/sources.list.d
  run_shell \
    'write NodeSource apt source list' \
    "printf '%s\n' '$repo_line' | sudo tee /etc/apt/sources.list.d/nodesource.list >/dev/null"
}

install_ubuntu_packages() {
  local packages=("${UBUNTU_PACKAGES[@]}")

  [[ $SKIP_PACKAGES == false ]] || { printf 'Skipping package installation\n'; return 0; }

  if [[ $DESKTOP == i3 ]]; then
    packages+=("${UBUNTU_I3_PACKAGES[@]}")
  fi

  configure_github_cli_apt_repo
  configure_nodesource_apt_repo
  packages+=(gh nodejs)

  printf 'Installing Ubuntu packages\n'
  run sudo apt update
  run sudo apt install -y "${packages[@]}"

  optional_step 'install Neovim from source' install_neovim_from_source
  install_user_tools
}

install_neovim_from_source() {
  local repo_dir="$HOME/repos/neovim"
  local runtime_dir="/usr/local/share/nvim/runtime"
  local tag

  printf 'Building the latest stable Neovim release from source\n'
  if [[ $DRY_RUN == true ]]; then
    printf 'dry-run: resolve the latest stable Neovim tag from %s\n' "$NEOVIM_REPOSITORY"
    printf 'dry-run: clone or update the resolved tag in %s\n' "$repo_dir"
    printf 'dry-run: sudo make distclean && sudo rm -rf %s && make CMAKE_BUILD_TYPE=Release && sudo cmake --install build\n' "$runtime_dir"
    return 0
  fi

  tag="$(latest_neovim_tag)" || die 'could not resolve the latest stable Neovim release tag'
  printf 'Using Neovim %s\n' "$tag"

  mkdir -p -- "$HOME/repos"
  if path_is_foreign_for_clone "$repo_dir"; then
    die "$repo_dir exists but is not a git repository; refusing to replace it"
  fi
  if [[ -e $repo_dir/.git || -L $repo_dir/.git ]] && ! git_clone_healthy "$repo_dir"; then
    move_broken_clone "$repo_dir"
  fi
  if [[ -e $repo_dir/.git || -L $repo_dir/.git ]]; then
    git -C "$repo_dir" fetch --force --tags origin
    git -C "$repo_dir" checkout --detach "$tag"
  else
    git clone --branch "$tag" --depth 1 "$NEOVIM_REPOSITORY" "$repo_dir"
  fi

  sudo make -C "$repo_dir" distclean
  sudo rm -rf -- "$runtime_dir"
  make -C "$repo_dir" CMAKE_BUILD_TYPE=Release
  sudo cmake --install "$repo_dir/build"
}

latest_neovim_tag() {
  local tag

  tag="$(
    git ls-remote --tags --refs "$NEOVIM_REPOSITORY" |
      while IFS=$'\t' read -r _ ref; do
        tag="${ref#refs/tags/}"
        [[ $tag =~ ^v[0-9]+\.[0-9]+\.[0-9]+$ ]] && printf '%s\n' "$tag"
      done |
      sort -V |
      tail -n 1
  )"

  [[ -n $tag ]] || return 1
  printf '%s\n' "$tag"
}

install_user_tools() {
  if ! command -v starship >/dev/null 2>&1; then
    optional_step 'install Starship' run_shell 'install Starship' 'curl -sS https://starship.rs/install.sh | sh -s -- -y'
  else
    printf 'Starship already installed\n'
  fi

  if ! command -v zoxide >/dev/null 2>&1; then
    optional_step 'install zoxide' run_shell 'install zoxide' 'curl -sSfL https://raw.githubusercontent.com/ajeetdsouza/zoxide/main/install.sh | sh'
  else
    printf 'zoxide already installed\n'
  fi

  if ! command -v uv >/dev/null 2>&1; then
    optional_step 'install uv' run_shell 'install uv' 'curl -LsSf https://astral.sh/uv/install.sh | sh'
  else
    printf 'uv already installed\n'
  fi

  optional_step 'install yazi' install_yazi_from_snap
  optional_step 'install obsidian' install_obsidian_from_snap

  if ! command -v cargo >/dev/null 2>&1; then
    optional_step 'install Rust toolchain' run_shell 'install Rust toolchain' 'curl --proto "=https" --tlsv1.3 https://sh.rustup.rs -sSf | sh -s -- -y'
  else
    printf 'Rust toolchain already installed\n'
  fi

  optional_step 'install tokei' install_cargo_tool tokei tokei

  if command -v pipx >/dev/null 2>&1 && ! command -v poetry >/dev/null 2>&1; then
    optional_step 'install poetry' run pipx install poetry
  fi

  install_ai_tools
  optional_step 'install browser-control' install_browser_control
  optional_step 'install Herdr' install_herdr
  optional_step 'install Tailscale' install_tailscale
  optional_step 'enable tailscaled' enable_tailscaled
  optional_step 'install heimdall' install_heimdall
}

install_yazi_from_snap() {
  if command -v yazi >/dev/null 2>&1; then
    printf 'yazi already installed\n'
    return 0
  fi

  run sudo snap install yazi --classic
}

install_obsidian_from_snap() {
  if [[ -x /snap/bin/obsidian ]]; then
    printf 'obsidian already installed\n'
    return 0
  fi

  if command -v obsidian >/dev/null 2>&1; then
    local resolved
    resolved="$(readlink -f -- "$(command -v obsidian)" 2>/dev/null || true)"
    # ~/.local/bin/obsidian is this repo's delegating wrapper, not a real
    # install, so only a binary elsewhere counts as already installed.
    if [[ $resolved != "$HOME/.local/bin/obsidian" ]]; then
      printf 'obsidian already installed\n'
      return 0
    fi
  fi

  run sudo snap install obsidian --classic
}

install_cargo_tool() {
  local command_name="$1"
  shift

  if command -v "$command_name" >/dev/null 2>&1; then
    printf '%s already installed\n' "$command_name"
    return 0
  fi

  run_shell \
    "install $command_name with cargo" \
    "source \"$HOME/.cargo/env\" 2>/dev/null || true; cargo install --locked $*"
}

install_ai_tools() {
  optional_step 'install OpenCode' install_npm_tool opencode @opencode/cli --allow-scripts=@opencode/cli
  optional_step 'install Pi' install_npm_tool pi @earendil-works/pi-coding-agent --ignore-scripts
  optional_step 'install Claude Code' install_npm_tool claude @anthropic-ai/claude-code --allow-scripts=@anthropic-ai/claude-code
  optional_step 'install Codex' install_npm_tool codex @openai/codex
}

install_npm_tool() {
  local command_name="$1" package="$2"
  shift 2

  if command -v "$command_name" >/dev/null 2>&1; then
    printf '%s already installed\n' "$command_name"
    return 0
  fi

  if [[ $DRY_RUN == true ]]; then
    printf 'dry-run: configure a user-owned npm prefix if the current prefix is outside $HOME\n'
    run npm install -g "$package" "$@"
    return 0
  fi

  # Switch to a user-owned npm prefix when the default points outside
  # $HOME (e.g. /usr on apt-installed Node), so the global install
  # does not require sudo.
  local prefix
  prefix="$(npm config get prefix 2>/dev/null || true)"
  if [[ -n "$prefix" && "$prefix" != "$HOME"/* ]]; then
    run mkdir -p "$HOME/.npm-global"
    run npm config set prefix "$HOME/.npm-global"
    printf 'configured npm prefix to %s (previous %s was outside $HOME)\n' "$HOME/.npm-global" "$prefix"
  fi

  run npm install -g "$package" "$@"
}

ensure_pnpm() {
  if command -v pnpm >/dev/null 2>&1; then
    printf 'pnpm already installed\n'
    return 0
  fi

  if [[ $DRY_RUN == true ]]; then
    printf 'dry-run: install pnpm (corepack when available, otherwise npm)\n'
    return 0
  fi

  local prefix
  if command -v corepack >/dev/null 2>&1; then
    prefix="$(npm config get prefix 2>/dev/null || true)"
    if [[ -z "$prefix" ]]; then
      prefix="$HOME/.npm-global"
    fi
    if [[ "$prefix" != "$HOME"/* ]]; then
      install_npm_tool pnpm pnpm
    else
      run_shell 'enable pnpm via corepack' "corepack enable --install-directory \"$prefix/bin\" pnpm"
    fi
  else
    install_npm_tool pnpm pnpm
  fi

  prefix="$(npm config get prefix 2>/dev/null || true)"
  prefix="${prefix:-$HOME/.npm-global}"
  case ":$PATH:" in
    *":$prefix/bin:"*) ;;
    *) export PATH="$prefix/bin:$PATH" ;;
  esac

  hash -r 2>/dev/null || true
  command -v pnpm >/dev/null 2>&1 || die 'pnpm installation failed; install pnpm manually then rerun dot init'
}

ensure_bun() {
  if command -v bun >/dev/null 2>&1; then
    printf 'bun already installed\n'
    return 0
  fi

  if [[ $DRY_RUN == true ]]; then
    printf 'dry-run: install bun\n'
    return 0
  fi

  run_shell 'install bun' 'curl -fsSL https://bun.sh/install | bash'
  case ":$PATH:" in
    *":$HOME/.bun/bin:"*) ;;
    *) export PATH="$HOME/.bun/bin:$PATH" ;;
  esac

  hash -r 2>/dev/null || true
  command -v bun >/dev/null 2>&1 || die 'bun installation failed; install bun manually then rerun dot init'
}

install_browser_control() {
  if command -v browser-control >/dev/null 2>&1; then
    printf 'browser-control already installed\n'
    return 0
  fi

  printf 'Installing browser-control\n'

  ensure_pnpm
  ensure_bun

  local repo_dir="$HOME/repos/browser-control"
  local clone_needed=false
  run mkdir -p -- "$HOME/repos"
  if path_is_foreign_for_clone "$repo_dir"; then
    die "$repo_dir exists but is not a git repository; refusing to replace it"
  fi
  if [[ -e $repo_dir/.git || -L $repo_dir/.git ]]; then
    if ! git_clone_healthy "$repo_dir"; then
      move_broken_clone "$repo_dir"
      clone_needed=true
    fi
  else
    clone_needed=true
  fi
  if [[ $clone_needed == true ]]; then
    run_shell 'clone browser-control repo' "git clone https://github.com/anomalyco/browser-control.git '$repo_dir'"
  else
    run_shell 'update browser-control repo' "git -C '$repo_dir' pull --ff-only"
  fi

  run_shell 'install browser-control dependencies' "(cd '$repo_dir' && pnpm_config_update_notifier=false pnpm install)"
  run_shell 'build browser-control' "(cd '$repo_dir' && pnpm build)"
  run_shell 'link browser-control globally' "(cd '$repo_dir' && bun link)"
  hash -r 2>/dev/null || true

  if [[ $DRY_RUN == false ]] && ! command -v browser-control >/dev/null 2>&1; then
    case ":$PATH:" in
      *":$HOME/.bun/bin:"*) ;;
      *) export PATH="$HOME/.bun/bin:$PATH" ;;
    esac
    hash -r 2>/dev/null || true
  fi
  if [[ $DRY_RUN == false ]] && ! command -v browser-control >/dev/null 2>&1; then
    die 'browser-control build finished but the command is not on PATH; ensure ~/.bun/bin is on PATH then rerun dot init'
  fi

  printf 'Load the unpacked extension from %s/extension/dist in your Chromium-family browser, then run `browser-control execute` to start the relay.\n' "$repo_dir"
}

# Heimdall's agent pushes host stats to the tailnet's heimdall server. The
# repo is private, so cloning needs an authenticated gh; without one this
# warns and skips instead of failing the whole setup.
heimdall_prerequisites() {
  # DOTFILES_SYSTEMD_DIR exists so tests can fake a systemd host.
  if [[ ! -d ${DOTFILES_SYSTEMD_DIR:-/run/systemd/system} ]] || ! command -v systemctl >/dev/null 2>&1; then
    printf 'heimdall: systemd is not running, skipping\n'
    return 1
  fi
  local tool
  for tool in go make; do
    if ! command -v "$tool" >/dev/null 2>&1; then
      printf 'heimdall: %s not found, skipping (install it, then rerun)\n' "$tool"
      return 1
    fi
  done
}

# Builds both architectures (cheap, static) and installs the binary and unit
# with the repo's own script. A host that also runs the server gets both
# components, because they share one binary and the server must not lag the
# agent's wire protocol.
build_install_heimdall() {
  local components=agent
  if systemctl cat heimdall-server.service >/dev/null 2>&1; then
    components="server agent"
  fi
  run_shell 'build heimdall' "(cd '$HEIMDALL_DIR' && make build-all)"
  run_shell "install heimdall ($components) and restart its units (sudo)" \
    "(cd '$HEIMDALL_DIR' && scripts/install-local.sh $components)"
}

install_heimdall() {
  if command -v heimdall >/dev/null 2>&1; then
    printf 'heimdall already installed\n'
    return 0
  fi

  printf 'Installing heimdall agent\n'
  heimdall_prerequisites || return 0

  local clone_needed=false
  if path_is_foreign_for_clone "$HEIMDALL_DIR"; then
    die "$HEIMDALL_DIR exists but is not a git repository; refusing to replace it"
  fi
  if [[ -e $HEIMDALL_DIR/.git || -L $HEIMDALL_DIR/.git ]]; then
    if ! git_clone_healthy "$HEIMDALL_DIR"; then
      clone_needed=true
    fi
  else
    clone_needed=true
  fi
  if [[ $clone_needed == true ]]; then
    if [[ $DRY_RUN == false ]] && { ! command -v gh >/dev/null 2>&1 || ! gh auth status >/dev/null 2>&1; }; then
      printf 'heimdall: gh is not authenticated (the repo is private); run `gh auth login`, then rerun dot init\n'
      return 0
    fi
    if [[ -e $HEIMDALL_DIR/.git || -L $HEIMDALL_DIR/.git ]]; then
      move_broken_clone "$HEIMDALL_DIR"
    fi
    run mkdir -p -- "$HOME/repos"
    run_shell 'clone heimdall repo' "gh repo clone '$HEIMDALL_REPOSITORY' '$HEIMDALL_DIR'"
  else
    run_shell 'update heimdall repo' "git -C '$HEIMDALL_DIR' pull --ff-only"
  fi

  build_install_heimdall
  printf 'The agent pushes to http://heimdall once this machine is logged into Tailscale (tailscale up --ssh).\n'
}

install_herdr() {
  if command -v herdr >/dev/null 2>&1; then
    printf 'herdr already installed\n'
    return 0
  fi

  run_shell 'install Herdr' 'curl -fsSL https://herdr.dev/install.sh | sh'
}

install_tailscale() {
  if command -v tailscale >/dev/null 2>&1; then
    printf 'tailscale already installed\n'
    return 0
  fi

  run_shell 'install Tailscale' 'curl -fsSL https://tailscale.com/install.sh | sudo sh'
}

enable_tailscaled() {
  command -v systemctl >/dev/null 2>&1 || return 0

  run sudo systemctl enable --now tailscaled
}

install_omarchy_packages() {
  [[ $SKIP_PACKAGES == false ]] || { printf 'Skipping package installation\n'; return 0; }

  command -v omarchy >/dev/null 2>&1 || die 'omarchy command not found'

  printf 'Installing Omarchy packages\n'
  run omarchy pkg add "${OMARCHY_PACKAGES[@]}"
  optional_step 'install Neovim from source' install_neovim_from_source
  install_ai_tools
  optional_step 'install browser-control' install_browser_control
  optional_step 'install Herdr' install_herdr
  optional_step 'enable tailscaled' enable_tailscaled
  optional_step 'install heimdall' install_heimdall
}

install_raspberrypi_packages() {
  local packages=("${RASPBERRYPI_PACKAGES[@]}")

  [[ $SKIP_PACKAGES == false ]] || { printf 'Skipping package installation\n'; return 0; }

  configure_github_cli_apt_repo
  configure_nodesource_apt_repo
  packages+=(gh nodejs)

  printf 'Installing Raspberry Pi packages\n'
  run sudo apt update
  run sudo apt install -y "${packages[@]}"

  configure_systemd_resolved
  optional_step 'install Neovim from source' install_neovim_from_source
  install_pi_user_tools
}

# Obsidian has no ARM64 .deb or Flatpak, so the Pi installs the official
# pinned ARM64 AppImage into ~/Applications; the repo launcher runs it and
# the manifest links the menu entry and icon.
install_obsidian_appimage() {
  local filename="Obsidian-${OBSIDIAN_VERSION}-arm64.AppImage"
  local target="$HOME/Applications/$filename"
  local url="https://github.com/obsidianmd/obsidian-releases/releases/download/v${OBSIDIAN_VERSION}/$filename"

  if [[ -x $target ]]; then
    printf 'obsidian already installed (%s)\n' "$filename"
    return 0
  fi

  run mkdir -p -- "$HOME/Applications"
  run curl -fsSL -o "$target" "$url"
  run chmod +x "$target"
}

# Raspberry Pi's default config selection adds the Obsidian AppImage
# launcher, menu entry, and icon; an explicit --configs selection wins.
# The cache cleanup units are added on Raspberry Pi even for an explicit
# selection, because the timer is machine maintenance rather than a desktop
# preference.
add_platform_configs() {
  local -n configs_ref=$1
  local config

  if ((${#configs_ref[@]} == 0)); then
    configs_ref=("${DEFAULT_SETUP_CONFIGS[@]}")
    if [[ $PLATFORM == raspberrypi ]]; then
      configs_ref+=("${OBSIDIAN_CONFIGS[@]}")
    fi
  fi

  [[ $PLATFORM == raspberrypi && ${configs_ref[0]:-} != all ]] || return 0
  for config in "${CLEANUP_CONFIGS[@]}"; do
    if [[ " ${configs_ref[*]} " != *" $config "* ]]; then
      configs_ref+=("$config")
    fi
  done
}

# Raspberry Pi OS has no resolver daemon, so tailscaled falls back to owning
# /etc/resolv.conf and races NetworkManager's DHCP renewals (tailscale#18757).
configure_systemd_resolved() {
  local stub=/run/systemd/resolve/stub-resolv.conf
  local changed=false
  local dropin="${DOTFILES_RESOLVED_DROPIN:-/etc/systemd/resolved.conf.d/99-dotfiles.conf}"
  local applied_marker="${XDG_STATE_HOME:-$HOME/.local/state}/dotfiles/resolved-config-applied"
  local desired=$'[Resolve]\nMulticastDNS=no\nLLMNR=no\n'
  local desired_check="${desired}x"
  local applied=""
  local differs=false needs_restart=false

  run sudo systemctl enable --now systemd-resolved
  # avahi already answers mDNS on 5353; keep resolved out of it.
  if [[ ! -f $dropin ]] || [[ "$(cat -- "$dropin" 2>/dev/null; printf x)" != "$desired_check" ]]; then
    differs=true
  fi
  [[ ! -f $applied_marker ]] || applied="$(cat -- "$applied_marker" 2>/dev/null; printf x)"
  if [[ $differs == true || $applied != "$desired_check" ]]; then
    needs_restart=true
  fi
  if [[ $DRY_RUN == true ]]; then
    if [[ $differs == true ]]; then
      printf 'dry-run: write systemd-resolved drop-in %s and restart systemd-resolved\n' "$dropin"
    elif [[ $needs_restart == true ]]; then
      printf 'dry-run: restart systemd-resolved after applying %s\n' "$dropin"
    fi
  else
    if [[ $differs == true ]]; then
      run sudo mkdir -p -- "$(dirname -- "$dropin")"
      printf '%s' "$desired" | run sudo tee "$dropin" >/dev/null
    fi
    if [[ $needs_restart == true ]]; then
      run sudo systemctl restart systemd-resolved
      mkdir -p -- "$(dirname -- "$applied_marker")"
      printf '%s' "$desired" >"$applied_marker"
    fi
  fi

  if [[ $(readlink -f /etc/resolv.conf 2>/dev/null) != "$stub" ]]; then
    changed=true
    run sudo ln -sf "$stub" /etc/resolv.conf
  fi

  # Only restart on a change: restarting tailscaled drops Tailscale SSH sessions.
  if [[ $changed == true ]]; then
    run sudo systemctl restart NetworkManager
    if systemctl is-active --quiet tailscaled 2>/dev/null; then
      run sudo systemctl restart tailscaled
    fi
  fi
}

install_pi_user_tools() {
  if ! command -v uv >/dev/null 2>&1; then
    optional_step 'install uv' run_shell 'install uv' 'curl -LsSf https://astral.sh/uv/install.sh | sh'
  else
    printf 'uv already installed\n'
  fi

  optional_step 'install yazi' install_yazi_from_deb
  optional_step 'install obsidian' install_obsidian_appimage

  if command -v pipx >/dev/null 2>&1 && ! command -v poetry >/dev/null 2>&1; then
    optional_step 'install poetry' run pipx install poetry
  fi

  install_ai_tools
  optional_step 'install browser-control' install_browser_control
  optional_step 'install Herdr' install_herdr
  optional_step 'install Tailscale' install_tailscale
  optional_step 'enable tailscaled' enable_tailscaled
  optional_step 'install heimdall' install_heimdall
}

install_yazi_from_deb() {
  if command -v yazi >/dev/null 2>&1; then
    printf 'yazi already installed\n'
    return 0
  fi

  run_shell \
    'install yazi from GitHub release .deb' \
    'tmp="$(mktemp --suffix=.deb)" && trap "rm -f \"$tmp\"" EXIT && curl -fsSL -o "$tmp" https://github.com/sxyazi/yazi/releases/latest/download/yazi-aarch64-unknown-linux-gnu.deb && sudo apt install -y "$tmp"'
}

configure_omarchy_zsh_shell() {
  local target="$HOME/.config/uwsm/env"
  local shell_line='export SHELL=/usr/bin/zsh'

  [[ -e $target ]] || return 0

  if grep -Fxq -- "$shell_line" "$target"; then
    printf 'Omarchy UWSM shell already configured in %s\n' "$target"
    return 0
  fi

  printf 'Configuring Omarchy UWSM shell in %s\n' "$target"
  if [[ $DRY_RUN == true ]]; then
    printf 'dry-run: append %s to %s\n' "$shell_line" "$target"
  else
    printf '\n%s\n' "$shell_line" >>"$target"
  fi
}

configure_login_shell() {
  local zsh_path login_shell user

  command -v zsh >/dev/null 2>&1 || return 0
  zsh_path="$(command -v zsh)"
  user="$(id -un)"
  command -v chsh >/dev/null 2>&1 || {
    printf 'warning: chsh not found; run: sudo chsh -s %s %s\n' "$zsh_path" "$user" >&2
    return 0
  }

  if command -v getent >/dev/null 2>&1; then
    login_shell="$(getent passwd "$user" | cut -d: -f7 || true)"
  else
    login_shell="${SHELL:-}"
  fi

  if [[ $login_shell == "$zsh_path" ]]; then
    printf 'Login shell already set to %s\n' "$zsh_path"
    return 0
  fi

  printf 'Setting login shell to %s for %s\n' "$zsh_path" "$user"
  # sudo prompts on the terminal, so the password prompt still works when
  # setup runs from `curl | bash`; root's chsh also skips PAM auth.
  if ! run sudo chsh -s "$zsh_path" "$user"; then
    printf 'warning: could not change login shell automatically; run: sudo chsh -s %s %s\n' "$zsh_path" "$user" >&2
    FAILED_STEPS+=('set login shell to zsh')
  fi
}

# Heimdall's repo is private, so a fresh bootstrap (gh installed but not
# authenticated) skips it. Recompute the condition instead of relying on a
# variable set by the install step, which runs in a subshell.
heimdall_skipped_without_gh_auth() {
  [[ $SKIP_PACKAGES == false && $DRY_RUN == false ]] || return 1
  command -v heimdall >/dev/null 2>&1 && return 1
  [[ ! -d $HEIMDALL_DIR/.git ]] || return 1
  command -v gh >/dev/null 2>&1 || return 1
  ! gh auth status >/dev/null 2>&1
}

tailscale_needs_login() {
  [[ $DRY_RUN == false ]] || return 1
  command -v tailscale >/dev/null 2>&1 || return 1
  ! tailscale status >/dev/null 2>&1
}

print_summary() {
  local step

  printf '\n'
  if ((${#FAILED_STEPS[@]} == 0)); then
    printf 'Setup finished successfully.\n'
  else
    printf 'Setup finished with %d failed step(s):\n' "${#FAILED_STEPS[@]}" >&2
    for step in "${FAILED_STEPS[@]}"; do
      printf '  - %s\n' "$step" >&2
    done
    printf 'Fix the errors above, then rerun: dot init\n' >&2
  fi

  if heimdall_skipped_without_gh_auth; then
    printf 'heimdall was skipped because gh is not authenticated; run `gh auth login`, then `dot init` (expected on a new machine).\n'
  fi
  if tailscale_needs_login; then
    printf 'Tailscale is not logged in; run `sudo tailscale up --ssh`.\n'
  fi

  if ((${#FAILED_STEPS[@]} > 0)); then
    exit "$PARTIAL_SETUP_STATUS"
  fi
}

configure_cleanup_timer() {
  local timer=dotfiles-cleanup.timer
  local target="$HOME/.config/systemd/user/$timer"
  local user linger

  [[ $PLATFORM == raspberrypi ]] || return 0
  command -v systemctl >/dev/null 2>&1 || return 0

  if [[ $DRY_RUN == false && ! -e $target && ! -L $target ]]; then
    printf 'warning: %s is not linked; skipping cache cleanup timer\n' "$timer" >&2
    return 0
  fi

  printf 'Enabling weekly cache cleanup timer\n'
  if [[ $DRY_RUN == true ]]; then
    printf 'dry-run: systemctl --user enable --now %s\n' "$timer"
  elif ! systemctl --user enable --now "$timer"; then
    printf 'warning: could not enable %s; run systemctl --user enable --now %s manually\n' "$timer" "$timer" >&2
    FAILED_STEPS+=('enable dotfiles-cleanup.timer')
    return 0
  fi

  command -v loginctl >/dev/null 2>&1 || return 0
  user="$(id -un)"
  linger="$(loginctl show-user "$user" -p Linger 2>/dev/null || true)"
  if [[ $linger == Linger=yes ]]; then
    return 0
  fi

  printf 'Enabling systemd lingering for %s\n' "$user"
  if [[ $DRY_RUN == true ]]; then
    printf 'dry-run: sudo loginctl enable-linger %s\n' "$user"
  elif ! sudo loginctl enable-linger "$user"; then
    printf 'warning: could not enable lingering; %s runs only while %s is logged in\n' "$timer" "$user" >&2
    FAILED_STEPS+=('enable systemd lingering')
  fi
}

configure_default_terminal() {
  local target="$HOME/.config/xdg-terminals.list"

  [[ $PLATFORM == omarchy ]] || return 0

  printf 'Configuring Ghostty as the default terminal in %s\n' "$target"

  if [[ $DRY_RUN == true ]]; then
    printf 'dry-run: write Ghostty terminal preference to %s\n' "$target"
    return 0
  fi

  mkdir -p -- "${target%/*}"
  cat >"$target" <<'EOF'
# Terminal emulator preference order for xdg-terminal-exec
# The first found and valid terminal will be used
com.mitchellh.ghostty.desktop
Alacritty.desktop
EOF
}

configure_hyprland_monitor_scale() {
  local target="$HOME/.config/hypr/monitors.lua"
  local tmp_file

  [[ $PLATFORM == omarchy ]] || return 0
  [[ -e $target ]] || return 0

  if grep -Fxq 'local omarchy_monitor_scale = 1' "$target"; then
    printf 'Hyprland monitor scale already configured in %s\n' "$target"
    return 0
  fi

  printf 'Configuring Hyprland monitor scale as 1x in %s\n' "$target"
  if [[ $DRY_RUN == true ]]; then
    printf 'dry-run: set omarchy_monitor_scale = 1 in %s\n' "$target"
    return 0
  fi

  tmp_file="$(mktemp)"
  while IFS= read -r line || [[ -n $line ]]; do
    if [[ $line =~ ^local[[:space:]]+omarchy_monitor_scale[[:space:]]*= ]]; then
      printf 'local omarchy_monitor_scale = 1\n' >>"$tmp_file"
    else
      printf '%s\n' "$line" >>"$tmp_file"
    fi
  done <"$target"
  mv -- "$tmp_file" "$target"
}

configure_ghostty_font_size() {
  local target="$HOME/.config/ghostty/config"
  local tmp_file

  [[ $PLATFORM == omarchy ]] || return 0
  [[ -e $target ]] || return 0

  if grep -Fxq 'font-size = 10' "$target"; then
    printf 'Ghostty font size already configured in %s\n' "$target"
    return 0
  fi

  printf 'Configuring Ghostty font size as 10 in %s\n' "$target"
  if [[ $DRY_RUN == true ]]; then
    printf 'dry-run: set font-size = 10 in %s\n' "$target"
    return 0
  fi

  tmp_file="$(mktemp)"
  while IFS= read -r line || [[ -n $line ]]; do
    if [[ $line =~ ^font-size[[:space:]]*= ]]; then
      printf 'font-size = 10\n' >>"$tmp_file"
    else
      printf '%s\n' "$line" >>"$tmp_file"
    fi
  done <"$target"
  mv -- "$tmp_file" "$target"
}

configure_hyprland_scrolling_layout() {
  local target="$HOME/.config/hypr/looknfeel.lua"

  [[ $PLATFORM == omarchy ]] || return 0
  [[ -e $target ]] || return 0

  if grep -Eq '^[[:space:]]*layout[[:space:]]*=[[:space:]]*"scrolling",?[[:space:]]*$' "$target"; then
    printf 'Hyprland scrolling layout already configured in %s\n' "$target"
    return 0
  fi

  printf 'Configuring Hyprland default layout as scrolling in %s\n' "$target"

  if [[ $DRY_RUN == true ]]; then
    printf 'dry-run: enable layout = "scrolling" in %s\n' "$target"
    return 0
  fi

  cat >>"$target" <<'EOF'

hl.config({
  general = {
    layout = "scrolling",
  },
})
EOF
}

reload_hyprland() {
  [[ $PLATFORM == omarchy ]] || return 0
  command -v hyprctl >/dev/null 2>&1 || return 0

  if [[ $DRY_RUN == true ]]; then
    printf 'dry-run: hyprctl reload && hyprctl configerrors\n'
    return 0
  fi

  hyprctl reload
  hyprctl configerrors
}

apply_configs() {
  local args=()
  local configs=("${CONFIGS[@]}")

  if [[ $DRY_RUN == true ]]; then
    args+=(--dry-run)
  fi

  if [[ $DESKTOP == i3 ]]; then
    args+=(--force-disabled)
    if ((${#configs[@]} == 0)) || [[ ${configs[0]} == all ]]; then
      "$DOTFILES_DIR/scripts/dotfiles.sh" "${args[@]}" install "${configs[@]}"
      configs=(i3 polybar alacritty rofi picom)
    else
      configs+=(i3 polybar alacritty rofi picom)
    fi
  fi

  printf 'Applying dotfiles config\n'
  add_platform_configs configs
  "$DOTFILES_DIR/scripts/dotfiles.sh" "${args[@]}" install "${configs[@]}"
}

validate_configs() {
  local args=() configs=("${CONFIGS[@]}")
  if [[ $DESKTOP == i3 ]]; then
    args+=(--force-disabled)
    if ((${#configs[@]} == 0)); then
      "$DOTFILES_DIR/scripts/dotfiles.sh" validate
      configs=(i3 polybar alacritty rofi picom)
    elif [[ ${configs[0]} == all ]]; then
      "$DOTFILES_DIR/scripts/dotfiles.sh" validate all
      configs=(i3 polybar alacritty rofi picom)
    else
      configs+=(i3 polybar alacritty rofi picom)
    fi
  fi
  add_platform_configs configs
  "$DOTFILES_DIR/scripts/dotfiles.sh" "${args[@]}" validate "${configs[@]}"
}

parse_args() {
  while (($#)); do
    case "$1" in
      --platform)
        (($# > 1)) || die '--platform requires a value'
        PLATFORM="$2"
        shift
        ;;
      --dry-run) DRY_RUN=true ;;
      --skip-packages) SKIP_PACKAGES=true ;;
      --desktop)
        (($# > 1)) || die '--desktop requires a value'
        DESKTOP="$2"
        shift
        ;;
      --configs)
        (($# > 1)) || die '--configs requires a value'
        parse_configs "$2"
        shift
        ;;
      -h|--help) usage; exit 0 ;;
      *) usage; exit 1 ;;
    esac
    shift
  done

  if [[ -z $PLATFORM ]]; then
    PLATFORM="$(detect_platform)" || die 'could not detect platform; pass --platform ubuntu, --platform omarchy, or --platform raspberrypi'
  fi

  case "$PLATFORM" in
    ubuntu|omarchy|raspberrypi) ;;
    *) die "unsupported platform: $PLATFORM" ;;
  esac

  case "$DESKTOP" in
    none|i3) ;;
    *) die "unsupported desktop: $DESKTOP" ;;
  esac
  [[ $DESKTOP != i3 || $PLATFORM == ubuntu ]] || die '--desktop i3 is only supported on Ubuntu'
}

main() {
  parse_args "$@"
  validate_configs

  case "$PLATFORM" in
    ubuntu) install_ubuntu_packages ;;
    omarchy) install_omarchy_packages ;;
    raspberrypi) install_raspberrypi_packages ;;
  esac

  apply_configs

  if [[ $PLATFORM == raspberrypi ]]; then
    configure_cleanup_timer
  fi

  if [[ $PLATFORM == omarchy ]]; then
    configure_omarchy_zsh_shell
    configure_default_terminal
    configure_hyprland_monitor_scale
    configure_ghostty_font_size
    configure_hyprland_scrolling_layout
    reload_hyprland
  fi

  configure_login_shell
  print_summary
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then
  main "$@"
fi
