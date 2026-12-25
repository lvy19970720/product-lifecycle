#!/usr/bin/env python3
"""Resolve user intent to a product-lifecycle route without writing files.

The routing table mirrors references/routing.md. Output is JSON on stdout.
"""

import argparse
import json
import re
import sys
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
BASE_REFERENCES = ("references/core.md", "references/routing.md")
LETTER_COMMAND = re.compile(
    r"^(?:请\s*)?(?:按\s*)?(?:手册\s*)?(?:模式\s*)?([a-dA-D])"
    r"\s*(?:模式)?\s*(?:执行|做|吧)?[。.!！]?$"
)
VAGUE_COMMANDS = {"帮我处理一下", "处理一下", "看看", "搞一下", "帮我看看"}
FRONTEND_KEYWORDS = ("前端", "react", "vue", "页面", "样式", "组件", "浏览器")
REFERENCE_SECTION = re.compile(
    r"(?mi)^\s{0,3}(?:#{1,6}\s*)?(?:参考材料|引用材料|附件内容|引用|示例|"
    r"references?|attached material|examples?)\s*[:：]?\s*(?:$|(?<=[:：]))"
)
READ_ONLY_REQUEST = re.compile(
    r"^(?:请\s*|帮我\s*)?(?:只分析|仅分析|只评估|仅评估|先分析|"
    r"分析|评估|判断)(?!报告)"
)
DOCUMENT_EDIT = re.compile(
    r"^(?:请\s*|帮我\s*|只|仅)*(?:整理|修订|编辑|更新|修改|改写|补充)"
)
MARKDOWN_PATH = re.compile(
    r"`([^`\r\n]+?\.md)`|(?<![\w/\\.-])([\w./\\-]+\.md)(?![\w.-])",
    re.IGNORECASE,
)


def request_only(text):
    head = REFERENCE_SECTION.split(text, maxsplit=1)[0]
    lines = []
    fence = None
    for line in head.splitlines():
        trimmed = line.lstrip()
        marker = trimmed[:3]
        if marker in {"```", "~~~"}:
            if fence is None:
                fence = marker
            elif marker == fence:
                fence = None
            continue
        if fence is None and not trimmed.startswith(">"):
            lines.append(line)
    return "\n".join(lines).strip()


def document_targets(text):
    paths = []
    for match in MARKDOWN_PATH.finditer(text):
        raw = (match.group(1) or match.group(2)).replace("\\", "/")
        path = Path(raw)
        if (
            raw.startswith(("/", "~"))
            or ":" in raw
            or ".." in path.parts
            or not path.parts
        ):
            return ()
        paths.append(path.as_posix())
    return tuple(dict.fromkeys(paths))


def rule(
    flow,
    scenario,
    primary_route,
    mode,
    keywords,
    references=(),
    allowed_writes=(),
    write_scope="authorized_project_files",
    stop_position="stop_after_verified_commit",
):
    return {
        "flow": flow,
        "scenario": scenario,
        "primary_route": primary_route,
        "mode": mode,
        "keywords": tuple(keyword.lower() for keyword in keywords),
        "references": tuple(references),
        "allowed_writes": tuple(allowed_writes),
        "write_scope": write_scope,
        "stop_position": stop_position,
    }


