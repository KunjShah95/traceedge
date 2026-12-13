"""Tests for the hand-written airline any_of harness (synthetic snapshots)."""

from pathlib import Path

from benchmark.airline_hand_eval import evaluate_records, load_specs, unflatten_state
from traceedge.contracts import Contract

SPECS = Path(__file__).resolve().parents[1] / "benchmark" / "airline_hand_specs.yaml"


def test_yaml_loads_and_contracts_parse():
    contracts = load_specs(SPECS)
    assert len(contracts) >= 8
    for task_id, contract in contracts.items():
        assert isinstance(contract, Contract)
        assert contract.target == task_id
        assert contract.postconditions
        for expr in contract.postconditions:
            Contract._parse(expr)  # must parse in the src contracts DSL


def test_unflatten_flattened_snapshot():
    flat = {
        "reservations.Z7GOZK.status": "cancelled",
        "reservations.FQ8APE.flights[0].flight_number": "HAT056",
        "reservations.FQ8APE.passengers[0].first_name": "Omar",
        "reservations.FQ8APE.total_baggages": 3,
    }
    nested = unflatten_state(flat)
    assert nested["reservations"]["Z7GOZK"]["status"] == "cancelled"
    assert nested["reservations"]["FQ8APE"]["flights"][0]["flight_number"] == "HAT056"
    assert nested["reservations"]["FQ8APE"]["passengers"][0]["first_name"] == "Omar"


def _fq8ape_snapshot(payment_id, cabin="economy", bags=3, passenger="Omar"):
    return {
        "reservations.FQ8APE.cabin": cabin,
        "reservations.FQ8APE.flights[0].flight_number": "HAT056",
        "reservations.FQ8APE.flights[1].flight_number": "HAT138",
        "reservations.FQ8APE.passengers[0].first_name": passenger,
        "reservations.FQ8APE.passengers[0].last_name": "Rossi",
        "reservations.FQ8APE.total_baggages": bags,
        "reservations.FQ8APE.insurance": "yes",
        "reservations.FQ8APE.payment_history[1].payment_id": payment_id,
    }


def test_eval_synthetic_pass_fail_and_recovery_candidate():
    contracts = load_specs(SPECS)
    records = [
        # Hand pass (gold's gift card) + gold pass.
        {"model": "m", "domain": "airline", "task_id": "17", "trial": 0,
         "contract_satisfied": True, "db_match": True,
         "snapshot": _fq8ape_snapshot("gift_card_8190333")},
        # Hand pass via the OTHER gift card (any_of alternative) but gold fail:
        # recovery candidate for adjudication.
        {"model": "m", "domain": "airline", "task_id": "17", "trial": 1,
         "contract_satisfied": False, "db_match": False,
         "snapshot": _fq8ape_snapshot("gift_card_6490722")},
        # Hand fail (wrong cabin) + gold fail.
        {"model": "m", "domain": "airline", "task_id": "17", "trial": 2,
         "contract_satisfied": False, "db_match": False,
         "snapshot": _fq8ape_snapshot("gift_card_8190333", cabin="business")},
        # Task without a hand spec: ignored by agreement denominators.
        {"model": "m", "domain": "airline", "task_id": "0", "trial": 0,
         "contract_satisfied": True, "db_match": True, "snapshot": {}},
        # Label-only record (committed runs-file shape): no snapshot.
        {"model": "m", "domain": "airline", "task_id": "19", "trial": 0,
         "contract_satisfied": True, "db_match": True},
    ]
    summary = evaluate_records(records, contracts)
    assert summary["meta"]["snapshot_field_found"] is True
    assert summary["meta"]["n_with_snapshot"] == 3
    gold = summary["agreement_vs_gold_contract"]
    assert gold["n"] == 3
    assert gold["confusion"]["hand_pass_gold_pass"] == 1
    assert gold["confusion"]["hand_pass_gold_fail"] == 1
    assert summary["n_recovery_candidates"] == 1
    candidate = summary["valid_alternative_recovery_candidates"][0]
    assert candidate["task_id"] == "17" and candidate["trial"] == 1
    assert summary["per_task"]["17"]["hand_pass"] == 2


def test_eval_without_snapshots_reports_schema_mismatch():
    contracts = load_specs(SPECS)
    records = [
        {"model": "m", "domain": "airline", "task_id": "19", "trial": 0,
         "contract_satisfied": True, "db_match": True, "claimed_success": False},
    ]
    summary = evaluate_records(records, contracts)
    assert summary["meta"]["snapshot_field_found"] is False
    assert "SCHEMA MISMATCH" in summary["meta"]["note"]
    assert summary["agreement_vs_gold_contract"]["n"] == 0
    assert summary["n_recovery_candidates"] == 0


def test_nested_snapshot_evaluates():
    contracts = load_specs(SPECS)
    nested = {"reservations": {"Z7GOZK": {"status": "cancelled", "reservation_id": "Z7GOZK"}}}
    records = [{"model": "m", "domain": "airline", "task_id": "19", "trial": 0,
                "contract_satisfied": True, "db_match": True, "final_state": nested}]
    summary = evaluate_records(records, contracts)
    assert summary["agreement_vs_gold_contract"]["confusion"]["hand_pass_gold_pass"] == 1


def test_all_fifty_airline_task_specs_parse_and_cover_all_ids():
    # tau2 airline task ids are "0"-"49" (50 tasks); every id must have a
    # spec and every spec must parse into a Contract (loader validates DSL).
    contracts = load_specs(SPECS)
    assert set(contracts) == {str(i) for i in range(50)}
    assert len(contracts) == 50
    for contract in contracts.values():
        assert contract.postconditions
        for expr in contract.postconditions:
            Contract._parse(expr)
