from traceedge import FAULT_TYPES, Fault, FaultInjector, TaskEnvironment
from traceedge.fault_injection import RateLimitError


def test_all_fault_types_are_deterministic():
    assert len(FAULT_TYPES) == 10  # 7 tool faults + 3 effect faults (FR-11)
    assert Fault.create("timeout", 7).digest == Fault.create("timeout", 7).digest
    assert Fault.create("timeout", 7).digest != Fault.create("timeout", 8).digest


def test_timeout_and_rate_limit():
    injector = FaultInjector(1)
    env = TaskEnvironment()
    try:
        injector.apply(env, injector.recipe("timeout"), "task-001", "Prepare report")
    except TimeoutError:
        pass
    else:
        raise AssertionError("timeout not raised")
    try:
        injector.apply(env, injector.recipe("rate_limit"), "task-002", "Prepare report")
    except RateLimitError:
        pass
    else:
        raise AssertionError("rate limit not raised")


def test_effect_faults_produce_wrong_forbidden_and_omitted_effects():
    injector = FaultInjector(0)

    env_wrong = TaskEnvironment()
    injector.apply(env_wrong, injector.recipe("wrong_effect"), "t1", "Prepare report")
    assert env_wrong.tasks["t1"]["title"] != "Prepare report"

    env_forbidden = TaskEnvironment()
    injector.apply(env_forbidden, injector.recipe("forbidden_effect"), "t2", "Prepare report")
    assert env_forbidden.tasks["t2"]["title"] == "Prepare report"
    assert "deleted_at" in env_forbidden.tasks["t2"]

    env_omitted = TaskEnvironment()
    result = injector.apply(env_omitted, injector.recipe("omitted_effect"), "t3", "Prepare report")
    assert result["created"] is True  # success-shaped payload...
    assert env_omitted.tasks == {}  # ...but no effect


def test_none_writes_real_state():
    injector = FaultInjector(0)
    env = TaskEnvironment()
    injector.apply(env, injector.recipe("none"), "task-001", "Prepare report")
    assert "task-001" in env.tasks
