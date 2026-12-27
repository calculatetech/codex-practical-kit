#!/usr/bin/env python3
"""Prepare RepoWise and keep its watcher beside the MCP server."""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

INIT_ARGS = [
    "init",
    "--yes",
    "--no-codex",
    "--no-agents",
    "--no-editor-setup",
    "--no-distill-hook",
    "--no-claude-md",
    "--no-workspace",
    "--no-prose",
]
WATCH_PATCH = (
    "from repowise.cli.commands import watch_cmd as w;"
    "original=w._event_paths;"
    "w._event_paths=lambda event,*args,**kwargs:set() if getattr(event,'event_type','') in "
    "{'opened','closed','closed_no_write'} else original(event,*args,**kwargs);"
    "w.watch_command.main(args=__import__('sys').argv[1:],standalone_mode=False)"
)


def git_root(cwd: Path) -> Path | None:
    result = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=cwd,
        text=True,
        capture_output=True,
        check=False,
    )
    return Path(result.stdout.strip()).resolve() if result.returncode == 0 else None


def run_setup(command: list[str], cwd: Path) -> subprocess.CompletedProcess:
    if command[1] == "update":
        result = subprocess.run(command, cwd=cwd, env=repowise_env(), capture_output=True,
                                text=True, encoding="utf-8", errors="replace")
        if result.stderr:
            print(result.stderr, file=sys.stderr, end="")
        result.check_returncode()
        return result
    return subprocess.run(command, cwd=cwd, env=repowise_env(), stdout=sys.stderr, check=True)


def repowise_env() -> dict[str, str]:
    env = os.environ.copy()
    env["REPOWISE_SKIP_EDITOR_SETUP"] = "1"
    return env


def has_head(root: Path) -> bool:
    return (
        subprocess.run(
            ["git", "rev-parse", "--verify", "HEAD"],
            cwd=root,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        ).returncode
        == 0
    )


def index_state(root: Path) -> dict:
    state_path = root / ".repowise" / "state.json"
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Invalid RepoWise state at {state_path}: {exc}") from exc
    if not isinstance(state, dict):
        raise RuntimeError(f"Invalid RepoWise state at {state_path}: expected an object")
    commit = state.get("last_sync_commit")
    if commit is not None and not isinstance(commit, str):
        raise RuntimeError(
            f"Invalid RepoWise state at {state_path}: last_sync_commit must be a string"
        )
    return state


def update_outcome(output: str | bytes | None) -> str | None:
    try:
        event = json.loads((output or "").splitlines()[-1])
    except (IndexError, ValueError):
        return None
    if isinstance(event, dict) and event.get("event") == "done":
        return event.get("outcome")
    return None


def deferred_lock(root: Path, diagnostic: str) -> Path:
    # RepoWise checks liveness and workspace membership before naming the writer.
    message = " ".join(diagnostic.split())
    if "A `repowise init` is running" in message:
        return root / ".repowise/.init.lock"
    if "Another `repowise update` is already running" in message:
        return root / ".repowise/.update.lock"
    if "A workspace update is already running" in message:
        for directory in (root, *root.parents):
            if (directory / ".repowise-workspace.yaml").is_file():
                return directory / ".repowise-workspace/.update.lock"
    raise RuntimeError("Could not identify the active RepoWise writer.")


def refresh(root: Path, execute: Callable[..., subprocess.CompletedProcess], *, index_only: bool = True) -> None:
    """Recover a held deletion once, using RepoWise's own full traversal."""
    flags = ["--index-only"] if index_only or "prune_refused_at" in index_state(root) else []
    deferred = False
    try:
        result = execute("update", *flags, "--no-agents", "--no-workspace", "--progress", "json", str(root))
    except subprocess.CalledProcessError as exc:
        # A previous hold alone cannot distinguish this refusal from a failed command.
        state = index_state(root)
        steps = (state.get("pending_repair") or {}).get("steps", [])
        if (
            update_outcome(exc.stdout) != "prune_refused"
            or "prune_refused_at" not in state
            or steps != ["Deleted-file prune (refused)"]
        ):
            raise
        if state.get("docs_mode") != "deterministic":
            raise RuntimeError("RepoWise rebuild would replace an existing wiki. Preserving it.")
        tracked = subprocess.check_output(["git", "status", "--porcelain", "-uno"], cwd=root)
        entries = subprocess.check_output(["git", "ls-files", "-v", "-z"], cwd=root)
        if tracked or any(e.startswith(b"S ") or e[:1].islower() for e in entries.split(b"\0")):
            raise RuntimeError("RepoWise rebuild needs a complete checkout with clean tracked files.")
        execute(*INIT_ARGS, "--no-seed", "--no-hook", str(root))
    else:
        deferred = update_outcome(result.stdout) == "deferred"
        if deferred:
            # Working-tree updates can start and finish at the same commit.
            lock = deferred_lock(root, result.stderr or "")
            for elapsed in range(121):
                # Init publishes its marker before trying the local update lock.
                # A losing init can exit while the original writer is still busy.
                if not lock.exists():
                    if lock.name != ".init.lock" or not lock.with_name(".update.lock").exists():
                        break
                    lock = lock.with_name(".update.lock")
                if elapsed == 120:
                    raise RuntimeError("RepoWise is still indexing. The existing writer was left running.")
                time.sleep(1)

    state = index_state(root)
    if "prune_refused_at" in state or state.get("pending_repair"):
        raise RuntimeError("RepoWise still has pending index repairs.")
    # Manual updates can refresh an unborn repository's content baseline.
    if not index_only and "last_sync_commit" in state and state["last_sync_commit"] is None and not has_head(root):
        if deferred:
            raise RuntimeError("Cannot verify a deferred refresh before the first Git commit.")
        return
    head = subprocess.check_output(["git", "rev-parse", "--verify", "HEAD"], cwd=root, text=True).strip()
    if state.get("last_sync_commit") != head:
        raise RuntimeError("RepoWise did not sync this checkout to HEAD.")


