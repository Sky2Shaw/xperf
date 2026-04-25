"""Export pydantic JSON schemas to directions/<name>/diagnosis_schema.json etc."""
from __future__ import annotations

import json
from pathlib import Path

from perf_agent.models.diagnosis import DirectionDiagnosis


def main() -> None:
    repo = Path(__file__).parent.parent
    target = repo / "directions" / "scalar" / "diagnosis_schema.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(DirectionDiagnosis.model_json_schema(), indent=2))
    print(f"wrote {target}")


if __name__ == "__main__":
    main()
