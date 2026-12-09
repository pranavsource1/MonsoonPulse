"""SQLite audit records, recoverable JSONL export, and dated weather caches."""

import json
import logging
import os
from datetime import date
from pathlib import Path

from sqlalchemy import URL, create_engine
from sqlalchemy.pool import NullPool

from monsoon.agents.state import AuditRecord, Outcome, RunResult, Snapshot

LOG = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS weather_runs (
    run_id TEXT PRIMARY KEY, created_at TEXT NOT NULL, payload TEXT NOT NULL,
    exported INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS weather_snapshots (
    region TEXT NOT NULL, issue_date TEXT NOT NULL, payload TEXT NOT NULL,
    PRIMARY KEY (region, issue_date)
);
CREATE TABLE IF NOT EXISTS weather_forecasts (
    region TEXT NOT NULL, issue_date TEXT NOT NULL, run_id TEXT NOT NULL,
    PRIMARY KEY (region, issue_date)
);
"""


class AuditStore:
    def __init__(self, database: Path, jsonl: Path) -> None:
        self.database = database
        self.jsonl = jsonl
        database.parent.mkdir(parents=True, exist_ok=True)
        self.engine = create_engine(
            URL.create("sqlite", database=str(database.resolve())),
            connect_args={"timeout": 5},
            poolclass=NullPool,
        )
        with self.engine.begin() as connection:
            for statement in SCHEMA.strip().split(";"):
                if statement.strip():
                    connection.exec_driver_sql(statement)

    def save_snapshot(self, snapshot: Snapshot) -> None:
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO weather_snapshots VALUES (?, ?, ?) "
                "ON CONFLICT(region, issue_date) DO UPDATE SET payload=excluded.payload",
                (snapshot.region, snapshot.issue_date.isoformat(), snapshot.model_dump_json()),
            )

    def snapshot(self, region: str, latest: date, *, live_only: bool = False) -> Snapshot | None:
        with self.engine.connect() as connection:
            row = connection.exec_driver_sql(
                "SELECT payload FROM weather_snapshots WHERE region=? AND issue_date<=? "
                "AND (NOT ? OR json_extract(payload, '$.historical')=0) "
                "ORDER BY issue_date DESC LIMIT 1",
                (region, latest.isoformat(), live_only),
            ).fetchone()
        return Snapshot.model_validate_json(row[0]) if row else None

    def save(self, record: AuditRecord) -> None:
        result = record.result
        with self.engine.begin() as connection:
            connection.exec_driver_sql(
                "INSERT INTO weather_runs(run_id, created_at, payload) VALUES (?, ?, ?)",
                (result.run_id, result.created_at.isoformat(), record.model_dump_json()),
            )
            if (
                result.outcome != Outcome.FALLBACK
                and result.forecasts
                and result.region
                and result.source_issue_date
                and result.data_freshness.status != "stale"
            ):
                connection.exec_driver_sql(
                    "INSERT INTO weather_forecasts VALUES (?, ?, ?) "
                    "ON CONFLICT(region, issue_date) DO UPDATE SET run_id=excluded.run_id",
                    (result.region, result.source_issue_date.isoformat(), result.run_id),
                )
        try:
            self.flush_jsonl()
        except OSError:
            LOG.exception("JSONL export is pending in SQLite")

    def flush_jsonl(self) -> None:
        self.jsonl.parent.mkdir(parents=True, exist_ok=True)
        with self.engine.begin() as connection:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            pending = connection.exec_driver_sql(
                "SELECT run_id, payload FROM weather_runs WHERE exported=0 ORDER BY rowid"
            ).fetchall()
            if not pending:
                return
            with self.jsonl.open("a+b") as log_file:
                log_file.seek(0)
                existing = set()
                tail = b""
                for tail in log_file:
                    try:
                        existing.add(json.loads(tail)["result"]["run_id"])
                    except (ValueError, KeyError, TypeError):
                        LOG.warning("Skipped a damaged JSONL record; SQLite is authoritative.")
                if tail and not tail.endswith(b"\n"):
                    log_file.write(b"\n")
                for run_id, payload in pending:
                    if run_id not in existing:
                        log_file.write(payload.encode("utf-8") + b"\n")
                log_file.flush()
                os.fsync(log_file.fileno())
            connection.exec_driver_sql(
                "UPDATE weather_runs SET exported=1 WHERE run_id=?",
                [(run_id,) for run_id, _ in pending],
            )

    def get(self, run_id: str) -> AuditRecord | None:
        with self.engine.connect() as connection:
            row = connection.exec_driver_sql(
                "SELECT payload FROM weather_runs WHERE run_id=?", (run_id,)
            ).fetchone()
        return AuditRecord.model_validate_json(row[0]) if row else None

    def forecast(self, region: str, latest: date) -> RunResult | None:
        with self.engine.connect() as connection:
            row = connection.exec_driver_sql(
                "SELECT r.payload FROM weather_forecasts f JOIN weather_runs r "
                "ON f.run_id=r.run_id WHERE f.region=? AND f.issue_date<=? "
                "ORDER BY f.issue_date DESC LIMIT 1",
                (region, latest.isoformat()),
            ).fetchone()
        return AuditRecord.model_validate_json(row[0]).result if row else None