def watch_command(repowise: str, platform: str | None = None) -> list[str]:
    if (platform or sys.platform) == "win32":
        return [repowise, "watch"]

    launcher = Path(repowise).resolve()
    try:
        first_line = launcher.read_bytes().splitlines()[0].decode("utf-8").strip()
    except (IndexError, OSError, UnicodeDecodeError) as exc:
        raise RuntimeError(f"Cannot read the RepoWise launcher at {launcher}: {exc}") from exc
    if not first_line.startswith("#!"):
        raise RuntimeError(f"RepoWise launcher has no Python shebang: {launcher}")
    words = shlex.split(first_line[2:])
    if not words:
        raise RuntimeError(f"RepoWise launcher has an empty shebang: {launcher}")
    command = words[1:] if Path(words[0]).name == "env" else words
    if command[:1] in (["-S"], ["--split-string"]):
        command = command[1:]
    elif command and command[0].startswith("-S"):
        command = [*shlex.split(command[0][2:]), *command[1:]]
    elif command and command[0].startswith("--split-string="):
        command = [*shlex.split(command[0].split("=", 1)[1]), *command[1:]]
    interpreter, *interpreter_args = command
    if not Path(interpreter).name.startswith("python"):
        tool_python = launcher.parent / "python"
        if not tool_python.is_file():
            return [repowise, "watch"]
        interpreter = str(tool_python)
        interpreter_args = []
    return [interpreter, *interpreter_args, "-c", WATCH_PATCH]


def stop_watcher(
    watcher: subprocess.Popen[bytes], platform: str | None = None
) -> None:
    if (platform or sys.platform) == "win32":
        taskkill = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "taskkill.exe"
        subprocess.run(
            [str(taskkill), "/PID", str(watcher.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
        )
    else:
        try:
            watcher.terminate()
        except OSError:
            pass
    watcher.wait()


def bootstrap(repowise: str, cwd: Path) -> int:
    root = git_root(cwd)
    if root is None:
        if any(cwd.iterdir()):
            return subprocess.run(
                [repowise, "mcp"], cwd=cwd, env=repowise_env(), check=False
            ).returncode
        run_setup(["git", "init", "--quiet"], cwd)
        root = git_root(cwd)
        if root is None:
            raise RuntimeError("Git did not create a repository")

    index_exists = (root / ".repowise").is_dir()
    head_exists = has_head(root)
    state = index_state(root) if index_exists and head_exists else {}
    needs_init = not index_exists or (
        head_exists and "prune_refused_at" not in state and not (state.get("last_sync_commit") or "").strip()
    )
    if needs_init:
        run_setup([repowise, *INIT_ARGS, str(root)], root)
    run_setup([repowise, "hook", "install", str(root), "--no-workspace"], root)
    if head_exists and index_exists:
        refresh(root, lambda *args: run_setup([repowise, *args], root))

    command = [
        *watch_command(repowise),
        "--index-only",
        "--no-workspace",
        str(root),
    ]
    with (root / ".repowise" / ".update.log").open("a", encoding="utf-8") as log:
        watcher = subprocess.Popen(
            command,
            cwd=root,
            env=repowise_env(),
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        time.sleep(1)
        status = watcher.poll()
        if status is not None:
            watcher.wait()
            return status or 1
        try:
            return subprocess.run(
                [repowise, "mcp", str(root)],
                cwd=root,
                env=repowise_env(),
                check=False,
            ).returncode
        finally:
            if watcher.poll() is None:
                stop_watcher(watcher)
            else:
                watcher.wait()


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1 and not (len(args) == 3 and args[1] == "--refresh"):
        print("usage: repowise_bootstrap.py <repowise-command> [--refresh PATH]", file=sys.stderr)
        return 2
    try:
        if len(args) == 3:
            root = git_root(Path(args[2]))
            if root is None or not has_head(root):
                raise RuntimeError("Refresh requires a Git checkout with a commit.")
            refresh(root, lambda *flags: run_setup([args[0], *flags], root))
            return 0
        return bootstrap(args[0], Path.cwd())
    except subprocess.CalledProcessError as exc:
        return exc.returncode
    except (OSError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
