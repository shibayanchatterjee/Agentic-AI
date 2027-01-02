"""Saves workflows and run history in one SQLite file."""

import json
import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .runner import Step
from .workflow import Workflow

SCHEMA = """
CREATE TABLE IF NOT EXISTS workflows (
    id TEXT PRIMARY KEY, definition TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
    id TEXT PRIMARY KEY,
    workflow_id TEXT NOT NULL REFERENCES workflows(id) ON DELETE CASCADE,
    started_by TEXT NOT NULL, status TEXT NOT NULL, started_at TEXT NOT NULL, finished_at TEXT
);
CREATE INDEX IF NOT EXISTS runs_by_workflow ON runs(workflow_id, started_at);
CREATE TABLE IF NOT EXISTS steps (
    run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    block TEXT NOT NULL, status TEXT NOT NULL, output TEXT, error TEXT,
    started_at TEXT NOT NULL, finished_at TEXT,
    PRIMARY KEY (run_id, block)
);
"""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


class Store:
    def __init__(self, path: Path | str):
        # Every call comes from the engine's event loop, so calls never overlap, even though the
        # loop can run in another thread than the one that opened the file.
        self._db = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.executescript(SCHEMA)
        # Nothing can still be running when the engine has only just started.
        self._db.execute("UPDATE runs SET status = 'interrupted' WHERE status = 'running'")
        self._db.execute("UPDATE steps SET status = 'interrupted' WHERE status = 'running'")

    def close(self) -> None:
        self._db.close()

    def save(self, workflow: Workflow, workflow_id: str | None = None) -> str:
        workflow_id = workflow_id or uuid.uuid4().hex
        self._db.execute(
            "INSERT INTO workflows VALUES (?, ?, ?) ON CONFLICT (id) DO UPDATE "
            "SET definition = excluded.definition, updated_at = excluded.updated_at",
            (workflow_id, workflow.model_dump_json(), _now()),
        )
        return workflow_id

    def workflow(self, workflow_id: str) -> Workflow | None:
        row = self._db.execute(
            "SELECT definition FROM workflows WHERE id = ?", (workflow_id,)
        ).fetchone()
        return Workflow.model_validate_json(row["definition"]) if row else None

    def workflows(self) -> dict[str, Workflow]:
        rows = self._db.execute("SELECT id, definition FROM workflows ORDER BY updated_at DESC")
        return {row["id"]: Workflow.model_validate_json(row["definition"]) for row in rows}

    def delete(self, workflow_id: str) -> None:
        self._db.execute("DELETE FROM workflows WHERE id = ?", (workflow_id,))

    def start_run(self, workflow_id: str, started_by: str) -> str:
        run_id = uuid.uuid4().hex
        self._db.execute(
            "INSERT INTO runs VALUES (?, ?, ?, 'running', ?, NULL)",
            (run_id, workflow_id, started_by, _now()),
        )
        return run_id

    def finish_run(self, run_id: str, status: str) -> None:
        self._db.execute(
            "UPDATE runs SET status = ?, finished_at = ? WHERE id = ?", (status, _now(), run_id)
        )

    def record(self, run_id: str, step: Step) -> None:
        finished = None if step.status == "running" else _now()
        output = None if step.output is None else json.dumps(step.output, ensure_ascii=False)
        self._db.execute(
            "INSERT INTO steps VALUES (?, ?, ?, ?, ?, ?, ?) ON CONFLICT (run_id, block) DO UPDATE "
            "SET status = excluded.status, output = excluded.output, error = excluded.error, "
            "finished_at = excluded.finished_at",
            (run_id, step.block, step.status, output, step.error, _now(), finished),
        )

    def runs(self, workflow_id: str, limit: int = 50) -> list[dict[str, Any]]:
        rows = self._db.execute(
            "SELECT * FROM runs WHERE workflow_id = ? ORDER BY started_at DESC LIMIT ?",
            (workflow_id, limit),
        )
        return [dict(row) for row in rows]

    def run(self, run_id: str) -> dict[str, Any] | None:
        row = self._db.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            return None
        steps = self._db.execute(
            "SELECT block, status, output, error, started_at, finished_at FROM steps "
            "WHERE run_id = ? ORDER BY rowid",
            (run_id,),
        )
        return dict(row) | {
            "steps": [
                dict(step) | {"output": json.loads(step["output"]) if step["output"] else None}
                for step in steps
            ]
        }
