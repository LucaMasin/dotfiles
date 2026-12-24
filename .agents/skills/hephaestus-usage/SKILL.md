---
name: hephaestus-usage
description: Read AI coding quota usage (Claude Code, Codex, OpenCode Go, GitHub Copilot) from Hephaestus. Use before starting heavy AI work, or when asked how much quota is left or when it resets.
---

# Hephaestus usage

```sh
curl -fsSL "${HEPHAESTUS_URL:-http://hephaestus}/api/snapshot"
```

Run it from a device on the same Tailscale network. Poll at most once a minute.

Read `providers[]` by `id` (`claude-code`, `codex`, `opencode-go`, `copilot`), then its `meters[]`:

- `percentUsed`: share of the quota used. 100 or more means the limit is reached.
- `pacePercent`: share of the window elapsed. `percentUsed` above it means usage is ahead of an even rate.
- `resetsAt`: when the window resets.

An absent field is unknown, never zero. A provider `status` other than `live` means no current reading: `stale` meters are from `checkedAt`.
