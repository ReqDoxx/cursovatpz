"""Render the actual pipeline JSON as a GitHub Actions job summary."""

import argparse
import json
import os
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("summary", type=Path)
args = parser.parse_args()
record = json.loads(args.summary.read_text())
counts = record["counts"]
lines = [
    "## CI · tests and accepted package",
    "",
    f"Decision: **{record['gate']}** · tests: **{counts['tests']}** · failures: **{counts['failures']}** · errors: **{counts['errors']}** · skipped: **{counts['skipped']}**",
    f"Coverage: **{record['coverage_percent']:.2f}%** · test time: **{record['test_seconds']:.3f} s**",
    "",
    f"Origins: {record['case_origins']['baseline']} baseline + {record['case_origins']['generated']} generated + {record['case_origins']['ai_suggested']} extra AI suggestions",
    "",
    "| Check | Result |",
    "|---|---|",
]
lines.extend(
    f"| {name} | {'PASS' if passed else 'FAIL'} |" for name, passed in record["checks"].items()
)
lines.extend(
    [
        "",
        "Publication: **"
        + ("accepted wheel available" if record["published_locally"] else "blocked")
        + "**",
    ]
)
if record["artifact"]:
    lines.extend(["", "Wheel SHA-256: `" + record["artifact"]["sha256"] + "`"])
target = os.environ.get("GITHUB_STEP_SUMMARY")
if target:
    with Path(target).open("a") as output:
        output.write("\n".join(lines) + "\n")
else:
    print("\n".join(lines))
