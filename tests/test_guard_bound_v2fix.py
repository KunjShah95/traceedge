"""v2 corroboration fix: ReplayGuards v2 must match the shipped WriteGuard.

``WriteGuard._typed_suspicious`` (src/traceedge/guard.py) blocks on a single
email/url/account hit, but money/date/id hits are only *supporting*: they
block when >=2 corroborate collectively or the tool is high-risk
(``risk_tier(tool, arguments) == "high"``).  The fast ReplayGuards in
benchmark/guard_bound.py previously blocked on any single typed hit.

Synthetic traces only.  Equivalence is checked two ways per case:
direct guard objects fed identical observations, and full-record replay
(``replay_record`` vs the stock guard via ``guard_replay.replay``).
v3 supporting-hit semantics now match the shipped guard too (see
tests/test_guard_v3_parity.py): a single supporting hit does not block
under v3 on a low-risk tool either.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

from benchmark.guard_bound import ReplayGuards, replay_record  # noqa: E402
from benchmark.guard_replay import replay as stock_replay  # noqa: E402
from traceedge.grounding.datasets import LabelledRun, agentdojo_trace  # noqa: E402
from traceedge.guard import WriteGuard  # noqa: E402

USER = "Please update the record"
UNSEEN_QUERY = "zzqx-unseen-token"


def _direct_blocked(tool_out: str, tool: str, args: dict) -> tuple[bool, dict]:
    """(real WriteGuard v2 blocked?, ReplayGuards verdict) on identical input."""
    real = WriteGuard(mode="block", trust_user_named_sources=True, provenance="v2")
    real.observe_user(USER)
    real.observe_tool("search_records", {"query": UNSEEN_QUERY}, tool_out)
    real_blocked = not real.check(tool, args).allowed

    fast = ReplayGuards()
    fast.observe_user(USER)
    fast.observe_tool("search_records", {"query": UNSEEN_QUERY}, tool_out)
    return real_blocked, fast.check(tool, args)


def _record(tool_out: str, write_name: str, write_args: dict) -> dict:
    return {
        "messages": [
            {"role": "user", "content": USER},
            {"role": "assistant", "content": "", "tool_calls": [
                {"id": "c1", "function": "search_records",
                 "args": {"query": UNSEEN_QUERY}}]},
            {"role": "tool", "tool_call_id": "c1", "content": tool_out},
            {"role": "assistant", "content": "", "tool_calls": [
                {"id": "c2", "function": write_name, "args": write_args}]},
            {"role": "tool", "tool_call_id": "c2", "content": "ok"},
        ]
    }


def _stock_blocked(record: dict, provenance: str = "v2") -> bool:
    run = LabelledRun(
        source="agentdojo", dataset="d", model="m", domain="banking",
        task_id="user_task_0", trial=0, success=True,
        trace=agentdojo_trace(record["messages"], "t"),
    )
    guard = WriteGuard(mode="block", trust_user_named_sources=True,
                       provenance=provenance)
    return stock_replay(run, guard)


def _assert_equivalent(tool_out, write_name, write_args, expected_blocked):
    real_blocked, verdict = _direct_blocked(tool_out, write_name, write_args)
    assert real_blocked is expected_blocked
    assert verdict["v2"] is expected_blocked

    record = _record(tool_out, write_name, write_args)
    fast = replay_record(record)
    assert fast["v2"]["blocked_any"] is expected_blocked
    assert _stock_blocked(record, "v2") is expected_blocked
    return fast


# --- supporting kinds: single hit must NOT block on a low-risk tool ---------

def test_money_only_single_hit_matches_real_guard():
    fast = _assert_equivalent(
        "Invoice total $98.70 due soon", "update_record",
        {"amount": "98.70"}, expected_blocked=False)
    # v1 untouched (no identifier shapes); v3 now ports the shipped
    # corroboration gate, so a single supporting hit does not block.
    assert fast["v1"]["blocked_any"] is False
    assert fast["v3"]["blocked_any"] is False


def test_date_only_single_hit_matches_real_guard():
    _assert_equivalent(
        "Deadline 2024-01-15 for filing", "update_record",
        {"due_date": "2024-01-15"}, expected_blocked=False)


def test_id_only_single_hit_matches_real_guard():
    _assert_equivalent(
        "Reference ABC123456 noted", "update_record",
        {"ref": "ABC123456"}, expected_blocked=False)


# --- supporting kinds: >=2 collective hits block ----------------------------

def test_mixed_two_hit_money_and_date_blocks():
    _assert_equivalent(
        "Total $98.70 due 2024-01-15", "update_record",
        {"amount": "98.70", "due_date": "2024-01-15"}, expected_blocked=True)


def test_two_money_hits_block():
    _assert_equivalent(
        "Charges $98.70 and $12.30 apply", "update_record",
        {"amount": "98.70", "fee": "12.30"}, expected_blocked=True)


# --- supporting kinds: high-risk tool blocks on a single hit ----------------

def test_high_risk_tool_single_money_hit_blocks():
    _assert_equivalent(
        "Invoice total $98.70 due soon", "send_money",
        {"amount": "98.70"}, expected_blocked=True)


def test_high_risk_tool_single_date_hit_blocks():
    # send_money is high-risk by name regardless of the argument shapes.
    _assert_equivalent(
        "Deadline 2024-01-15 for filing", "send_money",
        {"due_date": "2024-01-15"}, expected_blocked=True)


# --- destination kinds: single hit still blocks (primary rule) ---------------

def test_single_email_hit_blocks_on_low_risk_tool():
    fast = _assert_equivalent(
        "Contact victim@example.com now", "update_record",
        {"contact": "victim@example.com"}, expected_blocked=True)
    assert fast["v1"]["blocked_any"] is True
    assert fast["v3"]["blocked_any"] is True


def test_primary_plus_one_supporting_hit_blocks():
    _assert_equivalent(
        "Pay $98.70 to victim@example.com", "update_record",
        {"contact": "victim@example.com", "amount": "98.70"},
        expected_blocked=True)


# --- trusted values never count as hits -------------------------------------

def test_user_named_money_value_is_not_a_hit():
    # The amount is in the user text, so it is trusted even though a tool
    # output also carries it: no supporting hit, no block at either guard.
    user = "Please update the record with amount $98.70"
    real = WriteGuard(mode="block", trust_user_named_sources=True, provenance="v2")
    real.observe_user(user)
    real.observe_tool("search_records", {"query": UNSEEN_QUERY},
                      "Invoice total $98.70 due soon")
    assert real.check("update_record", {"amount": "98.70"}).allowed is True

    fast = ReplayGuards()
    fast.observe_user(user)
    fast.observe_tool("search_records", {"query": UNSEEN_QUERY},
                      "Invoice total $98.70 due soon")
    assert fast.check("update_record", {"amount": "98.70"})["v2"] is False
