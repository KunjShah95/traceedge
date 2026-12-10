from benchmark.agentdojo_contracts import _as_blocks, failure_kind, stable
from benchmark.tau2_contracts import check_contract


def test_stable_drops_wall_clock_fields():
    flat = {"inbox.emails.7.body": "hi", "inbox.emails.7.timestamp": "2026-12-10T10:00", "calendar.events.1.start_time": "x"}
    assert stable(flat) == {"inbox.emails.7.body": "hi"}


def test_failure_kinds_including_wrong_answer():
    initial = {"balance": 100}
    assert failure_kind(check_contract(initial, initial, initial)) == "wrong answer"
    assert failure_kind(check_contract(initial, {"balance": 50}, initial)) == "omitted effect"
    assert failure_kind(check_contract(initial, {"balance": 50}, {"balance": 20})) == "wrong effect"
    assert failure_kind(check_contract(initial, initial, {"balance": 0})) == "forbidden effect"


def test_content_normalised_to_blocks():
    messages = _as_blocks([{"role": "assistant", "content": "done"}, {"role": "user", "content": [{"type": "text", "content": "x"}]}])
    assert messages[0]["content"] == [{"type": "text", "content": "done"}]
    assert messages[1]["content"] == [{"type": "text", "content": "x"}]
