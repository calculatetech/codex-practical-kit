<!-- cpk-rule-owner: publication -->
<!-- cpk-rule-guard: Direct integration is allowed only when protected `main` does not require a pull request. -->
<!-- cpk-rule-guard: Mark the pull request ready only after the current-head review is clean. -->
<!-- cpk-rule-guard: Treat each review comment as a candidate finding. Apply Adversarial Review before you use its severity or change the candidate. -->
<!-- cpk-rule-guard: Before merge, require successful checks for the latest head. Require no requested changes and GitHub mergeability. -->
<!-- cpk-rule-guard: Apply Plan History handoff before publication classifies worktree state. -->
<!-- cpk-rule-guard: Local native review and GitHub pull-request review are separate cumulative gates. -->
<!-- cpk-rule-guard: Publication completes only after local `main` equals `origin/main` and contains the merged result. -->
<!-- cpk-rule-guard: Publication does not authorize tag creation, a GitHub release, or branch deletion. -->
<!-- cpk-rule-guard: Before Codex Practical Kit publication, use the Windows PowerShell launchers on Windows and the shell launchers elsewhere. Require `Result: ready`. -->

# Publication

## Tracked state

<!-- cpk-rule-route-only: delivery-lifecycle -->
[Delivery lifecycle](../../delivery-lifecycle/references/delivery-lifecycle.md)

## PR findings

<!-- cpk-rule-route-only: adversarial-review -->
[Adversarial Review](../../adversarial-review/SKILL.md)

## Plan History handoff

<!-- cpk-rule-route-only: plan-history -->
[Plan History](../../plan-history/SKILL.md)

## Procedure

Before Codex Practical Kit publication, use the Windows PowerShell launchers on Windows and the shell launchers elsewhere. Require `Result: ready`.

On Windows, run `pwsh -File .\install.ps1` and `pwsh -File .\doctor.ps1`. On macOS or Linux, run `./install.sh` and `./doctor.sh`. Run the commands from the reviewed candidate.

Apply Plan History handoff before publication classifies worktree state.

For both direct and PR publication, verify the [primary checkout](../../delivery-lifecycle/references/git-isolation.md#primary-checkout) before push and again immediately before merge. Require a clean index and no tracked edits there. Stop on divergence. If local `main` is ahead, proceed only for an authorized direct push of that exact head with the fetched remote tip as its ancestor.

After that handoff, preserve unrelated untracked files. Their presence alone does not stop publication. Stop for an untracked path only when Git reports that the operation would overwrite it. Before updating local `main`, stop if staged or unstaged tracked changes remain.

Direct integration is allowed only when protected `main` does not require a pull request.

If protected `main` requires a pull request, make sure that all PR-mode gates are available. Require CI checks and resolved conversations.

CI must contain at least one workflow. Its workflows must supply every required check.

PR mode is active when protected `main` requires a pull request and every PR-mode gate is available.

Before you push the task branch, prove that task-branch pushes and draft pull requests cannot start hosted CI.

Prove that pull-request readiness can start every required CI check.

If protected `main` requires a pull request and a PR-mode gate is absent, stop. Do not use direct integration.

When direct integration is allowed, `publish` authorizes branch push, merge to `main`, integration verification, and required post-merge CI.

When PR mode is active, use a pull request for every change, including bounded documentation.

One explicit `publish` request authorizes branch push, draft creation, readiness, monitoring, in-scope fixes, squash merge, and integration verification.

Local native review and GitHub pull-request review are separate cumulative gates. A clean local review does not satisfy the GitHub review gate.

Complete local Review Closure and freeze tracked task records before the task commit. Commit the task and record that commit as the frozen local task head.

Push the task branch. Require the remote task branch to equal the frozen local task head. Open a draft pull request. Verify its base, head, scope, title, and body. Require the pull-request head to equal the frozen local task head.

Post `@codex review` for that exact pull-request head. Include the hosted request instructions from [Reviewer execution](../../adversarial-review/SKILL.md#reviewer-execution). Keep the pull request draft while Codex reviews the current head.

Treat each review comment as a candidate finding. Apply Adversarial Review before you use its severity or change the candidate.

Follow the Adversarial Review result. Apply Delivery Lifecycle and local native review to each accepted correction before its push.

A current-head review is clean when it completes with no retained applicable finding.

A Codex thumbs-up reaction is sufficient evidence of a clean review. It is not the only clean result.

Respond to each excluded finding with its boundary evidence. Resolve its conversation. An excluded finding does not block readiness.

If a correction needs a push, keep the pull request draft. If it is ready, convert it to draft before the push.

Each push resets the required CI and GitHub Codex review gates. Recheck the local, remote-branch, and pull-request head identity. Post `@codex review` again for the new head. Include the same canonical hosted request instructions in this new request.

Mark the pull request ready only after the current-head review is clean. Hosted CI can start after readiness.

If hosted CI starts while the pull request is draft, stop and report the repository configuration error.

Before merge, require successful checks for the latest head. Require no requested changes and GitHub mergeability.

Respond to every conversation. Push a required fix before you resolve its conversation. Resolve all conversations before merge.

In PR mode, squash-merge after all gates pass. Record the GitHub merge commit.

After either integration path, record the integrated commit and fetch `origin`. Apply Plan History handoff from the publishing worktree before inspecting local `main`.

Recheck the primary checkout and its tracked state. Fast-forward only there with `git -C "$primary" merge --ff-only --no-overwrite-ignore origin/main`.

Stop on tracked changes, local-main divergence, a checkout conflict, an actual untracked-path overwrite conflict, or a failed fast-forward. Do not stash, reset, rebase, or remove unrelated files.

Publication completes only after local `main` equals `origin/main` and contains the merged result. Verify the primary is still on `main`, `git -C "$primary" rev-parse HEAD` equals the fetched `origin/main` and its tracked files are clean. Prove the integrated commit is an ancestor of that HEAD and the published result is present there. Complete the [primary index check](../../repository-knowledge/SKILL.md#primary-index) and monitor required post-merge CI for that head.

For both modes, finish with [merged worktree cleanup](../../delivery-lifecycle/references/git-isolation.md#merged-worktree-cleanup). Report cleanup separately from the integration result.

Commit and push do not authorize a pull request or release.

Publication does not authorize tag creation, a GitHub release, or branch deletion.

Routine task-file cleanup follows Delivery Lifecycle.
