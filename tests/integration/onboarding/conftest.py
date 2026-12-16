from pathlib import Path
import sys

PRODUCT = Path(__file__).resolve().parents[3]
sys.path.insert(0,str(PRODUCT/'src'))
sys.path.insert(0,str(PRODUCT/'tests/support/onboarding'))
sys.path.insert(0,str(PRODUCT/'tests/support'))
