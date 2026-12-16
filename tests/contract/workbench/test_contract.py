import pytest
from tests.fixtures.workbench.scenarios import CASES

IDS = [case_id for case_id in CASES if '.CONTRACT.' in case_id]


@pytest.mark.parametrize('case_id', IDS, ids=IDS)
def test_contract(case_id):
    CASES[case_id]()
