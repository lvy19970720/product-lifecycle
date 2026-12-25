"""Check the repository's skill package and acceptance test registration."""

import argparse
import ast
import hashlib
import importlib.util
import json
import re
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "product-lifecycle"
V3_PLAN = Path("docs/archive/2026-12-17-product-lifecycle-v3/ITERATION_PLAN.md")
ENTRY_REFERENCES = {"references/core.md", "references/routing.md"}
ROUTING_ROW = re.compile(
    r"^\|\s*(\d+)\s+[^|]+\|\s*[^|]+\|\s*`([^`]+)`\s*\|\s*`([^`]+)`\s*\|\s*([^|]+)\|$"
)
TABLE_RESOURCE = re.compile(r"`((?:references|assets)/[^`]+)`")
ENTRY_RESOURCE = re.compile(r"(?:references|assets)/[A-Za-z0-9_-]+\.md")


def _is_link(path):
    checker = getattr(path, "is_junction", None)
    return path.is_symlink() or (bool(checker()) if callable(checker) else False)


def validate_package(skill):
    entry = skill / "SKILL.md"
    if not entry.is_file():
        return ["SKILL.md is missing"]
    content = entry.read_text(encoding="utf-8")
    frontmatter = re.match(r"\A---\n(.+?)\n---\n(.*)\Z", content, re.DOTALL)
    if not frontmatter:
        return ["SKILL.md needs YAML frontmatter and a body"]

    errors = []
    # The shared entry uses plain, single-line scalars for these two fields.
    fields = {}
    for line in frontmatter[1].splitlines():
        if not line.strip() or line.lstrip().startswith("#") or line[0].isspace():
            continue
        key, separator, value = line.partition(":")
        if not separator or key in fields:
            errors.append(f"Invalid or repeated frontmatter field: {line}")
            continue
        fields[key] = value.strip()
    name = fields.get("name", "")
    if name != skill.name or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name):
        errors.append("Skill name must match its directory and use kebab-case")
    if len(name) > 64:
        errors.append("Skill name exceeds 64 characters")
    description = fields.get("description", "").strip("\"'")
    if not 1 <= len(description) <= 1024:
        errors.append("Skill description must be 1–1024 characters")
    if not frontmatter[2].strip():
        errors.append("SKILL.md has no instructions")

    package_root = skill.resolve()
    for path in sorted(skill.rglob("*")):
        relative = path.relative_to(skill).as_posix()
        if _is_link(path):
            errors.append(f"Package contains a link to a filesystem entry: {relative}")
        elif path.suffix.lower() == ".md" and path.is_file():
            errors.extend(validate_links(path, package_root))
    return errors


def validate_links(path, root):
    errors = []
    content = path.read_text(encoding="utf-8")
    # Reference files in this repository use inline Markdown links.
    content = re.sub(
        r"(?ms)^ {0,3}(`{3,}|~{3,})[^\n]*\n.*?^ {0,3}\1[ \t]*$", "", content
    )
    content = re.sub(r"(`+)[^\n]*?\1", "", content)
    for match in re.finditer(r"\[[^\]\n]+\]\(\s*(<[^>\n]+>|[^\s)]+)", content):
        href = urlsplit(match[1].strip("<>"))
        if href.scheme in {"https", "http", "mailto"} or not match[1].strip("<>"):
            continue
        link_path = unquote(href.path)
        if not link_path and not (href.scheme or href.netloc):
            continue
        target = (path.parent / link_path).resolve()
        if href.scheme or href.netloc or not target.is_relative_to(root):
            errors.append(f"Link leaves the skill package: {match[1]}")
        elif not target.exists():
            errors.append(f"Missing local link in {path.relative_to(root)}: {match[1]}")
    return errors


def _route_rules(skill):
    """Execute route.py without writing bytecode and index legacy scenario rules."""
    path = skill / "scripts" / "route.py"
    spec = importlib.util.spec_from_file_location("product_lifecycle_route", path)
    if spec is None or spec.loader is None:
        raise ValueError("route.py cannot be loaded")
    module = importlib.util.module_from_spec(spec)
    previous = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    return {
        item["scenario"]: item
        for item in module.RULES
        if item.get("scenario") is not None
    }


