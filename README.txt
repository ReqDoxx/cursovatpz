TaskFlow API: CI/CD demonstration
Repository: https://github.com/ReqDoxx/cursovatpz

The workflow has two jobs:
1. CI: locked dependencies, pip-audit, Ruff, Bandit, 25 tests, coverage >=90%,
   wheel build, installed-wheel import and health check.
2. CD: a separate GitHub-hosted runner downloads the accepted wheel, verifies
   SHA-256, installs it into a new venv, starts Uvicorn, and checks the HTTP API.

The staging environment is temporary: it exists for the deployment job and
is stopped after the HTTP checks. This repository does not provide a permanent
public API endpoint. The production environment is outside this demonstration.

A failed CI job prevents deployment and accepted-wheel publication.
Reports are retained for 7 days. Run the main branch to execute both jobs.
Run demo/priority-regression manually to observe failed tests and skipped CD.
The demonstration branch intentionally rejects the otherwise valid priority 5.

Local reproduction (Linux, Python 3.12)
python3.12 -m venv .venv
.venv/bin/python -m pip install --require-hashes -r requirements.lock
.venv/bin/python ci/audit.py
.venv/bin/python ci/run_pipeline.py --mode parallel --run-id manual-01
.venv/bin/python ci/deploy_staging.py --artifact-dir releases/manual-01 --output artifacts/deployment-manual-01 --revision local

Use a new run-id and output directory for every run. Refresh the audit before
starting a new cycle; an audit snapshot expires after 24 hours.

Results: artifacts/<run-id>/summary.json, *-junit.xml, logs, coverage.json,
sast.json; accepted wheels: releases/<run-id>/.
Deployment: artifacts/deployment-*/deployment.json and server/install logs.

Service launch
PYTHONPATH=src .venv/bin/python -m uvicorn taskflow.main:app --host 127.0.0.1 --port 8000
OpenAPI UI: http://127.0.0.1:8000/docs

Test design and provenance
10 baseline scenarios (B01-B10) + 12 generated boundary cases + 3 additional
AI-suggested edge scenarios (AI01-AI03), for 25 pytest cases in total.
The baseline, generator and templates were also prepared with AI assistance;
the three groups describe their role in the suite, not exclusive authorship.

Generator: ci/generate_cases.py
Input: test_design/constraints.json (requirements R04 and R05)
Output: test_design/generated_cases.json
Algorithm: min-1, min, min+1, max-1, max, max+1 for each of two fields.
The generator uses requirements, not validation functions from application code.
CI regenerates the data and verifies it against the committed result.

Run by group:
.venv/bin/python -m pytest -q -m baseline
.venv/bin/python -m pytest -q -m generated
.venv/bin/python -m pytest -q -m ai_assisted

The complete catalogue, including expected outcomes and assistance provenance,
is available in test_design/catalog.json and test_design/generated_cases.json.
Previous 52-case workflow runs remain in GitHub history. They describe an earlier
suite; the current workflow and catalogue use the 25-case suite.
