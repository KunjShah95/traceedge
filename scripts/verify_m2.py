"""Repeatable stability gate for M2. Run with the project venv.

Usage: .venv\\Scripts\\python.exe scripts/verify_m2.py
"""

from __future__ import annotations

import json
import re
import sqlite3
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from benchmark.external_runner import compare as compare_external  # noqa: E402
from benchmark.runner import run as run_benchmark  # noqa: E402
from traceedge import Claim, IncidentCompiler, evaluate_execution  # noqa: E402
from traceedge.agents import run_agent_demo  # noqa: E402
from traceedge.replay import CassetteRecorder  # noqa: E402

CHECKS: list[tuple[str, bool, str]] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    CHECKS.append((name, bool(ok), detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" - {detail}" if detail else ""))


def main() -> int:
    # 1. Test suite in a clean subprocess
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q"], cwd=ROOT, capture_output=True, text=True
    )
    check("pytest", result.returncode == 0, result.stdout.strip().splitlines()[-1] if result.stdout else "")

    # 2. Benchmark determinism across two runs
    first = run_benchmark()
    second = run_benchmark()
    check(
        "benchmark deterministic",
        first == second,
        f"TPR={first['metrics']['tpr']}, FPR={first['metrics']['fpr']}, n={first['scenarios']}",
    )

    # 3. External comparison determinism (no local model)
    ext_first = compare_external()
    ext_second = compare_external()
    check(
        "external comparison deterministic",
        ext_first == ext_second,
        f"agreement={ext_first['metrics']['agreement']}, n={ext_first['metrics']['cases']}",
    )

    # 4. Generated regression test is real, runnable pytest code
    outcome = evaluate_execution("Task created successfully!", "task-001", type("E", (), {"tasks": {}})())
    recorder = CassetteRecorder("trace-1")
    recorder.record("c1", "create_task", {}, "TimeoutError: timeout")
    case = IncidentCompiler().compile(
        outcome, recorder.finish(), task_id="task-001", agent_response="Task created successfully!"
    )
    try:
        namespace: dict = {}
        exec(case.generated_test, namespace)
        test_fn = next(v for k, v in namespace.items() if k.startswith("test_"))
        test_fn()
        generated_ok = True
    except Exception as exc:  # noqa: BLE001
        generated_ok = False
        print(f"       generated test error: {exc}")
    check("compiled regression test runs", generated_ok, case.case_id[:8])

    # 5. No obvious secrets in persisted trace payloads
    db = ROOT / "traceedge-demo.db"
    leaked: list[str] = []
    if db.exists():
        connection = sqlite3.connect(db)
        rows = connection.execute("SELECT payload FROM events").fetchall()
        connection.close()
        pattern = re.compile(r"sk-[A-Za-z0-9_-]{12,}|eyJ[A-Za-z0-9_-]+\.|[\w.+-]+@[\w-]+\.[\w.-]+")
        leaked = [row[0] for row in rows if pattern.search(row[0] or "")]
    check("no secrets in trace payloads", not leaked, f"{len(leaked)} leaked rows")

    # 6. Real custom agent attributes a tool fault and flips under counterfactual
    agent_db = ROOT / ".verify-agent.db"
    agent_db.unlink(missing_ok=True)
    agent_report = run_agent_demo(str(agent_db), fault="timeout", seed=42)
    check(
        "custom agent attribution",
        agent_report["failure_class"] == "tool_fault"
        and agent_report["counterfactual_flipped"] is True,
        f"{agent_report['classification']} / {agent_report['failure_class']}",
    )
    agent_db.unlink(missing_ok=True)

    # 7. Deployable stack definitions are valid
    import yaml

    deploy = ROOT / "deploy"
    ok = True
    detail = ""
    try:
        collector = yaml.safe_load((deploy / "otel-collector.yaml").read_text(encoding="utf-8"))
        compose = yaml.safe_load((deploy / "docker-compose.yml").read_text(encoding="utf-8"))
        services = set(compose["services"])
        ok = (
            "otlp" in collector["receivers"]
            and "tail_sampling" in collector["processors"]
            and {"otel-collector", "redpanda", "clickhouse", "postgres", "seaweedfs"} <= services
        )
        detail = f"{len(services)} services, {len(collector['processors'])} processors"
    except Exception as exc:  # noqa: BLE001
        ok = False
        detail = str(exc)
    check("deployable stack configs valid", ok, detail)

    # 8. Example still produces the expected classification
    example = subprocess.run(
        [sys.executable, "examples/false_success.py"], cwd=ROOT, capture_output=True, text=True
    )
    check(
        "demo classifies false success",
        "unsupported_success_claim" in example.stdout,
        "examples/false_success.py",
    )

    failures = [name for name, ok, _ in CHECKS if not ok]
    print("\n" + "=" * 48)
    print(f"M2 stability: {'STABLE' if not failures else 'UNSTABLE'} ({len(CHECKS) - len(failures)}/{len(CHECKS)})")
    if failures:
        print("Failed:", ", ".join(failures))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main())
