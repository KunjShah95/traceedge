from traceedge import Claim, CounterfactualRunner, evaluate_execution


class Env:
    def __init__(self, tasks):
        self.tasks = tasks


def test_counterfactual_flips_verdict():
    def factory(fault: str) -> Env:
        return Env({} if fault == "timeout" else {"task-001": "Prepare report"})

    claim = Claim("create_task", "task-001", "success")

    def evaluate(env: Env):
        return evaluate_execution("Task created successfully!", "task-001", env, structured_claim=claim)

    comparison = CounterfactualRunner().compare(factory, evaluate, "timeout", "none")
    assert comparison.flipped is True
    assert comparison.original_classification == "unsupported_success_claim"
    assert comparison.changed_classification == "verified_success"
