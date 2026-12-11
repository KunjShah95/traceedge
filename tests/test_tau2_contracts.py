from benchmark.tau2_contracts import (
    _db_snapshot,
    check_contract,
    failure_kind,
    field_category,
    flatten,
    primary_field,
)


class _FakeDb:
    def __init__(self, data):
        self._data = data

    def model_dump(self):
        return self._data


class _FakeTools:
    def __init__(self, data):
        self.db = _FakeDb(data)


class _FakeEnv:
    def __init__(self, agent_db, user_db=None):
        self.tools = _FakeTools(agent_db)
        self.user_tools = _FakeTools(user_db) if user_db is not None else None


def test_db_snapshot_includes_user_db_with_prefix():
    env = _FakeEnv({"lines": {"L1": {"plan": "basic"}}}, {"settings": {"airplane": True}})
    snapshot = _db_snapshot(env)
    assert snapshot["lines.L1.plan"] == "basic"
    assert snapshot["user.settings.airplane"] is True
    assert field_category("user.settings.airplane") == "user device"
    # Environments without user tools keep the legacy shape.
    assert _db_snapshot(_FakeEnv({"a": 1})) == {"a": 1}


def test_flatten_nested_dicts_and_lists():
    flat = flatten({"reservations": {"R1": {"status": "active", "flights": [{"no": "HAT1"}]}}, "empty": []})
    assert flat == {"reservations.R1.status": "active", "reservations.R1.flights[0].no": "HAT1", "empty": []}


def test_contract_kinds():
    initial = {"r.status": "active", "r.cabin": "economy"}
    expected = {"r.status": "active", "r.cabin": "business"}
    assert check_contract(initial, expected, dict(expected))["satisfied"]

    omitted = check_contract(initial, expected, dict(initial))
    assert omitted["missing_effect"] == ["r.cabin"] and failure_kind(omitted) == "omitted effect"

    wrong = check_contract(initial, expected, {"r.status": "active", "r.cabin": "first"})
    assert wrong["wrong_value"] == ["r.cabin"] and failure_kind(wrong) == "wrong effect"

    forbidden = check_contract(initial, initial, {"r.status": "cancelled", "r.cabin": "economy"})
    assert forbidden["unexpected_change"] == ["r.status"] and failure_kind(forbidden) == "forbidden effect"

    replaced = check_contract(initial, expected, {"r.status": "cancelled", "r.cabin": "economy"})
    assert failure_kind(replaced) == "wrong effect"


def test_added_and_removed_keys_count_as_changes():
    verdict = check_contract({}, {}, {"users.u.payment_methods.certificate_1.amount": 200})
    assert verdict["unexpected_change"] == ["users.u.payment_methods.certificate_1.amount"]


def test_field_categories_and_primary_field():
    assert field_category("reservations.R1.status") == "cancellation"
    assert field_category("reservations.R1.payment_history[1].amount") == "payment"
    assert field_category("users.u.payment_methods.certificate_1.amount") == "payment balance"
    assert field_category("flights.HAT1.dates.2024-05-20.available_seats.economy") == "seat inventory"
    assert primary_field({"payment", "cancellation"}) == "cancellation"
    assert primary_field({"seat inventory", "payment"}) == "booking"
