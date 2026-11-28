# pstack model configuration. One line per role. Delete a line to fall back to the skill default.
# `inherit-parent` or `auto` as a value: the role runs on the parent chat model (omit the subagent `model` and spawn a general-purpose subagent). Alias entries in a panel list still count toward its fan-out.
# defaults: 3
# budget: medium (high)
feature, refactoring: opencode-go/deepseek-v4.1-flash
bug-fix: opencode-go/deepseek-v4.1-flash
perf-issue: opencode-go/deepseek-v4.1-flash
hillclimb: opencode-go/deepseek-v4.1-flash
judgment and prose: opencode-go/glm-5.3-flash
arena runners: opencode-go/deepseek-v4.1-flash, opencode-go/glm-5.3-flash
arena cross-judge pool: opencode-go/deepseek-v4.1-flash, opencode-go/glm-5.3-flash
swarm workers: opencode-go/deepseek-v4.1-flash
interrogate reviewers: opencode-go/deepseek-v4.1-flash, opencode-go/glm-5.3-flash
