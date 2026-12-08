"""Deploy an accepted wheel into a fresh ephemeral environment and exercise its HTTP API."""

import argparse
import hashlib
import json
import os
import secrets
import socket
import subprocess
import time
import urllib.error
import urllib.request
import venv
from datetime import datetime, timezone
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--artifact-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--runtime", type=Path, default=Path(".staging/runtime"))
    parser.add_argument("--revision", required=True)
    args = parser.parse_args()
    root = Path.cwd().resolve()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    runtime = args.runtime.resolve()
    runtime.mkdir(parents=True, exist_ok=False)
    summary = {
        "revision": args.revision,
        "environment": "ephemeral-staging",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "status": "FAIL",
        "steps": [],
    }
    process = None
    server_log = None
    try:
        wheels = list(args.artifact_dir.rglob("*.whl"))
        manifests = list(args.artifact_dir.rglob("manifest.json"))
        if len(wheels) != 1 or len(manifests) != 1:
            raise ValueError("Expected exactly one wheel and its manifest")
        wheel = wheels[0].resolve()
        manifest = json.loads(manifests[0].read_text())
        digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
        if manifest["name"] != wheel.name or manifest["sha256"] != digest:
            raise ValueError("Artifact integrity verification failed")
        summary["artifact"] = {"name": wheel.name, "sha256": digest}
        venv.EnvBuilder(with_pip=True).create(runtime / "venv")
        python = runtime / "venv/bin/python"
        env = {**os.environ, "PYTHONNOUSERSITE": "1", "PIP_DISABLE_PIP_VERSION_CHECK": "1"}
        env.pop("PYTHONPATH", None)
        env.pop("PYTHONHOME", None)
        for name, command in [
            (
                "install-dependencies",
                [
                    str(python),
                    "-m",
                    "pip",
                    "install",
                    "--require-hashes",
                    "-r",
                    str(root / "requirements.lock"),
                ],
            ),
            ("install-wheel", [str(python), "-m", "pip", "install", "--no-deps", str(wheel)]),
        ]:
            with (output / (name + ".log")).open("w") as log:
                subprocess.run(
                    command,
                    cwd=runtime,
                    env=env,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                    check=True,
                    timeout=240,
                )
        imported = subprocess.check_output(
            [str(python), "-c", "import taskflow;print(taskflow.__file__)"],
            cwd=runtime,
            env=env,
            text=True,
            timeout=15,
        ).strip()
        if not Path(imported).is_relative_to(runtime / "venv"):
            raise ValueError("The deployed interpreter imported the source tree")
        summary["installed_module"] = imported
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            port = probe.getsockname()[1]
        base = f"http://127.0.0.1:{port}"
        summary["service_url"] = base
        env["TASKFLOW_DB"] = str(runtime / "staging.sqlite3")
        server_log = (output / "server.log").open("w")
        process = subprocess.Popen(
            [
                str(python),
                "-m",
                "uvicorn",
                "taskflow.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
            ],
            cwd=runtime,
            env=env,
            stdout=server_log,
            stderr=subprocess.STDOUT,
        )
        ready_until = time.monotonic() + 20
        while time.monotonic() < ready_until:
            if process.poll() is not None:
                raise RuntimeError("Deployed server terminated before readiness")
            try:
                with urllib.request.urlopen(base + "/health", timeout=1) as response:
                    if response.status == 200:
                        break
            except (OSError, urllib.error.URLError):
                time.sleep(0.2)
        else:
            raise TimeoutError("Deployed HTTP service did not become ready")

        def request(name, method, path, expected, data=None, token=None):
            headers = {"Content-Type": "application/json"}
            if token:
                headers["Authorization"] = "Bearer " + token
            req = urllib.request.Request(
                base + path,
                data=json.dumps(data).encode() if data is not None else None,
                headers=headers,
                method=method,
            )
            started = time.monotonic()
            try:
                with urllib.request.urlopen(req, timeout=10) as response:
                    status, body = response.status, response.read()
            except urllib.error.HTTPError as error:
                status, body = error.code, error.read()
            summary["steps"].append(
                {
                    "name": name,
                    "method": method,
                    "path": path,
                    "expected": expected,
                    "actual": status,
                    "seconds": round(time.monotonic() - started, 6),
                    "passed": status == expected,
                }
            )
            if status != expected:
                raise RuntimeError(f"{name}: expected {expected}, got {status}")
            return json.loads(body) if body else None

        if request("Health", "GET", "/health", 200) != {"status": "ok"}:
            raise ValueError("Unexpected health response")
        request("Anonymous access denied", "GET", "/tasks", 401)
        username = "staging-" + secrets.token_hex(4)
        password = secrets.token_urlsafe(20)
        request(
            "Register owner",
            "POST",
            "/auth/register",
            201,
            {"username": username, "password": password},
        )
        session = request(
            "Login owner", "POST", "/auth/login", 200, {"username": username, "password": password}
        )
        token = session["access_token"]
        task = request(
            "Create task",
            "POST",
            "/tasks",
            201,
            {"title": "Deployment smoke", "priority": 5},
            token,
        )
        identifier = task["id"]
        request("Read own task", "GET", "/tasks/" + identifier, 200, token=token)
        other = username + "-b"
        request(
            "Register second user",
            "POST",
            "/auth/register",
            201,
            {"username": other, "password": password},
        )
        stranger = request(
            "Login second user",
            "POST",
            "/auth/login",
            200,
            {"username": other, "password": password},
        )["access_token"]
        request("Cross-user access denied", "GET", "/tasks/" + identifier, 404, token=stranger)
        for version, status in [(1, "in_progress"), (2, "done")]:
            changed = request(
                "Transition to " + status,
                "PATCH",
                "/tasks/" + identifier + "/status",
                200,
                {"status": status, "version": version},
                token,
            )
            if changed["status"] != status or changed["version"] != version + 1:
                raise ValueError("Invalid deployed task state or version")
        request("Delete task", "DELETE", "/tasks/" + identifier, 204, token=token)
        request("Deleted task absent", "GET", "/tasks/" + identifier, 404, token=token)
        summary["status"] = "PASS"
    except Exception as error:
        summary["error"] = str(error)
        raise
    finally:
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
        if server_log is not None:
            server_log.close()
        summary["server_stopped"] = process is not None and process.poll() is not None
        (output / "deployment.json").write_text(json.dumps(summary, indent=2))
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            lines = [
                "## CD · ephemeral staging",
                "",
                f"Result: **{summary['status']}** · revision `{args.revision}`",
                "",
                "Accepted wheel installed into a new venv; Uvicorn started and exercised through HTTP.",
                "The temporary service is stopped after this job; this is not a persistent public endpoint.",
                "",
                "| Check | Expected | Actual |",
                "|---|---:|---:|",
            ]
            lines.extend(
                f"| {x['name']} | {x['expected']} | {x['actual']} |" for x in summary["steps"]
            )
            if "artifact" in summary:
                lines.extend(["", "Wheel SHA-256: `" + summary["artifact"]["sha256"] + "`"])
            with Path(os.environ["GITHUB_STEP_SUMMARY"]).open("a") as report:
                report.write("\n".join(lines) + "\n")
        print(json.dumps({k: summary[k] for k in ["environment", "status", "server_stopped"]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
