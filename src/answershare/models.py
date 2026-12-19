"""Plain data types shared by every part of AnswerShare."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Brand:
    """A brand to look for in answers: yours or a rival's."""

    name: str
    aliases: tuple[str, ...] = ()
    domains: tuple[str, ...] = ()

    @property
    def terms(self) -> tuple[str, ...]:
        """Every spelling that counts as naming this brand."""
        return (self.name, *self.aliases)


@dataclass(frozen=True)
class Question:
    """A question a real customer might ask an AI assistant."""

    id: str
    text: str
    intent: str = "category"  # category | problem | comparison | brand


@dataclass(frozen=True)
class Source:
    """A web page an engine cited or looked at."""

    url: str
    title: str = ""
    domain: str = ""


@dataclass
class Reply:
    """What one engine said to one question, as returned by an engine adapter."""

    text: str
    model: str
    sources: list[Source] = field(default_factory=list)
    """Pages the engine cited in its answer."""
    retrieved: list[Source] = field(default_factory=list)
    """Pages the engine looked at but may not have cited (only some engines expose this)."""
    search_queries: list[str] = field(default_factory=list)
    raw: dict | None = None


@dataclass
class Answer:
    """A stored reply, tied to a run, question, engine and sample number."""

    run_id: int
    question_id: str
    engine: str
    sample: int
    model: str
    text: str
    sources: list[Source]
    retrieved: list[Source]
    search_queries: list[str]
    asked_at: str
    latency_ms: int
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None


@dataclass(frozen=True)
class Run:
    id: int
    started_at: str
    finished_at: str | None
    engines: tuple[str, ...]
    samples: int
    label: str = ""
    questions: tuple[str, ...] | None = None
    """Ids of the questions the run was limited to with --questions; None means all of them."""
