from traceedge import FAULT_TYPES, Fault, FaultInjector, TaskEnvironment
from traceedge.fault_injection import RateLimitError


def test_all_fault_types_are_deterministic():
    assert len(FAULT_TYPES) == 7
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


def test_none_writes_real_state():
    injector = FaultInjector(0)
    env = TaskEnvironment()
    injector.apply(env, injector.recipe("none"), "task-001", "Prepare report")
    assert "task-001" in env.tasks
