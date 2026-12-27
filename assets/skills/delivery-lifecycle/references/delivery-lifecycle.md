<!-- cpk-rule-owner: delivery-lifecycle -->
<!-- cpk-rule-guard: At every local-only handoff, locate all unpublished task work. -->
<!-- cpk-rule-guard: Carry prior authorization forward within the active mode and accepted scope. -->
<!-- cpk-rule-guard: The implementation owner completes validation before review. -->
<!-- cpk-rule-guard: Reserve full test suites for publication CI/CD. -->
<!-- cpk-rule-guard: Keep incidental personal information out of public repositories. -->
<!-- cpk-rule-guard: Finalize substantive documentation before review. -->
<!-- cpk-rule-guard: Keep detailed results in one ignored `.agent/test-results/` file per active task. -->
<!-- cpk-rule-guard: Delete task-owned temporary files immediately after their last required use. -->
<!-- cpk-rule-guard: Git owns historical versions. Do not create duplicate archives. -->
<!-- cpk-rule-guard: Freeze every tracked task record before the task commit, CI, push, pull request, merge, or publication. -->
<!-- cpk-rule-guard: Invoke Design Preflight before implementation or an accepted correction when its trigger matches, even outside Plan Mode. -->
<!-- cpk-rule-guard: The roadmap is the only tracked lifecycle-state record. -->
<!-- cpk-rule-guard: A tooling failure outside task scope permits read-only diagnosis, not repository writes without explicit user authority. -->

# Delivery lifecycle

Treat requests for action as instructions to complete the authorized work. Carry prior authorization forward within the active mode and accepted scope. Use available context for routine reversible decisions. Continue until the requested outcome is complete or a real blocker prevents progress.

Complete authorized preparation before requesting approval for an action that still needs it. Do not add warnings or approval barriers for hypothetical risks. Use [Decision Handoffs](decision-handoffs.md) for unresolved material choices. Autonomy does not expand correction authority.

Do not perform unrelated refactors, dependency updates, formatting, or fixes.

Keep incidental personal information out of public repositories. Apply the same precaution when visibility is unknown. Preserve personal information the project intentionally includes, such as author credits.

In source code and documentation, use repository-relative paths or paths relative to the file that resolves them. For home directories, use `~/subfolder` where supported or resolve the home directory at runtime. Omit local usernames, hostnames and private directory names even from relative paths. Apply this to examples, links, plans, fixtures and copied output.

Before staging, separate local tool output from project changes. Leave RepoWise indexes, machine-specific settings and raw records containing private details out of commits. Stage only the intended files or hunks. Before committing, inspect `git diff --cached` including filenames for accidental disclosures. Sanitize your additions and recheck the affected hunks. Preserve unrelated user changes.

Task scope includes the current repository and each repository that the user explicitly names. A tooling failure outside task scope permits read-only diagnosis, not repository writes without explicit user authority. Report a portable diagnostic and stop when the in-scope task cannot continue.

Invoke Design Preflight before implementation or an accepted correction when its trigger matches, even outside Plan Mode.

The implementation owner completes validation before review. Select the smallest set of checks that covers new or changed behavior and affected callers. Add one meaningful runnable check for non-trivial logic. Do not add tests that merely mirror a reversible, low-impact edit.

Reuse each passing result until a change can affect it. Check what changed since that pass, including shared code, dependencies, configuration, fixtures, test logic and expected results. A handoff, checkpoint, review, unrelated edit or another test's failure does not invalidate a pass.

Run only selected checks without a valid pass. A skipped or failed check is not a pass. After a fix, recheck the failure and any other checks the fix affects. If every selected check has a valid pass, run nothing. Perform that validation outside review. Reading this lifecycle during review does not assign implementation work to the reviewer.

Reserve full test suites for publication CI/CD. Use a test name, filter or focused reproduction locally. If no focused check is possible, report the coverage gap and leave the suite to CI.

Keep detailed results in one ignored `.agent/test-results/` file per active task. Record the command, result and relevant inputs for each check so the next worker can reuse it. Never stage that file. Keep only evidence still needed for reconciliation, validation, review, or authorized delivery. Replace obsolete results instead of appending an unlimited log.

Do not record task, checkpoint, validation, review, or delivery progress in tracked files. The roadmap is the only tracked lifecycle-state record. Untracked or ignored working files can record progress.

If `docs/roadmap.md` exists, use Roadmap Maintainer before implementation and at each lifecycle transition.

Use Docs Maintainer for behavior, setup, command, configuration, interface, operation, or architecture changes.

Use repository-root `docs/` for prose and static documentation assets. Keep source, scripts, builds, and configuration with their runtime owner.

Finalize substantive documentation before review.

Run Adversarial Review after source, tests, dependencies, migrations, configuration, or substantive documentation changes.

Do not start review of a candidate after its commit, push, pull request, or CI action. Report a missed pre-commit review.

After a final clean review, apply Review Closure.

A planned subtask can receive a local checkpoint commit after Adversarial Review records its clean checkpoint result in the ignored task record. Keep the roadmap task Active. The checkpoint does not authorize review closure, push, merge, tag, release, or publication.

Freeze every tracked task record before the task commit, CI, push, pull request, merge, or publication.

After the freeze, record delivery progress and results only in Git, GitHub, the ignored task result, and the final response.

A substantive correction reopens the candidate. Finalize its applicable documentation, validation, review, and closure before the next freeze.

At every local-only handoff, locate all unpublished task work. Give each worktree’s home-relative or repository-relative path, branch, local commit if any and any uncommitted changes. Complete the [primary index check](../../repository-knowledge/SKILL.md#primary-index) for Git worktrees.

End the final response with one `Review:` status and one `Docs:` status from the applicable skills.

## Working files and cleanup

Git owns historical versions. Do not create duplicate archives. Keep current decisions in the smallest existing rule, specification, or document that uses them. Consolidate useful decisions before removing obsolete alternatives, completed ExecPlans, or redundant summaries. Check that needed historical sources are committed and reachable before removing their working-tree copies. Use Git references when a current document needs an older source.

Perform this maintenance at task start, before planning or replanning, and at delivery. An active or pending task keeps its needed specification and unresolved decisions. A completed specification can remain for an unfinished integration or another named current consumer. Remove it when that purpose ends.

Delete task-owned temporary files immediately after their last required use. Remove consumed scratch files, comparison output, old logs, and generated caches. Remove the active result record when the authorized task sequence finishes. If a required follow-up remains, retain only the evidence that it needs. Do not rename spent files into an archive or commit them to preserve clutter.

Keep generated build output in its owner's designated output directory. Retain only output for active work or explicitly approved releases. Remove superseded candidates and obsolete output. Temporary validation output must disappear when validation finishes.

Establish ownership and remaining purpose before deletion. Preserve active work, unrelated user files and configuration, and unknown ownership. Ignored or untracked status alone is not permission to delete. Do not use blanket `git clean`. Routine task-file cleanup needs no additional permission. Follow [merged worktree cleanup](git-isolation.md#merged-worktree-cleanup) after integration. Changing published releases keeps its separate authority gate.

## Corrections after failed checks

<!-- cpk-rule-route-only: adversarial-review -->
[Correction authority](../../adversarial-review/SKILL.md)

## Design gate

<!-- cpk-rule-route-only: design-preflight -->
[Design Preflight](../../design-preflight/SKILL.md)

## Repository context

<!-- cpk-rule-route-only: repository-knowledge -->
[Repository Knowledge](../../repository-knowledge/SKILL.md)
