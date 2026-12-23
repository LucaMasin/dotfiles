---
description: Audit agent-facing text and replace it with executable enforcement
---

Audit all unstructured agent-facing text in this repo (AGENTS.md, skills, cursor rules, architecture/spec markdown docs) and replace as much of it as possible with executable code, types, lints, and tests. Then prove empirically what text actually earns its context window.

Limits for the proof step: run at most 12 model sessions in total, counting test runs and retries. Never use a Sonnet-class model. Before starting any session, tell me the model, the number of sessions and the estimated cost, then wait for my approval. If 12 sessions cannot settle a question, say it is unproven. Always clean up every session you start, including failed and interrupted ones, and confirm that none are left.
