#!/usr/bin/env python3
"""Preview, install, or roll back the shared product-lifecycle skill package."""

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "skills" / "product-lifecycle"
PLATFORM_TARGETS = {
    "codex": Path(".agents/skills/product-lifecycle"),
    "claude": Path(".claude/skills/product-lifecycle"),
}
IGNORED_DIRECTORIES = {"__pycache__", ".ruff_cache", ".pytest_cache"}
IGNORED_SUFFIXES = {".pyc", ".pyo"}


def is_ignored(relative):
    return (
        any(part in IGNORED_DIRECTORIES for part in relative.parts)
        or relative.suffix.lower() in IGNORED_SUFFIXES
    )


def source_files(source=SOURCE):
    files = {}
    for path in sorted(source.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        relative = path.relative_to(source)
        if is_ignored(relative):
            continue
        files[relative.as_posix()] = path.read_bytes()
    return files


def target_files(target):
    files = {}
    if not target.is_dir():
        return files
    for path in sorted(target.rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(target)
        if is_ignored(relative):
            continue
        files[relative.as_posix()] = path.read_bytes()
    return files


def validate_source(source=SOURCE):
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from tools.validate import validate_package

    return validate_package(source)


def compare(source, target):
    files = source_files(source)
    existing = target_files(target)
    planned = []
    conflicts = []
    for relative in sorted(files):
        if relative not in existing:
            planned.append({"path": relative, "action": "create"})
        elif existing[relative] == files[relative]:
            planned.append({"path": relative, "action": "unchanged"})
        else:
            conflicts.append({"path": relative, "reason": "modified_by_user"})
    for relative in sorted(set(existing) - set(files)):
        conflicts.append({"path": relative, "reason": "extra_file"})
    return files, planned, conflicts


def payload(platform, target, status, planned=None, conflicts=None, **extra):
    result = {
        "platform": platform,
        "target": str(target),
        "status": status,
        "planned": planned or [],
        "conflicts": conflicts or [],
    }
    result.update(extra)
    return result


def install(platform, project, preview=False):
    project = project.resolve()
    target = (project / PLATFORM_TARGETS[platform]).resolve()
    if not project.is_dir():
        return payload(platform, target, "invalid_project"), 2
    errors = validate_source()
    if errors:
        return payload(platform, target, "invalid_source", errors=errors), 2

    files, planned, conflicts = compare(SOURCE, target)
    if preview:
        status = "preview_conflict" if conflicts else "preview"
        return payload(platform, target, status, planned, conflicts), 0
    if conflicts:
        return payload(platform, target, "conflict", planned, conflicts), 1

    created = []
    for entry in planned:
        if entry["action"] != "create":
            continue
        relative = entry["path"]
        destination = target / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(files[relative])
        created.append(relative)
    if not created:
        return payload(platform, target, "up_to_date", planned, conflicts), 0
    return payload(
        platform, target, "installed", planned, conflicts, created=created
    ), 0


def uninstall(platform, project):
    project = project.resolve()
    target = (project / PLATFORM_TARGETS[platform]).resolve()
    if not project.is_dir():
        return payload(platform, target, "invalid_project"), 2
    if not target.is_dir():
        return payload(platform, target, "not_installed"), 0

    files = source_files(SOURCE)
    existing = target_files(target)
    removed = []
    preserved = []
    for relative in sorted(existing):
        path = target / relative
        if relative in files and existing[relative] == files[relative]:
            path.unlink()
            removed.append(relative)
        else:
            reason = "modified_by_user" if relative in files else "extra_file"
            preserved.append({"path": relative, "reason": reason})

    for directory in sorted(
        (path for path in target.rglob("*") if path.is_dir()),
        key=lambda path: len(path.parts),
        reverse=True,
    ):
        if not any(directory.iterdir()):
            directory.rmdir()
    if target.exists() and not any(target.iterdir()):
        target.rmdir()

    status = "rolled_back" if removed else "nothing_to_remove"
    return payload(platform, target, status, removed=removed, preserved=preserved), 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("preview", "install", "uninstall"))
    parser.add_argument("--platform", choices=tuple(PLATFORM_TARGETS), required=True)
    parser.add_argument("--project", type=Path, required=True)
    args = parser.parse_args(argv)

    if args.action == "uninstall":
        result, code = uninstall(args.platform, args.project)
    else:
        result, code = install(
            args.platform, args.project, preview=args.action == "preview"
        )
    json.dump(result, sys.stdout, ensure_ascii=False, indent=2, sort_keys=True)
    sys.stdout.write("\n")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
