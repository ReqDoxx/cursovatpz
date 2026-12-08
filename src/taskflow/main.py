"""Local entry point. No automatic service installation."""

import os
from pathlib import Path

from taskflow.api import create_app

app = create_app(Path(os.environ.get("TASKFLOW_DB", "data/taskflow.sqlite3")))
