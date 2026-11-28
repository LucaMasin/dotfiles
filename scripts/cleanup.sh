#!/usr/bin/env bash
set -euo pipefail

# Prune regenerable caches so small disks (SD cards) do not fill up. Only
# cache data is removed: package managers and builds recreate it on demand.
# Project files, installed tools, and user documents are never touched.

DRY_RUN=false
FAILURES=0

usage() {
  cat <<'EOF'
Usage: cleanup.sh [--dry-run]

Prune regenerable package and build caches. The apt cache step runs only
when passwordless sudo is available; otherwise it is skipped.
EOF
}

die() {
  printf 'error: %s\n' "$*" >&2
  exit 1
}

parse_args() {
  while (($#)); do
    case "$1" in
      --dry-run) DRY_RUN=true ;;
      -h|--help) usage; exit 0 ;;
      *) die "unknown option: $1 (run cleanup.sh --help)" ;;
    esac
    shift
  done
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

have() {
  command -v "$1" >/dev/null 2>&1
}

section() {
  printf '\n==> %s\n' "$*"
}

attempt() {
  local description="$1"
  shift

  if [[ $DRY_RUN == true ]]; then
    run "$@"
    return 0
  fi

  if "$@"; then
    return 0
  fi

  printf 'warning: %s failed; continuing\n' "$description" >&2
  FAILURES=$((FAILURES + 1))
}

disk_usage() {
  df -Ph "$HOME" 2>/dev/null |
    awk 'NR == 2 { printf "%s used of %s (%s), %s available\n", $3, $2, $5, $4 }'
}

clean_uv() {
  if ! have uv; then
    printf 'uv not installed; skipping\n'
    return 0
  fi

  section 'uv cache'
  attempt 'uv cache prune' uv cache prune
}

clean_go() {
  if ! have go; then
    printf 'go not installed; skipping\n'
    return 0
  fi

  section 'Go build cache'
  attempt 'go clean -cache' go clean -cache
}

clean_npm() {
  if ! have npm; then
    printf 'npm not installed; skipping\n'
    return 0
  fi

  section 'npm cache'
  attempt 'npm cache clean' npm cache clean --force
}

clean_pnpm() {
  if ! have pnpm; then
    printf 'pnpm not installed; skipping\n'
    return 0
  fi

  section 'pnpm store'
  attempt 'pnpm store prune' pnpm store prune
}

clean_pip() {
  if ! have pip; then
    printf 'pip not installed; skipping\n'
    return 0
  fi

  section 'pip cache'
  attempt 'pip cache purge' pip cache purge
}

clean_apt() {
  if [[ $DRY_RUN == true ]]; then
    section 'apt package cache'
    run sudo -n apt-get clean
    return 0
  fi

  if ! have sudo || ! sudo -n true 2>/dev/null; then
    printf 'apt package cache: passwordless sudo unavailable; skipping\n'
    return 0
  fi

  section 'apt package cache'
  attempt 'apt-get clean' sudo -n apt-get clean
}

main() {
  parse_args "$@"

  printf 'Cache cleanup for %s\n' "$HOME"
  printf 'Before: %s\n' "$(disk_usage)"

  clean_uv
  clean_go
  clean_npm
  clean_pnpm
  clean_pip
  clean_apt

  printf '\nAfter: %s\n' "$(disk_usage)"

  if ((FAILURES > 0)); then
    printf 'Cleanup finished with %d failure(s)\n' "$FAILURES" >&2
    return 1
  fi

  printf 'Cleanup complete\n'
}

main "$@"
