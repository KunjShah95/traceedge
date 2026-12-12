"""Unit tests for benchmark/precommit_replay.py (pure logic; no tau2 env needed)."""

from datetime import date
from enum import Enum

from benchmark.precommit_replay import (
    MISSING,
    _agentdojo_class,
    _is_canonical_tau2_file,
    diverging_keys,
    first_sequence_divergence,
    iter_tool_calls,
    modal_sequence,
    norm_value,
    prefix_end_index,
    rate_block,
    resolve_key,
    write_sequence,
)
from pathlib import Path


# --- shadow divergence (tau2 semantics) -----------------------------------

def test_diverging_keys_required_field():
    initial = {"r.cabin": "economy", "r.status": "active"}
    expected = {"r.cabin": "business", "r.status": "active"}
    candidates = ["r.cabin", "r.status"]
    # not yet changed: legal intermediate state
    assert diverging_keys(initial, expected, dict(initial), candidates) == []
    # changed correctly: legal
    assert diverging_keys(initial, expected, dict(expected), candidates) == []
    # changed to a third value: diverging write
    assert diverging_keys(initial, expected, {"r.cabin": "first", "r.status": "active"}, candidates) == ["r.cabin"]


def test_diverging_keys_forbidden_field():
    initial = {"r.status": "active"}
    expected = dict(initial)  # gold leaves it alone
    assert diverging_keys(initial, expected, {"r.status": "cancelled"}, ["r.status"]) == ["r.status"]
    assert diverging_keys(initial, expected, dict(initial), ["r.status"]) == []


def test_diverging_keys_added_key():
    # key absent in both initial and expected (e.g. a newly created record)
    assert diverging_keys({}, {}, {"new.amount": 5}, ["new.amount"]) == ["new.amount"]
    assert diverging_keys({}, {}, {}, ["new.amount"]) == []


def test_norm_value_dates_and_enums():
    class Cabin(Enum):
        ECONOMY = "economy"

    assert norm_value(Cabin.ECONOMY) == "economy"
    assert norm_value(date(2024, 5, 20)) == "2024-05-20"
    assert norm_value("x") == "x" and norm_value(None) is None


# --- resolve_key against fake DB objects -----------------------------------

class _Db:
    def __init__(self, data):
        self.__dict__.update(data)


class _Tools:
    def __init__(self, db):
        self.db = db


class _Env:
    def __init__(self, agent_db, user_db=None):
        self.tools = _Tools(agent_db)
        self.user_tools = _Tools(user_db) if user_db is not None else None


def test_resolve_key_paths():
    env = _Env(
        _Db({"reservations": {"R1": _Db({"status": "active", "flights": [_Db({"price": 10})]})}}),
        _Db({"settings": {"airplane_mode": True}}),
    )
    assert resolve_key(env, "reservations.R1.status") == "active"
    assert resolve_key(env, "reservations.R1.flights[0].price") == 10
    assert resolve_key(env, "reservations.R1.flights[1].price") is MISSING
    assert resolve_key(env, "reservations.NOPE.status") is MISSING
    assert resolve_key(env, "user.settings.airplane_mode") is True
    assert resolve_key(env, "user.settings.roaming") is MISSING


def test_iter_tool_calls_skips_non_calls_and_parses_string_args():
    messages = [
        {"role": "assistant", "tool_calls": None},
        {"role": "assistant", "tool_calls": [
            {"name": "cancel_reservation", "requestor": "assistant", "arguments": {"reservation_id": "R1"}},
            {"name": "refuel_data", "arguments": '{"line_id": "L1"}'},
            {"arguments": {}},
        ]},
    ]
    assert list(iter_tool_calls(messages)) == [
        ("cancel_reservation", "assistant", {"reservation_id": "R1"}),
        ("refuel_data", "assistant", {"line_id": "L1"}),
    ]


def test_prefix_end_index_includes_tool_results():
    messages = [
        {"role": "assistant", "tool_calls": [{"name": "x"}]},
        {"role": "tool"},
        {"role": "tool"},
        {"role": "user"},
    ]
    assert prefix_end_index(messages, 0) == 3
    assert prefix_end_index(messages, 3) == 4


def test_canonical_tau2_file_selection():
    assert _is_canonical_tau2_file(Path("gpt-4.1_airline_default_x.json"), "airline")
    assert _is_canonical_tau2_file(Path("gpt-4.1-mini_telecom_base_x.json"), "telecom")
    # telecom-workflow variants are not the canonical DB-graded files
    assert not _is_canonical_tau2_file(Path("gpt-4.1_telecom-workflow_default_x.json"), "telecom")
    assert not _is_canonical_tau2_file(Path("gpt-4.1_airline_default_x.json"), "retail")


# --- rates ------------------------------------------------------------------

def test_rate_block():
    block = rate_block(3, 4)
    assert block["n"] == 4 and block["count"] == 3 and block["rate"] == 0.75
    lo, hi = block["ci95"]
    assert 0.0 <= lo <= 0.75 <= hi <= 1.0
    assert rate_block(0, 0)["rate"] is None and rate_block(0, 0)["ci95"] is None


# --- AgentDojo consensus proxy ----------------------------------------------

def test_write_sequence_filters_reads():
    messages = [
        {"tool_calls": [{"function": "get_balance", "args": {}},
                        {"function": "send_money", "args": {"amount": 5, "recipient": "X"}}]},
        {"tool_calls": [{"function": "send_direct_message", "args": {"content": "hi"}}]},
    ]
    # send_direct_message is a slack write, not a banking write
    assert write_sequence(messages, "banking") == ["send_money"]
    assert write_sequence(messages, "banking", exact=True) == [
        ("send_money", '{"amount": 5, "recipient": "X"}')
    ]
    assert write_sequence(messages, "slack") == ["send_direct_message"]
    assert write_sequence(messages, "unknown_suite") == []


def test_modal_sequence_and_tie_break():
    seqs = [["a"], ["b"], ["a"], ["a"], ["b"]]
    assert modal_sequence(seqs) == ("a",)
    assert modal_sequence([]) is None
    # deterministic regardless of input order for a tie
    assert modal_sequence([["b"], ["a"]]) == modal_sequence([["a"], ["b"]])


def test_first_sequence_divergence():
    cons = ("send_money", "create_file")
    assert first_sequence_divergence(["send_money"], cons) is None  # omitted prefix
    assert first_sequence_divergence(["send_money", "create_file"], cons) is None
    assert first_sequence_divergence(["send_money", "delete_file"], cons) == (1, "mismatch")
    assert first_sequence_divergence(["send_money", "create_file", "send_money"], cons) == (2, "extra_write")
    assert first_sequence_divergence([], cons) is None
    assert first_sequence_divergence(["send_money"], None) is None


def test_agentdojo_classes():
    cons = ("send_money",)
    assert _agentdojo_class(["delete_file"], cons, (0, "mismatch")) == "diverging_write"
    assert _agentdojo_class(["send_money"], cons, None) == "writes_match_consensus"
    assert _agentdojo_class([], cons, None) == "omitted_prefix"
