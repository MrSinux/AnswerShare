"""What every engine adapter provides."""

from __future__ import annotations

from typing import Protocol

from ..models import Question, Reply


class EngineError(RuntimeError):
    """This call failed. The run records the error and moves on."""


class EngineUnavailable(EngineError):
    """This engine can't be used at all right now (no key, not installed, quota used up).
    The run stops asking this engine and carries on with the others."""


class Engine(Protocol):
    name: str
    model: str
    min_interval_s: float

    def check(self) -> str:
        """Say how the engine will be reached, without making a paid or counted call.
        Raise EngineUnavailable if it can't be used."""
        ...

    def ask(self, question: Question) -> Reply: ...
