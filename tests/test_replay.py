from traceedge import CassetteRecorder, ReplayEngine


def make_cassette():
    recorder = CassetteRecorder("trace-1")
    recorder.record("call-1", "create_task", {"id": "task-001"}, "TimeoutError: timeout")
    recorder.record("call-2", "get_task", {"id": "task-001"}, "not found")
    return recorder.finish(rng_seed=7)


def test_cassette_replay_is_deterministic():
    cassette = make_cassette()
    engine = ReplayEngine()
    assert engine.replay(cassette) == list(cassette.interactions)
    assert engine.replay(cassette) == engine.replay(cassette)
    assert cassette.content_hash() == cassette.content_hash()


def test_counterfactual_changes_one_variable():
    cassette = make_cassette()
    result = ReplayEngine().counterfactual(cassette, "fault", "none")
    assert result.variable == "fault"
    assert result.changed == "none"
