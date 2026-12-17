#!/usr/bin/env python3
"""Read-only project scan: detect toolchains and candidate commands.

The scan never runs project scripts or modifies the target project. It only
reads configuration files and checks whether the required runtime executables
are discoverable on PATH. Results are printed as JSON on stdout.
"""

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

IGNORED_DIRS = {
    ".git",
    ".idea",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    ".venv",
    ".vscode",
    "__pycache__",
    "build",
    "dist",
    "node_modules",
    "target",
    "venv",
}

# config file name -> (toolchain, runtime executable, candidate command)
CONFIG_RULES = {
    "pom.xml": ("maven", "mvn", "mvn test"),
    "pyproject.toml": ("python", "python", "python -m pytest"),
    "package.json": ("node", "npm", "npm test"),
    "go.mod": ("go", "go", "go test ./..."),
    "Cargo.toml": ("rust", "cargo", "cargo test"),
}


def find_config_files(root):
    found = []
    for current, directories, files in os.walk(root):
        directories[:] = sorted(
            name
            for name in directories
            if name not in IGNORED_DIRS and not name.startswith(".")
        )
        for name in sorted(files):
            if name in CONFIG_RULES:
                path = Path(current) / name
                found.append(path)
    return sorted(found, key=lambda path: path.relative_to(root).as_posix())


def node_command(path):
    """Pick a candidate npm command from package.json scripts without running it."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return CONFIG_RULES["package.json"][2]
    scripts = data.get("scripts") if isinstance(data, dict) else None
    if not isinstance(scripts, dict):
        return CONFIG_RULES["package.json"][2]
    if "test" in scripts:
        return "npm test"
    if "build" in scripts:
        return "npm run build"
    return CONFIG_RULES["package.json"][2]


def command_for(path):
    _toolchain, _runtime, default_command = CONFIG_RULES[path.name]
    if path.name == "package.json":
        return node_command(path)
    return default_command


def scan_project(root):
    root = root.resolve()
    configs = find_config_files(root)
    if not configs:
        return {
            "root": str(root),
            "git_present": (root / ".git").exists(),
            "status": "unknown_toolchain",
            "commands": [],
            "missing_runtimes": [],
            "project_commands_executed": [],
        }

    commands = []
    missing_runtimes = []
    for path in configs:
        toolchain, runtime, _default = CONFIG_RULES[path.name]
        relative = path.relative_to(root).as_posix()
        available = shutil.which(runtime) is not None
        if not available and runtime not in missing_runtimes:
            missing_runtimes.append(runtime)
        commands.append(
            {
                "source": relative,
                "toolchain": toolchain,
                "runtime": runtime,
                "runtime_available": available,
                "command": command_for(path),
                "status": "candidate",
            }
        )

    return {
        "root": str(root),
        "git_present": (root / ".git").exists(),
        "status": "missing_runtime" if missing_runtimes else "ok",
        "commands": commands,
        "missing_runtimes": sorted(missing_runtimes),
        "project_commands_executed": [],
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Target project root directory")
    args = parser.parse_args(argv)
    if not args.root.is_dir():
        parser.exit(2, f"ERROR: project root is not a directory: {args.root}\n")
    result = scan_project(args.root)
    json.dump(result, sys.stdout, ensure_ascii=False, indent=2, sort_keys=True)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
