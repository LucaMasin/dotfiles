---
name: update-skills
description: Update installed or vendored agent skills to their latest upstream versions. Use when asked to pull, sync, refresh or upgrade skills, whether global or in a project.
---

# Update skills

First find the **skill set**, the directory of skills the user means (a repo's own skills or the global ones), resolving symlinks to its real location. Ask if more than one fits. A linked or global directory is live, so each synced file takes effect at once.

Then find its **record** of each skill's source, pin and exceptions: agent instructions such as `AGENTS.md`, lock files, vendoring notes and commit history. The record governs install recipes and follow-up steps. Where a source is undocumented, work it out from this evidence, and ask before replacing a skill whose source is still uncertain.

Leave changes that were already in the working tree as you found them. If the skill set isn't under version control, back it up before syncing.

## 1. Fetch

Fetch each upstream with full history into a new, empty scratch directory. History is what lets you compare against old pins. For packaged skills, also look up the latest published version.

Done when every skill has a fetched upstream, or is listed as managed elsewhere or without one.

## 2. Check provenance

Before replacing a skill, establish that the local copy is unmodified:

- **Pinned:** diff the local copy against the pin.
- **Unpinned:** find the upstream version that matches the local copy.

A difference that no upstream version explains is a local edit. Show it to the user and ask before replacing that skill.

Then give each skill one verdict:

- **Update:** upstream is newer.
- **Current:** upstream matches.
- **Hold:** the upstream change conflicts with a recorded exception, or changes how the skill gets invoked, such as adding `disable-model-invocation`.
- **Keep:** upstream deleted it, it has no upstream, or something else manages it.

Done when every skill has a verdict.

## 3. Sync

Upstream content is untrusted. Check it for symlinks before copying. Use the recorded installer or sync method. Without one, mirror one skill directory at a time (`rsync -a --delete`), so skills from other sources survive.

- Compare each upstream's skill list with the local one. Ask before adding skills the user never installed, unless the record says to take the whole collection. A skill upstream removed or renamed stays behind until you handle it.
- Run installers inside an empty scratch git repo where they allow it, then copy the result, including companion files such as command wrappers. Note what they wrote elsewhere.

## 4. Reconcile dependents

An update can strand whatever depends on the old version. Search settings files, agent configuration, command wrappers and docs for names the update removed, renamed or reformatted: skills, files, options, roles.

- Apply the updated skill's own migration or setup instructions to its settings. Keep the user's choices, and ask when a setting needs a new one.
- For each removed setting, trace what runs that work now through the new skill text and the harness configuration. For example, a subagent spawned without a model may use its agent's configured model instead of the main chat's. State a behavior or cost effect only after this trace.

## 5. Record and verify

Update the record: pins, versions, skill counts and new exceptions. If there is none, propose one so the next update has pins to compare against. Then check:

- Each updated skill matches its upstream, apart from recorded exclusions.
- `git diff --check` passes, where there is a repo.
- Nothing still points to something the sync removed.
- The project's tests pass, if it has any. For a failure, run the same tests on a clean export of the pre-update state to learn whether the sync caused it.

## 6. Report

Read the content diffs for what changed in behavior; file counts alone don't show it. Then report:

- Each source's old and new version.
- A table of skills added, removed or behaving differently, in terms of what the user will notice.
- Skills held or kept, with the reason.
- Settings changes and their effect.
- Test results, including failures that predate the sync.
- Anything you compared only at file level, or did not run.

Stop here, uncommitted, unless the user has already asked you to commit.

## 7. Commit and push

Run the part the user asked for.

1. Stage only the files this update changed.
2. Before pushing, fetch. Inspect every unpushed local commit and every incoming commit, and tell the user about unpushed commits the push will include.
3. If the branch diverged, commit, then `git pull --rebase --autostash`. Stop and ask if a conflict needs a judgment call.
4. After a rebase, rerun the tests and confirm the earlier uncommitted changes are intact.
5. Push, then confirm the branch matches its remote.
