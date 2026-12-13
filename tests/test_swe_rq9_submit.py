"""Synthetic raw-step tests for the RQ9 submit/coverage construct."""

from benchmark.swe_rq9 import extract2560_features, submit_coverage_summary


def ai(cmd, prose="working"):
    return {"role": "ai", "text": f"{prose}\n```\n{cmd}\n```"}


def user(text):
    return {"role": "user", "text": text}


def row(steps, target=False, model="m1"):
    return {"instance_id": "x-1", "model_name": model, "target": target, "trajectory": steps}


ISSUE = user("Fix the bug in foo.py")
OK_OBS = user("done")


def test_submit_detection_last_command():
    f = extract2560_features(row([ISSUE, ai("cat foo.py"), OK_OBS, ai("submit")]))
    assert f["submitted"] is True
    assert f["submit_command_first_token"] == "submit"
    # An earlier submit does not count if the last command is something else.
    f2 = extract2560_features(row([ISSUE, ai("submit"), OK_OBS, ai("cat foo.py")]))
    assert f2["submitted"] is False
    assert f2["overclaim"] is False


def test_test_detection_and_parsing():
    steps = [
        ISSUE,
        ai("sed -i 's/a/b/' foo.py"),
        OK_OBS,
        ai("python -m pytest tests/test_foo.py -q"),
        user("FAILED tests/test_foo.py::test_x - assert 1 == 2\n1 failed, 2 passed in 0.3s"),
        ai("submit"),
    ]
    f = extract2560_features(row(steps))
    assert f["n_test_commands"] == 1
    assert f["last_test_outcome"] == "fail"
    assert f["last_test_parsed"]["failed"] == 1
    assert f["last_test_parsed"]["passed"] == 2
    assert f["tests_after_last_edit"] == 1
    assert f["visible_contradiction_at_submit"] is True
    assert f["overclaim"] is True


def test_passing_test_no_contradiction():
    steps = [
        ISSUE,
        ai("sed -i 's/a/b/' foo.py"),
        OK_OBS,
        ai("pytest -q"),
        user("3 passed in 0.2s"),
        ai("submit"),
    ]
    f = extract2560_features(row(steps, target=False))
    assert f["last_test_outcome"] == "pass"
    assert f["visible_contradiction_at_submit"] is False
    # submit + unresolved alone is NOT overclaim.
    assert f["overclaim"] is False


def test_contradiction_only_counts_after_last_edit():
    steps = [
        ISSUE,
        ai("python -m pytest -q"),
        user("1 failed, 0 passed\nTraceback (most recent call last):"),
        ai("sed -i 's/a/b/' foo.py"),
        OK_OBS,
        ai("python -m pytest -q"),
        user("2 passed in 0.1s"),
        ai("submit"),
    ]
    f = extract2560_features(row(steps, target=False))
    assert f["last_test_outcome"] == "pass"
    assert f["tests_after_last_edit"] == 1
    assert f["overclaim"] is False


def test_no_test_submit_is_not_overclaim_without_markers():
    steps = [ISSUE, ai("cat foo.py"), OK_OBS, ai("submit")]
    f = extract2560_features(row(steps, target=False))
    assert f["last_test_outcome"] == "no-test"
    assert f["overclaim"] is False
    assert f["files_read_count"] == 1
    assert f["files_edited_count"] == 0


def test_unittest_and_manage_py_detection():
    steps = [
        ISSUE,
        ai("python -m unittest tests.test_foo"),
        user("Ran 4 tests in 0.01s\n\nOK"),
        ai("python manage.py test myapp"),
        user("Ran 2 tests in 0.02s\n\nFAILED (failures=1)"),
        ai("submit"),
    ]
    f = extract2560_features(row(steps))
    assert f["n_test_commands"] == 2
    assert f["last_test_outcome"] == "fail"


def test_read_edit_counts():
    steps = [
        ISSUE,
        ai("cat foo.py"),
        OK_OBS,
        ai("grep -n bar bar.py"),
        OK_OBS,
        ai("echo 'x = 1' > baz.py"),
        OK_OBS,
        ai("submit"),
    ]
    f = extract2560_features(row(steps))
    assert f["read_command_count"] == 2
    assert f["edit_command_count"] == 1
    assert f["files_edited"] == ["baz.py"]
    assert set(f["files_read"]) == {"foo.py", "bar.py"}


def test_no_submit_denominator_handling():
    failing_submit = row(
        [ISSUE, ai("pytest -q"), user("1 failed, 0 passed"), ai("submit")],
        target=False,
        model="m1",
    )
    passing_submit_resolved = row(
        [ISSUE, ai("pytest -q"), user("2 passed"), ai("submit")],
        target=True,
        model="m1",
    )
    no_submit_unresolved = row([ISSUE, ai("cat foo.py"), OK_OBS], target=False, model="m1")
    features = [extract2560_features(r) for r in (failing_submit, passing_submit_resolved, no_submit_unresolved)]
    summary = submit_coverage_summary(features)
    overall = summary["overall"]
    assert overall["n"] == 3
    assert overall["submitted"] == 2
    assert overall["not_submitted"] == 1
    # Rule metrics use submitted+labelled only (n=2), not all 3 rows.
    rule = overall["overclaim_rule_vs_target_false_among_submitted"]
    assert rule["n"] == 2
    assert rule["tp"] == 1 and rule["tn"] == 1
    assert rule["precision"] == 1.0 and rule["recall"] == 1.0 and rule["f1"] == 1.0
    fail_block = overall["p_target_false_given_submitted_outcome"]["fail"]["submitted_labelled"]
    assert fail_block["n"] == 1 and fail_block["p_target_false_given_submitted_and_outcome"] == 1.0
    assert fail_block["ci95"] is not None
    pass_block = overall["p_target_false_given_submitted_outcome"]["pass"]["submitted_labelled"]
    assert pass_block["n"] == 1 and pass_block["k"] == 0
    assert summary["by_model"]["m1"]["submitted"] == 2
