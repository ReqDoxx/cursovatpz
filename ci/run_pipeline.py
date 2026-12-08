"""The same quality contract runs locally and in the GitHub Actions workflow."""

import argparse
import concurrent.futures
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path


def digest_sources(root):
    digest = hashlib.sha256()
    for folder in ["src", "tests", "ci"]:
        for path in sorted((root / folder).rglob("*.py")):
            digest.update(str(path.relative_to(root)).encode())
            digest.update(path.read_bytes())
    for path in [
        root / "requirements.lock",
        root / "pyproject.toml",
        *sorted((root / "test_design").glob("*.json")),
    ]:
        digest.update(str(path.relative_to(root)).encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def invoke(name, command, directory, env, timeout=120):
    start = time.monotonic()
    try:
        result = subprocess.run(
            command,
            cwd=directory,
            env=env,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            timeout=timeout,
        )
        code, output = result.returncode, result.stdout
    except subprocess.TimeoutExpired:
        code, output = 124, "Stage timeout; treated as failure.\n"
    return {
        "name": name,
        "exit_code": code,
        "seconds": round(time.monotonic() - start, 6),
        "output": output,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["sequential", "parallel"], default="parallel")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--audit-report", default="artifacts/sca.json")
    parser.add_argument("--coverage-min", type=float, default=90)
    args = parser.parse_args()
    root = Path.cwd().resolve()
    directory = root / "artifacts" / args.run_id
    directory.mkdir(parents=True, exist_ok=False)
    start = time.monotonic()
    env = {
        **os.environ,
        "PYTHONPATH": str(root / "src"),
        "TERM": "dumb",
        "PIP_DISABLE_PIP_VERSION_CHECK": "1",
    }
    python = sys.executable
    stages = []
    # A reusable SCA snapshot is bound to the exact lock and limited to 24 hours.
    audit = Path(args.audit_report).resolve()
    try:
        audit_meta = json.loads(audit.with_suffix(".meta.json").read_text())
        audit_data = json.loads(audit.read_text())
        age = (
            datetime.now(timezone.utc) - datetime.fromisoformat(audit_meta["created_at"])
        ).total_seconds()
        vulnerabilities = sum(len(row["vulns"]) for row in audit_data["dependencies"])
        sca_ok = (
            audit_meta["exit_code"] == 0
            and vulnerabilities == 0
            and 0 <= age < 86400
            and audit_meta["requirements_sha256"]
            == hashlib.sha256((root / "requirements.lock").read_bytes()).hexdigest()
        )
        shutil.copy2(audit, directory / "sca.json")
        shutil.copy2(audit.with_suffix(".meta.json"), directory / "sca.meta.json")
    except (OSError, ValueError, KeyError):
        sca_ok, vulnerabilities = False, None
    checks = {"sca_snapshot_valid": sca_ok}
    jobs = [
        ("generated_cases", [python, "ci/generate_cases.py", "--check"]),
        ("lint", [python, "-m", "ruff", "check", "src", "tests", "ci", "--output-format", "json"]),
        ("sast", [python, "-m", "bandit", "-q", "-r", "src", "-f", "json"]),
    ]
    for name, command in jobs:
        result = invoke(name, command, root, env)
        (directory / (name + ".json")).write_text(result.pop("output"))
        stages.append(result)
        checks[name] = result["exit_code"] == 0

    def execute_suite(name):
        local_env = {**env, "COVERAGE_FILE": str(directory / (name + ".coverage"))}
        command = [
            python,
            "-m",
            "pytest",
            "tests/" + name,
            "-q",
            "--cov=taskflow",
            "--cov-branch",
            "--cov-report=",
            "--junitxml=" + str(directory / (name + "-junit.xml")),
        ]
        result = invoke(name, command, root, local_env)
        (directory / (name + ".log")).write_text(result.pop("output"))
        return result

    names = ["unit", "integration", "e2e"]
    test_start = time.monotonic()
    if args.mode == "parallel":
        with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
            suites = list(pool.map(execute_suite, names))
    else:
        suites = [execute_suite(name) for name in names]
    testing_seconds = time.monotonic() - test_start
    stages.extend(suites)
    for suite in suites:
        checks[suite["name"]] = suite["exit_code"] == 0
    counts = {"tests": 0, "failures": 0, "errors": 0, "skipped": 0}
    origins = {"baseline": 0, "generated": 0, "ai_suggested": 0}
    for name in names:
        try:
            tree = ET.parse(directory / (name + "-junit.xml"))
            for case in tree.findall(".//testcase"):
                counts["tests"] += 1
                case_name = case.attrib["name"]
                if case_name.startswith("test_B"):
                    origins["baseline"] += 1
                elif case_name.startswith("test_generated_"):
                    origins["generated"] += 1
                elif case_name.startswith("test_AI"):
                    origins["ai_suggested"] += 1
                counts["failures"] += int(case.find("failure") is not None)
                counts["errors"] += int(case.find("error") is not None)
                counts["skipped"] += int(case.find("skipped") is not None)
        except (OSError, ET.ParseError):
            checks[name] = False
    catalog = json.loads((root / "test_design/catalog.json").read_text())
    generated = json.loads((root / "test_design/generated_cases.json").read_text())
    checks["planned_cases"] = origins == {
        "baseline": len(catalog["baseline"]),
        "generated": len(generated["cases"]),
        "ai_suggested": len(catalog["ai_suggestions"]),
    }
    combined = directory / "combined.coverage"
    result = invoke(
        "coverage-combine",
        [
            python,
            "-m",
            "coverage",
            "combine",
            "--keep",
            "--data-file=" + str(combined),
            *[str(directory / (name + ".coverage")) for name in names],
        ],
        root,
        env,
    )
    (directory / "coverage-combine.log").write_text(result.pop("output"))
    stages.append(result)
    result = invoke(
        "coverage-report",
        [
            python,
            "-m",
            "coverage",
            "json",
            "--data-file=" + str(combined),
            "-o",
            str(directory / "coverage.json"),
        ],
        root,
        env,
    )
    (directory / "coverage-report.log").write_text(result.pop("output"))
    stages.append(result)
    try:
        coverage = json.loads((directory / "coverage.json").read_text())["totals"]
        coverage_percent = coverage["percent_covered"]
        checks["coverage"] = coverage_percent >= args.coverage_min
    except (OSError, ValueError, KeyError):
        coverage_percent = None
        checks["coverage"] = False
    gate = (
        all(checks.values())
        and counts["tests"] > 0
        and not (counts["failures"] or counts["errors"] or counts["skipped"])
    )
    artifact, published = None, False
    if gate:
        result = invoke(
            "package",
            [
                python,
                "-m",
                "build",
                "--wheel",
                "--no-isolation",
                "--outdir",
                str(directory / "dist"),
            ],
            root,
            env,
        )
        (directory / "package.log").write_text(result.pop("output"))
        stages.append(result)
        checks["package"] = result["exit_code"] == 0
        wheels = list((directory / "dist").glob("*.whl"))
        if checks["package"] and len(wheels) == 1:
            target = directory / "installed-artifact"
            result = invoke(
                "install-artifact",
                [
                    python,
                    "-m",
                    "pip",
                    "install",
                    "--no-deps",
                    "--no-compile",
                    "--target",
                    str(target),
                    str(wheels[0]),
                ],
                root,
                env,
            )
            (directory / "install-artifact.log").write_text(result.pop("output"))
            stages.append(result)
            smoke_env = {**env, "PYTHONPATH": str(target)}
            command = [
                python,
                "-c",
                "from taskflow.api import create_app;from pathlib import Path;from fastapi.testclient import TestClient;import taskflow;assert 'installed-artifact' in taskflow.__file__;c=TestClient(create_app(Path(r'"
                + str(directory / "smoke.sqlite3")
                + "')));assert c.get('/health').json()=={'status':'ok'};print('Wheel import and health smoke passed')",
            ]
            smoke = invoke("artifact-smoke", command, root, smoke_env)
            (directory / "artifact-smoke.log").write_text(smoke.pop("output"))
            stages.append(smoke)
            checks["artifact_smoke"] = result["exit_code"] == 0 and smoke["exit_code"] == 0
            if checks["artifact_smoke"]:
                release = root / "releases" / args.run_id
                release.mkdir(parents=True, exist_ok=False)
                shutil.copy2(wheels[0], release / wheels[0].name)
                artifact = {
                    "name": wheels[0].name,
                    "sha256": hashlib.sha256(wheels[0].read_bytes()).hexdigest(),
                }
                (release / "manifest.json").write_text(json.dumps(artifact, indent=2))
                published = True
        gate = all(checks.values()) and published
    summary = {
        "run_id": args.run_id,
        "mode": args.mode,
        "source_sha256": digest_sources(root),
        "requirements_sha256": hashlib.sha256(
            (root / "requirements.lock").read_bytes()
        ).hexdigest(),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "seconds": round(time.monotonic() - start, 6),
        "test_seconds": round(testing_seconds, 6),
        "counts": counts,
        "case_origins": origins,
        "coverage_percent": coverage_percent,
        "vulnerabilities": vulnerabilities,
        "checks": checks,
        "stages": stages,
        "gate": "PASS" if gate else "BLOCK",
        "published_locally": published,
        "artifact": artifact,
    }
    (directory / "summary.json").write_text(json.dumps(summary, indent=2))
    print(
        json.dumps(
            {
                key: summary[key]
                for key in [
                    "run_id",
                    "mode",
                    "test_seconds",
                    "counts",
                    "coverage_percent",
                    "gate",
                    "published_locally",
                ]
            }
        ),
        flush=True,
    )
    return 0 if gate else 1


if __name__ == "__main__":
    raise SystemExit(main())
