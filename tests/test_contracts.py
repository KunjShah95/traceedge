import pytest

from traceedge import Contract

YAML = """
name: task_created
version: 1
target: task-001
probe_budget_ms: 50
read_only: true
postconditions:
  - "exists tasks[{target}]"
  - 'equals tasks[{target}].title == "Prepare report"'
  - "absent tasks[{target}].deleted_at"
"""


def test_contract_evaluates_state():
    contract = Contract.from_yaml(YAML)
    good = {"tasks": {"task-001": {"title": "Prepare report"}}}
    assert contract.evaluate(good).ok is True
    assert contract.evaluate({}).ok is False


def test_target_substitution():
    contract = Contract.from_yaml(YAML).resolve_target("task-042")
    state = {"tasks": {"task-042": {"title": "Prepare report"}}}
    assert contract.evaluate(state).ok is True


def test_unsafe_expression_rejected():
    bad = YAML.replace("exists tasks[{target}]", "exists __import__('os')")
    with pytest.raises(ValueError):
        Contract.from_yaml(bad)
