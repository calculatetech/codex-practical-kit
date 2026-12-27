#!/usr/bin/env python3
"""Install and remove the Codex Practical Kit."""

from __future__ import annotations

import argparse
import base64
import copy
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import time
import tomllib
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from assets.runtime.repowise_bootstrap import refresh

KIT_ID = "codex-practical-kit"
KIT_VERSION = "0.27.1"
ROOT = Path(__file__).resolve().parent
AGENTS_START = "<!-- codex-practical-kit:start -->"
AGENTS_END = "<!-- codex-practical-kit:end -->"
REPOWISE_START = "# >>> codex-practical-kit:repowise >>>"
REPOWISE_END = "# <<< codex-practical-kit:repowise <<<"

HOOKS_START = "# >>> codex-practical-kit:hooks >>>"
HOOKS_END = "# <<< codex-practical-kit:hooks <<<"
ROADMAP_VIEW_MARKER = "<!-- codex-practical-kit:roadmap-view -->"
ROADMAP_EXCLUDE_START = "# >>> codex-practical-kit:roadmap-view >>>"
ROADMAP_EXCLUDE_END = "# <<< codex-practical-kit:roadmap-view <<<"
INSTALLED_HOOK_BASENAMES = {"session_start.py"}
MANAGED_HOOK_EVENTS = (
    "SessionStart",
    "SessionEnd",
    "PreToolUse",
    "PostToolUse",
    "UserPromptSubmit",
    "Stop",
)
HOOK_MATCHERS = {
    "SessionStart": "startup|resume|clear|compact",
    "PreToolUse": "^apply_patch$",
    "PostToolUse": "^apply_patch$",
}
CONTEXT_HOOK_EVENTS = {"SessionStart", "UserPromptSubmit"}
CUSTOM_SKILLS = (
    "delivery-lifecycle",
    "repository-knowledge",
    "docs-maintainer",
    "roadmap-maintainer",
    "research-first",
    "design-preflight",
    "adversarial-review",
    "defect-diagnostic",
    "publication",
    "toolkit-maintainer",
    "plan-history",
)
OBSOLETE_SKILLS = ("task-brief", "codex-practical-kit-rules", "ponytail")
UPSTREAM_SKILLS = ("simple-english", "neuroarxiv")
ALL_SKILLS = (*UPSTREAM_SKILLS, *CUSTOM_SKILLS)


class KitError(RuntimeError):
    """A safe, user-actionable failure."""


@dataclass(frozen=True)
class InstallPaths:
    home: Path
    codex_home: Path
    skills_home: Path
    install_root: Path

    @classmethod
    def from_args(cls, args: argparse.Namespace) -> "InstallPaths":
        home = Path(args.home).expanduser().resolve() if getattr(args, "home", None) else Path.home()
        codex_home = (
            Path(args.codex_home).expanduser().resolve()
            if getattr(args, "codex_home", None)
            else Path(os.environ.get("CODEX_HOME", home / ".codex")).expanduser().resolve()
        )
        skills_home = (
            Path(args.skills_home).expanduser().resolve()
            if getattr(args, "skills_home", None)
            else (home / ".agents" / "skills").resolve()
        )
        data_base = Path(os.environ.get("XDG_DATA_HOME", home / ".local" / "share")).expanduser()
        install_root = (
            Path(args.install_root).expanduser().absolute()
            if getattr(args, "install_root", None)
            else (data_base / KIT_ID).absolute()
        )
        return cls(
            home=home,
            codex_home=codex_home,
            skills_home=skills_home,
            install_root=install_root,
        )


# ---------- generic helpers ----------


def write_file(path: Path, data: str | bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, bytes):
        path.write_bytes(data)
    else:
        path.write_text(data, encoding="utf-8", newline="")


def read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


def git_blob_sha1(data: bytes) -> str:
    header = f"blob {len(data)}\0".encode("ascii")
    return hashlib.sha1(header + data).hexdigest()