RULES = (
    rule(
        "discuss",
        None,
        "product_iteration",
        "discuss",
        ("只讨论", "先聊需求", "聊需求", "需求讨论"),
        references=("references/product.md",),
        write_scope="none",
        stop_position="discuss_in_chat_without_writing",
    ),
    rule(
        "plan_only",
        None,
        "product_iteration",
        "plan",
        ("只出方案", "出方案", "只出蓝图", "只写蓝图", "方案待确认"),
        references=(
            "references/product.md",
            "references/design.md",
            "assets/PRD.md",
            "assets/PLAN.md",
        ),
        allowed_writes=("docs/ITERATION_PLAN.md",),
        write_scope="blueprint_only",
        stop_position="await_plan_confirmation_before_code",
    ),
    rule(
        "review",
        None,
        "review",
        "review",
        ("代码审查", "code review", "只读审查", "只审查", "只读代码审查", "审查报告"),
        references=("references/review.md",),
        allowed_writes=("docs/audit/CODE_REVIEW_REPORT.md",),
        write_scope="audit_report",
        stop_position="report_only_await_confirmation_before_fixes",
    ),
    rule(
        "slimming",
        None,
        "slimming",
        "slimming",
        ("瘦身", "project-slimming", "死代码", "量化审计"),
        references=("references/refactoring.md",),
        allowed_writes=("docs/audit/SLIMMING_REPORT.md",),
        write_scope="audit_report",
        stop_position="report_only_await_confirmation_before_deleting",
    ),
    rule(
        "release_prepare",
        None,
        "release",
        "release_prepare",
        ("准备上线", "发布准备", "上线准备", "发布计划"),
        references=("references/release.md", "assets/RELEASE.md"),
        allowed_writes=("docs/audit/RELEASE.md",),
        write_scope="release_report",
        stop_position="await_production_authorization",
    ),
    rule(
        "deliver_to_test",
        None,
        "product_iteration",
        "deliver",
        ("做到提测", "进入提测", "交付到提测", "实现到提测"),
        references=("references/design.md", "references/delivery.md"),
        write_scope="authorized_project_files",
        stop_position="stop_at_test_delivery_with_manual_checklist",
    ),
    rule(
        "resume",
        None,
        "resume",
        "resume",
        ("继续推进", "断点续推", "恢复进度", "活跃蓝图", "未完成 phase", "接着上一步"),
        write_scope="active_blueprint",
        stop_position="recover_from_plan_and_git",
    ),
    rule(
        "new_project",
        1,
        "product_iteration",
        "blueprint",
        ("从零", "0-1", "全新项目", "新项目开发", "新建项目"),
        references=(
            "references/product.md",
            "references/design.md",
            "assets/PRD.md",
            "assets/PLAN.md",
        ),
        allowed_writes=("docs/ITERATION_PLAN.md",),
        write_scope="blueprint",
        stop_position="await_blueprint_confirmation_before_code",
    ),
    rule(
        "legacy_iteration",
        2,
        "product_iteration",
        "blueprint",
        ("新版本", "版本迭代", "存量项目", "二开", "增量闭环"),
        references=(
            "references/product.md",
            "references/design.md",
            "assets/PRD.md",
            "assets/PLAN.md",
        ),
        allowed_writes=("docs/ITERATION_PLAN.md",),
        write_scope="blueprint",
        stop_position="await_blueprint_confirmation_before_code",
    ),
    rule(
        "refactor",
        3,
        "engineering",
        "blueprint",
        ("重构", "技术栈迁移", "迁移到", "老项目改造"),
        references=("references/refactoring.md", "references/delivery.md"),
        allowed_writes=("docs/REFACTOR_PLAN.md",),
        write_scope="blueprint",
        stop_position="await_refactor_plan_confirmation_before_code",
    ),
    rule(
        "single_fix",
        4,
        "maintenance",
        "micro",
        (
            "单点修复",
            "单点 bug",
            "单点bug",
            "修复这个",
            "修复一个 bug",
            "bug 修复",
            "报错信息",
        ),
        references=("references/delivery.md",),
    ),
    rule(
        "spike",
        5,
        "engineering",
        "micro",
        ("预研", "原型验证", "spike", "poc", "可行性验证"),
        references=("references/delivery.md",),
        write_scope="spike_artifact_only",
        stop_position="stop_with_spike_report",
    ),
    rule(
        "hotfix",
        6,
        "maintenance",
        "hotfix",
        ("线上故障", "线上紧急", "紧急故障", "hotfix", "告警", "止血"),
        references=("references/maintenance.md", "references/delivery.md"),
        stop_position="stop_after_mitigation_confirmation",
    ),
    rule(
        "dependency",
        7,
        "maintenance",
        "micro",
        ("依赖升级", "漏洞", "cve", "供应链", "依赖治理"),
        references=("references/maintenance.md",),
        stop_position="stop_after_full_verification",
    ),
    rule(
        "performance",
        8,
        "performance",
        "micro",
        ("性能优化", "性能问题", "性能", "可观测", "慢查询", "内存泄漏", "压测"),
        references=("references/performance.md", "assets/PERF_REPORT.md"),
        stop_position="stop_after_report_with_baseline_comparison",
    ),
    rule(
        "database",
        9,
        "engineering",
        "micro",
        ("数据库", "schema", "表结构", "数据修复", "迁移脚本", "索引"),
        references=("references/delivery.md", "references/refactoring.md"),
        stop_position="await_confirmation_before_production_data",
    ),
    rule(
        "api",
        10,
        "engineering",
        "micro",
        ("接口契约", "openapi", "api 契约", "接口变更", "接口联调", "接口参数", "接口"),
        references=("references/delivery.md", "references/design.md"),
    ),
    rule(
        "governance",
        11,
        "maintenance",
        "micro",
        ("技术债", "补测试", "测试补强", "文档治理", "治理"),
        references=("references/refactoring.md", "references/review.md"),
    ),
    rule(
        "parallel",
        12,
        "engineering",
        "parallel",
        ("受控并行", "多 agent", "多agent", "并行", "worktree"),
        references=("references/delivery.md", "references/refactoring.md"),
        stop_position="orchestrate_main_thread_shared_files",
    ),
    rule(
        "onboarding",
        13,
        "maintenance",
        "audit",
        ("项目交接", "交接", "接管", "遗留系统", "接手"),
        references=("references/review.md", "references/refactoring.md"),
        allowed_writes=("docs/audit/ONBOARDING_REPORT.md",),
        write_scope="audit_report",
        stop_position="read_only_until_report_delivered",
    ),
    rule(
        "ci",
        14,
        "release",
        "ci",
        ("ci/cd", "ci ", "流水线", "工程基建", "构建缓存", "持续集成"),
        references=("references/release.md", "references/delivery.md"),
        allowed_writes=("docs/audit/CI_REPORT.md",),
        write_scope="audit_report",
        stop_position="stop_after_full_pipeline_evidence",
    ),
    rule(
        "frontend_change",
        None,
        "engineering",
        "micro",
        ("前端", "页面", "样式", "react", "vue", "浏览器"),
        references=("references/delivery.md", "references/design.md"),
        write_scope="authorized_project_files",
    ),
)


