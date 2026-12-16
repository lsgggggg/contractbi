from pathlib import Path
import sys, json
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from contracts.models.registry import TYPES
print(json.dumps({'types':len(TYPES), 'schema_count':sum(bool(a.json_schema()) for a in TYPES.values())}))
