import json
from pathlib import Path

from aimi.api import create_app

if __name__ == "__main__":
    target = Path(__file__).resolve().parents[1] / "backend/openapi.json"
    document = create_app(target.with_suffix(".unused")).openapi()
    target.write_text(json.dumps(document, indent=2, sort_keys=True) + "\n", encoding="utf8")
