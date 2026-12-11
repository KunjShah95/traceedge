from traceedge import Contract, ReadOnlyVerifier

YAML = """
name: task_created
version: 1
postconditions:
  - "exists tasks[{target}]"
  - 'equals tasks[{target}].title == "Prepare report"'
"""


class Env:
    def __init__(self, tasks, task_id):
        self.tasks = tasks
        self.task_id = task_id

    def read_state(self):
        return {"tasks": dict(self.tasks)}


def test_probe_is_read_only_and_observed():
    contract = Contract.from_yaml(YAML)
    environment = Env({"task-001": {"title": "Prepare report"}}, "task-001")
    verifier = ReadOnlyVerifier()
    before = environment.read_state()
    result = verifier.probe(contract, environment)
    assert result.observed is True
    assert environment.read_state() == before
    assert verifier.identity.can_write is False
    assert result.evidence_uri.startswith("sha256:")


def test_probe_detects_missing_effect():
    contract = Contract.from_yaml(YAML)
    result = ReadOnlyVerifier().probe(contract, Env({}, "task-001"))
    assert result.observed is False


def test_probe_budget_is_preemptive(monkeypatch):
    import time

    import pytest

    def slow_evaluate(self, state):
        time.sleep(0.3)
        return Contract.from_yaml(YAML).evaluate(state)

    monkeypatch.setattr(Contract, "evaluate", slow_evaluate)
    contract = Contract.from_yaml(YAML).model_copy(update={"probe_budget_ms": 10})
    started = time.perf_counter()
    with pytest.raises(TimeoutError):
        ReadOnlyVerifier().probe(contract, Env({"task-001": {"title": "Prepare report"}}, "task-001"))
    # Gave up at the budget instead of waiting out the 0.3s evaluation.
    assert time.perf_counter() - started < 0.25
