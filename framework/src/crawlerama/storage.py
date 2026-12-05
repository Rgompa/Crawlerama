"""File-backed persistence: one directory per run under the workspace."""

from __future__ import annotations

import os
import re
import shutil
import uuid
from pathlib import Path

from crawlerama.models import Run, utc_now

_RUN_ID = re.compile(r"^[0-9a-f]{12}$")


class RunNotFoundError(KeyError):
    """No run exists with the requested id."""


def new_run_id() -> str:
    return uuid.uuid4().hex[:12]


class RunStore:
    """Layout: ``<workspace>/runs/<run id>/run.json`` plus ``automation/`` for generated code."""

    def __init__(self, workspace_dir: Path) -> None:
        self._root = workspace_dir.resolve() / "runs"
        self._root.mkdir(parents=True, exist_ok=True)

    def run_dir(self, run_id: str) -> Path:
        # Run ids arrive in URLs; refusing anything but our own format keeps paths in the workspace.
        if not _RUN_ID.fullmatch(run_id):
            raise RunNotFoundError(run_id)
        return self._root / run_id

    def automation_dir(self, run_id: str) -> Path:
        return self.run_dir(run_id) / "automation"

    def save(self, run: Run) -> None:
        run.updated_at = utc_now()
        directory = self.run_dir(run.id)
        directory.mkdir(parents=True, exist_ok=True)
        target = directory / "run.json"
        temporary = target.with_suffix(".json.tmp")
        temporary.write_text(run.model_dump_json(indent=2), encoding="utf-8")
        os.replace(temporary, target)  # atomic: a crash never leaves a half-written run

    def load(self, run_id: str) -> Run:
        path = self.run_dir(run_id) / "run.json"
        if not path.is_file():
            raise RunNotFoundError(run_id)
        return Run.model_validate_json(path.read_text(encoding="utf-8"))

    def load_all(self) -> list[Run]:
        runs = []
        for path in self._root.glob("*/run.json"):
            if _RUN_ID.fullmatch(path.parent.name):
                runs.append(Run.model_validate_json(path.read_text(encoding="utf-8")))
        return sorted(runs, key=lambda run: run.created_at, reverse=True)

    def delete(self, run_id: str) -> None:
        shutil.rmtree(self.run_dir(run_id), ignore_errors=True)