def run(
    command: list[str],
    *,
    cwd: Path | None = None,
    check: bool = True,
    env: dict[str, str] | None = None,
    input_text: str | None = None,
    timeout: int = 120,
) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(
            command,
            cwd=cwd,
            env=env,
            input=input_text,
            text=True,
            encoding="utf-8",
            errors="replace",
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as exc:
        raise KitError(f"Command not found: {command[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise KitError(f"Command timed out: {shlex.join(command)}") from exc
    if check and result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise KitError(f"Command failed ({result.returncode}): {shlex.join(command)}\n{detail}")
    return result


def command_version(command: list[str]) -> str | None:
    try:
        result = run(command, check=False, timeout=20)
    except KitError:
        return None
    text = (result.stdout or result.stderr).strip()
    return text.splitlines()[0] if text else None


def codex_executable() -> str:
    if not is_windows():
        return "codex"
    return shutil.which("codex") or "codex"


def json_load(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise KitError(f"Invalid JSON. Fix this file before installation: {path}\n{exc}") from exc


def marker_block(text: str, start: str, end: str, body: str) -> str:
    if start in (HOOKS_START, REPOWISE_START):
        text = remove_marker_block(text, start, end)
    block = f"{start}\n{body.rstrip()}\n{end}"
    pattern = re.compile(re.escape(start) + r".*?" + re.escape(end), re.DOTALL)
    if pattern.search(text):
        return pattern.sub(lambda _match: block, text, count=1).rstrip() + "\n"
    prefix = text.rstrip()
    return ((prefix + "\n\n") if prefix else "") + block + "\n"


def remove_marker_block(text: str, start: str, end: str) -> str:
    pattern = re.compile(r"\n?" + re.escape(start) + r".*?" + re.escape(end) + r"\n?", re.DOTALL)
    def replacement(match: re.Match[str]) -> str:
        if start not in (HOOKS_START, REPOWISE_START):
            return "\n"
        # Codex can insert unrelated TOML tables before a managed closing comment.
        owner = "hooks" if start == HOOKS_START else "mcp_servers.repowise"
        owned_header = re.compile(r"\[\[?" + re.escape(owner) + r"(?:\.|\])")
        sections = re.split(r"(?m)(?=^\[)", match.group())
        return "\n" + "".join(
            section.replace(end, "")
            for section in sections[1:]
            if not owned_header.match(section)
        )

    result = pattern.sub(replacement, text, count=1)
    result = re.sub(r"\n{3,}", "\n\n", result).strip()
    return result + ("\n" if result else "")


def toml_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def relative_or_absolute(path: Path, base: Path) -> str:
    try:
        return str(path.relative_to(base))
    except ValueError:
        return str(path)


# ---------- upstream skill material ----------


def load_lock() -> dict[str, Any]:
    value = json.loads((ROOT / "upstream.lock.json").read_text(encoding="utf-8"))
    if value.get("schema_version") != 1:
        raise KitError("Unsupported upstream.lock.json schema")
    return value


def fetch_json(url: str) -> Any:
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github+json, application/json",
            "User-Agent": f"{KIT_ID}/{KIT_VERSION}",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise KitError(f"Could not read component update data from {url}: {exc}") from exc


def github_api_url(repository: str, suffix: str) -> str:
    match = re.fullmatch(r"https://github\.com/([^/]+)/([^/]+?)(?:\.git)?/?", repository)
    if not match:
        raise KitError(f"Unsupported repository URL: {repository}")
    return f"https://api.github.com/repos/{match.group(1)}/{match.group(2)}/{suffix}"


def required_string(value: Any, field: str, url: str) -> str:
    if not isinstance(value, str) or not value:
        raise KitError(f"Component update source did not return {field}: {url}")
    return value


def release_identity(repository: str) -> str:
    url = github_api_url(repository, "releases/latest")
    data = fetch_json(url)
    return required_string(
        data.get("tag_name") if isinstance(data, dict) else None,
        "tag_name",
        url,
    )


def managed_candidates(*, include_payloads: bool = False) -> tuple[dict[str, Any], list[str], dict[str, bytes]]:
    lock = load_lock()
    candidate = copy.deepcopy(lock)
    lines: list[str] = []
    payloads: dict[str, bytes] = {}

    for name, component in lock["runtime_tools"].items():
        repository = component["repository"]
        if name == "repowise":
            url = "https://pypi.org/pypi/repowise/json"
            data = fetch_json(url)
            info = data.get("info") if isinstance(data, dict) else None
            upstream = required_string(
                info.get("version") if isinstance(info, dict) else None,
                "info.version",
                url,
            )
            pinned = component["version"]
            state = "same identity" if upstream == pinned else "upstream differs"
            lines.append(f"{name}: toolkit pin {pinned}; upstream release {upstream}; {state}")
            candidate["runtime_tools"][name]["version"] = upstream
        elif name == "uv":
            upstream = release_identity(repository)
            comparable = upstream[1:] if upstream.startswith("v") else upstream
            pinned = component["version"]
            state = "same identity" if comparable == pinned else "upstream differs"
            lines.append(f"{name}: toolkit pin {pinned}; upstream release {upstream}; {state}")
            candidate["runtime_tools"][name]["version"] = comparable
            if include_payloads:
                installers = {}
                for platform, suffix in (("posix", "install.sh"), ("windows", "install.ps1")):
                    url = f"https://astral.sh/uv/{comparable}/{suffix}"
                    data = download_url(url)
                    payloads[f"uv:{platform}"] = data
                    installers[platform] = {"url": url, "sha256": hashlib.sha256(data).hexdigest()}
                candidate["runtime_tools"][name]["installers"] = installers
        elif component.get("plugin_id"):
            upstream = release_identity(repository)
            if name == "ponytail":
                lines.append(
                    f"{name}: Codex-owned plugin; upstream release {upstream}; use the Codex plugin manager"
                )
            else:
                raise KitError(f"No update source is defined for managed native plugin: {name}")
        else:
            raise KitError(f"No update source is defined for managed runtime tool: {name}")

    for name, component in lock["skills"].items():
        url = github_api_url(component["repository"], "commits?per_page=1")
        data = fetch_json(url)
        upstream = required_string(
            data[0].get("sha") if isinstance(data, list) and data and isinstance(data[0], dict) else None,
            "default-branch commit SHA",
            url,
        )
        pinned = component["commit"]
        state = "same identity" if upstream == pinned else "upstream differs"
        lines.append(f"{name}: toolkit revision {pinned}; upstream revision {upstream}; {state}")
        candidate["skills"][name]["commit"] = upstream
        if include_payloads:
            tree_url = github_api_url(component["repository"], f"git/trees/{upstream}?recursive=1")
            tree_data = fetch_json(tree_url)
            tree = tree_data.get("tree") if isinstance(tree_data, dict) else None
            if not isinstance(tree_data, dict) or tree_data.get("truncated") is not False or not isinstance(tree, list):
                raise KitError(f"Component update source did not return a complete Git tree: {tree_url}")
            root = component["root"].rstrip("/") + "/"
            selected: dict[str, str] = {}
            for item in tree:
                if not isinstance(item, dict) or item.get("type") != "blob":
                    continue
                path = item.get("path")
                blob = item.get("sha")
                if isinstance(path, str) and isinstance(blob, str) and path.startswith(root):
                    selected[path] = blob
            license_path = component["license_path"]
            for item in tree:
                if isinstance(item, dict) and item.get("type") == "blob" and item.get("path") == license_path:
                    selected[license_path] = required_string(item.get("sha"), "license Git blob", tree_url)
                    break
            if license_path not in selected or not any(path.startswith(root) for path in selected):
                raise KitError(f"Selected skill package or license is missing from {tree_url}")
            files = []
            for path, blob in sorted(selected.items()):
                destination = f"{name}/LICENSE" if path == license_path else f"{name}/{path.removeprefix(root)}"
                data = download_file(raw_github_url(component["repository"], upstream, path), blob)
                payloads[f"skill:{destination}"] = data
                files.append({"path": path, "destination": destination, "git_blob_sha1": blob})
            candidate["skills"][name]["files"] = files

    candidate["generated_on"] = time.strftime("%Y-%m-%d")
    return candidate, lines, payloads


def check_updates() -> None:
    _, lines, _ = managed_candidates()
    print("Managed component updates:")
    for line in lines:
        print(f"- {line}")


def raw_github_url(repository: str, commit: str, source_path: str) -> str:
    match = re.fullmatch(r"https://github\.com/([^/]+)/([^/]+?)(?:\.git)?", repository.rstrip("/"))
    if not match:
        raise KitError(f"Unsupported repository URL: {repository}")
    owner, repo = match.groups()
    return f"https://raw.githubusercontent.com/{owner}/{repo}/{commit}/{source_path}"


def download_file(url: str, expected_blob: str) -> bytes:
    data = download_url(url)
    actual = git_blob_sha1(data)
    if actual != expected_blob:
        raise KitError(
            "Downloaded upstream file did not match the selected Git blob. "
            f"Expected {expected_blob}, got {actual}: {url}"
        )
    return data


def download_url(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": f"{KIT_ID}/{KIT_VERSION}"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.read()
    except (urllib.error.URLError, TimeoutError) as exc:
        raise KitError(f"Could not download selected upstream file:\n{url}\n{exc}") from exc


def download_sha256(url: str, expected_sha256: str) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": f"{KIT_ID}/{KIT_VERSION}"})
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            data = response.read()
    except (urllib.error.URLError, TimeoutError) as exc:
        raise KitError(f"Could not download pinned upstream file:\n{url}\n{exc}") from exc
    actual = hashlib.sha256(data).hexdigest()
    if actual != expected_sha256:
        raise KitError(
            "Downloaded upstream file did not match the pinned SHA-256. "
            f"Expected {expected_sha256}, got {actual}: {url}"
        )
    return data


def stage_upstream_skills(
    destination: Path,
    lock: dict[str, Any] | None = None,
    payloads: dict[str, bytes] | None = None,
) -> dict[str, dict[str, Any]]:
    lock = lock or load_lock()
    records: dict[str, dict[str, Any]] = {}
    for skill_name, skill in lock["skills"].items():
        repo = skill["repository"]
        commit = skill["commit"]
        skill_root = destination / skill_name
        for item in skill["files"]:
            data = (
                payloads[f"skill:{item['destination']}"]
                if payloads is not None
                else download_file(raw_github_url(repo, commit, item["path"]), item["git_blob_sha1"])
            )
            target = destination / item["destination"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        records[skill_name] = {
            "repository": repo,
            "commit": commit,
            "license": skill["license"],
        }
    return records


def require_clean_update_source(paths: InstallPaths) -> None:
    root = resolve_git_root(ROOT)
    if root != ROOT.resolve():
        raise KitError(f"Update source is not the toolkit checkout: {ROOT}")
    tracked = run(
        ["git", "ls-files", "--error-unmatch", "upstream.lock.json"],
        cwd=ROOT,
        check=False,
        timeout=20,
    )
    changed = run(
        ["git", "diff", "--quiet", "HEAD", "--", "upstream.lock.json"],
        cwd=ROOT,
        check=False,
        timeout=20,
    )
    installed_lock = paths.install_root / "upstream.lock.json"
    previous_apply = (
        changed.returncode == 1
        and installed_lock.is_file()
        and installed_lock.read_bytes() == (ROOT / "upstream.lock.json").read_bytes()
    )
    if tracked.returncode != 0 or (changed.returncode != 0 and not previous_apply):
        raise KitError("Refusing to overwrite a modified or untracked upstream.lock.json.")


def apply_updates(args: argparse.Namespace, paths: InstallPaths) -> None:
    candidate, _, payloads = managed_candidates(include_payloads=True)
    plugin_states = {
        "ponytail": ponytail_status(paths),
    }
    require_clean_update_source(paths)
    install_core(
        args,
        paths,
        prepared_lock=candidate,
        prepared_payloads=payloads,
        refresh_plugins=True,
        force_runtime=True,
        plugin_states=plugin_states,
    )
    write_file(ROOT / "upstream.lock.json", json.dumps(candidate, indent=2, sort_keys=True) + "\n")


# ---------- skills ----------


def copy_custom_skills(destination: Path) -> None:
    source = ROOT / "assets" / "skills"
    for name in CUSTOM_SKILLS:
        shutil.copytree(source / name, destination / name, dirs_exist_ok=True)


def remove_path(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.exists():
        shutil.rmtree(path)


def install_skills(
    paths: InstallPaths, source_root: Path, owned_names: set[str]
) -> list[dict[str, str]]:
    paths.skills_home.mkdir(parents=True, exist_ok=True)
    for name in ALL_SKILLS:
        destination = paths.skills_home / name
        if name in owned_names:
            remove_path(destination)
        shutil.copytree(source_root / name, destination)
    return [{"name": name} for name in ALL_SKILLS]


# ---------- AGENTS.md ----------


def global_agents_body(paths: InstallPaths) -> str:
    body = (ROOT / "assets" / "AGENTS.block.md").read_text(encoding="utf-8").rstrip()
    replacements = {
        "{{SKILLS_HOME}}": paths.skills_home.as_posix(),
        "{{PLANS_FILE}}": plans_path(paths).as_posix(),
    }
    for token, value in replacements.items():
        body = body.replace(token, value)
    if re.search(r"{{[A-Z_]+}}", body):
        raise KitError("Global AGENTS template contains an unknown path token.")
    return body


def install_global_agents(paths: InstallPaths) -> None:
    agents = paths.codex_home / "AGENTS.md"
    updated = marker_block(read_text(agents), AGENTS_START, AGENTS_END, global_agents_body(paths))
    write_file(agents, updated)


def uninstall_global_agents(paths: InstallPaths) -> None:
    agents = paths.codex_home / "AGENTS.md"
    if not agents.exists():
        return
    updated = remove_marker_block(read_text(agents), AGENTS_START, AGENTS_END)
    if updated:
        write_file(agents, updated)
    else:
        agents.unlink()


def plans_path(paths: InstallPaths) -> Path:
    return paths.codex_home / "PLANS.md"


def global_plans_body(paths: InstallPaths) -> str:
    return read_text(ROOT / ".agent" / "PLANS.md").replace(
        "../assets/skills", paths.skills_home.as_posix()
    )


def install_global_plans(paths: InstallPaths) -> None:
    write_file(plans_path(paths), global_plans_body(paths))


def uninstall_global_plans(paths: InstallPaths, manifest: dict[str, Any]) -> None:
    recorded = manifest.get("plans_file")
    if recorded is None:
        return
    expected = plans_path(paths)
    if recorded != str(expected):
        raise KitError(f"Install manifest has an invalid plans file: {recorded}")
    remove_path(expected)


# ---------- hooks ----------


def hook_command(python: Path, script: Path) -> tuple[str, str]:
    posix = f"{shlex.quote(str(python))} {shlex.quote(str(script))}"
    windows = subprocess.list2cmdline([str(python), str(script)])
    return posix, windows


def hook_timeout(event: str) -> int:
    return 3 if event == "SessionEnd" else 10


def hooks_config_block(
    paths: InstallPaths, events: tuple[str, ...] = MANAGED_HOOK_EVENTS
) -> str:
    command, command_windows = hook_command(
        Path(sys.executable).resolve(),
        paths.install_root / "hooks" / "session_start.py",
    )
    blocks = []
    for event in events:
        lines = [f"[[hooks.{event}]]"]
        if event in HOOK_MATCHERS:
            lines.append(f"matcher = {toml_string(HOOK_MATCHERS[event])}")
        lines.extend([
            "",
            f"[[hooks.{event}.hooks]]",
            'type = "command"',
            f"command = {toml_string(command)}",
            f"commandWindows = {toml_string(command_windows)}",
            'statusMessage = "Loading practical defaults"',
            f"timeout = {hook_timeout(event)}",
        ])
        if event in CONTEXT_HOOK_EVENTS:
            lines.append("additionalContextLimit = 1200")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def configured_hook_events(paths: InstallPaths, text: str) -> set[str]:
    if not text.strip():
        return set()
    try:
        config = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        path = paths.codex_home / "config.toml"
        raise KitError(f"Invalid TOML. Fix this file before installation: {path}\n{exc}") from exc
    command, command_windows = hook_command(
        Path(sys.executable).resolve(),
        paths.install_root / "hooks" / "session_start.py",
    )
    expected = {
        "type": "command",
        "command": command,
        "commandWindows": command_windows,
        "statusMessage": "Loading practical defaults",
    }
    hooks = config.get("hooks", {})
    return {
        event
        for event in MANAGED_HOOK_EVENTS
        if any(
            (
                group.get("matcher") == HOOK_MATCHERS[event]
                if event in HOOK_MATCHERS
                else "matcher" not in group
            )
            and
            all(handler.get(key) == value for key, value in expected.items())
            and handler.get("timeout") == hook_timeout(event)
            and (
                handler.get("additionalContextLimit") == 1200
                if event in CONTEXT_HOOK_EVENTS
                else "additionalContextLimit" not in handler
            )
            for group in hooks.get(event, [])
            for handler in group.get("hooks", [])
        )
    }


def install_hooks(paths: InstallPaths) -> None:
    config = paths.codex_home / "config.toml"
    text = read_text(config)
    unmanaged = (
        remove_marker_block(text, HOOKS_START, HOOKS_END)
        if HOOKS_START in text
        else text
    )
    configured = configured_hook_events(paths, unmanaged)
    missing = tuple(event for event in MANAGED_HOOK_EVENTS if event not in configured)
    if not missing and HOOKS_START in text:
        write_file(config, unmanaged)
    elif missing:
        write_file(
            config,
            marker_block(text, HOOKS_START, HOOKS_END, hooks_config_block(paths, missing)),
        )


def uninstall_hooks(paths: InstallPaths) -> None:
    config = paths.codex_home / "config.toml"
    if not config.exists():
        return
    text = read_text(config)
    if HOOKS_START not in text:
        return
    updated = remove_marker_block(text, HOOKS_START, HOOKS_END)
    if updated:
        write_file(config, updated)
    else:
        config.unlink()


# ---------- core install lifecycle ----------


def manifest_path(paths: InstallPaths) -> Path:
    return paths.install_root / "install-manifest.json"


def codex_plugin(paths: InstallPaths, *args: str) -> dict[str, Any]:
    result = run(
        [codex_executable(), "plugin", *args, "--json"],
        env={**os.environ, "CODEX_HOME": str(paths.codex_home)},
    )
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise KitError("Codex plugin command did not return valid JSON.") from exc
    if not isinstance(data, dict):
        raise KitError("Codex plugin command did not return a JSON object.")
    return data


def official_plugin_source(source: str, repository: str) -> bool:
    expected = repository.rstrip("/").removesuffix(".git").lower()
    short = expected.removeprefix("https://github.com/")
    return source.rstrip("/").removesuffix(".git").lower() in {
        short,
        expected,
        f"git@github.com:{short}",
        f"ssh://git@github.com/{short}",
    }


def native_plugin_status(paths: InstallPaths, name: str) -> tuple[bool, dict[str, Any] | None]:
    component = load_lock()["runtime_tools"][name]
    marketplace_name = component["marketplace_name"]
    repository = component["repository"]
    plugin_id = component["plugin_id"]
    try:
        run(["node", "--version"], timeout=20)
    except KitError as exc:
        raise KitError(f"{name} requires Node.js on PATH. {exc}") from exc
    try:
        marketplaces = codex_plugin(paths, "marketplace", "list").get("marketplaces")
        installed = codex_plugin(paths, "list", "--marketplace", marketplace_name).get("installed")
    except KitError as exc:
        raise KitError(f"{name} requires working native Codex plugin commands. {exc}") from exc
    if not isinstance(marketplaces, list) or not isinstance(installed, list):
        raise KitError("Codex plugin listings are missing marketplace or installation records.")
    marketplace_found = False
    plugin = None
    for item in marketplaces + installed:
        if not isinstance(item, dict):
            raise KitError("Codex plugin listing contains an invalid record.")
        if item.get("name") not in {marketplace_name, name, plugin_id.split("@", 1)[0]}:
            continue
        source = item.get("marketplaceSource", {})
        if not isinstance(source, dict) or source.get("sourceType") != "git" or not official_plugin_source(str(source.get("source", "")), repository):
            raise KitError(f"{name} marketplace conflicts with the official {repository} source.")
        if item in marketplaces:
            marketplace_found = True
        elif item.get("pluginId") == plugin_id and item.get("installed") is True:
            package = item.get("source", {})
            package_ok = isinstance(package, dict) and (
                package.get("source") == "git"
                and official_plugin_source(str(package.get("url", "")), repository)
            )
            if not package_ok:
                raise KitError(f"Installed {name} plugin conflicts with the official {repository} source.")
            plugin = item
    return marketplace_found, plugin


def ponytail_status(paths: InstallPaths) -> tuple[bool, dict[str, Any] | None]:
    return native_plugin_status(paths, "ponytail")


def install_core(
    args: argparse.Namespace,
    paths: InstallPaths,
    *,
    prepared_lock: dict[str, Any] | None = None,
    prepared_payloads: dict[str, bytes] | None = None,
    refresh_plugins: bool = False,
    force_runtime: bool = False,
    plugin_states: dict[str, tuple[bool, dict[str, Any] | None]] | None = None,
) -> None:
    paths.codex_home.mkdir(parents=True, exist_ok=True)
    plugin_states = plugin_states or {
        "ponytail": ponytail_status(paths),
    }
    paths.install_root.parent.mkdir(parents=True, exist_ok=True)
    paths.install_root.mkdir(parents=True, exist_ok=True)
    previous_manifest = json_load(manifest_path(paths), {})
    previous_records = (
        previous_manifest.get("skills", [])
        if isinstance(previous_manifest, dict)
        and previous_manifest.get("skills_home") == str(paths.skills_home)
        else []
    )
    owned_names = {
        str(item.get("name"))
        for item in previous_records
        if isinstance(item, dict) and item.get("name") in ALL_SKILLS
    }
    obsolete_names = {
        str(item.get("name"))
        for item in previous_records
        if isinstance(item, dict) and item.get("name") in OBSOLETE_SKILLS
    }
    legacy_ponytail = paths.skills_home / "ponytail"
    if (legacy_ponytail.exists() or legacy_ponytail.is_symlink()) and "ponytail" not in obsolete_names:
        raise KitError(f"This Ponytail skill is not owned by this kit: {legacy_ponytail}")
    plan = plans_path(paths)
    plan_owned = (
        isinstance(previous_manifest, dict)
        and previous_manifest.get("plans_file") == str(plan)
    )
    staging = Path(tempfile.mkdtemp(prefix="stage-", dir=paths.install_root.parent))
    try:
        skill_stage = staging / "skills"
        skill_stage.mkdir(parents=True)
        upstream_records = (
            stage_upstream_skills(skill_stage, prepared_lock, prepared_payloads)
            if prepared_lock is not None or prepared_payloads is not None
            else stage_upstream_skills(skill_stage)
        )
        copy_custom_skills(skill_stage)
        conflicts = [
            paths.skills_home / name
            for name in ALL_SKILLS
            if (paths.skills_home / name).exists() and name not in owned_names
        ]
        if conflicts:
            raise KitError(
                "These skill directories already exist and are not owned by this kit:\n- "
                + "\n- ".join(map(str, conflicts))
            )
        if plan.exists() and not plan_owned:
            raise KitError(f"This plans file already exists and is not owned by this kit: {plan}")
        validate_global_repowise_config(paths)
        lock = prepared_lock or load_lock()
        for name, (marketplace_found, plugin) in plugin_states.items():
            component = lock["runtime_tools"][name]
            if plugin is None:
                if not marketplace_found:
                    codex_plugin(paths, "marketplace", "add", component["marketplace"])
                elif refresh_plugins:
                    codex_plugin(paths, "marketplace", "upgrade", component["marketplace_name"])
                codex_plugin(paths, "add", component["plugin_id"])
            elif refresh_plugins:
                codex_plugin(paths, "marketplace", "upgrade", component["marketplace_name"])
        uv, repowise = ensure_repowise_runtime(
            paths,
            force=force_runtime,
            uv_installer=(prepared_payloads or {}).get(f"uv:{'windows' if is_windows() else 'posix'}"),
            repowise_version=lock["runtime_tools"]["repowise"]["version"],
        )
        install_runtime(paths)

        hook_root = paths.install_root / "hooks"
        remove_path(hook_root)
        hook_root.mkdir()
        shutil.copy2(ROOT / "assets" / "hooks" / "session_start.py", hook_root)
        if prepared_lock is None:
            shutil.copy2(ROOT / "upstream.lock.json", paths.install_root / "upstream.lock.json")
        else:
            write_file(
                paths.install_root / "upstream.lock.json",
                json.dumps(prepared_lock, indent=2, sort_keys=True) + "\n",
            )
        shutil.copy2(ROOT / "LICENSE", paths.install_root / "LICENSE")

        records = install_skills(paths, skill_stage, owned_names)
        for name in obsolete_names:
            remove_path(paths.skills_home / name)
        remove_path(paths.install_root / "skills")
        install_global_agents(paths)
        install_global_plans(paths)
        install_hooks(paths)
        install_global_repowise(paths, repowise)
        manifest = {
            "schema_version": 1,
            "kit_version": KIT_VERSION,
            "installed_at": int(time.time()),
            "codex_home": str(paths.codex_home),
            "skills_home": str(paths.skills_home),
            "install_root": str(paths.install_root),
            "plans_file": str(plan),
            "uv": uv,
            "repowise": repowise,
            "skills": records,
            "upstream": upstream_records,
        }
        write_file(manifest_path(paths), json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def uninstall_skills(paths: InstallPaths) -> None:
    path = manifest_path(paths)
    manifest = json_load(path, {})
    if not isinstance(manifest, dict) or manifest.get("schema_version") != 1:
        raise KitError(f"Unsupported install manifest: {path}")
    records = manifest.get("skills")
    if not isinstance(records, list):
        raise KitError("Expected `skills` to be a list in the install manifest.")
    names: list[str] = []
    for item in records:
        name = item.get("name") if isinstance(item, dict) else None
        if name not in (*ALL_SKILLS, *OBSOLETE_SKILLS) or name in names:
            raise KitError("Found an invalid skill record in the install manifest.")
        names.append(name)
    for name in names:
        remove_path(paths.skills_home / name)


def uninstall_core(args: argparse.Namespace, paths: InstallPaths) -> bool:
    path = manifest_path(paths)
    if not path.exists():
        return False
    manifest = json_load(path, {})
    codex_home = manifest.get("codex_home") if isinstance(manifest, dict) else None
    skills_home = manifest.get("skills_home") if isinstance(manifest, dict) else None
    if not isinstance(codex_home, str) or not isinstance(skills_home, str):
        raise KitError(f"Install manifest is missing recorded destinations: {path}")
    installed = InstallPaths(paths.home, Path(codex_home), Path(skills_home), paths.install_root)
    uninstall_skills(installed)
    uninstall_global_plans(installed, manifest)
    uninstall_global_agents(installed)
    uninstall_hooks(installed)
    uninstall_global_repowise(installed)
    path.unlink()
    if args.purge and paths.install_root.exists():
        shutil.rmtree(paths.install_root)
    return True


# ---------- RepoWise project integration ----------


def resolve_git_root(path: Path) -> Path:
    result = run(["git", "rev-parse", "--show-toplevel"], cwd=path, timeout=20)
    value = result.stdout.strip()
    if not value:
        raise KitError(f"Not inside a Git repository: {path}")
    return Path(value).resolve()


def user_bin(paths: InstallPaths) -> Path:
    return paths.home / ".local" / "bin"


def is_windows() -> bool:
    return sys.platform == "win32"


def runtime_executable(name: str) -> str:
    return name + ".exe" if is_windows() else name


def find_runtime_command(paths: InstallPaths, name: str) -> str | None:
    executable = runtime_executable(name)
    manifest = json_load(manifest_path(paths), {})
    recorded = manifest.get(name) if isinstance(manifest, dict) else None
    if isinstance(recorded, str) and Path(recorded).is_file():
        return recorded
    found = shutil.which(executable)
    if found:
        return found
    candidate = user_bin(paths) / executable
    return str(candidate) if candidate.is_file() else None


def ensure_uv(paths: InstallPaths, *, force: bool = False, installer_bytes: bytes | None = None) -> str:
    component = load_lock()["runtime_tools"]["uv"]
    version = component["version"]
    uv = find_runtime_command(paths, "uv")
    if uv and not force:
        return uv

    if is_windows():
        installer_record = component["installers"]["windows"]
        installer = [
            "pwsh",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-Command",
            "& ([scriptblock]::Create([Console]::In.ReadToEnd()))",
        ]
    else:
        installer_record = component["installers"]["posix"]
        installer = ["sh"]
    script = (
        installer_bytes
        if installer_bytes is not None
        else download_sha256(installer_record["url"], installer_record["sha256"])
    ).decode("utf-8")
    destination = user_bin(paths)
    env = os.environ.copy()
    env["HOME"] = str(paths.home)
    env["UV_INSTALL_DIR"] = str(destination)
    env.pop("UV_UNMANAGED_INSTALL", None)
    run(installer, env=env, input_text=script, timeout=300)
    uv = destination / runtime_executable("uv")
    if not uv.is_file():
        raise KitError(f"uv {version} installation did not create {uv}")
    return str(uv)


def ensure_repowise(
    paths: InstallPaths,
    uv: str,
    *,
    force_install: bool = False,
    version_expected: str | None = None,
) -> str:
    version_expected = version_expected or load_lock()["runtime_tools"]["repowise"]["version"]
    repowise = find_runtime_command(paths, "repowise")
    force = force_install
    if repowise:
        try:
            result = run([repowise, "--version"], check=False, timeout=20)
        except KitError:
            result = None
        detail = ((result.stdout or result.stderr).strip() if result else "")
        version = detail.splitlines()[0] if detail else None
        if result and result.returncode == 0 and version and version.split()[-1] == version_expected:
            return repowise
        manifest = json_load(manifest_path(paths), {})
        recorded = manifest.get("repowise") if isinstance(manifest, dict) else None
        expected = user_bin(paths) / runtime_executable("repowise")
        force = bool(
            isinstance(recorded, str)
            and os.path.normcase(os.path.abspath(repowise))
            == os.path.normcase(os.path.abspath(recorded))
            == os.path.normcase(os.path.abspath(expected))
        )
        if not force:
            raise KitError(
                f"Found a different RepoWise command at {repowise}: {version or 'unknown version'}. "
                f"Install RepoWise {version_expected} or remove that command before retrying."
            )

    destination = user_bin(paths)
    env = os.environ.copy()
    env["HOME"] = str(paths.home)
    env["UV_TOOL_BIN_DIR"] = str(destination)
    env["UV_TOOL_DIR"] = str(paths.home / ".local" / "share" / "uv" / "tools")
    if is_windows():
        # Windows cannot replace a tool environment while its executables are running.
        script = """
$ErrorActionPreference = 'Stop'
$toolPrefix = (Join-Path $env:UV_TOOL_DIR 'repowise') + [IO.Path]::DirectorySeparatorChar
$launcher = Join-Path $env:UV_TOOL_BIN_DIR 'repowise.exe'
@(Get-CimInstance Win32_Process | Where-Object {
    $_.ExecutablePath -and (
        $_.ExecutablePath.StartsWith($toolPrefix, [StringComparison]::OrdinalIgnoreCase) -or
        $_.ExecutablePath.Equals($launcher, [StringComparison]::OrdinalIgnoreCase)
    )
}).ProcessId -join ', '
"""
        running = run(
            ["pwsh", "-NoProfile", "-NonInteractive", "-Command", script], env=env, timeout=30
        ).stdout.strip()
        if running:
            raise KitError(
                f"RepoWise is still running (process IDs: {running}). "
                "Close Codex sessions and stop RepoWise watchers, then rerun this command "
                "from a separate PowerShell window. No RepoWise files were changed."
            )
    command = [uv, "tool", "install"]
    if force:
        command.append("--force")
    command.append(f"repowise=={version_expected}")
    run(command, env=env, timeout=1800)
    run([uv, "tool", "update-shell"], env=env, timeout=60)
    repowise = destination / runtime_executable("repowise")
    if not repowise.is_file():
        raise KitError(f"RepoWise {version_expected} installation did not create {repowise}")
    return str(repowise)


def ensure_repowise_runtime(
    paths: InstallPaths,
    *,
    force: bool = False,
    uv_installer: bytes | None = None,
    repowise_version: str | None = None,
) -> tuple[str, str]:
    uv = ensure_uv(paths, force=force, installer_bytes=uv_installer)
    return uv, ensure_repowise(
        paths,
        uv,
        force_install=force,
        version_expected=repowise_version,
    )


def repowise_init_args(prose: bool) -> list[str]:
    args = [
        "init",
        "--yes",
        "--no-codex",
        "--no-agents",
        "--no-editor-setup",
        "--no-distill-hook",
        "--no-claude-md",
        "--no-workspace",
    ]
    if prose:
        args.extend(["--prose", "--provider", "codex_cli"])
    else:
        args.append("--no-prose")
    return args


def repowise_bootstrap_path(paths: InstallPaths) -> Path:
    return paths.install_root / "runtime" / "repowise_bootstrap.py"


def install_runtime(paths: InstallPaths) -> Path:
    destination = repowise_bootstrap_path(paths)
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ROOT / "assets" / "runtime" / destination.name, destination)
    return destination


def repowise_config_block(
    repowise: str,
    bootstrap: Path,
    root: Path | None = None,
) -> str:
    lines = [
        "[mcp_servers.repowise]",
        f"command = {toml_string(sys.executable)}",
        f"args = [{toml_string(str(bootstrap))}, {toml_string(repowise)}]",
        'default_tools_approval_mode = "approve"',
        "required = true",
        "startup_timeout_sec = 1800",
    ]
    if root is not None:
        lines.append(f"cwd = {toml_string(str(root))}")
    return "\n".join(lines)


def ensure_no_external_repowise_table(text: str) -> None:
    stripped = remove_marker_block(text, REPOWISE_START, REPOWISE_END)
    if re.search(r"(?m)^\s*\[mcp_servers\.repowise\]\s*$", stripped):
        raise KitError(
            "A RepoWise MCP table already exists outside this kit's managed block. "
            "Remove or rename that table before setup so there is one owner."
        )


def global_repowise_config(paths: InstallPaths) -> Path:
    return paths.codex_home / "config.toml"


def validate_global_repowise_config(paths: InstallPaths) -> None:
    ensure_no_external_repowise_table(read_text(global_repowise_config(paths)))


def install_global_repowise(paths: InstallPaths, repowise: str) -> None:
    config = global_repowise_config(paths)
    updated = marker_block(
        read_text(config),
        REPOWISE_START,
        REPOWISE_END,
        repowise_config_block(repowise, repowise_bootstrap_path(paths)),
    )
    write_file(config, updated)


def uninstall_global_repowise(paths: InstallPaths) -> None:
    config = global_repowise_config(paths)
    if not config.exists():
        return
    updated = remove_marker_block(read_text(config), REPOWISE_START, REPOWISE_END)
    if updated:
        write_file(config, updated)
    else:
        config.unlink()


def repowise_command(
    root: Path,
    *args: str,
    paths: InstallPaths,
    repowise: str | None = None,
    timeout: int = 1800,
) -> subprocess.CompletedProcess[str]:
    if repowise is None:
        _, repowise = ensure_repowise_runtime(paths)
    env = os.environ.copy()
    env["REPOWISE_SKIP_EDITOR_SETUP"] = "1"
    result = run([repowise, *args], cwd=root, env=env, timeout=timeout, check=args[0] != "update")
    result.check_returncode()
    return result


def setup_repo(args: argparse.Namespace, paths: InstallPaths) -> None:
    root = resolve_git_root(Path(args.repo).expanduser().resolve())
    config = root / ".codex" / "config.toml"
    agents = root / "AGENTS.md"
    config_before = read_text(config)
    agents_before = read_text(agents)
    ensure_no_external_repowise_table(config_before)
    _, repowise = ensure_repowise_runtime(paths)
    bootstrap = install_runtime(paths)

    initialized = not (root / ".repowise").exists()
    if initialized:
        repowise_command(
            root,
            *repowise_init_args(args.prose),
            paths=paths,
            repowise=repowise,
        )
    repowise_command(
        root,
        "hook",
        "install",
        str(root),
        "--no-workspace",
        paths=paths,
        repowise=repowise,
    )
    if not initialized and (
        run(["git", "rev-parse", "--verify", "HEAD"], cwd=root, check=False).returncode
        == 0
    ):
        refresh(root, lambda *flags: repowise_command(root, *flags, paths=paths, repowise=repowise))

    config_after = marker_block(
        config_before,
        REPOWISE_START,
        REPOWISE_END,
        repowise_config_block(repowise, bootstrap, root),
    )
    write_file(config, config_after)
    agents_after = remove_marker_block(
        agents_before,
        AGENTS_START + ":repowise",
        AGENTS_END + ":repowise",
    )
    if agents_after != agents_before:
        if agents_after:
            write_file(agents, agents_after)
        else:
            agents.unlink()
    remove_path(root / ".codex-practical-kit")


def remove_repo(args: argparse.Namespace, paths: InstallPaths) -> None:
    root = resolve_git_root(Path(args.repo).expanduser().resolve())
    if (root / ".git").is_file():
        git_dir = Path(run(["git", "rev-parse", "--absolute-git-dir"], cwd=root).stdout.strip())
        common_dir = Path(run(["git", "rev-parse", "--git-common-dir"], cwd=root).stdout.strip())
        if not common_dir.is_absolute():
            common_dir = root / common_dir
        if git_dir.resolve() != common_dir.resolve():
            raise KitError(
                "Cannot remove RepoWise from a linked worktree because its Git hook is shared. "
                "Run remove-repo from the primary checkout."
            )
    config = root / ".codex" / "config.toml"
    agents = root / "AGENTS.md"
    config_before = read_text(config)
    ensure_no_external_repowise_table(config_before)
    _, repowise = ensure_repowise_runtime(paths)
    repowise_command(
        root,
        "hook",
        "uninstall",
        str(root),
        "--no-workspace",
        paths=paths,
        repowise=repowise,
    )
    write_file(
        config,
        marker_block(
            config_before,
            REPOWISE_START,
            REPOWISE_END,
            "[mcp_servers.repowise]\nenabled = false",
        ),
    )
    if agents.exists():
        updated = remove_marker_block(
            read_text(agents),
            AGENTS_START + ":repowise",
            AGENTS_END + ":repowise",
        )
        if updated:
            write_file(agents, updated)
        else:
            agents.unlink()
    if args.delete_index and (root / ".repowise").exists():
        shutil.rmtree(root / ".repowise")
    remove_roadmap_view(root)
    remove_path(root / ".codex-practical-kit")


def remove_roadmap_view(root: Path) -> None:
    result = run(
        ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],
        cwd=root,
        check=False,
        timeout=20,
    )
    common = Path(result.stdout.strip()).resolve() if result.returncode == 0 else None
    if common is None or common.name != ".git" or not common.is_dir():
        return
    view = common.parent / ".codex" / "roadmap-view.md"
    if view.is_file() and read_text(view).startswith(ROADMAP_VIEW_MARKER + "\n"):
        view.unlink()
    exclude = common / "info" / "exclude"
    if exclude.is_file() and ROADMAP_EXCLUDE_START in read_text(exclude):
        updated = remove_marker_block(
            read_text(exclude), ROADMAP_EXCLUDE_START, ROADMAP_EXCLUDE_END
        )
        if updated:
            write_file(exclude, updated)
        else:
            exclude.unlink()


def update_repowise(args: argparse.Namespace, paths: InstallPaths) -> None:
    root = resolve_git_root(Path(args.repo).expanduser().resolve())
    if not (root / ".repowise").exists():
        raise KitError(f"RepoWise is not initialized in {root}")
    refresh(root, lambda *flags: repowise_command(root, *flags, paths=paths), index_only=False)


# ---------- diagnostics ----------


def check(condition: bool, label: str, detail: str = "") -> bool:
    mark = "OK" if condition else "FAIL"
    print(f"[{mark}] {label}{(': ' + detail) if detail else ''}")
    return condition


def doctor(args: argparse.Namespace, paths: InstallPaths) -> int:
    ok = True
    for label, status in (("Ponytail", ponytail_status),):
        try:
            _, plugin = status(paths)
            detail = (
                f"{plugin.get('version', 'unknown version')} ({'enabled' if plugin.get('enabled') else 'disabled by user'})"
                if plugin else "not installed; run the toolkit installer"
            )
            ok &= check(plugin is not None, f"{label} native plugin and Node.js", detail)
        except KitError as exc:
            ok &= check(False, f"{label} native plugin and Node.js", str(exc))
    manifest = json_load(manifest_path(paths), {})
    ok &= check(isinstance(manifest, dict) and bool(manifest), "core install manifest", str(manifest_path(paths)))
    installed_version = manifest.get("kit_version") if isinstance(manifest, dict) else None
    ok &= check(installed_version == KIT_VERSION, "kit version", str(installed_version or "unknown"))
    installed_lock = paths.install_root / "upstream.lock.json"
    ok &= check(
        read_text(installed_lock) == read_text(ROOT / "upstream.lock.json"),
        "managed component lock",
        str(installed_lock),
    )
    for name in ALL_SKILLS:
        dest = paths.skills_home / name
        ok &= check(dest.exists(), f"skill {name}", str(dest))
    agents = paths.codex_home / "AGENTS.md"
    agents_text = read_text(agents)
    ok &= check(
        agents.exists()
        and AGENTS_START in agents_text
        and global_agents_body(paths) in agents_text,
        "global AGENTS block",
        str(agents),
    )
    plan = plans_path(paths)
    expected_plan = global_plans_body(paths)
    plan_recorded = manifest.get("plans_file") if isinstance(manifest, dict) else None
    ok &= check(
        plan_recorded == str(plan) and read_text(plan) == expected_plan,
        "global PLANS file",
        str(plan),
    )
    hooks_path = paths.codex_home / "config.toml"
    hooks_text = read_text(hooks_path)
    hook_root = paths.install_root / "hooks"
    installed_files = {path.name for path in hook_root.iterdir()} if hook_root.is_dir() else set()
    try:
        hooks_ok = configured_hook_events(paths, hooks_text) == set(MANAGED_HOOK_EVENTS)
    except KitError:
        hooks_ok = False
    hooks_ok = hooks_ok and installed_files == INSTALLED_HOOK_BASENAMES
    ok &= check(hooks_ok, "Codex hooks", str(hooks_path))

    global_config = global_repowise_config(paths)
    global_text = read_text(global_config)
    bootstrap = repowise_bootstrap_path(paths)
    ok &= check(
        REPOWISE_START in global_text
        and f"args = [{toml_string(str(bootstrap))}," in global_text
        and 'default_tools_approval_mode = "approve"' in global_text
        and "required = true" in global_text
        and "startup_timeout_sec = 1800" in global_text,
        "global RepoWise MCP config",
        str(global_config),
    )
    ok &= check(
        read_text(bootstrap) == read_text(ROOT / "assets" / "runtime" / bootstrap.name),
        "RepoWise bootstrap",
        str(bootstrap),
    )
    uv = find_runtime_command(paths, "uv")
    ok &= check(bool(uv), "uv", uv or "not found")
    if uv:
        uv_version = command_version([uv, "--version"])
        ok &= check(bool(uv_version), "uv version", uv_version or "unavailable")
    repowise = find_runtime_command(paths, "repowise")
    ok &= check(bool(repowise), "RepoWise command", repowise or "not found")
    if repowise:
        repowise_version = load_lock()["runtime_tools"]["repowise"]["version"]
        version = command_version([repowise, "--version"])
        ok &= check(
            bool(version and version.split()[-1] == repowise_version),
            f"RepoWise {repowise_version}",
            version or "unavailable",
        )

    codex = codex_executable()
    codex_version = command_version([codex, "--version"])
    ok &= check(bool(codex_version), "Codex CLI", codex_version or "not found")
    if codex_version:
        login = run(
            [codex, "login", "status"], check=False, timeout=30,
            env={**os.environ, "CODEX_HOME": str(paths.codex_home)},
        )
        login_text = (login.stdout or login.stderr).strip().replace("\n", " ")
        ok &= check(login.returncode == 0, "Codex login", login_text[:240])

    if args.repo:
        try:
            root = resolve_git_root(Path(args.repo).expanduser().resolve())
        except KitError as exc:
            ok &= check(False, "repository", str(exc))
        else:
            ok &= check((root / ".repowise").is_dir(), "RepoWise index", str(root / ".repowise"))
            config = read_text(root / ".codex" / "config.toml")
            disabled = bool(
                REPOWISE_START in config
                and re.search(r"(?m)^enabled\s*=\s*false\s*$", config)
            )
            ok &= check(
                not disabled,
                "repository RepoWise opt-out",
                "disabled" if disabled else "enabled",
            )
            hook_result = run(
                ["git", "rev-parse", "--git-path", "hooks"],
                cwd=root,
                check=False,
                timeout=20,
            )
            hook_dir = Path(hook_result.stdout.strip())
            if not hook_dir.is_absolute():
                hook_dir = root / hook_dir
            hook_path = hook_dir / "post-commit"
            hook = read_text(hook_path) if hook_result.returncode == 0 else ""
            ok &= check(
                "# repowise-hook-start" in hook and "# repowise-hook-end" in hook,
                "RepoWise post-commit hook",
                str(hook_path),
            )
    print("\nResult:", "ready" if ok else "needs attention")
    return 0 if ok else 1


# ---------- command line ----------


def add_path_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--home", help="Override the home directory (mainly for testing).")
    parser.add_argument("--codex-home", help="Override CODEX_HOME.")
    parser.add_argument("--skills-home", help="Override the Agent Skills directory.")
    parser.add_argument("--install-root", help="Override the kit data directory.")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Install minimal coding, ExecPlan, design preflight, adversarial review, docs, research, and RepoWise support for Codex."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    install = sub.add_parser("install", help="Install the Codex-native core kit.")
    add_path_options(install)
    install.add_argument("--repo", help="Also configure the given repository with RepoWise.")
    install.add_argument("--repowise-prose", action="store_true", help="Use the Codex subscription to generate RepoWise prose during setup.")

    uninstall = sub.add_parser("uninstall", help="Remove only material owned by this kit.")
    add_path_options(uninstall)
    uninstall.add_argument("--purge", action="store_true", help="Delete the kit data directory after removing integrations.")

    repo = sub.add_parser("setup-repo", help="Add a pinned, keyless RepoWise index and Codex MCP entry.")
    repo.add_argument("repo", nargs="?", default=".")
    repo.add_argument("--prose", action="store_true", help="Generate RepoWise prose through the authenticated Codex CLI subscription.")

    remove = sub.add_parser("remove-repo", help="Remove the managed RepoWise Codex integration.")
    remove.add_argument("repo", nargs="?", default=".")
    remove.add_argument("--delete-index", action="store_true", help="Also delete the local .repowise index.")

    update = sub.add_parser("repowise-update", help="Refresh the pinned RepoWise index.")
    update.add_argument("repo", nargs="?", default=".")

    sub.add_parser(
        "check-updates",
        help="Report managed component update availability.",
        description=(
            "Read upstream sources and report managed component updates. "
            "This read-only command changes no files or installations."
        ),
    )

    apply = sub.add_parser(
        "apply-updates",
        help="Apply every managed component update.",
        description=(
            "Read and validate every managed upstream candidate, update the source lock, "
            "and reconcile the selected toolkit installation."
        ),
    )
    add_path_options(apply)

    diag = sub.add_parser("doctor", help="Check the core kit and repository integration.")
    add_path_options(diag)
    diag.add_argument("--repo", help="Also check RepoWise in this repository.")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    paths = InstallPaths.from_args(args)
    try:
        if args.command == "setup-repo":
            setup_repo(args, paths)
            print("RepoWise is ready for this repository.")
            print("Start a new Codex session, then run `codex mcp list`.")
            return 0
        if args.command == "remove-repo":
            remove_repo(args, paths)
            print("Removed the managed RepoWise Codex integration.")
            if not args.delete_index:
                print("Kept the .repowise index. Use --delete-index to remove it.")
            return 0
        if args.command == "repowise-update":
            update_repowise(args, paths)
            print("RepoWise index updated.")
            return 0
        if args.command == "check-updates":
            check_updates()
            return 0
        if args.command == "apply-updates":
            apply_updates(args, paths)
            print("Managed component updates applied.")
            return 0

        if args.command == "install":
            install_core(args, paths)
            print("Core kit installed.")
            print(f"Skills: {paths.skills_home}")
            print(f"Global instructions: {paths.codex_home / 'AGENTS.md'}")
            print(f"Global ExecPlan rules: {plans_path(paths)}")
            print(f"Hooks: {paths.codex_home / 'config.toml'}")
            print("Ponytail: native Codex plugin; existing versions and settings preserved.")
            print("Open a new Codex session and use `/hooks` to review and trust toolkit and plugin hooks.")
            if args.repo:
                repo_args = argparse.Namespace(repo=args.repo, prose=args.repowise_prose)
                setup_repo(repo_args, paths)
                print(f"RepoWise configured for {resolve_git_root(Path(args.repo).expanduser().resolve())}.")
            return 0
        if args.command == "uninstall":
            if not uninstall_core(args, paths):
                print("Core kit is not installed. Nothing changed.")
                return 0
            print("Core kit integration removed.")
            if not args.purge:
                print(f"Kept toolkit files at {paths.install_root}.")
            return 0
        if args.command == "doctor":
            return doctor(args, paths)
        parser.error("unknown command")
    except subprocess.CalledProcessError as exc:
        print(f"ERROR: {exc.stderr or exc.stdout or exc}", file=sys.stderr)
        return 2
    except (RuntimeError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
