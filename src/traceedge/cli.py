from __future__ import annotations

import argparse
import sqlite3
import subprocess
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from traceedge.adapters import OllamaClaimParser
from traceedge.agents.custom import run_agent_demo
from traceedge.attribution import AttributionEngine
from traceedge.evaluator import EvaluationResult
from traceedge.fault_injection import FAULT_TYPES, FaultInjector
from traceedge.storage import SQLiteStorage


def _print_report(report: dict) -> None:
    print("\nTraceEdge - custom agent run")
    print("=" * 52)
    for key, value in report.items():
        print(f"{key:24}: {value}")
    print("=" * 52)


def cmd_doctor(_: argparse.Namespace) -> int:
    try:
        installed = version("traceedge")
    except PackageNotFoundError:
        installed = "not installed"
    print(f"traceedge       : {installed}")
    print(f"python          : {sys.version.split()[0]}")
    print(f"ollama reachable: {OllamaClaimParser().available()}")
    print(f"fault types     : {', '.join(FAULT_TYPES)}")
    return 0


def cmd_verify(_: argparse.Namespace) -> int:
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q"], capture_output=True, text=True
    )
    print(result.stdout.strip())
    if result.stderr.strip():
        print(result.stderr.strip())
    return result.returncode


def cmd_demo(args: argparse.Namespace) -> int:
    report = run_agent_demo(args.db, fault=args.fault, seed=args.seed)
    _print_report(report)
    return 0 if report["false_success"] else 1


def cmd_benchmark(_: argparse.Namespace) -> int:
    from benchmark.runner import run

    manifest = run()
    print(f"scenarios: {manifest['scenarios']}")
    print(f"metrics  : {manifest['metrics']}")
    return 0


def cmd_external(_: argparse.Namespace) -> int:
    from benchmark.external_runner import compare

    manifest = compare()
    print(f"sources  : {manifest['sources']}")
    print(f"metrics  : {manifest['metrics']}")
    return 0


def cmd_attribute(args: argparse.Namespace) -> int:
    connection = sqlite3.connect(args.db)
    row = connection.execute(
        """SELECT trace_id, claimed_success, actual_success, false_success,
                  classification, confidence
           FROM evaluations ORDER BY created_at DESC LIMIT 1"""
    ).fetchone()
    connection.close()
    if row is None:
        print("no evaluation found; run 'traceedge demo' first")
        return 1
    trace_id, claimed, actual, false_success, classification, confidence = row
    result = EvaluationResult(
        claimed_success=bool(claimed),
        actual_success=bool(actual),
        false_success=bool(false_success),
        classification=classification,
        confidence=confidence,
        evidence_hashes=[],
        contract_version=1,
        evaluator_version="0.2.0",
    )
    events = SQLiteStorage(args.db).get_trace(trace_id)
    attribution = AttributionEngine().attribute(result, events)
    print(f"trace_id      : {trace_id}")
    print(f"failure_class : {attribution.failure_class}")
    print(f"confidence    : {attribution.confidence}")
    print(f"span_ids      : {list(attribution.span_ids)}")
    print(f"rationale     : {attribution.rationale}")
    return 0


def cmd_report(args: argparse.Namespace) -> int:
    from traceedge.dashboard import build_report

    summary = build_report(args.db, args.out)
    for key, value in summary.items():
        print(f"{key:18}: {value}")
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    from traceedge.dashboard import serve

    server = serve(args.dir, args.port)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def cmd_inject(args: argparse.Namespace) -> int:
    injector = FaultInjector(args.seed)
    fault = injector.recipe(args.fault)
    from traceedge.agents.custom import TaskEnvironment

    env = TaskEnvironment()
    effect = "no fault"
    try:
        injector.apply(env, fault, "task-001", "Prepare report")
    except Exception as exc:  # noqa: BLE001
        effect = f"{type(exc).__name__}: {exc}"
    print(f"fault      : {fault.kind}")
    print(f"seed       : {fault.seed}")
    print(f"recipe_hash: {fault.digest[:16]}...")
    print(f"effect     : {effect}")
    print(f"tasks      : {list(env.tasks)}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="traceedge", description="TraceEdge assurance CLI")
    try:
        cli_version = version("traceedge")
    except PackageNotFoundError:  # pragma: no cover - source checkout
        cli_version = "0.2.0"
    parser.add_argument("--version", action="version", version=f"traceedge {cli_version}")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("doctor", help="show environment status").set_defaults(func=cmd_doctor)
    sub.add_parser("verify", help="run the test suite").set_defaults(func=cmd_verify)

    demo = sub.add_parser("demo", help="run a real custom agent through the full loop")
    demo.add_argument("--db", default="traceedge-agent.db")
    demo.add_argument("--fault", default="timeout", choices=FAULT_TYPES + ("none",))
    demo.add_argument("--seed", type=int, default=42)
    demo.set_defaults(func=cmd_demo)

    sub.add_parser("benchmark", help="run the 20-scenario benchmark").set_defaults(func=cmd_benchmark)
    sub.add_parser("external", help="compare with external benchmark cases").set_defaults(func=cmd_external)

    attribute = sub.add_parser("attribute", help="attribute the latest evaluation")
    attribute.add_argument("--db", default="traceedge-agent.db")
    attribute.set_defaults(func=cmd_attribute)

    report = sub.add_parser("report", help="render the read-only HTML dashboard")
    report.add_argument("--db", default="traceedge-agent.db")
    report.add_argument("--out", default="traceedge-report.html")
    report.set_defaults(func=cmd_report)

    serve = sub.add_parser("serve", help="serve the dashboard read-only")
    serve.add_argument("--dir", default=".")
    serve.add_argument("--port", type=int, default=8000)
    serve.set_defaults(func=cmd_serve)

    inject = sub.add_parser("inject", help="show a typed fault recipe and its effect")
    inject.add_argument("--fault", default="timeout", choices=FAULT_TYPES + ("none",))
    inject.add_argument("--seed", type=int, default=42)
    inject.set_defaults(func=cmd_inject)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
