"""Generate reproducible three-value boundary cases from requirements, not application code."""

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def generate(spec):
    rows = []
    for field, prefix in [("title_length", "TITLE"), ("priority", "PRI")]:
        rule = spec[field]
        lower, upper = rule["min"], rule["max"]
        if type(lower) is not int or type(upper) is not int or not 0 < lower < upper:
            raise ValueError("Expected positive integer bounds, min < max")
        values = sorted({lower - 1, lower, lower + 1, upper - 1, upper, upper + 1})
        for number, value in enumerate(values, 1):
            rows.append(
                {
                    "id": f"G-{prefix}-{number:02d}",
                    "requirement": rule["requirement"],
                    "field": field,
                    "boundary_value": value,
                    "input": "x" * value if field == "title_length" else value,
                    "expected_valid": lower <= value <= upper,
                    "technique": "3-value boundary value analysis",
                    "origin": "deterministic-generator",
                }
            )
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="Verify the committed generated data")
    args = parser.parse_args()
    source = ROOT / "test_design/constraints.json"
    payload = {
        "constraints_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "generator": "ci/generate_cases.py",
        "cases": generate(json.loads(source.read_text())),
    }
    output = ROOT / "test_design/generated_cases.json"
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    if args.check:
        if not output.exists() or output.read_text() != text:
            raise SystemExit("Generated cases differ from requirements: run ci/generate_cases.py")
    else:
        output.write_text(text)
    print(f"{'Verified' if args.check else 'Generated'} {len(payload['cases'])} boundary cases")


if __name__ == "__main__":
    main()