def build(
    text,
    primary_route,
    mode,
    flow,
    scenario,
    references,
    allowed_writes,
    write_scope,
    stop_position,
    needs_clarification,
    reason=None,
    project=None,
):
    unavailable = [
        reference for reference in references if not (SKILL_ROOT / reference).is_file()
    ]
    result = {
        "input": text,
        "needs_clarification": needs_clarification,
        "primary_route": primary_route,
        "mode": mode,
        "flow": flow,
        "legacy_scenario": scenario,
        "references": list(references),
        "unavailable_references": unavailable,
        "allowed_writes": list(allowed_writes),
        "write_scope": write_scope,
        "stop_position": stop_position,
        "deletes": [],
    }
    if reason is not None:
        result["clarification_reason"] = reason
    if project is not None:
        result["project"] = str(project.resolve())
    return result


def resolve(text, project=None, references=()):
    request = request_only(text)
    result = resolve_request(request, project=project)
    result["reference_count"] = len(references) + int(request != text.strip())
    return result


def resolve_request(text, project=None):
    normalized = text.lower()
    if READ_ONLY_REQUEST.match(normalized):
        return build(
            text,
            "analysis",
            "analysis",
            "read_only_analysis",
            None,
            BASE_REFERENCES,
            (),
            "none",
            "report_analysis_without_writing",
            False,
            project=project,
        )
    targets = document_targets(text) if DOCUMENT_EDIT.match(text) else ()
    if targets:
        return build(
            text,
            "maintenance",
            "micro",
            "document_edit",
            None,
            BASE_REFERENCES,
            targets,
            "named_documents_only",
            "stop_after_verified_document_edit",
            False,
            project=project,
        )
    if not normalized or normalized in VAGUE_COMMANDS:
        return build(
            text,
            None,
            "clarify",
            "clarify",
            None,
            BASE_REFERENCES,
            (),
            "none",
            "clarify_before_any_write",
            True,
            "unspecified_intent",
            project,
        )
    if LETTER_COMMAND.fullmatch(normalized):
        return build(
            text,
            None,
            "clarify",
            "clarify",
            None,
            BASE_REFERENCES,
            (),
            "none",
            "clarify_before_any_write",
            True,
            "ambiguous_legacy_mode_letter",
            project,
        )

    for item in RULES:
        if not any(keyword in normalized for keyword in item["keywords"]):
            continue
        references = list(BASE_REFERENCES)
        references.extend(
            reference for reference in item["references"] if reference not in references
        )
        if (
            any(keyword in normalized for keyword in FRONTEND_KEYWORDS)
            and "references/frontend.md" not in references
        ):
            references.append("references/frontend.md")
        return build(
            text,
            item["primary_route"],
            item["mode"],
            item["flow"],
            item["scenario"],
            references,
            item["allowed_writes"],
            item["write_scope"],
            item["stop_position"],
            False,
            project=project,
        )

    return build(
        text,
        None,
        "clarify",
        "clarify",
        None,
        BASE_REFERENCES,
        (),
        "none",
        "clarify_before_any_write",
        True,
        "unmatched_intent",
        project,
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--request",
        "--text",
        dest="request",
        required=True,
        help="Current user request, without attached material",
    )
    parser.add_argument(
        "--reference",
        action="append",
        default=[],
        help="Inert quoted material; repeat for multiple references",
    )
    parser.add_argument(
        "--project",
        type=Path,
        help="Optional target project path; routing stays read-only",
    )
    args = parser.parse_args(argv)
    result = resolve(args.request, project=args.project, references=args.reference)
    json.dump(result, sys.stdout, ensure_ascii=False, indent=2, sort_keys=True)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
