"""Durable saved analyses, separate from the replaceable OEIS indexes."""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path


class InvestigationStore:
    def __init__(self, path: Path):
        self.path = path

    @contextmanager
    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.path)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS investigations (
                    id TEXT PRIMARY KEY, title TEXT NOT NULL, notes TEXT NOT NULL DEFAULT '',
                    ruled_out TEXT NOT NULL DEFAULT '{}', updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS investigation_runs (
                    investigation_id TEXT NOT NULL REFERENCES investigations(id),
                    id TEXT NOT NULL, parent_id TEXT,
                    finished_at TEXT NOT NULL, status TEXT NOT NULL, term_count INTEGER NOT NULL,
                    payload TEXT NOT NULL, PRIMARY KEY (investigation_id, id)
                );
            """)
            with conn:
                yield conn
        finally:
            conn.close()

    @staticmethod
    def _insert_run(conn, investigation_id, job) -> None:
        query = (job["output"] or {}).get("query") if isinstance(job["output"], dict) else None
        conn.execute(
            "INSERT INTO investigation_runs VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                investigation_id, job["id"], job.get("parent_run_id"), job["finished_at"],
                job["status"], len(query) if isinstance(query, list) else 0,
                json.dumps(job, ensure_ascii=False),
            ),
        )

    def create(self, job: dict) -> dict:
        query = job["output"]["query"]
        title = ", ".join("?" if term is None else str(term) for term in query[:6])
        if len(query) > 6:
            title += ", …"
        investigation_id = uuid.uuid4().hex
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO investigations (id, title, updated_at) VALUES (?, ?, ?)",
                (investigation_id, title, job["finished_at"]),
            )
            self._insert_run(conn, investigation_id, {**job, "parent_run_id": None})
        return self.get(investigation_id)

    def append_run(self, investigation_id: str, job: dict) -> None:
        with self._connect() as conn:
            self._insert_run(conn, investigation_id, job)
            conn.execute(
                "UPDATE investigations SET updated_at = ? WHERE id = ?", (job["finished_at"], investigation_id)
            )

    def list(self) -> list[dict]:
        with self._connect() as conn:
            return [
                dict(row) for row in conn.execute(
                    "SELECT id, title, updated_at FROM investigations ORDER BY updated_at DESC, id"
                )
            ]

    def get(self, investigation_id: str) -> dict:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM investigations WHERE id = ?", (investigation_id,)).fetchone()
            if row is None:
                raise KeyError(investigation_id)
            runs = conn.execute(
                "SELECT id, parent_id, finished_at, status, term_count FROM investigation_runs "
                "WHERE investigation_id = ? ORDER BY finished_at DESC, id",
                (investigation_id,),
            )
            return {**dict(row), "ruled_out": json.loads(row["ruled_out"]), "runs": [dict(run) for run in runs]}

    def get_run(self, investigation_id: str, run_id: str) -> dict:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT payload FROM investigation_runs WHERE investigation_id = ? AND id = ?",
                (investigation_id, run_id),
            ).fetchone()
            if row is None:
                raise KeyError(run_id)
            return {**json.loads(row["payload"]), "investigation_id": investigation_id}

    def update(self, investigation_id: str, changes: dict, now: str) -> dict:
        title, notes = changes.get("title"), changes.get("notes")
        exclusion = changes.get("exclusion")
        if title is not None and (not isinstance(title, str) or not title.strip()):
            raise ValueError("title must be nonempty text")
        if notes is not None and not isinstance(notes, str):
            raise ValueError("notes must be text")
        if exclusion is not None and not (
            isinstance(exclusion, dict) and isinstance(exclusion.get("key"), str)
            and isinstance(exclusion.get("label"), (str, type(None)))
        ):
            raise ValueError("exclusion must contain a candidate key and a label or null")
        with self._connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute("SELECT ruled_out FROM investigations WHERE id = ?", (investigation_id,)).fetchone()
            if row is None:
                raise KeyError(investigation_id)
            ruled_out = json.loads(row["ruled_out"])
            if exclusion is not None:
                if exclusion.get("label") is None:
                    ruled_out.pop(exclusion["key"], None)
                else:
                    ruled_out[exclusion["key"]] = exclusion["label"]
            conn.execute(
                "UPDATE investigations SET title = COALESCE(?, title), notes = COALESCE(?, notes), "
                "ruled_out = ?, updated_at = ? WHERE id = ?",
                (title.strip() if title is not None else None, notes, json.dumps(ruled_out), now, investigation_id),
            )
        return self.get(investigation_id)
