"""Isolated inputs for toolchain and plan recovery tests."""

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
