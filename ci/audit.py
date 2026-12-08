"""Refresh SCA evidence; failure or a missing report is never treated as success."""

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

parser = argparse.ArgumentParser()
parser.add_argument("--output", default="artifacts/sca.json")
args = parser.parse_args()
lock = Path("requirements.lock").resolve()
output = Path(args.output).resolve()
output.parent.mkdir(parents=True, exist_ok=True)
result = subprocess.run(
    [
        sys.executable,
        "-m",
        "pip_audit",
        "--disable-pip",
        "--no-deps",
        "-r",
        str(lock),
        "--format",
        "json",
        "--output",
        str(output),
    ],
    timeout=180,
)
metadata = {
    "requirements_sha256": hashlib.sha256(lock.read_bytes()).hexdigest(),
    "created_at": datetime.now(timezone.utc).isoformat(),
    "exit_code": result.returncode,
}
output.with_suffix(".meta.json").write_text(json.dumps(metadata, indent=2))
sys.exit(result.returncode)
