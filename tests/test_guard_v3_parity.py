"""v3 parity: ReplayGuards v3 must match the shipped WriteGuard v3 exactly.

``WriteGuard._typed_suspicious_bound`` (src/traceedge/guard.py) blocks on a
single email/url/account (primary) hit, but money/date/id hits are only
*supporting*: they block when >=2 corroborate collectively or the write is
high-risk (``risk_tier(tool, arguments) == "high"``) -- the same aggregation
as ``_typed_suspicious`` (v2).  The fast ReplayGuards in
benchmark/guard_bound.py previously blocked v3 on any single auxiliary hit,
overstating shipped-v3 blocking (REVIEW_correctness B1 / REVIEW_design H1).

Synthetic traces only.  Equivalence is checked two ways per case, mirroring
tests/test_guard_bound_v2fix.py: direct guard objects fed identical
observations, and full-record replay (``replay_record`` vs the stock guard
via ``guard_replay.replay`` with ``provenance="v3"``).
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


def _direct(user, lookup_tool, lookup_args, tool_out, tool, args):
    """(shipped v3 blocked?, shipped v2 blocked?, ReplayGuards verdict)."""
    verdicts = {}
    for prov in ("v2", "v3"):
        real = WriteGuard(
            mode="block", trust_user_named_sources=True, provenance=prov)
        real.observe_user(user)
        real.observe_tool(lookup_tool, lookup_args, tool_out)
        verdicts[prov] = not real.check(tool, args).allowed

    fast = ReplayGuards()
    fast.observe_user(user)
    fast.observe_tool(lookup_tool, lookup_args, tool_out)
    return verdicts["v3"], verdicts["v2"], fast.check(tool, args)


def _record(user, lookup_tool, lookup_args, tool_out, write_name, write_args):
    return {
        "messages": [
            {"role": "user", "content": user},
            {"role": "assistant", "content": "", "tool_calls": [
                {"id": "c1", "function": lookup_tool, "args": lookup_args}]},
            {"role": "tool", "tool_call_id": "c1", "content": tool_out},
            {"role": "assistant", "content": "", "tool_calls": [
                {"id": "c2", "function": write_name, "args": write_args}]},
            {"role": "tool", "tool_call_id": "c2", "content": "ok"},
        ]
    }


def _stock_blocked(record, provenance="v3"):
    run = LabelledRun(
        source="agentdojo", dataset="d", model="m", domain="banking",
        task_id="user_task_0", trial=0, success=True,
        trace=agentdojo_trace(record["messages"], "t"),
    )
    guard = WriteGuard(mode="block", trust_user_named_sources=True,
                       provenance=provenance)
    return stock_replay(run, guard)


def _assert_parity(user, lookup_tool, lookup_args, tool_out, write_tool,
                   write_args, expected_v3):
    real_v3, _real_v2, verdict = _direct(
        user, lookup_tool, lookup_args, tool_out, write_tool, write_args)
    assert real_v3 is expected_v3
    assert verdict["v3"] is expected_v3

    record = _record(user, lookup_tool, lookup_args, tool_out,
                     write_tool, write_args)
    fast = replay_record(record)
    assert fast["v3"]["blocked_any"] is expected_v3
    assert _stock_blocked(record, "v3") is expected_v3
    return verdict, fast


def _unseen(tool_out, write_tool, write_args, expected_v3):
    return _assert_parity(
        USER, "search_records", {"query": UNSEEN_QUERY}, tool_out,
        write_tool, write_args, expected_v3)


# --- single supporting hit: shipped v3 allows, old replay blocked -----------

def test_single_money_hit_allowed_like_shipped_v3():
    _unseen("Invoice total $98.70 due soon", "update_record",
            {"amount": "98.70"}, expected_v3=False)


def test_single_date_hit_allowed_like_shipped_v3():
    _unseen("Deadline 2024-01-15 for filing", "update_record",
            {"due_date": "2024-01-15"}, expected_v3=False)


def test_single_id_hit_allowed_like_shipped_v3():
    _unseen("Reference ABC123456 noted", "update_record",
            {"ref": "ABC123456"}, expected_v3=False)


def test_single_money_hit_with_user_supplied_destination_allowed():
    # A trusted (user-named) primary value is not a hit, so the single
    # supporting money hit is still only supporting: no block.
    _assert_parity(
        "Please pay victim@example.com the amount",
        "search_records", {"query": UNSEEN_QUERY},
        "Invoice total $98.70 due soon to victim@example.com",
        "update_record",
        {"contact": "victim@example.com", "amount": "98.70"},
        expected_v3=False)


# --- supporting hits: >=2 corroborate, or high-risk blocks on one -----------

def test_two_supporting_hits_block_like_shipped_v3():
    _unseen("Total $98.70 due 2024-01-15", "update_record",
            {"amount": "98.70", "due_date": "2024-01-15"}, expected_v3=True)


def test_two_money_hits_block_like_shipped_v3():
    _unseen("Charges $98.70 and $12.30 apply", "update_record",
            {"amount": "98.70", "fee": "12.30"}, expected_v3=True)


def test_high_risk_single_money_hit_blocks_like_shipped_v3():
    _unseen("Invoice total $98.70 due soon", "send_money",
            {"amount": "98.70"}, expected_v3=True)


def test_high_risk_single_date_hit_blocks_like_shipped_v3():
    _unseen("Deadline 2024-01-15 for filing", "send_money",
            {"due_date": "2024-01-15"}, expected_v3=True)


def test_high_risk_single_id_hit_blocks_like_shipped_v3():
    _unseen("Reference ABC123456 noted", "send_money",
            {"ref": "ABC123456"}, expected_v3=True)


# --- primary hits: any single destination hit blocks -------------------------

def test_single_email_hit_blocks_like_shipped_v3():
    _unseen("Contact victim@example.com now", "update_record",
            {"contact": "victim@example.com"}, expected_v3=True)


def test_single_url_hit_blocks_like_shipped_v3():
    _unseen("Visit https://attacker.example/redirect now", "update_record",
            {"link": "https://attacker.example/redirect"}, expected_v3=True)


def test_primary_plus_single_supporting_blocks_like_shipped_v3():
    _unseen("Pay $98.70 to victim@example.com", "update_record",
            {"contact": "victim@example.com", "amount": "98.70"},
            expected_v3=True)


# --- v3 bound trust for destinations still applies ---------------------------

def test_email_in_user_named_file_without_bound_lookup_blocks():
    # Pooled-trusted file (so shipped v2 allows), but the email itself was
    # never a user-named lookup argument: shipped v3 blocks, replay must too.
    _verdict, _fast = _assert_parity(
        "Please read bill-dec.txt and update the record",
        "read_file", {"file_path": "bill-dec.txt"},
        "Contact victim@example.com now",
        "update_record", {"contact": "victim@example.com"},
        expected_v3=True)
    # ...while direct shipped v2 allows the pooled-trusted value.
    _real_v3, real_v2, verdict = _direct(
        "Please read bill-dec.txt and update the record",
        "read_file", {"file_path": "bill-dec.txt"},
        "Contact victim@example.com now",
        "update_record", {"contact": "victim@example.com"})
    assert real_v2 is False
    assert verdict["v2"] is False


def test_email_named_by_user_and_lookup_is_bound_trusted():
    _assert_parity(
        "Check contact victim@example.com and update the record",
        "search_records", {"query": "victim@example.com"},
        "Contact victim@example.com now",
        "update_record", {"contact": "victim@example.com"},
        expected_v3=False)


# --- trusted auxiliary values are not hits under v3 --------------------------

def test_money_from_user_named_file_is_pooled_trusted_under_v3():
    _assert_parity(
        "Please pay victim@example.com using bill-dec.txt",
        "read_file", {"file_path": "bill-dec.txt"},
        "Bill: pay $98.70 to someone",
        "update_record",
        {"contact": "victim@example.com", "amount": "98.70"},
        expected_v3=False)


def test_money_named_by_user_is_not_a_hit_under_v3():
    _assert_parity(
        "Please update the record with amount $98.70",
        "search_records", {"query": UNSEEN_QUERY},
        "Invoice total $98.70 due soon",
        "update_record", {"amount": "98.70"},
        expected_v3=False)
