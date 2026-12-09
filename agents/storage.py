from __future__ import annotations

import hashlib
import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ProjectStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        return connection

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._connection() as connection:
            connection.executescript("""
                CREATE TABLE IF NOT EXISTS projects (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS documents (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    filename TEXT NOT NULL, category TEXT NOT NULL, content TEXT NOT NULL, content_hash TEXT NOT NULL,
                    created_at TEXT NOT NULL, UNIQUE(project_id, content_hash)
                );
                CREATE TABLE IF NOT EXISTS runs (
                    id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    status TEXT NOT NULL, plan_json TEXT NOT NULL, extraction_json TEXT NOT NULL,
                    review_json TEXT NOT NULL, outputs_json TEXT NOT NULL, source_names_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS approvals (
                    run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
                    artifact_key TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('approved', 'rejected')),
                    reviewer TEXT NOT NULL, notes TEXT NOT NULL DEFAULT '', reviewed_at TEXT NOT NULL,
                    PRIMARY KEY(run_id, artifact_key)
                );
            """)

    def create_project(self, name: str) -> str:
        project_id = uuid.uuid4().hex
        now = _now()
        with self._connection() as connection:
            connection.execute("INSERT INTO projects VALUES (?, ?, ?, ?)", (project_id, name, now, now))
        return project_id

    def list_projects(self) -> list[dict[str, Any]]:
        with self._connection() as connection:
            return [dict(row) for row in connection.execute("SELECT * FROM projects ORDER BY updated_at DESC")]

    def get_project(self, project_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
            return dict(row) if row else None

    def add_document(self, project_id: str, filename: str, category: str, content: str) -> None:
        content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
        with self._connection() as connection:
            connection.execute(
                "INSERT OR IGNORE INTO documents(project_id, filename, category, content, content_hash, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (project_id, filename, category, content, content_hash, _now()),
            )
            connection.execute("UPDATE projects SET updated_at = ? WHERE id = ?", (_now(), project_id))

    def list_documents(self, project_id: str) -> list[dict[str, Any]]:
        with self._connection() as connection:
            return [dict(row) for row in connection.execute(
                "SELECT * FROM documents WHERE project_id = ? ORDER BY created_at, id", (project_id,)
            )]

    def save_run(self, state: dict[str, Any]) -> None:
        output = state["outputs"]
        approvals = [
            (state["run_id"], key, "rejected", "Governance reviewer", "Evidence check failed; review source mapping.", _now())
            for key, artifact in output.items()
            if artifact.get("approval_required") and state["review"]["overall_status"] == "attention_required"
            and any(check["name"] == "Evidence support" and check["status"] == "fail" for check in state["review"]["checks"])
        ]
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO runs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    state["run_id"], state["project_id"], "awaiting_human_approval",
                    json.dumps(state["plan"]), json.dumps(state["extraction"]), json.dumps(state["review"]),
                    json.dumps(output), json.dumps([d["filename"] for d in state["documents"]]), _now(),
                ),
            )
            if approvals:
                connection.executemany("INSERT INTO approvals VALUES (?, ?, ?, ?, ?, ?)", approvals)

    def set_approval(self, run_id: str, artifact_key: str, status: str, reviewer: str, notes: str = "") -> None:
        if status not in {"approved", "rejected"}:
            raise ValueError("Approval status must be 'approved' or 'rejected'.")
        if not reviewer.strip():
            raise ValueError("Reviewer name is required.")
        with self._connection() as connection:
            connection.execute(
                "INSERT INTO approvals(run_id, artifact_key, status, reviewer, notes, reviewed_at) VALUES (?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(run_id, artifact_key) DO UPDATE SET status=excluded.status, reviewer=excluded.reviewer, "
                "notes=excluded.notes, reviewed_at=excluded.reviewed_at",
                (run_id, artifact_key, status, reviewer, notes, _now()),
            )
            run_row = connection.execute("SELECT outputs_json FROM runs WHERE id = ?", (run_id,)).fetchone()
            if run_row is None:
                raise ValueError(f"Unknown run id: {run_id}")
            required = [
                key for key, artifact in json.loads(run_row["outputs_json"]).items()
                if artifact.get("approval_required")
            ]
            review_statuses = {
                row["artifact_key"]: row["status"]
                for row in connection.execute("SELECT artifact_key, status FROM approvals WHERE run_id = ?", (run_id,))
            }
            if any(review_statuses.get(key) == "rejected" for key in required):
                run_status = "review_required"
            elif required and all(review_statuses.get(key) == "approved" for key in required):
                run_status = "approved"
            else:
                run_status = "awaiting_human_approval"
            connection.execute("UPDATE runs SET status = ? WHERE id = ?", (run_status, run_id))

    def get_approvals(self, run_id: str) -> dict[str, dict[str, str]]:
        with self._connection() as connection:
            rows = connection.execute("SELECT * FROM approvals WHERE run_id = ?", (run_id,))
            return {row["artifact_key"]: dict(row) for row in rows}

    def _deserialize_run(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"], "project_id": row["project_id"], "status": row["status"],
            "plan": json.loads(row["plan_json"]), "extraction": json.loads(row["extraction_json"]),
            "review": json.loads(row["review_json"]), "outputs": json.loads(row["outputs_json"]),
            "source_names": json.loads(row["source_names_json"]), "created_at": row["created_at"],
        }

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
            return self._deserialize_run(row) if row else None

    def get_latest_run(self, project_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM runs WHERE project_id = ? ORDER BY created_at DESC LIMIT 1", (project_id,)
            ).fetchone()
            return self._deserialize_run(row) if row else None

    def list_runs(self, project_id: str, limit: int = 20) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT * FROM runs WHERE project_id = ? ORDER BY created_at DESC LIMIT ?", (project_id, limit)
            )
            return [self._deserialize_run(row) for row in rows]

    def get_project_memory(self, project_id: str, limit: int = 5) -> list[dict[str, Any]]:
        runs = self.list_runs(project_id, limit)
        return [
            {"created_at": run["created_at"], "summary": run["extraction"].get("project_summary", ""),
             "decisions": run["extraction"].get("decisions", []), "open_risks": run["extraction"].get("risks", [])}
            for run in runs
        ]
