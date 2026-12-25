"""Ask every question to every engine, several times, and store what comes back."""

from __future__ import annotations

import time
from collections.abc import Callable

from .config import Project
from .engines.base import Engine, EngineError, EngineUnavailable
from .models import Answer, Question, Run
from .store import Store, now_iso


def resume_questions(project: Project, original: Run) -> tuple[Question, ...]:
    """The questions a run started with, so resuming fills the same grid: all of them, or the
    ones picked with --questions. Ids since removed from the project file are left out."""
    if original.questions is None:
        return project.questions
    return tuple(q for q in project.questions if q.id in original.questions)


def run(
    project: Project,
    store: Store,
    engines: dict[str, Engine],
    samples: int | None = None,
    questions: tuple[Question, ...] | None = None,
    label: str = "",
    resume_run_id: int | None = None,
    started_at: str = "",
    clock: Callable[[], str] = now_iso,
    sleep: Callable[[float], None] = time.sleep,
    log: Callable[[str], None] = print,
) -> int:
    samples = samples or project.samples
    if resume_run_id is not None:
        run_id = resume_run_id
        questions = questions or resume_questions(project, store.run(run_id))
        done = store.done_cells(run_id)
    else:
        questions = questions or project.questions
        limited = {q.id for q in questions} != {q.id for q in project.questions}
        run_id = store.new_run(tuple(engines), samples, label=label, started_at=started_at,
                               questions=tuple(q.id for q in questions) if limited else None)
        done = set()

    total = len(questions) * len(engines) * samples
    stopped: dict[str, str] = {}
    last_call: dict[str, float] = {}
    n = 0
    # Repeat samples go in separate passes so the same question isn't asked back to back.
    for sample in range(1, samples + 1):
        for q in questions:
            for name, engine in engines.items():
                n += 1
                if (q.id, name, sample) in done or name in stopped:
                    continue
                wait = engine.min_interval_s - (time.monotonic() - last_call.get(name, -1e9))
                if wait > 0:
                    sleep(wait)
                started = time.monotonic()
                last_call[name] = started
                try:
                    reply = engine.ask(q)
                except EngineUnavailable as e:
                    stopped[name] = str(e)
                    log(f"  {name}: stopped. {e}")
                    continue
                except EngineError as e:
                    store.add_answer(
                        Answer(run_id, q.id, name, sample, engine.model, "", [], [], [],
                               clock(), int((time.monotonic() - started) * 1000), str(e))
                    )
                    log(f"  [{n}/{total}] {name} · {q.id} #{sample}: error. {e}")
                    continue
                store.add_answer(
                    Answer(
                        run_id=run_id,
                        question_id=q.id,
                        engine=name,
                        sample=sample,
                        model=reply.model,
                        text=reply.text,
                        sources=reply.sources,
                        retrieved=reply.retrieved,
                        search_queries=reply.search_queries,
                        asked_at=clock(),
                        latency_ms=int((time.monotonic() - started) * 1000),
                    ),
                    raw=reply.raw,
                )
                found = len(reply.sources)
                log(f"  [{n}/{total}] {name} · {q.id} #{sample}: {found} source{'' if found == 1 else 's'}")
    store.finish_run(run_id, finished_at=clock())
    for name, why in stopped.items():
        log(f"Note: {name} stopped early ({why}).")
    return run_id
