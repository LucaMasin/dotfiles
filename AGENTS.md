# AGENTS.md

Personal Linux dotfiles repo with a small Windows subset. `dot` is the CLI, `dotfiles-manifest.conf` lists installable configs, `docs/` holds the reference.

## Check your work

```bash
python3 -m unittest discover -s tests -v
```

The tests use temporary homes and mocked installers. `tests/test_contracts.py` enforces the repo rules: manifest format, CLI help and completions, doc links, the skill record and the public-repo email rule. There is no CI, so run them yourself.

## Safety

Setup, apply, update, upgrade, link and cleanup commands change the real machine (packages, home directory, `sudo`). Preview them with `--dry-run` (`-DryRun` for `windows/setup.ps1`) and ask before running them for real. Never run `windows/setup.ps1` against the real Windows home, including from WSL; test with `-SkipTools -HomeDir <temp dir>` on a copy of the repo.

## Conventions

- Add a config package as one line in `dotfiles-manifest.conf`, not as installer logic.
- This repo is public. Commit with the configured identity, without `-c user.*` or `--author`, and keep personal email addresses and project details out of files and outside requests.
- Skills in `.agents/skills/` are mostly vendored. Change them upstream, not here. `.agents/skill-sources.json` records each source and refresh method.
- Keep diffs small. Update the matching page in `docs/` when a command, platform or safety rule changes.
