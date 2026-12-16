import pytest
from tests.fixtures.workbench.scenarios import CASES

IDS = [case_id for case_id in CASES if '.CONTRACT.' not in case_id]


@pytest.mark.parametrize('case_id', IDS, ids=IDS)
def test_presentation(case_id):
    CASES[case_id]()
