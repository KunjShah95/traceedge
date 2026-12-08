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