def validate_routing(skill):
    """Keep routing.md's scenario table aligned with route.py and SKILL.md slim."""
    routing = skill / "references" / "routing.md"
    entry = skill / "SKILL.md"
    if not routing.is_file() or not entry.is_file():
        return ["Routing table or SKILL.md is missing"]

    errors = []
    rows = {}
    for line in routing.read_text(encoding="utf-8").splitlines():
        match = ROUTING_ROW.match(line)
        if match is None:
            continue
        number = int(match[1])
        if number in rows:
            errors.append(f"Routing table repeats scenario {number}")
        rows[number] = (match[2], match[3], sorted(TABLE_RESOURCE.findall(match[4])))

    rules = _route_rules(skill)
    if set(rows) != set(rules):
        errors.append(
            f"Routing table scenarios {sorted(rows)} do not match route.py {sorted(rules)}"
        )
    for number in sorted(set(rows) & set(rules)):
        primary, mode, references = rows[number]
        rule = rules[number]
        if primary != rule["primary_route"]:
            errors.append(
                f"Routing table scenario {number} primary_route {primary} "
                f"!= route.py {rule['primary_route']}"
            )
        if mode != rule["mode"]:
            errors.append(
                f"Routing table scenario {number} mode {mode} "
                f"!= route.py {rule['mode']}"
            )
        expected = sorted(rule["references"])
        if references != expected:
            errors.append(
                f"Routing table scenario {number} references {references} "
                f"!= route.py {expected}"
            )

    repeated = sorted(
        set(ENTRY_RESOURCE.findall(entry.read_text(encoding="utf-8")))
        - ENTRY_REFERENCES
    )
    if repeated:
        errors.append(
            "SKILL.md repeats stage resources; keep them in routing.md: "
            + ", ".join(repeated)
        )
    return errors


def validate_registration(root):
    plan_path = root / V3_PLAN
    if not plan_path.is_file():
        plan_path = root / "docs/ITERATION_PLAN.md"
    plan = plan_path.read_text(encoding="utf-8")
    rows = re.findall(r"(?m)^\| AC-(\d+) \|[^\n]+\| Phase (\d+) \|$", plan)
    declared = {int(number): int(phase) for number, phase in rows}
    if len(rows) != len(declared) or not declared:
        return ["Acceptance table is missing or contains duplicate IDs"]

    errors = []
    found = Counter()
    phase_sections = re.split(r"(?m)^- \[([ x])\] \*\*Phase (\d+) · [^\n]+\n", plan)
    phases = {
        int(number): (checked == "x", body)
        for checked, number, body in zip(
            phase_sections[1::3], phase_sections[2::3], phase_sections[3::3]
        )
    }
    for path in sorted((root / "tests").glob("test_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef):
                continue
            match = re.fullmatch(r"test_ac(\d+)", node.name)
            if not match:
                continue
            number = int(match[1])
            found[number] += 1
            test_id = f"{path.relative_to(root).as_posix()}::{node.name}"
            phase = declared.get(number)
            checked, body = phases.get(phase, (False, ""))
            if f"`{test_id}`" not in body:
                errors.append(f"Test is missing from Phase {phase}: {test_id}")
            for decorator in node.decorator_list:
                if (
                    not isinstance(decorator, ast.Call)
                    or ast.unparse(decorator.func) != "unittest.skip"
                ):
                    continue
                expected = f"Pending Phase {declared.get(number)}: AC-{number}"
                if (
                    len(decorator.args) != 1
                    or not isinstance(decorator.args[0], ast.Constant)
                    or decorator.args[0].value != expected
                ):
                    errors.append(f"Incorrect pending reason for {test_id}: {expected}")
                if checked:
                    errors.append(f"Completed Phase {phase} still skips {test_id}")

    if found != Counter(declared.keys()):
        errors.append(
            f"Expected one test per AC: declared={sorted(declared)}, tests={dict(found)}"
        )
    return errors


def validate_legacy(legacy_root):
    manifest = json.loads(
        (ROOT / "tests/fixtures/legacy_sources.json").read_text(encoding="utf-8")
    )
    errors = []
    for name, digest in manifest.items():
        path = legacy_root / name
        if (
            not path.is_file()
            or hashlib.sha256(path.read_bytes()).hexdigest() != digest
        ):
            errors.append(
                f"Legacy source missing or changed from the migration baseline: {name}"
            )
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--legacy-root",
        type=Path,
        help="Verify the v2.2 source snapshot when available",
    )
    args = parser.parse_args()
    try:
        errors = (
            validate_package(SKILL)
            + validate_routing(SKILL)
            + validate_registration(ROOT)
        )
        if args.legacy_root is not None:
            errors.extend(validate_legacy(args.legacy_root))
    except (OSError, ValueError, SyntaxError) as exc:
        parser.exit(1, f"FAIL: {exc}\n")
    if errors:
        parser.exit(1, "\n".join(f"FAIL: {error}" for error in errors) + "\n")
    print(
        "PASS: Skill package links, routing consistency and blueprint test registration"
    )
    if args.legacy_root is not None:
        print("PASS: 11 v2.2 source files match the migration baseline")


if __name__ == "__main__":
    main()
