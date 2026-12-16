"""Emit contract's consumer pointers and capabilities from the frozen implementation."""
from pathlib import Path
import json
import sys
PRODUCT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(PRODUCT),str(PRODUCT/'src')]
from openbi.domain.versions import capabilities

if __name__=='__main__':
    target=PRODUCT/'contracts/capabilities.json'
    target.write_text(json.dumps(capabilities(),ensure_ascii=False,sort_keys=True,indent=2)+'\n')
    print(json.dumps({'written':str(target.relative_to(PRODUCT))}))
