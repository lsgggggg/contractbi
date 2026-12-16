from pathlib import Path
import sys
import pytest
CANDIDATE=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(CANDIDATE/'tests/support'))
from storage.fixtures import build_state

@pytest.fixture
def state(tmp_path):
    value=build_state(tmp_path)
    yield value
    value.db.close()
