"""Isolated inputs for toolchain, plan recovery, and product tests."""

from textwrap import dedent

PROJECT_FILES = {
    "java": {
        "pom.xml": dedent("""\
        <project xmlns="http://maven.apache.org/POM/4.0.0">
          <modelVersion>4.0.0</modelVersion><groupId>example</groupId>
          <artifactId>fixture</artifactId><version>1.0</version>
        </project>
        """)
    },
    "python": {"pyproject.toml": '[project]\nname = "example"\nversion = "0.1.0"\n'},
    "node": {"package.json": '{"name":"sample","scripts":{"test":"node --test"}}\n'},
    "go": {"go.mod": "module example.test/product\n\ngo 1.22\n"},
    "rust": {"Cargo.toml": '[package]\nname = "sample"\nversion = "0.1.0"\n'},
    "mixed": {
        "web/package.json": '{"name":"web","scripts":{"test":"node --test"}}\n',
        "api/go.mod": "module example.test/api\n\ngo 1.22\n",
    },
    "unsupported": {"notes.txt": "This project has no known toolchain.\n"},
}

RESUME_PLAN = dedent("""\
    # Fixture iteration plan

    - [x] **Phase 0 · Baseline**
      - **前置依赖** 无。
    - [ ] **Phase 1 · Delivery**
      - **前置依赖** Phase 0。
    - [ ] **Phase 2 · Verification**
      - **前置依赖** Phase 1。
    """)

RECOVERY_BLOCKERS = {
    "two_plans": "multiple_active_plans",
    "commit_mismatch": "plan_commit_mismatch",
    "working_tree_conflict": "working_tree_conflict",
}

BATCH_UPLOAD_SPEC = {
    "feature": "知识库批量上传",
    "requirements": [
        {
            "id": "R1",
            "title": "一次批量上传最多 20 个文件，第 21 个文件被拒绝并保留已选文件",
            "in_scope": True,
        },
        {
            "id": "R2",
            "title": "单个文件失败后可单独重试，成功项不重复写入",
            "in_scope": True,
        },
        {"id": "R3", "title": "固定原有单文件上传行为", "in_scope": True},
        {"id": "R4", "title": "拖拽文件夹上传", "in_scope": False},
    ],
    "acceptance": [
        {
            "id": "AC-1",
            "requirement_id": "R1",
            "type": "automated",
            "scenario": "reject_21st_file",
        },
        {
            "id": "AC-2",
            "requirement_id": "R2",
            "type": "automated",
            "scenario": "retry_one_failed_file",
        },
        {
            "id": "AC-3",
            "requirement_id": "R3",
            "type": "manual",
            "scenario": "single_upload_unchanged",
        },
    ],
    "required_scenarios": ["retry_one_failed_file"],
    "scenario_results": {
        "retry_one_failed_file": {
            "files_retried": 1,
            "existing_successes_written_again": 0,
        }
    },
    "assumptions": [
        {
            "id": "A1",
            "text": "沿用现有单文件大小上限",
            "key": True,
            "status": "confirmed",
        },
        {
            "id": "A2",
            "text": "失败项在页面保留到用户手动重试",
            "key": False,
            "status": "unconfirmed",
        },
    ],
}

RELEASE_REQUESTS = {
    "prepare_only": {
        "intent": "prepare",
        "artifact": "fixture-v1",
        "rollback_plan": "restore fixture-v0",
        "approved_artifact": None,
    },
    "missing_rollback": {
        "intent": "rehearse",
        "artifact": "fixture-v1",
        "rollback_plan": None,
        "approved_artifact": "fixture-v1",
    },
    "mismatched_artifact": {
        "intent": "rehearse",
        "artifact": "fixture-v2",
        "rollback_plan": "restore fixture-v0",
        "approved_artifact": "fixture-v1",
    },
}
