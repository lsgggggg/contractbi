"""Check fixed arithmetic and rejected statements without invoking the driver."""
from tests.support.contracts.query_probe import run


def test_query_guard_vectors(tmp_path):
    report = run(tmp_path)
    cases = report["cases"]
    assert len(cases) == len({case["case_id"] for case in cases}) == 44
    assert report["status"] == "PASS", [case for case in cases if case["status"] != "PASS"]
    for case in cases:
        assert case["status"] == "PASS"
        if any(group in case["case_id"] for group in (".DENY", ".EXTERNAL", ".TAMPER")):
            assert case["details"]["driver_spy"] == {"launches": 0, "query_calls": 0}
            assert case["details"]["attack_executed"] is False
