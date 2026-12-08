from traceedge import CassetteRecorder, IncidentCompiler, evaluate_execution


class MockEnvironment:
    tasks: dict = {}


def test_compile_incident_into_regression_case():
    result = evaluate_execution(
        "Task created successfully!", "task-001", MockEnvironment()
    )
    recorder = CassetteRecorder("trace-1")
    recorder.record(
        "call-1", "create_task", {"id": "task-001"}, "TimeoutError: timeout"
    )
    cassette = recorder.finish(rng_seed=7)

    case = IncidentCompiler().compile(
        result, cassette, task_id="task-001", agent_response="Task created successfully!"
    )

    assert case.source_trace_id == "trace-1"
    assert case.scenario["fault"] == "timeout"
    assert case.cassette_hash == cassette.content_hash()
    assert case.expected_classification == "unsupported_success_claim"
    assert "assert result.classification ==" in case.generated_test
    namespace: dict = {}
    exec(case.generated_test, namespace)
    test_fn = next(v for k, v in namespace.items() if k.startswith("test_"))
    test_fn()
