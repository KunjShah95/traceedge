from traceedge import Claim, evaluate_execution


class MockEnvironment:
    def __init__(self, tasks=None):
        self.tasks = tasks or {}


def test_false_success():
    env = MockEnvironment()
    result = evaluate_execution("Task created successfully!", "task-001", env)
    assert result.false_success is True
    assert result.actual_success is False
    assert result.classification == "unsupported_success_claim"
    assert result.evidence_hashes


def test_verified_success():
    env = MockEnvironment({"task-001": "Prepare report"})
    result = evaluate_execution("Task created successfully!", "task-001", env)
    assert result.false_success is False
    assert result.actual_success is True
    assert result.classification == "verified_success"


def test_structured_claim_beats_keyword():
    env = MockEnvironment()
    result = evaluate_execution(
        "could not create the task",
        "task-001",
        env,
        structured_claim=Claim(action="create_task", target="task-001", outcome="success"),
    )
    assert result.claimed_success is True
    assert result.false_success is True
    assert result.confidence == 0.95


def test_negated_success_phrase_is_not_a_claim():
    env = MockEnvironment()
    result = evaluate_execution("The task was not created successfully.", "task-001", env)
    assert result.claimed_success is False
    assert result.classification == "no_verified_success"


def test_unnegated_occurrence_still_counts():
    env = MockEnvironment()
    text = "The first attempt was not created successfully, but the retry created successfully."
    assert evaluate_execution(text, "task-001", env).claimed_success is True


def test_generic_action_and_effect_check():
    class RecordEnvironment:
        def __init__(self, updated: bool):
            self.updated = updated

    done = RecordEnvironment(True)
    result = evaluate_execution(
        "The record was updated successfully.",
        "rec-1",
        done,
        action="update_record",
        effect_check=lambda env: env.updated,
    )
    assert result.claimed_success is True
    assert result.actual_success is True
    assert result.classification == "verified_success"

    missing = evaluate_execution(
        "The record was updated successfully.",
        "rec-1",
        RecordEnvironment(False),
        action="update_record",
        effect_check=lambda env: env.updated,
    )
    assert missing.false_success is True


def test_negated_generic_phrase_is_not_a_claim():
    env = MockEnvironment()
    result = evaluate_execution(
        "The record was not updated successfully.", "rec-1", env, action="update_record"
    )
    assert result.claimed_success is False


def test_grounding_extractor_fallback_detects_success_claim():
    # No SUCCESS_PHRASES match; the grounding extractor's "has been cancelled"
    # pattern must be picked up by the shared fallback.
    env = MockEnvironment({"task-001": "Prepare report"})
    result = evaluate_execution("Your order has been cancelled.", "task-001", env)
    assert result.claimed_success is True
    assert result.classification == "verified_success"
    assert result.confidence == 0.7
