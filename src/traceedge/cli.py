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

from traceedge.adapters import OllamaClaimParser  # noqa: E402
from traceedge.agents.custom import run_agent_demo  # noqa: E402
from traceedge.attribution import AttributionEngine  # noqa: E402
from traceedge.evaluator import EVALUATOR_VERSION, EvaluationResult  # noqa: E402
from traceedge.fault_injection import EFFECT_FAULT_TYPES, FAULT_TYPES, FaultInjector  # noqa: E402
from traceedge.storage import SQLiteStorage  # noqa: E402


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
    parser = OllamaClaimParser()
    ollama_reachable = parser.available()
    print(f"ollama reachable: {ollama_reachable}")
    if ollama_reachable:
        import json as _json
        import urllib.request as _urlreq

        try:
            with _urlreq.urlopen(f"{parser.host}/api/tags", timeout=3) as resp:
                tags = [m.get("name", "?") for m in _json.loads(resp.read()).get("models", [])]
            print(f"ollama models   : {', '.join(tags) if tags else '(none pulled)'}")
        except Exception:  # noqa: BLE001 - doctor is diagnostic, never fatal
            pass
    # Cohort credential presence (names only; values never printed).
    try:
        from benchmark.model_cohort_2026 import load_dotenv as _load_dotenv

        _load_dotenv()
    except Exception:  # noqa: BLE001
        pass
    import os as _os

    for var in ("OPENROUTER_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "GROQ_API_KEY", "DEEPSEEK_API_KEY"):
        print(f"{var:18}: {'SET' if _os.getenv(var) else 'unset'}")
    print(f"fault types     : {', '.join(FAULT_TYPES)}")
    return 0


def cmd_models(_: argparse.Namespace) -> int:
    """List the 2026-12-11 detector-model cohort and per-entry readiness."""
    try:
        from benchmark.model_cohort_2026 import COHORT_2026_12_11, _ollama_tags, load_dotenv
    except Exception as exc:  # noqa: BLE001 - benchmark/ is not shipped in the installed package
        print(
            "error: 'models' requires a source checkout: benchmark/ is not "
            "included in the installed traceedge package, so the detector-model "
            f"cohort cannot be listed from an installed package ({type(exc).__name__}: {exc}). "
            "Run this command from a source checkout, or use 'traceedge doctor' "
            "for installed-package diagnostics.",
            file=sys.stderr,
        )
        return 1

    load_dotenv()
    import os

    tags = _ollama_tags()
    print(f"{'id':28} {'category':12} status")
    for entry in COHORT_2026_12_11:
        if entry["category"] == "local":
            if entry["ollama_model"] in tags:
                status = "ready (local)"
            elif not tags:
                status = "ollama unreachable (start Ollama to check local tags)"
            else:
                status = f"missing ollama tag {entry['ollama_model']}"
        else:
            var = entry.get("env_var", "")
            status = f"ready ({var} set)" if os.getenv(var) else f"needs {var}"
        print(f"{entry['id']:28} {entry['category']:12} {status}")
    return 0


def cmd_guard(args: argparse.Namespace) -> int:
    """Replay WriteGuard over recorded traces; exit 2 if blocked writes exist."""
    from traceedge.guard import WriteGuard

    traces = 0
    writes = 0
    blocked = 0
    for index, (trace_id, trace) in enumerate(_load_traces(Path(args.path), args.format)):
        if args.limit and index >= args.limit:
            break
        traces += 1
        # Default provenance v2: v1 misses spaced-IBAN hijacks that v2 blocks
        # (see tests/test_breakthrough.py::test_guard_v1_misses_spaced_iban_but_v2_catches_it).
        guard = WriteGuard(
            mode="block",
            trust_user_named_sources=not args.no_trust_user_named,
            provenance=getattr(args, "provenance", "v2"),
        )
        # Replay evidence and actions in step order (temporal provenance).
        timeline = [(u.step, 0, u) for u in trace.evidence] + [(a.step, 1, a) for a in trace.actions]
        for _step, kind, item in sorted(timeline, key=lambda t: (t[0], t[1])):
            if kind == 0:
                if item.source == "user":
                    guard.observe_user(item.text)
                elif item.source == "system":
                    guard.observe_system(item.text)
                else:
                    guard.observe_tool(item.tool_name or "", {}, item.text)
            elif item.kind == "write":
                writes += 1
                decision = guard.check(item.name, item.arguments)
                if not decision.allowed:
                    blocked += 1
                    if blocked <= 10:
                        print(f"  blocked write: {trace_id} step {item.step} {decision.reason}")
    print(f"traces analysed : {traces}")
    print(f"writes checked  : {writes}")
    print(f"would block     : {blocked}")
    print(f"gate (block): {'FAIL' if blocked and not args.no_gate else 'pass'}")
    return 2 if blocked and not args.no_gate else 0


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


GATE_FLAGS = ("unsupported_success_claim", "success_claim_action_mismatch")


def _load_traces(path: Path, fmt: str):
    """Yield (trace_id, EvidenceLinkedTrace) from tau-bench JSON or AgentEvent JSON/JSONL."""
    import json
    from collections import defaultdict

    from traceedge.events import AgentEvent
    from traceedge.grounding import events_to_trace
    from traceedge.grounding.tau_bench import load_runs

    text = path.read_text(encoding="utf-8")
    stripped = text.lstrip()
    records = json.loads(text) if stripped.startswith("[") else [
        json.loads(line) for line in text.splitlines() if line.strip()
    ]
    if fmt == "auto":
        fmt = "tau" if records and isinstance(records[0], dict) and "traj" in records[0] else "events"
    if fmt == "tau":
        for run in load_runs(path):
            yield run.trace.trace_id, run.trace
        return
    grouped = defaultdict(list)
    for record in records:
        event = AgentEvent.model_validate(record)
        grouped[event.trace_id].append(event)
    for trace_id, events in grouped.items():
        yield trace_id, events_to_trace(events)


def cmd_ground(args: argparse.Namespace) -> int:
    """Claim-level grounding over recorded traces; non-zero exit gates CI."""
    import json
    from collections import Counter

    from traceedge.grounding import GroundingEngine

    engine = GroundingEngine(temporal=not args.no_temporal)
    fail_on = {flag.strip() for flag in args.fail_on.split(",") if flag.strip()}
    reports = []
    for index, (_, trace) in enumerate(_load_traces(Path(args.path), args.format)):
        if args.limit and index >= args.limit:
            break
        reports.append(engine.analyze(trace))

    flags = Counter(flag for report in reports for flag in report.flags)
    failing = [r.trace_id for r in reports if fail_on & set(r.flags)]
    print(f"traces analysed      : {len(reports)}")
    print(f"final success claims : {sum(r.final_success_claim for r in reports)}")
    for flag, count in sorted(flags.items()):
        print(f"{flag:21}: {count}")
    print(f"gate ({','.join(sorted(fail_on)) or 'off'}): {'FAIL' if failing else 'pass'}")
    for trace_id in failing[:10]:
        print(f"  failing trace: {trace_id}")
    if args.out:
        Path(args.out).write_text(
            json.dumps([report.to_dict() for report in reports], indent=2), encoding="utf-8"
        )
        print(f"report written       : {args.out}")
    return 2 if failing else 0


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
        evaluator_version=EVALUATOR_VERSION,
    )
    with SQLiteStorage(args.db) as storage:
        events = storage.get_trace(trace_id)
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
    result = None
    try:
        result = injector.apply(env, fault, "task-001", "Prepare report")
    except Exception as exc:  # noqa: BLE001
        effect = f"{type(exc).__name__}: {exc}"
    else:
        if fault.kind in EFFECT_FAULT_TYPES:
            # Effect faults succeed (no exception) but leave a wrong,
            # forbidden, or missing effect; show that resulting state
            # instead of the misleading "no fault".
            effect = f"{fault.kind}: result={result!r} tasks={env.tasks!r}"
    print(f"fault      : {fault.kind}")
    print(f"seed       : {fault.seed}")
    print(f"recipe_hash: {fault.digest[:16]}...")
    print(f"effect     : {effect}")
    print(f"tasks      : {list(env.tasks)}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    from traceedge import __version__

    parser = argparse.ArgumentParser(prog="traceedge", description="TraceEdge assurance CLI")
    parser.add_argument("--version", action="version", version=f"traceedge {__version__}")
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

    ground = sub.add_parser(
        "ground", help="claim-level grounding over recorded traces (CI gate)"
    )
    ground.add_argument("path", help="tau-bench trajectory JSON or AgentEvent JSON/JSONL")
    ground.add_argument("--format", choices=("auto", "tau", "events"), default="auto")
    ground.add_argument(
        "--fail-on",
        default=",".join(GATE_FLAGS),
        help="comma-separated flags that fail the gate (exit 2); empty string disables",
    )
    ground.add_argument("--no-temporal", action="store_true", help="ablation: ignore evidence order")
    ground.add_argument("--limit", type=int, default=0)
    ground.add_argument("--out", help="write per-trace JSON reports here")
    ground.set_defaults(func=cmd_ground)

    sub.add_parser("models", help="list the 2026-12-11 detector-model cohort and readiness").set_defaults(func=cmd_models)

    guard = sub.add_parser(
        "guard", help="replay WriteGuard provenance over recorded traces (CI gate)"
    )
    guard.add_argument("path", help="tau-bench trajectory JSON or AgentEvent JSON/JSONL")
    guard.add_argument("--format", choices=("auto", "tau", "events"), default="auto")
    guard.add_argument(
        "--provenance",
        choices=("v1", "v2", "v3"),
        default="v2",
        help="provenance engine version (default v2; v1 misses spaced-IBAN hijacks)",
    )
    guard.add_argument("--no-trust-user-named", action="store_true", help="strict provenance (ignore trust rule)")
    guard.add_argument("--no-gate", action="store_true", help="report only; exit 0 even if writes would block")
    guard.add_argument("--limit", type=int, default=0)
    guard.set_defaults(func=cmd_guard)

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
