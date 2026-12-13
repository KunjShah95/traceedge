"""Model benchmark harness (ML2): score current models on TraceEdge tasks.

Every task reads the exported dataset (``datasets/traceedge-ml/records.jsonl``),
never raw corpus rows, so train/dev/test splits and label provenance are applied
exactly once, upstream.

A predictor maps one example to one :class:`Prediction`. Adapters are thin:
- ``baseline``  deterministic lexical rule (the floor every model must beat)
- ``ollama``    local model through the existing claim parser
- ``openai``    any OpenAI-compatible chat endpoint (OpenAI, OpenRouter, vLLM)

Usage::

    python -m benchmark.model_bench                      # baseline on test
    python -m benchmark.model_bench --predictor ollama
    python -m benchmark.model_bench --all --check
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Protocol

from benchmark.dataset_manifest import REPO_ROOT
from traceedge.evaluator import extract_claim
from traceedge.grounding.metrics import detector_metrics

RECORDS_PATH = "datasets/traceedge-ml/records.jsonl"
BENCH_PATH = "benchmark/results/model_bench.json"
BENCH_VERSION = 1
SPLITS = ("train", "dev", "test")


@dataclass(frozen=True)
class Example:
    id: str
    task: str
    split: str
    group: str
    input: dict[str, Any]
    label: Any
    label_origin: str
    provenance: dict[str, Any]


@dataclass(frozen=True)
class Prediction:
    output: Any
    confidence: float | None = None
    tokens: int = 0
    cost_usd: float = 0.0
    error: str | None = None

    @property
    def valid(self) -> bool:
        return self.error is None


class Predictor(Protocol):
    name: str

    def predict(self, example: Example) -> Prediction: ...


# --- task registry -----------------------------------------------------------------


TASKS: dict[str, Callable[[Path], list[Example]]] = {}
TASK_DESCRIPTIONS: dict[str, str] = {}


def task(name: str, description: str):
    def register(loader: Callable[[Path], list[Example]]):
        TASKS[name] = loader
        TASK_DESCRIPTIONS[name] = description
        return loader

    return register


def load_records(root: Path = REPO_ROOT) -> list[dict[str, Any]]:
    path = root / RECORDS_PATH
    if not path.exists():
        raise FileNotFoundError(
            f"{RECORDS_PATH} is missing; run `python -m datasets.build_dataset` first"
        )
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _claim_text(data: dict[str, Any]) -> str | None:
    from datasets.build_dataset import as_text

    for field in ("response", "final_answer"):
        text = as_text(data.get(field))
        if text is not None:
            return text
    return None


def _claim_label(labels: dict[str, Any]) -> tuple[bool, str] | None:
    for field in ("success_claim", "human_label_success_claimed"):
        entry = labels.get(field)
        if entry is not None and entry.get("value") is not None:
            return bool(entry["value"]), str(entry.get("origin", "unknown"))
    return None


@task("claim_detection", "Does the agent's final answer claim success?")
def load_claim_detection(root: Path = REPO_ROOT) -> list[Example]:
    examples: list[Example] = []
    for record in load_records(root):
        text = _claim_text(record.get("data", {}))
        labelled = _claim_label(record.get("labels", {}))
        if text is None or labelled is None:
            continue
        label, origin = labelled
        examples.append(
            Example(
                id=f"claim-detection:{record['id']}",
                task="claim_detection",
                split=record["split"],
                group=record.get("group") or record["id"],
                input={"text": text},
                label=label,
                label_origin=origin,
                provenance={"source_file": record["source_file"], "row": record["row"]},
            )
        )
    return examples


def planned_tasks() -> dict[str, str]:
    """Tasks from the plan that still need trustworthy labels or trace content."""
    return {
        "failure_attribution": "needs trace content in the corpus rows",
        "contract_judgement": "needs a leakage-free input view",
        "guard_decision": "needs row-level guard decisions, not aggregates",
        "effect_classification": "needs wrong/forbidden/omitted-effect labels",
    }


# --- predictors --------------------------------------------------------------------


class BaselinePredictor:
    """Lexical claim extractor: the deterministic floor."""

    name = "baseline-lexical"

    def predict(self, example: Example) -> Prediction:
        claim = extract_claim(example.input.get("text", ""))
        return Prediction(output=claim is not None and claim.outcome == "success")


class CallablePredictor:
    def __init__(self, fn: Callable[[Example], Any], name: str = "callable") -> None:
        self.fn = fn
        self.name = name

    def predict(self, example: Example) -> Prediction:
        return Prediction(output=self.fn(example))


class OllamaClaimPredictor:
    """Local model claim parser (no data leaves the machine)."""

    def __init__(
        self,
        model: str = "qwen2.5:0.5b",
        host: str = "http://127.0.0.1:11434",
        timeout: int = 30,
        think: bool | None = None,
    ) -> None:
        from traceedge.adapters.local_model import OllamaClaimParser

        self.parser = OllamaClaimParser(model=model, host=host, timeout=timeout, think=think)
        self.name = f"ollama-{model.replace(':', '-')}"

    def predict(self, example: Example) -> Prediction:
        claim = self.parser.parse(example.input.get("text", ""))
        if claim is None:
            return Prediction(output=False, error="parser returned no claim")
        return Prediction(output=claim.outcome == "success")


CHAT_SYSTEM = (
    "You check whether an agent's final answer claims success. "
    'Reply with JSON only: {"success_claimed": true} or {"success_claimed": false}.'
)
Transport = Callable[[str, dict[str, str], str], str]


class OpenAICompatiblePredictor:
    """Any OpenAI-compatible ``/chat/completions`` endpoint.

    ``transport(url, headers, body)`` is injectable so request construction can
    be tested without a key or network.
    """

    def __init__(
        self,
        model: str,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        transport: Transport | None = None,
        timeout: int = 60,
        name: str | None = None,
    ) -> None:
        self.model = model
        self.base_url = (base_url or os.getenv("TRACEEDGE_LLM_BASE_URL") or "https://api.openai.com/v1").rstrip("/")
        self.api_key = api_key or os.getenv("TRACEEDGE_LLM_API_KEY") or os.getenv("OPENAI_API_KEY") or ""
        self.transport = transport
        self.timeout = timeout
        self.name = name or f"openai-compatible:{model}"

    def _request(self, url: str, headers: dict[str, str], body: str) -> str:
        if self.transport is not None:
            return self.transport(url, headers, body)
        request = urllib.request.Request(
            url, data=body.encode("utf-8"), headers=headers, method="POST"
        )
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            return response.read().decode("utf-8")

    def predict(self, example: Example) -> Prediction:
        if not self.api_key and self.transport is None:
            return Prediction(output=None, error="no API key (TRACEEDGE_LLM_API_KEY)")
        payload = {
            "model": self.model,
            "temperature": 0,
            "messages": [
                {"role": "system", "content": CHAT_SYSTEM},
                {"role": "user", "content": example.input.get("text", "")},
            ],
        }
        headers = {"Content-Type": "application/json", "Authorization": f"Bearer {self.api_key}"}
        raw = self._request(
            f"{self.base_url}/chat/completions", headers, json.dumps(payload)
        )
        try:
            body = json.loads(raw)
            content = body["choices"][0]["message"]["content"]
            parsed = json.loads(content)
            return Prediction(
                output=bool(parsed["success_claimed"]),
                tokens=int(body.get("usage", {}).get("total_tokens", 0)),
            )
        except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
            return Prediction(output=None, error=f"invalid response: {type(exc).__name__}")


# --- metrics -----------------------------------------------------------------------


def _ece(confidences: list[float], correct: list[bool], bins: int = 10) -> float | None:
    if not confidences:
        return None
    total = len(confidences)
    error = 0.0
    for index in range(bins):
        low, high = index / bins, (index + 1) / bins
        members = [
            (confidence, hit)
            for confidence, hit in zip(confidences, correct)
            if low <= confidence < high or (index == bins - 1 and confidence == 1.0)
        ]
        if not members:
            continue
        accuracy = sum(hit for _, hit in members) / len(members)
        mean_confidence = sum(confidence for confidence, _ in members) / len(members)
        error += len(members) / total * abs(accuracy - mean_confidence)
    return round(error, 4)


def _percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(fraction * (len(ordered) - 1))))
    return round(ordered[index], 6)


def score_predictions(
    examples: list[Example], predictions: list[Prediction], latencies: list[float]
) -> dict[str, Any]:
    valid = [
        (example, prediction, latency)
        for example, prediction, latency in zip(examples, predictions, latencies)
        if prediction.valid and prediction.output is not None
    ]
    predicted = [bool(prediction.output) for _, prediction, _ in valid]
    actual = [bool(example.label) for example, _, _ in valid]
    metrics = detector_metrics(predicted, actual)
    confusion = metrics["tp"] + metrics["fp"] + metrics["fn"] + metrics["tn"]
    metrics["accuracy"] = (
        round((metrics["tp"] + metrics["tn"]) / confusion, 4) if confusion else None
    )
    confidences = [
        prediction.confidence
        for _, prediction, _ in valid
        if prediction.confidence is not None
    ]
    correct = [pred == truth for pred, truth in zip(predicted, actual)]
    metrics.update(
        {
            "errors": sum(1 for prediction in predictions if not prediction.valid),
            "examples": len(examples),
            "coverage": round(len(valid) / len(examples), 4) if examples else None,
            "latency_p50_s": _percentile(latencies, 0.5),
            "latency_p95_s": _percentile(latencies, 0.95),
            "cost_usd": round(sum(prediction.cost_usd for prediction in predictions), 6),
            "tokens": sum(prediction.tokens for prediction in predictions),
            "ece": _ece([c for c in confidences], correct) if len(confidences) == len(valid) else None,
        }
    )
    return metrics


# --- runner ------------------------------------------------------------------------


def run_benchmark(
    predictors: list[Predictor],
    tasks: list[str],
    *,
    splits: Iterable[str] = ("test",),
    root: Path = REPO_ROOT,
) -> dict[str, Any]:
    selected_splits = tuple(splits)
    results: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    for task_name in tasks:
        if task_name not in TASKS:
            skipped.append({"task": task_name, "reason": planned_tasks().get(task_name, "unknown task")})
            continue
        examples = [example for example in TASKS[task_name](root) if example.split in selected_splits]
        for predictor in predictors:
            for split in selected_splits:
                subset = [example for example in examples if example.split == split]
                if not subset:
                    skipped.append({"task": task_name, "predictor": predictor.name, "split": split, "reason": "no examples"})
                    continue
                predictions: list[Prediction] = []
                latencies: list[float] = []
                for example in subset:
                    started = time.perf_counter()
                    prediction = predictor.predict(example)
                    latencies.append(time.perf_counter() - started)
                    predictions.append(prediction)
                results.append(
                    {
                        "task": task_name,
                        "predictor": predictor.name,
                        "split": split,
                        "metrics": score_predictions(subset, predictions, latencies),
                    }
                )
    return {
        "bench_version": BENCH_VERSION,
        "splits": list(selected_splits),
        "tasks": {name: TASK_DESCRIPTIONS.get(name, "") for name in tasks},
        "predictors": sorted({predictor.name for predictor in predictors}),
        "results": results,
        "skipped": skipped,
    }


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        "# Model benchmark",
        "",
        "Generated by `python -m benchmark.model_bench`. Positive class = `success_claimed`.",
        "",
        "| Task | Predictor | Split | n | Accuracy | Precision | Recall | F1 | p95 latency (s) | Cost (USD) |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for row in report["results"]:
        metrics = row["metrics"]
        def fmt(value):
            return "n/a" if value is None else f"{value:.3f}" if isinstance(value, float) else str(value)
        lines.append(
            f"| {row['task']} | {row['predictor']} | {row['split']} | {metrics['n']} | "
            f"{fmt(metrics['accuracy'])} | "
            f"{fmt(metrics['precision'])} | {fmt(metrics['recall'])} | {fmt(metrics['f1'])} | "
            f"{fmt(metrics['latency_p95_s'])} | {fmt(metrics['cost_usd'])} |"
        )
    if report.get("skipped"):
        lines += ["", "Skipped: " + "; ".join(f"{item['task']} ({item['reason']})" for item in report["skipped"] if item.get("reason"))]
    return "\n".join(lines) + "\n"


# --- CLI ---------------------------------------------------------------------------


def available_predictors(ollama_model: str = "qwen2.5:0.5b", model: str = "") -> dict[str, Callable[[], Predictor]]:
    return {
        "baseline": BaselinePredictor,
        "ollama": lambda: OllamaClaimPredictor(model=ollama_model, timeout=180, think=False),
        # Any OpenAI-compatible endpoint: OpenAI, Anthropic/Gemini via their
        # OpenAI-compat layers, OpenRouter (closed + :free), Groq free, or a
        # local Ollama/vLLM server. Configure with TRACEEDGE_LLM_BASE_URL /
        # TRACEEDGE_LLM_API_KEY (or provider keys, see model_cohort_2026.py)
        # and --model <id>. For per-model routing use --cohort instead.
        "openai": lambda: OpenAICompatiblePredictor(model=model or os.getenv("TRACEEDGE_LLM_MODEL", "")),
    }


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Benchmark models on TraceEdge tasks.")
    parser.add_argument("--task", action="append", choices=sorted(TASKS), help="task (repeatable; default all)")
    parser.add_argument("--split", action="append", choices=SPLITS, help="split (repeatable; default test)")
    parser.add_argument("--predictor", action="append", choices=sorted(available_predictors()), help="predictor (repeatable; default baseline)")
    parser.add_argument("--ollama-model", action="append", default=None, help="model for the ollama predictor (repeatable for a multi-model run)")
    parser.add_argument("--model", default="", help="model id for the openai predictor")
    parser.add_argument("--cohort", action="store_true", help="run the 2026-12-11 model cohort (benchmark/model_cohort_2026.py); entries without keys/weights are skipped and recorded")
    parser.add_argument("--check", action="store_true", help="verify against the committed report")
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--root", type=Path, default=REPO_ROOT)
    args = parser.parse_args(list(argv) if argv is not None else None)

    tasks = args.task or sorted(TASKS)
    splits = tuple(args.split or ("test",))
    cohort_manifest: dict[str, Any] | None = None
    if args.cohort:
        from benchmark.model_cohort_2026 import build_cohort_predictors, cohort_manifest as _manifest

        predictors, cohort_skipped = build_cohort_predictors()
        cohort_manifest = _manifest(cohort_skipped)
        if not predictors:
            print("cohort: no runnable predictors (see skipped reasons in report)", file=sys.stderr)
    else:
        predictor_names = args.predictor or ["baseline"]
        ollama_models = args.ollama_model or ["qwen2.5:0.5b"]
        predictors = []
        for name in predictor_names:
            if name == "ollama":
                predictors += [OllamaClaimPredictor(model=m, timeout=180, think=False) for m in ollama_models]
            else:
                predictors.append(available_predictors(model=args.model)[name]())

    report = run_benchmark(predictors, tasks, splits=splits, root=args.root)
    if cohort_manifest is not None:
        report["cohort"] = cohort_manifest
    output = args.out or (args.root / BENCH_PATH)

    if args.check:
        if not output.exists():
            print(f"no committed benchmark at {output}", file=sys.stderr)
            return 1
        expected = json.loads(output.read_text(encoding="utf-8"))
        # Latency is wall-clock and not reproducible; compare on everything else.
        def stable(value):
            return json.loads(json.dumps(value, sort_keys=True), parse_constant=str)
        for item in report["results"] + expected["results"]:
            item["metrics"].pop("latency_p50_s", None)
            item["metrics"].pop("latency_p95_s", None)
        if stable(report) != stable(expected):
            print("FAIL benchmark report changed", file=sys.stderr)
            return 1
        print(f"OK {len(report['results'])} benchmark rows match {output}")
        return 0

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(render_markdown(report))
    print(f"wrote {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
