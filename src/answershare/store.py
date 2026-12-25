"""A single SQLite file per project. Raw answers are stored; scores are not.

Scores are recomputed from the stored text every time, so fixing a brand alias or a
domain re-scores the whole history consistently.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

from .models import Answer, Run, Source

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
    id           INTEGER PRIMARY KEY,
    started_at   TEXT NOT NULL,
    finished_at  TEXT,
    engines      TEXT NOT NULL,
    samples      INTEGER NOT NULL,
    label        TEXT NOT NULL DEFAULT '',
    questions    TEXT
);
CREATE TABLE IF NOT EXISTS answers (
    id             INTEGER PRIMARY KEY,
    run_id         INTEGER NOT NULL REFERENCES runs(id),
    question_id    TEXT NOT NULL,
    engine         TEXT NOT NULL,
    sample         INTEGER NOT NULL,
    model          TEXT NOT NULL,
    text           TEXT NOT NULL,
    sources        TEXT NOT NULL,
    retrieved      TEXT NOT NULL,
    search_queries TEXT NOT NULL,
    asked_at       TEXT NOT NULL,
    latency_ms     INTEGER NOT NULL,
    error          TEXT,
    raw            TEXT,
    UNIQUE (run_id, question_id, engine, sample)
);
"""


class StoreError(RuntimeError):
    """The answers file can't be opened."""


def now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()


def _src_json(sources: list[Source]) -> str:
    return json.dumps([{"url": s.url, "title": s.title, "domain": s.domain} for s in sources])


def _src_load(text: str) -> list[Source]:
    return [Source(**s) for s in json.loads(text or "[]")]


class Store:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            raise StoreError(f"Can't use the data folder {self.path.parent}: {e.strerror or e}. "
                             "Check data_dir in the project file.") from None
        self.db = None
        try:
            self.db = sqlite3.connect(self.path)
            self.db.row_factory = sqlite3.Row
            self.db.executescript(SCHEMA)
        except sqlite3.Error as e:
            if self.db is not None:
                self.db.close()
            raise StoreError(f"Can't open the saved answers in {self.path}: {e}. If the file is damaged, "
                             "move it away and a new one is made at the next run.") from None
        # Databases made before runs remembered their questions get the column added. NULL there
        # is read as the questions the run holds answers to.
        if "questions" not in {r["name"] for r in self.db.execute("PRAGMA table_info(runs)")}:
            self.db.execute("ALTER TABLE runs ADD COLUMN questions TEXT")
            self.db.commit()

    def close(self) -> None:
        self.db.close()

    def __enter__(self) -> Store:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # runs -----------------------------------------------------------------
    def new_run(
        self, engines: tuple[str, ...], samples: int, label: str = "", started_at: str = "",
        questions: tuple[str, ...] | None = None,
    ) -> int:
        """`questions`: the ids the run asks, so a question added to the project file later doesn't
        make this run look incomplete."""
        cur = self.db.execute(
            "INSERT INTO runs (started_at, engines, samples, label, questions) VALUES (?, ?, ?, ?, ?)",
            (started_at or now_iso(), ",".join(engines), samples, label,
             json.dumps(list(questions)) if questions is not None else None),
        )
        self.db.commit()
        return int(cur.lastrowid)

    def set_label(self, run_id: int, label: str) -> None:
        self.db.execute("UPDATE runs SET label = ? WHERE id = ?", (label, run_id))
        self.db.commit()

    def finish_run(self, run_id: int, finished_at: str = "") -> None:
        self.db.execute(
            "UPDATE runs SET finished_at = ? WHERE id = ?", (finished_at or now_iso(), run_id)
        )
        self.db.commit()

    def runs(self) -> list[Run]:
        rows = self.db.execute("SELECT * FROM runs ORDER BY started_at, id").fetchall()
        asked: dict[int, set[str]] = {}
        for run_id, question in self.db.execute("SELECT DISTINCT run_id, question_id FROM answers"):
            asked.setdefault(run_id, set()).add(question)
        return [
            Run(
                id=r["id"],
                started_at=r["started_at"],
                finished_at=r["finished_at"],
                engines=tuple(e for e in r["engines"].split(",") if e),
                samples=r["samples"],
                label=r["label"],
                questions=(tuple(json.loads(r["questions"])) if r["questions"]
                           else tuple(sorted(asked.get(r["id"], ())))),
            )
            for r in rows
        ]

    def run(self, run_id: int) -> Run:
        for r in self.runs():
            if r.id == run_id:
                return r
        raise KeyError(f"no run with id {run_id}")

    # answers --------------------------------------------------------------
    def add_answer(self, a: Answer, raw: dict | None = None) -> None:
        self.db.execute(
            """INSERT OR REPLACE INTO answers
               (run_id, question_id, engine, sample, model, text, sources, retrieved,
                search_queries, asked_at, latency_ms, error, raw)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                a.run_id,
                a.question_id,
                a.engine,
                a.sample,
                a.model,
                a.text,
                _src_json(a.sources),
                _src_json(a.retrieved),
                json.dumps(a.search_queries),
                a.asked_at,
                a.latency_ms,
                a.error,
                json.dumps(raw) if raw is not None else None,
            ),
        )
        self.db.commit()

    def answers(self, run_id: int | None = None, include_errors: bool = False) -> list[Answer]:
        sql = "SELECT * FROM answers"
        args: tuple = ()
        clauses = []
        if run_id is not None:
            clauses.append("run_id = ?")
            args += (run_id,)
        if not include_errors:
            clauses.append("error IS NULL")
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY run_id, question_id, engine, sample"
        return [self._answer(r) for r in self.db.execute(sql, args).fetchall()]

    def done_cells(self, run_id: int) -> set[tuple[str, str, int]]:
        rows = self.db.execute(
            "SELECT question_id, engine, sample FROM answers WHERE run_id = ? AND error IS NULL",
            (run_id,),
        ).fetchall()
        return {(r[0], r[1], r[2]) for r in rows}

    @staticmethod
    def _answer(r: sqlite3.Row) -> Answer:
        return Answer(
            run_id=r["run_id"],
            question_id=r["question_id"],
            engine=r["engine"],
            sample=r["sample"],
            model=r["model"],
            text=r["text"],
            sources=_src_load(r["sources"]),
            retrieved=_src_load(r["retrieved"]),
            search_queries=json.loads(r["search_queries"] or "[]"),
            asked_at=r["asked_at"],
            latency_ms=r["latency_ms"],
            error=r["error"],
        )
