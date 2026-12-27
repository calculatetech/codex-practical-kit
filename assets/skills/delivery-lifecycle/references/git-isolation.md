<!-- cpk-rule-owner: git-isolation -->
<!-- cpk-rule-guard: Automatically remove the merged task’s temporary worktree. -->
<!-- cpk-rule-guard: Reserve the primary checkout for `main`. -->
<!-- cpk-rule-guard: Develop features only in temporary linked worktrees. -->
<!-- cpk-rule-guard: Use a task branch for one writable implementation stream. -->

# Git task isolation

## Primary checkout

Reserve the primary checkout for `main`. From any worktree, read the first worktree record of `git worktree list --porcelain -z`. Preserve the full path as `$primary`. Stop if the primary is bare, missing or ambiguous. Verify that `git -C "$primary" symbolic-ref --quiet HEAD` returns `refs/heads/main`. If it fails or differs, report the primary branch or detached state and where `main` is checked out, if anywhere. Stop without moving work or switching branches.

## Task work

Before task work, verify the primary checkout and fetch `origin` once. Local `main` must equal `origin/main`.

If the two revisions differ, stop. Do not pull, merge, rebase, or reset automatically.

Use a temporary linked worktree before the first task edit, including bounded documentation, comments, formatting and roadmap updates. Keep the primary checkout available for integration.

Use a task branch for one writable implementation stream.

Develop features only in temporary linked worktrees. Create each stream with `git worktree add -b <task-branch> <temporary-path> main` outside the primary checkout or resume its existing linked worktree. Keep task documentation and roadmap changes there too. Before starting feature work, stop and report any tracked changes in the primary.

Do not stash, commit, discard, or change mixed tracked work. Preserve untracked files unless the task needs the same path.

Record the base branch, base commit, task branch, and isolation form in the task ExecPlan. Keep the temporary worktree path and branch in the local task record through integration.

Task implementation authorizes coherent local checkpoint commits on the isolated branch. Review the cumulative diff from its base.

A checkpoint does not authorize push, merge, pull-request creation, or branch and worktree removal.

## Merged worktree cleanup

Automatically remove the merged task’s temporary worktree. Skip this step if the task used no temporary checkout. After verified integration in the primary checkout and successful required CI, match the exact task head to the merge. For direct integration, prove the task head is an ancestor of the integrated commit. For squash merges, verify that the merged PR links the frozen task head to the recorded merge commit.

Work from the primary checkout. Release only task-owned processes using the temporary directory. Set `$task` to the recorded temporary worktree path. Confirm the registered linked path, branch and HEAD still match the merged task. Never remove the primary, another task’s checkout, a locked or active worktree, or one with staged or unstaged changes.

Inspect all untracked and ignored contents before removal, including local configuration. Apply [working file cleanup](delivery-lifecycle.md#working-files-and-cleanup) to spent task files, build output and disposable RepoWise data. Stop cleanup if any file is still needed, unrelated or of uncertain ownership. A clean Git status alone cannot protect ignored files.

Recheck the path, branch, HEAD and clean state immediately before removal. Once safe, run `git -C "$primary" worktree remove -- "$task"` without force. Verify the directory and its Git worktree registration are gone. If any check or removal fails, stop cleanup and report the retained path and reason. Branch deletion still requires separate authorization.

## Plan history

<!-- cpk-rule-route-only: plan-history -->
[Plan history](../../plan-history/SKILL.md)
